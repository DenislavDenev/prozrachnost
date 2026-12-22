"""The steps of Здравни пари: python -m ingest.run --step <step>

    migrate    the tables and the registers (the foundation of danni must be there)
    bmp        the payments to every hospital: hospital care, medical devices, drugs (PDF)
    sebra      the payments of НЗОК in СЕБРА by day and code (Excel, one file a month)
    pls        the list of the drugs НЗОК pays for, published whole on the 1st and the 16th (Excel)
    check      every quality rule
    freshness  the list of problems, empty when all is well

A step reads the newest files not read yet. With --backfill it reads every file since FIRST_YEAR that was not read
(--limit N takes the oldest N, so that the backfill can go in several nights). A file that was refused is not read
again until --retry.

Ingest and serving are apart. The steps above fill zdrave_src and zdrave; the pages read pub_zdrave, which changes only
by a publication at the end of a step whose rules all hold (db/publish/*.sql).
"""
import argparse
import datetime as dt
import re

from . import bmp, http, listing, pipeline, pls, sebra, store
from .config import BMP_URL, DSN, FIRST_YEAR, PLS_FIRST_YEAR, PLS_URL, RAW, ROOT, SEBRA_URL, TOOL
from .pipeline import ShapeError

NEWEST = {'bmp': 12, 'sebra': 3, 'pls': 4}   # what a daily run looks at; the rest is the backfill


def today():
    return dt.datetime.now(dt.timezone.utc).date()


def done(conn, source, retry=False):
    """The addresses whose file is taken in (or was refused). A held one is read again, so that it can be confirmed."""
    return {ref for (ref,) in conn.execute('''SELECT DISTINCT f.ref FROM ops.fetch f JOIN ops.load l
          ON l.tool = f.tool AND l.source = f.source AND l.raw_file_id = f.raw_file_id
        WHERE f.tool = %s AND f.source = %s AND l.status <> 'held' AND (l.status <> 'rejected' OR %s)''',
                                           (TOOL, source, not retry))}


def upload(url):
    m = re.search(r'/upload/(\d+)/', url or '')
    return int(m.group(1)) if m else 0


def choose(conn, source, links, backfill, limit, retry):
    """The files of this run, oldest upload first. The newest one is always read again: a file can be changed under
    the same address, and the source is seen to be reachable also on a day with nothing new."""
    taken = done(conn, source, retry)
    pool = links if backfill else links[-NEWEST[source]:]
    new = [link for link in pool if link[1] not in taken]
    new = new[:limit] if limit else new
    return new if links[-1] in new else new + links[-1:]


def read_files(conn, r, source, chosen, take, get):
    """Download, keep and take in each file. A file that cannot be read is refused and reported; three failed
    downloads in a row mean the source is down."""
    problems, failed = [], 0
    for _, url, name in chosen:
        try:
            raw = get(url)
        except Exception as e:
            problems.append(f'{name}: {e}')
            failed += 1
            if failed >= 3:
                problems.append(f'{source}: три поредни грешки, останалите файлове не са четени')
                break
            continue
        failed = 0
        file = pipeline.save_raw(conn, r, source, url, raw, RAW, name=name[-40:])
        try:
            take(raw, url, name, file)
        except ShapeError as e:
            pipeline.reject(conn, r, source, url, e, file.raw_file_id)
            problems.append(f'{name}: {e}')
    return problems


def read_bmp(conn, r, get=None, backfill=False, limit=None, retry=False, day=None):
    get = get or http.fetch
    year = (day or today()).year
    links = []
    for y in range(FIRST_YEAR if backfill else year - 1, year + 1):
        try:
            links += listing.bmp(get(BMP_URL.format(year=y)))
        except http.Refused:
            if y != year:   # in January the page of the new year may not be there yet
                raise

    def take(raw, url, name, file):
        parsed = bmp.parse(raw)
        if parsed['category'] != listing.bmp_category(name):
            raise ShapeError(f'файлът е {parsed["category"]} по заглавие, а не по име')
        category, as_of, now = parsed['category'], parsed['as_of'], pipeline.utcnow()
        current = conn.execute('''SELECT url FROM zdrave.report
            WHERE superseded_at IS NULL AND category = %s AND as_of = %s''', (category, as_of)).fetchone()
        if current and upload(current[0]) > upload(url):
            r.count('older')   # a later upload of the same report is already in
            return
        pipeline.load(conn, r, 'bmp', f'{category}/{as_of.isoformat()}', store.bmp_rows(parsed),
                      store.write_bmp(category, as_of, url, now), raw_file_id=file.raw_file_id,
                      current=store.read_bmp, now=now)

    chosen = choose(conn, 'bmp', sorted(set(links)), backfill, limit, retry)
    return read_files(conn, r, 'bmp', chosen, take, get)


def read_sebra(conn, r, get=None, backfill=False, limit=None, retry=False, day=None):
    get = get or http.fetch
    def take(raw, url, name, file):
        parsed, now = sebra.parse(raw), pipeline.utcnow()
        r.stats.setdefault('notes', []).extend(parsed['notes'])
        pipeline.load(conn, r, 'sebra', parsed['month'], parsed['rows'], store.write_sebra(parsed['month'], now),
                      raw_file_id=file.raw_file_id, current=store.read_sebra, now=now)

    chosen = choose(conn, 'sebra', listing.sebra(get(SEBRA_URL)), backfill, limit, retry)
    return read_files(conn, r, 'sebra', chosen, take, get)


def read_pls(conn, r, get=None, backfill=False, limit=None, retry=False, day=None):
    get = get or http.fetch
    year = (day or today()).year
    links = []
    for y in range(PLS_FIRST_YEAR if backfill else year - 1, year + 1):
        try:
            links += listing.pls(get(PLS_URL.format(year=y)))
        except http.Refused:
            if y != year:
                raise

    def take(raw, url, name, file):
        parsed, now = pls.parse(raw), pipeline.utcnow()
        pipeline.load(conn, r, 'pls', parsed['effective'].isoformat(), parsed['products'],
                      store.write_pls(parsed['effective'], url, now), raw_file_id=file.raw_file_id,
                      current=store.read_pls, now=now, hold_when=store.pls_hold)

    chosen = choose(conn, 'pls', sorted(set(links)), backfill, limit, retry)
    return read_files(conn, r, 'pls', chosen, take, get)


STEPS = {'bmp': read_bmp, 'sebra': read_sebra, 'pls': read_pls}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--step', choices=['migrate', 'check', 'freshness', *STEPS], required=True)
    p.add_argument('--backfill', action='store_true')
    p.add_argument('--limit', type=int)
    p.add_argument('--retry', action='store_true')
    a = p.parse_args(argv)
    with pipeline.connect(DSN) as conn:
        if a.step == 'migrate':
            pipeline.require_core(conn, '0008')
            result = {'migrations': pipeline.migrate(conn, TOOL, ROOT)}
        elif a.step == 'freshness':
            result = {'problems': pipeline.freshness(conn, TOOL)}
        else:
            try:
                with pipeline.run(conn, TOOL, a.step, params={'backfill': a.backfill, 'limit': a.limit},
                                  sha=pipeline.code_sha(ROOT)) as r:
                    problems = [] if a.step == 'check' else STEPS[a.step](
                        conn, r, backfill=a.backfill, limit=a.limit, retry=a.retry)
                    failed = pipeline.run_checks(conn, r)
                    # The serving layer follows only when every rule holds. A file that was refused is not a
                    # reason to hold the rest: what is stored is still sound.
                    problems += failed or pipeline.publish(conn, r, ROOT).problems
                    result = {'step': a.step, 'stats': r.stats, 'problems': problems}
            except pipeline.Busy as e:
                result = {'step': a.step, 'status': 'skipped', 'note': str(e)}
            except (ShapeError, pipeline.CorruptRaw, http.Refused) as e:
                result = {'step': a.step, 'problems': [str(e)]}
    return pipeline.report(result)


if __name__ == '__main__':
    raise SystemExit(main())
