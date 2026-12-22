"""The steps of Имоти: python -m ingest.run --step <step>

    migrate    the tables and the registers (the foundation of danni must be there)
    register   the monthly extracts of the property register from the archive of Наблюдател, newest first;
               --limit N reads at most N extracts in one run (each is 100-200 MB)
    sales      the public sales of the private bailiffs, every page of the list
    check      every quality rule
    freshness  the list of problems, empty when all is well

Ingest and serving are apart. The steps above fill imoti_src and imoti; the pages read pub_imoti, which changes only by
a publication at the end of a step whose rules all hold (db/publish/*.sql).
"""
import argparse
import json

from . import archive, bcpea, http, pipeline, register, store
from .config import DATASET, DSN, RAW, ROOT, TOOL
from .pipeline import ShapeError

REFERENCE = {'Номенклатура на службите по вписвания': 'offices', 'Номенклатура на видовете актове': 'acts',
             'Номенклатура на видовете имоти': 'kinds'}


def done(conn):
    """The sha256 of the extracts already taken in. A held one is read again, so that it can be confirmed, and a refused
    one, so that a corrected parser takes it."""
    return {s for (s,) in conn.execute('''SELECT DISTINCT f.sha256 FROM ops.load l JOIN ops.raw_file f USING (raw_file_id)
        WHERE l.tool = %s AND l.source = 'register' AND l.status IN ('loaded', 'confirmed', 'unchanged')''', (TOOL,))}


def _registered(conn, r, ref, line, root):
    _, raw = pipeline.register_raw(conn, r, 'register-ref', ref, archive.path_of(line, root), media_type='application/json',
                                   expect_sha=line['sha256'])
    return raw


def read_register(conn, r, root=None, now=None, limit=None):
    now = now or pipeline.utcnow()
    archive.check_fresh('egov', part=DATASET, now=now, root=root)
    listing = archive.latest('egov', {f'{DATASET}/list'}, root).get(f'{DATASET}/list')
    if not listing:
        raise archive.ArchiveError('архивът още няма списъка с ресурсите на регистъра')
    resources = json.loads(_registered(conn, r, 'list', listing, root))
    months = {}
    for res in resources:
        month = register.month_of(res['name'])
        if month:
            months.setdefault(month, []).append(res)
        elif res['name'] not in REFERENCE:
            raise ShapeError(f'непознат ресурс в набора: {res["name"]!r}')
    lines = archive.latest('egov', {res['uri'] for res in resources}, root)

    names = {}
    for res in resources:
        if res['name'] in REFERENCE:
            if res['uri'] not in lines:
                raise archive.ArchiveError(f'архивът още няма „{res["name"]}“')
            names[REFERENCE[res['name']]] = _registered(conn, r, res['uri'], lines[res['uri']], root)
    if len(names) != len(REFERENCE):
        raise ShapeError('в набора липсва номенклатура')
    offices, acts = register.offices(names['offices']), register.act_types(names['acts'])
    register.property_types(names['kinds'])
    municipalities = register.Municipalities(conn.execute(
        'SELECT municipality_code, oblast_code, name_bg FROM core.municipality WHERE gone_at IS NULL').fetchall())
    store.write_act_types(conn, acts)

    taken = done(conn)
    problems, read, missing, waiting = [], 0, [], []
    for month in sorted(months, reverse=True):
        ref = month.strftime('%Y-%m')
        # a month given twice (2023-03): the resource that has documents, the newer one if both do
        held = sorted((res for res in months[month] if res['uri'] in lines), key=lambda res: res.get('created_at') or '',
                      reverse=True)
        if not held:
            waiting.append(ref)
            continue
        res = next((x for x in held if register.has_data(archive.path_of(lines[x['uri']], root))), None)
        if not res:
            store.mark_missing(conn, month, held[0]['uri'], now)
            missing.append(ref)
            continue
        line = lines[res['uri']]
        if line['sha256'] in taken or (limit is not None and read >= limit):
            continue
        read += 1
        file, raw = pipeline.register_raw(conn, r, 'register', ref, archive.path_of(line, root), media_type='application/json',
                                          fetched_at=archive.stamp(line['at']), expect_sha=line['sha256'])
        del raw   # the parser reads the file piece by piece
        try:
            rows = register.parse(file.path, month, offices, acts, municipalities)
        except ShapeError as e:
            pipeline.reject(conn, r, 'register', ref, e, file.raw_file_id, now=now)
            problems.append(f'регистър {ref}: {e}')
            continue
        pipeline.load(conn, r, 'register', ref, rows, store.write_month(month, res['uri'], now), raw_file_id=file.raw_file_id,
                      current=store.read_month, now=now, hold_when=register.hold_when)
    r.stats.update(read=read, no_data_at_source=sorted(missing), not_in_archive=sorted(waiting))
    return problems


def read_sales(conn, r, get=http.fetch, now=None):
    now = now or pipeline.utcnow()
    files = []

    def page(n):
        raw = get(bcpea.page_url(n))
        files.append(pipeline.save_raw(conn, r, 'sales', f'page-{n}', raw, RAW, name=f'page-{n}.html', media_type='text/html'))
        return raw

    try:
        rows = bcpea.read_all(page)
    except (ShapeError, UnicodeDecodeError, ValueError, http.Refused, RuntimeError) as e:
        pipeline.reject(conn, r, 'sales', 'properties', e, files[-1].raw_file_id if files else None, now=now)
        return [f'продажби на ЧСИ: {e}']
    r.stats['pages'] = len(files)
    pipeline.load(conn, r, 'sales', 'properties', rows, store.write_sales(store.Places(conn), now),
                  raw_file_id=files[0].raw_file_id, current=store.read_sales, now=now,
                  hold_when=pipeline.missing_over(0.4))
    return []


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--step', choices=['migrate', 'register', 'sales', 'check', 'freshness'], required=True)
    p.add_argument('--limit', type=int)
    a = p.parse_args(argv)
    with pipeline.connect(DSN) as conn:
        if a.step == 'migrate':
            pipeline.require_core(conn, '0008')
            result = {'migrations': pipeline.migrate(conn, TOOL, ROOT)}
        elif a.step == 'freshness':
            result = {'problems': pipeline.freshness(conn, TOOL)}
        else:
            try:
                with pipeline.run(conn, TOOL, a.step, params={'limit': a.limit}, sha=pipeline.code_sha(ROOT)) as r:
                    problems = []
                    if a.step == 'register':
                        problems = read_register(conn, r, limit=a.limit)
                    elif a.step == 'sales':
                        problems = read_sales(conn, r)
                    failed = pipeline.run_checks(conn, r)
                    # The serving layer follows only when every rule holds. A read that was refused is not a
                    # reason to hold the rest: what is stored is still sound.
                    problems += failed or pipeline.publish(conn, r, ROOT).problems
                    result = {'step': a.step, 'stats': r.stats, 'problems': problems}
            except pipeline.Busy as e:
                result = {'step': a.step, 'status': 'skipped', 'note': str(e)}
            except (ShapeError, pipeline.CorruptRaw, archive.ArchiveError) as e:
                result = {'step': a.step, 'problems': [str(e)]}
    return pipeline.report(result)


if __name__ == '__main__':
    raise SystemExit(main())
