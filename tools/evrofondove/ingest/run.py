"""The steps of Еврофондове: python -m ingest.run --step <step>

    migrate    the tables and the registers (the foundation of danni must be there)
    fetch      the list of programmes, the source's totals and every programme, one at a time with PAUSE between
               the requests; --period N (repeatable) or --programme N (repeatable) reads only those
    check      every quality rule
    freshness  the list of problems, empty when all is well

A programme is taken in only when the answer counts itself right and agrees with the totals ИСУН publishes for the
programme; a smaller one is held until a second read says the same. Ingest and serving are apart: the pages read
pub_evrofondove, which changes only by a publication at the end of a step whose rules all hold (db/publish/*.sql).
"""
import argparse
import csv
import datetime as dt
import gzip
import io
from decimal import Decimal

from . import http, parse, pipeline, store
from .config import CRITERIA_URL, DSN, PROGRAMME_URL, RAW, ROOT, STALE_DAYS, TOOL, TOTALS_URL
from .pipeline import ShapeError

SOURCE = 'isun'
# the source's totals sum the unrounded amounts, ours the amounts rounded to cents
CENT, SLACK = Decimal('0.01'), Decimal('1')
SAME = (0, Decimal(0), Decimal(0))


def labels():
    """{programme id: the short name of its row in the totals of ИСУН}."""
    with open(ROOT / 'db' / 'ref' / 'programmes.csv', encoding='utf-8', newline='') as f:
        return {int(r['programme_id']): r['totals_label'] for r in csv.DictReader(f)}


def differences():
    """{programme id: (projects, total, paid): ours minus the source's totals} where ИСУН disagrees with itself."""
    with open(ROOT / 'db' / 'ref' / 'differences.csv', encoding='utf-8', newline='') as f:
        return {int(r['programme_id']): (int(r['projects']), Decimal(r['total_eur']), Decimal(r['paid_eur']))
                for r in csv.DictReader(f)}


def agreement(rows, source, known=None):
    """The difference under which the programme agrees with the source's totals: none, or the pinned one; None when it
    agrees under neither."""
    ours, tolerance = parse.sums(rows), CENT * source[0] + SLACK
    for diff in (SAME, known):
        if diff and ours[0] - diff[0] == source[0] and all(abs(ours[i] - diff[i] - source[i]) <= tolerance for i in (1, 2)):
            return diff
    return None


def difference(rows, source, known=None):
    """Why the parsed programme does not agree with the source's totals; None when it does."""
    projects, total, paid = parse.sums(rows)
    s_projects, s_total, s_paid = source
    tolerance = CENT * s_projects + SLACK
    if agreement(rows, source, known) is not None:
        return None
    if projects != s_projects:
        return f'проекти {projects}, а по обобщението на ИСУН {s_projects}'
    if abs(total - s_total) > tolerance:
        return f'обща стойност {total}, а по обобщението на ИСУН {s_total}'
    if abs(paid - s_paid) > tolerance:
        return f'платено {paid}, а по обобщението на ИСУН {s_paid}'
    return None


def hold_when(old, rows):
    """How many records count as missing: more than 1% of the projects or of the contracts gone, or the total value
    down by more than 1%. A live register corrects and removes single records; that is not a hold."""
    missing = 0
    for prefix in ('p:', 'c:'):
        had = {k for k in old if k.startswith(prefix)}
        lost = len(had - rows.keys())
        if lost > len(had) / 100:
            missing += lost
    before, after = parse.sums(old)[1], parse.sums(rows)[1]
    if after < before * Decimal('0.99'):
        missing += 1
    return missing


def get_raw(conn, r, get, ref, url, name, kind='json'):
    body = get(url, kind)
    file = pipeline.save_raw(conn, r, SOURCE, ref, body, RAW, name=name, media_type='application/gzip')
    return file, body


def read_totals(conn, r, get):
    _, body = get_raw(conn, r, get, 'totals', TOTALS_URL, 'totals.xml.gz', 'xml')
    return parse.totals(gzip.decompress(body))


def read_programme(conn, r, programme, label, totals, get, now=None, known=None):
    """One programme. Returns (problem or None, the totals used, whether the site refused it)."""
    pid = programme['id']
    ref, file = f'programme/{pid}', None
    title = programme['name']
    try:
        file, body = get_raw(conn, r, get, ref, f'{PROGRAMME_URL}{pid}', f'programme-{pid}.json.gz')
        with gzip.GzipFile(fileobj=io.BytesIO(body)) as stream:
            rows = parse.programme(stream)
        source = totals.get(label) if label else None
        if source:
            reason = difference(rows, source, known)
            if reason:   # the register is live: ask for the totals once more before refusing
                totals = read_totals(conn, r, get)
                source = totals.get(label)
                reason = difference(rows, source, known) if source else 'редът липсва в обобщението на ИСУН'
            if reason:
                raise ShapeError(reason)
        elif label:
            raise ShapeError(f'редът „{label}“ липсва в обобщението на ИСУН')
    except http.Refused as e:   # the site may refuse one programme and serve the next: the caller decides
        pipeline.reject(conn, r, SOURCE, ref, e, None)
        return f'{title}: {e}', totals, True
    except Exception as e:   # one bad programme does not stop the others
        pipeline.reject(conn, r, SOURCE, ref, e, file.raw_file_id if file else None)
        return f'{title}: {e}', totals, False
    now = now or pipeline.utcnow()
    loaded = pipeline.load(conn, r, SOURCE, ref, rows, store.write(pid, ref, now), raw_file_id=file.raw_file_id,
                           current=store.read, now=now, hold_when=hold_when)
    if loaded.status == 'held':
        return None, totals, False   # reported by freshness once it is older than hold_alert_after
    store.accepted(conn, pid, source, now, agreement(rows, source, known) if source else SAME)
    if not label:
        r.count('without_source_totals')
    return None, totals, False


def fetch(conn, r, get=http.fetch, periods=(), only=(), now=None):
    problems = []
    try:
        _, body = get_raw(conn, r, get, 'criteria', CRITERIA_URL, 'criteria.json.gz')
        listed = parse.criteria(gzip.decompress(body))
        store.programmes(conn, listed, now or pipeline.utcnow())
        totals = read_totals(conn, r, get)
        names, pinned, failed, refused = labels(), differences(), 0, 0
        chosen = [p for p in listed if (not periods or p['period_id'] in periods) and (not only or p['id'] in only)]
        r.stats['programmes'] = len(chosen)
        for programme in chosen:
            unmapped = programme['id'] not in names
            if unmapped:
                problems.append(f'{programme["name"]}: нова програма без ред в db/ref/programmes.csv')
            problem, totals, denied = read_programme(conn, r, programme, names.get(programme['id']), totals, get, now,
                                                     pinned.get(programme['id']))
            refused = refused + 1 if denied else 0
            if problem:
                problems.append(problem)
                failed += 1
                if refused >= 2:   # two in a row: the site is refusing us, not one programme
                    problems.append('сайтът отказа две поредни програми, останалите не са четени')
                    break
                if failed >= 5:
                    problems.append('пет поредни неуспешни програми, останалите не са четени')
                    break
            else:
                failed = 0
    except http.Refused as e:
        pipeline.reject(conn, r, SOURCE, 'access', e)
        problems.append(str(e))
    return problems


def stale(conn, now=None):
    """The programmes that were tried or read and have no accepted read in STALE_DAYS."""
    since = (now or pipeline.utcnow()) - dt.timedelta(days=STALE_DAYS)
    return [f'{name}: непрочетена над {STALE_DAYS} дни' for (name,) in conn.execute('''SELECT name FROM evrofondove.programme
        WHERE gone_at IS NULL AND (read_at IS NULL OR read_at < %s) ORDER BY name''', (since,))]


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--step', choices=['migrate', 'fetch', 'check', 'freshness'], required=True)
    p.add_argument('--period', type=int, action='append', default=[])
    p.add_argument('--programme', type=int, action='append', default=[])
    a = p.parse_args(argv)
    with pipeline.connect(DSN) as conn:
        if a.step == 'migrate':
            pipeline.require_core(conn, '0009')
            result = {'migrations': pipeline.migrate(conn, TOOL, ROOT)}
        elif a.step == 'freshness':
            result = {'problems': pipeline.freshness(conn, TOOL) + stale(conn)}
        else:
            try:
                with pipeline.run(conn, TOOL, a.step, params={'period': a.period, 'programme': a.programme},
                                  sha=pipeline.code_sha(ROOT)) as r:
                    problems = fetch(conn, r, periods=a.period, only=a.programme) if a.step == 'fetch' else []
                    failed = pipeline.run_checks(conn, r)
                    # The serving layer follows only when every rule holds. A programme that was refused is not a
                    # reason to hold the rest: what is stored is still sound.
                    problems += failed or pipeline.publish(conn, r, ROOT).problems
                    result = {'step': a.step, 'stats': r.stats, 'problems': problems}
            except pipeline.Busy as e:
                result = {'step': a.step, 'status': 'skipped', 'note': str(e)}
            except (ShapeError, pipeline.CorruptRaw) as e:
                result = {'step': a.step, 'problems': [str(e)]}
    return pipeline.report(result)


if __name__ == '__main__':
    raise SystemExit(main())
