"""The steps of Околна среда: python -m ingest.run --step <step>

    migrate    the tables and the registers (the foundation of danni must be there)
    quakes     the earthquakes of НИГГГ from the archive of Наблюдател
    fires      the forest fires of ИАГ by month: the months never read and the last three; --backfill reads all again
    gamma      today's gamma bulletin of АЯР
    air        the air bulletins and quarterly tables of ИАОС from the archive of Наблюдател
    check      every quality rule
    freshness  the list of problems, empty when all is well

Ingest and serving are apart. The steps above fill sreda_src and sreda; the pages read pub_sreda, which changes only by
a publication at the end of a step whose rules all hold (db/publish/*.sql).
"""
import argparse
import datetime as dt
import json

from . import air, archive, fires, gamma, http, pipeline, quakes, store
from .config import DSN, FIRES_URL, GAMMA_URL, RAW, ROOT, TOOL
from .pipeline import ShapeError

FIRES_FROM = dt.date(2010, 1, 1)
RECENT_MONTHS = 3           # corrections are read for the current month and the two before it
GAMMA_LATE = dt.timedelta(days=3)


def today():
    return dt.datetime.now(dt.timezone.utc).date()


def done(conn, sources):
    """The sha256 of the archive files already taken in. A held one is read again, so that it can be confirmed."""
    return {s for (s,) in conn.execute('''SELECT DISTINCT f.sha256 FROM ops.load l JOIN ops.raw_file f USING (raw_file_id)
        WHERE l.tool = %s AND l.source = ANY(%s) AND l.status <> 'held' ''', (TOOL, list(sources)))}


# ---------------------------------------------------------------- earthquakes

def read_quakes(conn, r, root=None, now=None):
    """Every file of data.xml that the archive has kept since the last one taken, oldest first. With nothing new, the
    newest is read again, so the source is seen to be fresh."""
    archive.check_fresh('urls', part='niggg', now=now, root=root)
    lines = list(archive.index('niggg', root))
    if not lines:
        raise archive.ArchiveError('архивът няма нито един файл на НИГГГ')
    taken = done(conn, ['quakes'])
    last = max((i for i, line in enumerate(lines) if line['sha256'] in taken), default=-1)
    problems = []
    for line in lines[last + 1:] or lines[-1:]:
        read_at = archive.stamp(line['at'])
        file, raw = pipeline.register_raw(conn, r, 'quakes', 'data.xml', archive.path_of(line, root), media_type='text/xml',
                                          fetched_at=read_at, expect_sha=line['sha256'])
        try:
            rows = quakes.parse(raw, now=read_at)
        except ShapeError as e:
            pipeline.reject(conn, r, 'quakes', 'data.xml', e, file.raw_file_id, now=read_at)
            problems.append(f'{line["file"]}: {e}')
            continue
        pipeline.load(conn, r, 'quakes', 'data.xml', rows, store.write_quakes(read_at), raw_file_id=file.raw_file_id,
                      current=store.read_quakes, now=read_at, hold_when=quakes.hold_when(read_at))
    return problems


# ---------------------------------------------------------------- fires

def months_to_read(conn, day, backfill=False):
    every = list(fires.months(FIRES_FROM, day))
    if backfill:
        return every
    known = {ref for (ref,) in conn.execute("SELECT ref FROM ops.load WHERE tool = %s AND source = 'fires' AND is_current",
                                            (TOOL,))}
    return [m for i, m in enumerate(every) if m.strftime('%Y-%m') not in known or i >= len(every) - RECENT_MONTHS]


def read_fires(conn, r, get=http.fetch, backfill=False, day=None):
    day = day or today()
    problems, failed = [], 0
    for month in months_to_read(conn, day, backfill):
        ref, file = month.strftime('%Y-%m'), None
        now = pipeline.utcnow()
        try:
            raw = get(FIRES_URL, fires.period(month))
            file = pipeline.save_raw(conn, r, 'fires', ref, raw, RAW, name=f'{ref}.html', media_type='text/html')
            rows = fires.rows(fires.parse(raw))
        except Exception as e:   # one bad month does not stop the others; three in a row mean the source is down
            pipeline.reject(conn, r, 'fires', ref, e, file.raw_file_id if file else None)
            problems.append(f'пожари {ref}: {e}')
            failed += 1
            if failed >= 3:
                problems.append('пожари: три поредни грешки, останалите месеци не са четени')
                break
            continue
        failed = 0
        pipeline.load(conn, r, 'fires', ref, rows, store.write_fires(month, now), raw_file_id=file.raw_file_id,
                      current=store.read_fires, now=now, hold_when=fires.hold_when)
    return problems


# ---------------------------------------------------------------- gamma

def read_gamma(conn, r, get=http.fetch, now=None):
    now = now or pipeline.utcnow()
    file = None
    try:
        raw = get(GAMMA_URL)
        file = pipeline.save_raw(conn, r, 'gamma', GAMMA_URL, raw, RAW, name='bulletin.html', media_type='text/html')
        tables = gamma.parse(raw, now)
    except Exception as e:
        pipeline.reject(conn, r, 'gamma', GAMMA_URL, e, file.raw_file_id if file else None)
        return [f'гама фон: {e}']
    rows, problems = gamma.rows(tables), []
    for table in tables:
        network, at = table['network'], table['measured_at']
        mine = {row['station']: row for row in rows.values() if row['network'] == network}
        pipeline.load(conn, r, 'gamma', f'{network}/{at.date().isoformat()}', mine, store.write_gamma(network, at, now),
                      raw_file_id=file.raw_file_id, current=store.read_gamma, now=now)
        if now - at > GAMMA_LATE:
            problems.append(f'гама фон ({network}): бюлетинът не е обновяван от {at:%d.%m.%Y}')
    return problems


# ---------------------------------------------------------------- air

def read_air(conn, r, root=None, now=None):
    """Every resource of the air data sets whose newest file in the archive is not taken yet."""
    now = now or pipeline.utcnow()
    archive.check_fresh('egov', now=now, root=root, read_before='data sets with no resources')
    catalogue_line = archive.latest('egov', {'iaos/catalog'}, root).get('iaos/catalog')
    if not catalogue_line:
        raise archive.ArchiveError('архивът още няма списъка с наборите на ИАОС')
    _, raw = pipeline.register_raw(conn, r, 'air-catalog', 'iaos/catalog', archive.path_of(catalogue_line, root),
                                   media_type='application/json', expect_sha=catalogue_line['sha256'])
    catalogue = json.loads(raw)
    # oldest first: when two data sets give the same day or quarter, the newer one is the last word
    catalogue = sorted(catalogue, key=lambda d: (d.get('created_at') or '', d['uri']))
    lines = archive.latest('egov', {res['uri'] for d in catalogue for res in d['resources']}, root)
    taken = done(conn, ['air-bulletin', 'air-quarter'])
    problems, missing = [], 0
    for dataset in catalogue:
        bulletin = 'Ежедневен бюлетин' in dataset['name']
        source = 'air-bulletin' if bulletin else 'air-quarter'
        for res in dataset['resources']:
            line = lines.get(res['uri'])
            if not line:
                missing += 1
                continue
            if line['sha256'] in taken:
                continue
            read_at = archive.stamp(line['at'])
            file, body = pipeline.register_raw(conn, r, source, res['uri'], archive.path_of(line, root),
                                               media_type='application/json', fetched_at=read_at, expect_sha=line['sha256'])
            ref = res['uri']
            try:
                if bulletin:
                    day = air.bulletin_day(res['name'])
                    ref = day.isoformat()
                data = air.table(body)
                if not data:
                    r.count('empty')   # the portal holds no data for the resource
                    continue
                if bulletin:
                    rows = store.bulletin_rows(air.parse_bulletin(data), dataset['uri'], res['uri'])
                    write, current = store.write_bulletin(day, now), store.read_bulletin
                else:
                    quarter = air.parse_quarter(data, res['name'])
                    rows = store.quarter_rows(quarter, dataset['uri'], res['uri'])
                    r.count('unnamed_rows', quarter['unnamed'])
                    write, current = store.write_quarter(now), store.read_quarter
            except ShapeError as e:
                pipeline.reject(conn, r, source, ref, e, file.raw_file_id, now=now)
                problems.append(f'{res["name"]}: {e}')
                continue
            pipeline.load(conn, r, source, ref, rows, write, raw_file_id=file.raw_file_id, current=current, now=now,
                          hold_when=pipeline.missing_over(0.2))
    r.stats['not_in_archive'] = missing
    return problems


STEPS = {'quakes': read_quakes, 'fires': read_fires, 'gamma': read_gamma, 'air': read_air}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--step', choices=['migrate', 'check', 'freshness', *STEPS], required=True)
    p.add_argument('--backfill', action='store_true')
    a = p.parse_args(argv)
    with pipeline.connect(DSN) as conn:
        if a.step == 'migrate':
            pipeline.require_core(conn, '0008')
            result = {'migrations': pipeline.migrate(conn, TOOL, ROOT)}
        elif a.step == 'freshness':
            result = {'problems': pipeline.freshness(conn, TOOL)}
        else:
            try:
                with pipeline.run(conn, TOOL, a.step, params={'backfill': a.backfill}, sha=pipeline.code_sha(ROOT)) as r:
                    problems = []
                    if a.step == 'fires':
                        problems = read_fires(conn, r, backfill=a.backfill)
                    elif a.step != 'check':
                        problems = STEPS[a.step](conn, r)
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
