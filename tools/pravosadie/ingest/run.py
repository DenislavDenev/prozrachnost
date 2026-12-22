"""The steps of Правосъдие: python -m ingest.run --step <step>

    migrate    the tables and the registers (the foundation of danni must be there)
    vss        the list of the judicial council and every CSV file on it (34 a year), one request a second
    prb        the catalogue of the prosecution's open data and its reports
    check      every quality rule
    freshness  the list of problems, empty when all is well

Both sources publish once a year and correct without notice, so a run reads everything again: an unchanged file
writes nothing. Ingest and serving are apart. The steps fill pravosadie_src and pravosadie; the pages read
pub_pravosadie, which changes only by a publication at the end of a step whose rules all hold (db/publish/*.sql).
"""
import argparse
from urllib.parse import urljoin

from . import courts, http, pipeline, prb, store, vss
from .config import DSN, PRB_API, RAW, ROOT, TOOL, VSS_HOST, VSS_INDEX
from .pipeline import ShapeError

GIVE_UP = 3     # requests failed one after another: the source is down, the rest wait for the next run


def take(conn, r, source, ref, url, get, name, media_type):
    """The bytes of one request, kept under their sha256."""
    raw = get(url)
    return pipeline.save_raw(conn, r, source, ref, raw, RAW, name=name, media_type=media_type), raw


def read_vss(conn, r, get=http.fetch):
    known = courts.registry()
    store.upsert_courts(conn, known)
    file = None
    try:
        file, raw = take(conn, r, 'vss', 'index', VSS_INDEX, get, 'index.html', 'text/html')
        listed = {(year, n): urljoin(VSS_HOST, u) for year, urls in vss.index(raw).items()
                  for n, u in enumerate(urls, 1)}
        outside = [u for u in listed.values() if not u.startswith(VSS_HOST)]
        if outside:
            raise ShapeError(f'списъкът сочи извън сайта на ВСС: {outside[0]}')
    except Exception as e:
        pipeline.reject(conn, r, 'vss', 'index', e, file.raw_file_id if file else None)
        return [f'ВСС, списък: {e}']
    pipeline.load(conn, r, 'vss', 'index', {f'{y}/{n:02}': {'url': u} for (y, n), u in listed.items()},
                  lambda conn, load_id, rows: None, raw_file_id=file.raw_file_id)
    problems, failed = [], 0
    for (year, n), url in sorted(listed.items()):
        error, answered = read_file(conn, r, year, n, url, known, get)
        if error:
            problems.append(f'ВСС {year}/{n:02}: {error}')
        failed = 0 if answered else failed + 1
        if failed >= GIVE_UP:
            problems.append('ВСС: три поредни неуспешни заявки, останалите файлове не са четени')
            break
    return problems


def read_file(conn, r, year, n, url, known, get=http.fetch):
    """One file of the list: (the error or None, whether the source answered). A bad file is recorded and keeps what
    was stored from it before; it does not stop the others."""
    ref, file, now = f'{year}/{n:02}', None, pipeline.utcnow()
    try:
        file, raw = take(conn, r, 'vss', ref, url, get, f'{year}-{n:02}.csv', 'text/csv')
        kind, title, parsed = vss.parse(raw, known)
        pipeline.load(conn, r, 'vss', ref, store.vss_rows(kind, title, parsed), store.write_vss(year, n, now),
                      raw_file_id=file.raw_file_id, current=store.read_vss, now=now)
    except Exception as e:
        pipeline.reject(conn, r, 'vss', ref, e, file.raw_file_id if file else None)
        store.list_file(conn, year, n, url, now, error=str(e)[:500])
        return str(e), file is not None
    store.list_file(conn, year, n, url, now, title=title, kind=kind)
    return None, True


def read_prb(conn, r, get=http.fetch):
    file = None
    try:
        url = PRB_API + 'byToYear'
        file, raw = take(conn, r, 'prb', 'catalogue', url, get, 'byToYear.json', 'application/json')
        reports = prb.catalogue(raw)
    except Exception as e:
        pipeline.reject(conn, r, 'prb', 'catalogue', e, file.raw_file_id if file else None)
        return [f'ПРБ, каталог: {e}']
    pipeline.load(conn, r, 'prb', 'catalogue', {f'{d["year"]}/{d["report"]}': d for d in reports},
                  lambda conn, load_id, rows: None, raw_file_id=file.raw_file_id)
    problems, failed = [], 0
    for d in sorted(reports, key=lambda d: (d['year'], d['report'])):
        ref, file, now = f'{d["year"]}/{d["report"]}', None, pipeline.utcnow()
        try:
            file, raw = take(conn, r, 'prb', ref, f'{PRB_API}file/download/{d["id"]}', get, f'{d["id"]}.xlsx', None)
            failed = 0
            rows = prb.parse(raw, d['report'], d['year'])
            pipeline.load(conn, r, 'prb', ref, rows, store.write_prb(d['year'], d['report'], now),
                          raw_file_id=file.raw_file_id, current=store.read_prb, now=now)
        except Exception as e:
            pipeline.reject(conn, r, 'prb', ref, e, file.raw_file_id if file else None)
            problems.append(f'ПРБ {ref}: {e}')
            if not file:
                failed += 1
                if failed >= GIVE_UP:
                    problems.append('ПРБ: три поредни неуспешни заявки, останалите справки не са четени')
                    break
    return problems


STEPS = {'vss': read_vss, 'prb': read_prb}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--step', choices=['migrate', 'check', 'freshness', *STEPS], required=True)
    a = p.parse_args(argv)
    with pipeline.connect(DSN) as conn:
        if a.step == 'migrate':
            pipeline.require_core(conn, '0008')
            result = {'migrations': pipeline.migrate(conn, TOOL, ROOT)}
        elif a.step == 'freshness':
            result = {'problems': pipeline.freshness(conn, TOOL)}
        else:
            try:
                with pipeline.run(conn, TOOL, a.step, sha=pipeline.code_sha(ROOT)) as r:
                    problems = STEPS[a.step](conn, r) if a.step in STEPS else []
                    failed = pipeline.run_checks(conn, r)
                    # The serving layer follows only when every rule holds. A file that was refused is not a reason
                    # to hold the rest: what is stored is still sound.
                    problems += failed or pipeline.publish(conn, r, ROOT).problems
                    result = {'step': a.step, 'stats': r.stats, 'problems': problems}
            except pipeline.Busy as e:
                result = {'step': a.step, 'status': 'skipped', 'note': str(e)}
            except (ShapeError, pipeline.CorruptRaw) as e:
                result = {'step': a.step, 'problems': [str(e)]}
    return pipeline.report(result)


if __name__ == '__main__':
    raise SystemExit(main())
