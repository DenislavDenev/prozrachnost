"""The steps of Избори: python -m ingest.run --step <step>

    migrate    the tables and the registers (the foundation of danni must be there)
    read       the exports of ЦИК: the elections not read yet and the three newest; --election <code> reads one,
               --all reads every one again, --file <export.zip> takes a file downloaded by hand instead
    check      every quality rule
    freshness  the list of problems, empty when all is well

The elections are listed in db/ref/elections.csv; the national figures each must reproduce, from the result pages of
ЦИК, in db/ref/totals.csv. An election that does not reproduce them is refused and nothing of it is written.

Ingest and serving are apart: the pages read pub_izbori, which changes only by a publication at the end of a step whose
rules all hold (db/publish/*.sql).
"""
import argparse
import csv
import time
from pathlib import Path

from . import cik, http, pipeline, store
from .config import DSN, PAUSE, RAW, ROOT, TOOL
from .pipeline import ShapeError

REF = ROOT / 'db' / 'ref'
NEWEST = 3   # ЦИК publishes an updated database after a decision; the newest elections are read again each time


def elections(path=REF / 'elections.csv'):
    with open(path, encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


def official(path=REF / 'totals.csv'):
    """{election: {'voters_list'|'voted'|'invalid'|'none': n, 'party': sorted votes of the lists}}"""
    out = {}
    with open(path, encoding='utf-8', newline='') as f:
        for row in csv.DictReader(f):
            entry = out.setdefault(row['code'], {'party': []})
            if row['metric'] == 'party':
                entry['party'].append(int(row['value']))
            else:
                entry[row['metric']] = int(row['value'])
    return out


def differences(totals, expected):
    """What the sections do not reproduce of the official figures: [text]."""
    out = [f'{k}: {totals[k]} по секции, {expected[k]} обявени' for k in ('voters_list', 'voted', 'invalid', 'none')
           if totals[k] != expected[k]]
    mine = sorted(v for v in totals['parties'].values() if v)
    if mine != sorted(expected['party']):
        out.append(f'гласове по партии: сбор {sum(mine)} по секции, {sum(expected["party"])} обявени, '
                   f'{len(mine)} срещу {len(expected["party"])} листи')
    return out


def wanted(conn, listed, every=False, one=None):
    """The elections this run reads."""
    importable = [e for e in listed if e['imported'] == '1']
    if one:
        found = [e for e in importable if e['code'] == one]
        if not found:
            raise ShapeError(f'{one}: няма такъв избор за четене в db/ref/elections.csv')
        return found
    if every:
        return importable
    newest = sorted(importable, key=lambda e: e['date'], reverse=True)[:NEWEST]
    return [e for e in importable if e in newest or not store.built(conn, e['code'])]


def read_election(conn, r, election, raw, file_id, expected, now=None):
    """One export already stored: parse, compare with the official figures, load and build. Returns problems."""
    code = election['code']
    try:
        if code not in expected:
            raise ShapeError('няма обявен общ резултат в db/ref/totals.csv')
        data = cik.parse(cik.read_zip(raw, election['folder']))
        wrong = differences(cik.totals(data), expected[code])
        pipeline.record_check(conn, r, 'official_totals', 0, len(wrong), f'{code}: {"; ".join(wrong) or "съвпадат"}')
        if wrong:
            raise ShapeError('; '.join(wrong))
    except ShapeError as e:
        pipeline.reject(conn, r, 'cik', code, e, file_id, now=now)
        return [f'{code}: {e}']
    with conn.transaction():   # the landing rows and the clean tables of an election change together
        done = pipeline.load(conn, r, 'cik', code, store.rows(data), store.write, raw_file_id=file_id,
                             current=store.current, now=now)
        if done.status in ('loaded', 'confirmed') or (done.status == 'unchanged' and not store.built(conn, code)):
            store.build(conn, code, done.load_id)
    r.count('sections', len(data['sections']))
    return []


def read(conn, r, every=False, one=None, file=None, get=http.fetch, pause=PAUSE, listed=None, expected=None):
    listed = listed or elections()
    expected = official() if expected is None else expected
    store.write_elections(conn, listed)
    todo = wanted(conn, listed, every, one)
    if file and len({e['export_url'] for e in todo}) != 1:
        raise ShapeError('--file иска --election: един файл е за един архив')
    problems, got, asked = [], {}, False
    for election in todo:
        url = election['export_url']
        if url not in got:
            got = {}   # one archive in memory at a time; the elections of one archive follow each other in the list
            try:
                if file:
                    raw = Path(file).read_bytes()
                else:
                    if asked:
                        time.sleep(pause)
                    asked = True
                    raw = get(url)
                got[url] = pipeline.save_raw(conn, r, 'cik', election['code'], raw, RAW, name='export.zip',
                                             media_type='application/zip'), raw
            except Exception as e:   # one election that cannot be had does not stop the others
                pipeline.reject(conn, r, 'cik', election['code'], e)
                problems.append(f'{election["code"]}: {e}')
                got[url] = None
        if got[url] is None:
            continue
        stored, raw = got[url]
        problems += read_election(conn, r, election, raw, stored.raw_file_id, expected)
    with conn.transaction():
        store.signals(conn)
    return problems


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--step', choices=['migrate', 'read', 'check', 'freshness'], required=True)
    p.add_argument('--election')
    p.add_argument('--all', action='store_true')
    p.add_argument('--file')
    a = p.parse_args(argv)
    with pipeline.connect(DSN) as conn:
        if a.step == 'migrate':
            pipeline.require_core(conn, '0009')
            result = {'migrations': pipeline.migrate(conn, TOOL, ROOT)}
        elif a.step == 'freshness':
            result = {'problems': pipeline.freshness(conn, TOOL)}
        else:
            try:
                with pipeline.run(conn, TOOL, a.step, params={'election': a.election, 'all': a.all},
                                  sha=pipeline.code_sha(ROOT)) as r:
                    problems = read(conn, r, every=a.all, one=a.election, file=a.file) if a.step == 'read' else []
                    failed = pipeline.run_checks(conn, r)
                    # a refused election does not hold the others: what is stored is still sound
                    problems += failed or pipeline.publish(conn, r, ROOT).problems
                    result = {'step': a.step, 'stats': r.stats, 'problems': problems}
            except pipeline.Busy as e:
                result = {'step': a.step, 'status': 'skipped', 'note': str(e)}
            except (ShapeError, pipeline.CorruptRaw) as e:
                result = {'step': a.step, 'problems': [str(e)]}
    return pipeline.report(result)


if __name__ == '__main__':
    raise SystemExit(main())
