"""The steps of Енергия: python -m ingest.run --step <step>

    migrate    the tables and the registers (the foundation of danni must be there)
    eso-load   the load and the forecast of ЕСО from the archive of Наблюдател
    eso-gen    the production of ЕСО: the last three days and the days of the last ten never read;
               --backfill reads every day from 06.04.2021 that is not stored yet
    gas        the regulated price of natural gas of „Булгаргаз“
    entsoe     skipped: ENTSO-E needs a key that nobody has yet
    check      every quality rule
    freshness  the list of problems, empty when all is well

Ingest and serving are apart. The steps above fill energia_src and energia; the pages read pub_energia, which changes
only by a publication at the end of a step whose rules all hold (db/publish/*.sql).
"""
import argparse
import datetime as dt
import os

from . import archive, eso_gen, eso_load, gas, hours, http, pipeline, store
from .config import DSN, GAS_URL, GEN_URL, RAW, ROOT, TOOL
from .pipeline import ShapeError

RECENT = 3          # days read again for corrections
WINDOW = 10         # days the load JSON of ЕСО keeps; a day older than this cannot be read any more
LOST_ALERT = 7      # how long a lost day is repeated in the alerts; it stays on the sources page for good


def today():
    return dt.datetime.now(hours.SOFIA).date()


def done(conn, sources):
    """The sha256 of the archive files already taken in."""
    return {s for (s,) in conn.execute('''SELECT DISTINCT f.sha256 FROM ops.load l JOIN ops.raw_file f USING (raw_file_id)
        WHERE l.tool = %s AND l.source = ANY(%s) AND l.status <> 'held' ''', (TOOL, list(sources)))}


def gaps(conn, day=None):
    """The problems of missing measured load: a day still inside the window of the source that was not read for three
    days, and a day that has just left the window without being read."""
    day = day or today()
    have = {d for (d,) in conn.execute('SELECT DISTINCT day FROM energia.load_hour WHERE superseded_at IS NULL')}
    if not have:
        return []
    problems = []
    for back in range(3, WINDOW + LOST_ALERT):
        missing = day - dt.timedelta(days=back)
        if missing > min(have) and missing not in have:
            what = 'още не е прочетен и ще излезе от прозореца' if back < WINDOW else 'изпуснат, вече не е в източника'
            problems.append(f'товар {missing:%d.%m.%Y}: {what}')
    return problems


# ---------------------------------------------------------------- load

def read_load(conn, r, root=None, now=None):
    """Every file of the load that the archive has kept since the last one taken, oldest first. With nothing new the
    newest is read again, so the source is seen to be fresh."""
    archive.check_fresh('urls', part='eso_load', now=now, root=root)
    lines = list(archive.index('eso_load', root))
    if not lines:
        raise archive.ArchiveError('архивът няма нито един файл на товара')
    taken = done(conn, ['eso-load', 'eso-forecast'])
    last = max((i for i, line in enumerate(lines) if line['sha256'] in taken), default=-1)
    problems = []
    for line in lines[last + 1:] or lines[-1:]:
        read_at = archive.stamp(line['at'])
        file, raw = pipeline.register_raw(conn, r, 'eso-load', 'load_plus_forecast', archive.path_of(line, root),
                                          media_type='application/json', fetched_at=read_at, expect_sha=line['sha256'])
        try:
            found = eso_load.parse(raw, read_at)
        except ShapeError as e:
            pipeline.reject(conn, r, 'eso-load', 'load_plus_forecast', e, file.raw_file_id, now=read_at)
            problems.append(f'{line["file"]}: {e}')
            continue
        for source, kind in (('eso-load', 'actual'), ('eso-forecast', 'forecast')):
            for day, values in sorted(found[kind].items()):
                pipeline.load(conn, r, source, day.isoformat(), eso_load.rows(values),
                              store.write_load(day, read_at, forecast=kind == 'forecast'), raw_file_id=file.raw_file_id,
                              current=store.read_load, now=read_at)
        r.count('incomplete_days', len(found['incomplete']))
    return problems + gaps(conn, now and now.astimezone(hours.SOFIA).date())


# ---------------------------------------------------------------- production

def days_to_read(conn, day, backfill=False):
    stored = {ref for (ref,) in conn.execute("SELECT ref FROM ops.load WHERE tool = %s AND source = 'eso-gen' AND is_current",
                                             (TOOL,))}
    yesterday = day - dt.timedelta(days=1)
    first = eso_gen.FIRST_DAY if backfill else max(eso_gen.FIRST_DAY, day - dt.timedelta(days=WINDOW))
    every = [first + dt.timedelta(days=n) for n in range((yesterday - first).days + 1)]
    recent = RECENT if not backfill else 0
    return [d for d in every if d.isoformat() not in stored or (day - d).days <= recent]


def read_gen(conn, r, get=http.fetch, backfill=False, day=None):
    day = day or today()
    problems, failed = [], 0
    for d in days_to_read(conn, day, backfill):
        ref, file = d.isoformat(), None
        now = pipeline.utcnow()
        try:
            raw = get(f'{GEN_URL}{d:%d.%m.%Y}')
            file = pipeline.save_raw(conn, r, 'eso-gen', ref, raw, RAW, name=f'{ref}.html', media_type='text/html')
            found = eso_gen.parse(raw, d)
        except Exception as e:   # one bad day does not stop the others; three in a row mean the source is down
            pipeline.reject(conn, r, 'eso-gen', ref, e, file.raw_file_id if file else None)
            problems.append(f'производство {d:%d.%m.%Y}: {e}')
            failed += 1
            if failed >= 3:
                problems.append('производство: три поредни грешки, останалите дни не са четени')
                break
            continue
        failed = 0
        if found is None:
            pipeline.reject(conn, r, 'eso-gen', ref, 'ЕСО няма данни за деня', file.raw_file_id)
            r.count('no_data')
            if (day - d).days <= RECENT:
                problems.append(f'производство {d:%d.%m.%Y}: ЕСО още няма данни')
            continue
        pipeline.load(conn, r, 'eso-gen', ref, eso_gen.rows(found), store.write_gen(d, now), raw_file_id=file.raw_file_id,
                      current=store.read_gen, now=now, hold_when=eso_gen.hold_when)
    return problems


# ---------------------------------------------------------------- gas

def read_gas(conn, r, get=http.fetch):
    file, now = None, pipeline.utcnow()
    try:
        raw = get(GAS_URL)
        file = pipeline.save_raw(conn, r, 'gas', 'regulated-prices', raw, RAW, name='regulated-prices.html',
                                 media_type='text/html')
        rows = gas.parse(raw)
    except Exception as e:
        pipeline.reject(conn, r, 'gas', 'regulated-prices', e, file.raw_file_id if file else None)
        return [f'цени на газа: {e}']
    pipeline.load(conn, r, 'gas', 'regulated-prices', rows, store.write_gas(now), raw_file_id=file.raw_file_id,
                  current=store.read_gas, now=now)
    return []


STEPS = {'eso-load': read_load, 'eso-gen': read_gen, 'gas': read_gas}


def entsoe_note(env=os.environ):
    """What the entsoe step says. No answer of the API has been seen, so there is no parser to run even with a key."""
    if env.get('ENTSOE_TOKEN'):
        return 'има ключ за ENTSO-E, но четенето още не е написано: трябва истински отговор за фикстура'
    return 'пропуснато: няма ключ за ENTSO-E (регистрира се от собственика, ENTSOE_TOKEN)'


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--step', choices=['migrate', 'check', 'freshness', 'entsoe', *STEPS], required=True)
    p.add_argument('--backfill', action='store_true')
    a = p.parse_args(argv)
    if a.step == 'entsoe':
        return pipeline.report({'step': a.step, 'status': 'skipped', 'note': entsoe_note()})
    with pipeline.connect(DSN) as conn:
        if a.step == 'migrate':
            pipeline.require_core(conn, '0008')
            result = {'migrations': pipeline.migrate(conn, TOOL, ROOT)}
        elif a.step == 'freshness':
            result = {'problems': pipeline.freshness(conn, TOOL) + gaps(conn)}
        else:
            try:
                with pipeline.run(conn, TOOL, a.step, params={'backfill': a.backfill}, sha=pipeline.code_sha(ROOT)) as r:
                    problems = []
                    if a.step == 'eso-gen':
                        problems = read_gen(conn, r, backfill=a.backfill)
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
