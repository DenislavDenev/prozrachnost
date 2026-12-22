"""The steps of Транспорт: python -m ingest.run --step <step>

    migrate    the tables and the registers (the foundation of danni must be there)
    static     the timetable from the archive of Наблюдател: lines, stops and the trips of today and the next two days
    serve      the realtime reader, a permanent service
    aggregate  the sums of the finished days, the retention of the detail; --backfill publishes every day again
    check      every quality rule
    freshness  the list of problems, empty when all is well

The pages read pub_transport, which changes only by a publication after all rules hold (db/publish/*.sql).
"""
import argparse
import datetime as dt

from . import archive, gtfs, pipeline, service, store
from .config import DSN, ROOT, TOOL
from .pipeline import ShapeError

PLAN_DAYS = 3
UNMATCHED = 0.10        # the share of trips of the feed that are not in the timetable before it is a problem


def read_static(conn, r, root=None, now=None):
    now = now or pipeline.utcnow()
    archive.check_fresh('urls', part='gtfs_sofia', now=now, root=root)
    line = archive.latest('gtfs_sofia', {'latest'}, root).get('latest')
    if not line:
        raise archive.ArchiveError('архивът още няма разписанието на София')
    path = archive.path_of(line, root)
    file, raw = pipeline.register_raw(conn, r, 'routes', 'routes', path, media_type='application/zip',
                                      fetched_at=archive.stamp(line['at']), expect_sha=line['sha256'])
    today = now.astimezone(gtfs.SOFIA).date()
    days = [today + dt.timedelta(days=i) for i in range(PLAN_DAYS)]
    try:
        feed = gtfs.parse(raw, days)
    except ShapeError as e:
        pipeline.reject(conn, r, 'routes', 'routes', e, file.raw_file_id)
        pipeline.reject(conn, r, 'stops', 'stops', e, file.raw_file_id)
        return [f'разписанието: {e}']
    problems, refused = [], False
    for source, rows, write, current in (('routes', feed['routes'], store.write_routes(now), store.read_routes),
                                         ('stops', feed['stops'], store.write_stops(now), store.read_stops)):
        done = pipeline.load(conn, r, source, source, rows, write, raw_file_id=file.raw_file_id, current=current,
                             hold_when=pipeline.missing_over(0.1))
        refused |= done.status == 'held'
    if refused:
        return ['разписанието губи много линии или спирки: задържано, курсовете не са обновени']
    for day in days:
        problem = store.plan(conn, day, feed['trips'][day], now)
        if problem:
            problems.append(problem)
        r.count('trips_planned', len(feed['trips'][day]))
    r.stats['feed_version'] = feed['version']['feed_version']
    return problems


def unmatched(conn):
    row = conn.execute('''SELECT sum(matched), sum(unmatched) FROM transport.reading
        WHERE from_at > now() - interval '1 hour' ''').fetchone()
    matched, missing = row[0] or 0, row[1] or 0
    if matched + missing and missing / (matched + missing) > UNMATCHED:
        return [f'{missing / (matched + missing):.0%} от курсовете в реално време не са в разписанието']
    return []


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--step', choices=['migrate', 'static', 'serve', 'aggregate', 'check', 'freshness'], required=True)
    p.add_argument('--backfill', action='store_true')
    a = p.parse_args(argv)
    with pipeline.connect(DSN) as conn:
        if a.step == 'serve':
            service.serve(conn)
            return 0
        if a.step == 'migrate':
            pipeline.require_core(conn, '0008')
            result = {'migrations': pipeline.migrate(conn, TOOL, ROOT)}
        elif a.step == 'freshness':
            result = {'problems': pipeline.freshness(conn, TOOL) + unmatched(conn)}
        else:
            try:
                with pipeline.run(conn, TOOL, a.step, params={'backfill': a.backfill}, sha=pipeline.code_sha(ROOT)) as r:
                    today = pipeline.utcnow().astimezone(gtfs.SOFIA).date()
                    problems = []
                    if a.step == 'static':
                        problems = read_static(conn, r)
                    elif a.step == 'aggregate':
                        r.stats['days'] = store.aggregate(conn, today)
                    failed = pipeline.run_checks(conn, r)
                    window = None if a.backfill else {'since': today - dt.timedelta(days=10)}
                    problems += failed or pipeline.publish(conn, r, ROOT, window=window).problems
                    if a.step == 'aggregate' and not failed:
                        r.stats['detail_removed'] = store.retain(conn, today)
                    result = {'step': a.step, 'stats': r.stats, 'problems': problems}
            except pipeline.Busy as e:
                result = {'step': a.step, 'status': 'skipped', 'note': str(e)}
            except (ShapeError, pipeline.CorruptRaw, archive.ArchiveError) as e:
                result = {'step': a.step, 'problems': [str(e)]}
    return pipeline.report(result)


if __name__ == '__main__':
    raise SystemExit(main())
