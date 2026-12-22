"""The steps of Труд и пенсии: python -m ingest.run --step <step>

    migrate    the tables and the registers (the foundation of danni must be there)
    az         Приложение №1 of the monthly bulletins of АЗ: the files saved by hand in the inbox, then the months never
               read and the last two from the site, if robots.txt or the owner allows it; --limit N takes N months
    noi        the six datasets of НОИ on data.egov.bg, from the archive of Наблюдател
    wages      the average annual wage by oblast of НСИ
    check      every quality rule
    freshness  the list of problems, empty when all is well

Ingest and serving are apart. The steps above fill trud_src and trud; the pages read pub_trud, which changes only by a
publication at the end of a step whose rules all hold (db/publish/*.sql).
"""
import argparse
import datetime as dt
import hashlib
import json
import re

from . import archive, az, azsite, config, http, noi, pipeline, store, wages
from .config import DSN, RAW, ROOT, TOOL
from .pipeline import ShapeError

RECENT = 2          # the last months are read again for corrections
# АЗ publishes a month around the 20th of the next one; this long after its end without a newer one, something is wrong
AZ_LATE = dt.timedelta(days=75)


def done(conn, source):
    """The sha256 of the files already taken in. A held one is read again, so that it can be confirmed."""
    return {s for (s,) in conn.execute('''SELECT DISTINCT f.sha256 FROM ops.load l JOIN ops.raw_file f USING (raw_file_id)
        WHERE l.tool = %s AND l.source = %s AND l.status <> 'held' ''', (TOOL, source))}


# ---------------------------------------------------------------- АЗ

def take_month(conn, r, year, month, ext, raw, file_url):
    ref, now = f'{year}-{month:02}', pipeline.utcnow()
    file = pipeline.save_raw(conn, r, 'az', ref, raw, RAW, name=f'{ref}-ei1.{ext}')
    try:
        rows = az.parse(raw, ext, year, month)
    except ShapeError as e:
        pipeline.reject(conn, r, 'az', ref, e, file.raw_file_id)
        return [f'АЗ {ref}: {e}']
    pipeline.load(conn, r, 'az', ref, rows, store.write_az(dt.date(year, month, 1), file_url, now),
                  raw_file_id=file.raw_file_id, current=store.read_az, now=now)
    return []


def read_inbox(conn, r, inbox):
    """Files a person has saved from the site, each taken once."""
    problems, taken = [], done(conn, 'az')
    for path in sorted(inbox.iterdir()) if inbox.is_dir() else []:
        m = re.fullmatch(r'(20\d\d)-(0[1-9]|1[0-2])-ei1\.(xlsx|xls|pdf)', path.name)
        if not m:
            problems.append(f'АЗ: непознато име на файл в папката за ръчни файлове: {path.name}')
            continue
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() not in taken:
            problems += take_month(conn, r, int(m[1]), int(m[2]), m[3], raw, config.AZ_LIST_URL)
    return problems


def read_az(conn, r, get=http.fetch, since=config.AZ_SINCE, limit=None, inbox=None, override=None):
    problems = read_inbox(conn, r, inbox or config.AZ_INBOX)
    robots = get(config.AZ_ROBOTS_URL)
    pages = azsite.months(get(config.AZ_LIST_URL))
    have = {ref for (ref,) in conn.execute("SELECT ref FROM ops.load WHERE tool = %s AND source = 'az' AND is_current",
                                           (TOOL,))}
    every = sorted(m for m in pages if m >= since)
    want = [m for m in every if f'{m[0]}-{m[1]:02}' not in have or m in every[-RECENT:]]
    r.stats['months_wanted'] = len(want)
    failed = 0
    for year, month in want[:limit]:
        ref = f'{year}-{month:02}'
        try:
            file_url, ext = azsite.appendix(get(pages[year, month]), pages[year, month])
            if not http.allowed(robots, file_url, override):
                # not an error of a run: the age of the data is what freshness reports
                r.stats['blocked_by_robots'] = len(want)
                break
            raw = get(file_url)
        except Exception as e:   # one bad month does not stop the others; three in a row mean the source is down
            pipeline.reject(conn, r, 'az', ref, e)
            problems.append(f'АЗ {ref}: {e}')
            failed += 1
            if failed >= 3:
                problems.append('АЗ: три поредни грешки, останалите месеци не са четени')
                break
            continue
        failed = 0
        problems += take_month(conn, r, year, month, ext, raw, file_url)
    return problems


def late_az(conn, today=None):
    newest = conn.execute('SELECT max(month) FROM trud.unemployment WHERE superseded_at IS NULL').fetchone()[0]
    if not newest:
        return []
    end = (newest + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
    if (today or dt.date.today()) - end <= AZ_LATE:
        return []
    return [f'АЗ: последният прочетен месец е {newest:%m.%Y}, по-нов не е идвал']


# ---------------------------------------------------------------- НОИ

def read_noi(conn, r, root=None, now=None):
    lists = archive.latest('egov', {f'{uri}/list' for uri, _ in noi.DATASETS.values()}, root)
    # the time the archive last read the portal well is the time of this read
    seen = archive.check_fresh('egov', now=now, root=root, read_before='data sets with no resources')
    problems = []
    for key, (uri, _) in noi.DATASETS.items():
        line = lists.get(f'{uri}/list')
        if not line:
            problems.append(f'НОИ {key}: архивът още не е чел набора')
            continue
        resources = [x['uri'] for x in json.loads(archive.path_of(line, root).read_bytes())]
        found = archive.latest('egov', set(resources), root)
        if len(resources) != 1 or resources[0] not in found:
            problems.append(f'НОИ {key}: очакван е един ресурс в архива, в набора са {len(resources)}')
            continue
        line = found[resources[0]]
        read_at = archive.stamp(line['at'])
        file, raw = pipeline.register_raw(conn, r, 'noi', key, archive.path_of(line, root), media_type='application/json',
                                          fetched_at=read_at, expect_sha=line['sha256'])
        try:
            rows = noi.parse(raw, key)
        except ShapeError as e:
            pipeline.reject(conn, r, 'noi', key, e, file.raw_file_id)
            problems.append(f'НОИ {key}: {e}')
            continue
        pipeline.load(conn, r, 'noi', key, rows, store.write_noi(key, seen), raw_file_id=file.raw_file_id,
                      current=store.read_noi, now=seen)
    return problems


# ---------------------------------------------------------------- НСИ

def read_wages(conn, r, get=http.fetch):
    file, now = None, pipeline.utcnow()
    try:
        raw = get(config.NSI_WAGE_URL)
        file = pipeline.save_raw(conn, r, 'wages', config.NSI_WAGE_URL, raw, RAW, name='Labour_2.2.2_EUR.xlsx')
        rows = wages.parse(raw)
    except Exception as e:
        pipeline.reject(conn, r, 'wages', config.NSI_WAGE_URL, e, file.raw_file_id if file else None)
        return [f'заплати: {e}']
    pipeline.load(conn, r, 'wages', config.NSI_WAGE_URL, rows, store.write_wages(now), raw_file_id=file.raw_file_id,
                  current=store.read_wages, now=now)
    return []


STEPS = {'az': read_az, 'noi': read_noi, 'wages': read_wages}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--step', choices=['migrate', 'check', 'freshness', *STEPS], required=True)
    p.add_argument('--limit', type=int)
    a = p.parse_args(argv)
    with pipeline.connect(DSN) as conn:
        if a.step == 'migrate':
            pipeline.require_core(conn, '0008')
            result = {'migrations': pipeline.migrate(conn, TOOL, ROOT)}
        elif a.step == 'freshness':
            result = {'problems': pipeline.freshness(conn, TOOL) + late_az(conn)}
        else:
            try:
                with pipeline.run(conn, TOOL, a.step, params={'limit': a.limit}, sha=pipeline.code_sha(ROOT)) as r:
                    problems = []
                    if a.step == 'az':
                        problems = read_az(conn, r, limit=a.limit)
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
