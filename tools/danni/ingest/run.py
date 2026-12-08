"""The steps of the shared foundation: python -m ingest.run --step <step>

    migrate    the schemas ops, core, pub, api_v1 and the registers; the licence list
    place      EKATTE from the archive of Наблюдател and the municipality reference -> core.nuts, oblast, municipality, settlement
    org        the organisations with a valid ЕИК from Тендер -> core.org
    check      every quality rule of the foundation

Every step but migrate and freshness ends with the rules and, when they hold, a publication of the shared part of
the serving layer (pub.*): the places and the catalogue of the datasets.
    freshness  the list of problems, empty when all is well
"""
import argparse
import csv
import datetime as dt
import io
import tomllib

import psycopg

import pipeline
from pipeline import ShapeError

from . import ekatte
from .config import ARCHIVE, DSN, RAW, ROOT, TENDER_DSN, TENDER_SCHEMA, TOOL

EKATTE_TABLE = {'ek_reg1.json': 'ekatte_region', 'ek_reg2.json': 'ekatte_region', 'ek_obl.json': 'ekatte_oblast',
                'ek_obst.json': 'ekatte_municipality', 'ek_atte.json': 'ekatte_settlement'}
# archives tried, newest first, when the newest is cut short at the source; two weeks of daily reads
LOOKBACK = 14
REF_COLUMNS = ('municipality_code', 'eik', 'name_bg', 'name_en', 'drawn_as_eik')
ORG_COLUMNS = ('eik', 'name', 'legal_form', 'seat', 'registered_on', 'register_status', 'is_public_body', 'is_buyer')


def eik_valid(e):
    """The same rule as core.eik_valid() in SQL; a test compares the two."""
    if not e or not e.isascii() or not e.isdigit() or len(e) not in (9, 13) or set(e) == {'0'}:
        return False
    d = [int(c) for c in e]
    s = sum((i + 1) * d[i] for i in range(8)) % 11
    if s == 10:
        s = sum((i + 3) * d[i] for i in range(8)) % 11
        if s == 10:
            s = 0
    if s != d[8]:
        return False
    if len(e) == 9:
        return True
    s = (2 * d[8] + 7 * d[9] + 3 * d[10] + 5 * d[11]) % 11
    if s == 10:
        s = (4 * d[8] + 9 * d[9] + 5 * d[10] + 7 * d[11]) % 11
        if s == 10:
            s = 0
    return s == d[12]


def writer(table, columns):
    """write() for pipeline.load(): COPY the rows into danni_src.<table> under the load id."""
    def write(conn, load_id, rows):
        with conn.cursor().copy(f"COPY danni_src.{table} (load_id, {', '.join(columns)}) FROM STDIN") as copy:
            for row in rows.values():
                copy.write_row((load_id, *(row[c] for c in columns)))
    return write


def reader(table, columns):
    """current() for pipeline.load(): the rows of a load, keyed like the parser keys them."""
    def current(conn, load_id):
        cur = conn.execute(f"SELECT {', '.join(columns)} FROM danni_src.{table} WHERE load_id = %s", (load_id,))
        return {row[0]: dict(zip(columns, row)) for row in cur}
    return current


def drop_previous(conn, table, loaded):
    """Landing policy `latest`: the rows of the replaced version leave the landing zone; the ledger row stays."""
    if loaded.previous:
        conn.execute(f'DELETE FROM danni_src.{table} WHERE load_id = %s', (loaded.previous,))


def build(conn, name):
    with conn.transaction():
        conn.execute((ROOT / 'db' / 'build' / f'{name}.sql').read_text(encoding='utf-8'))


def ekatte_files(archive):
    """The archives of EKATTE, newest first, at most LOOKBACK of them."""
    files = sorted((archive / 'ekatte').glob('*.zip'), reverse=True)
    if not files:
        raise ShapeError('В архива няма файл на ЕКАТТЕ')
    return files[:LOOKBACK]


def read_at(path):
    """The time Наблюдател read the file: it writes each file once, when it reads it."""
    return dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc)


def newest_whole_ekatte(conn, r, archive):
    """The newest archive whose files are whole. A newer one that НСИ published cut short is rejected (once) and
    passed over; any other fault stops the step. Returns (raw file, read time, parsed rows, the names passed over)."""
    passed = []
    for path in ekatte_files(archive):
        at = read_at(path)
        file, raw = pipeline.register_raw(conn, r, 'ekatte', path.name, path, media_type='application/zip', fetched_at=at)
        try:
            return file, at, ekatte.parse(raw), passed, None
        except ShapeError as e:
            if not conn.execute('''SELECT 1 FROM ops.load WHERE tool = %s AND source = 'ekatte' AND raw_file_id = %s
                    AND status = 'rejected' ''', (r.tool, file.raw_file_id)).fetchone():
                pipeline.reject(conn, r, 'ekatte', 'archive', e, file.raw_file_id, now=at)
            if not isinstance(e, ekatte.Partial):
                raise
            if isinstance(e, ekatte.ShortSettlements):
                day = path.name.split('.')[0]
                candidates = (archive / 'ekatte_settlements').glob(f'{day}.*.json')
                export = max(candidates, key=read_at, default=None)
                if export is not None:
                    export_at = read_at(export)
                    original, body = pipeline.register_raw(conn, r, 'ekatte', export.name, export,
                                                           media_type='application/json', fetched_at=export_at)
                    parsed = ekatte.parse(raw, settlements=body)
                    r.stats['settlement_file'] = original.path.name
                    return file, at, parsed, passed, (original, export_at)
            passed.append(path.name)
            last = e
    raise ShapeError(f'Няма пълен архив на ЕКАТТЕ сред последните {len(passed)}: {last}')


def municipality_ref(raw):
    rows = {}
    for row in csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))):
        if tuple(row) != REF_COLUMNS or not all(row[c] for c in REF_COLUMNS if c != 'name_en'):
            raise ShapeError('municipality.csv: променени колони или празна стойност')
        row['name_en'] = row['name_en'] or None
        if row['municipality_code'] in rows or not eik_valid(row['eik']) or not eik_valid(row['drawn_as_eik']):
            raise ShapeError(f"municipality.csv: дубликат или невалиден ЕИК за {row['municipality_code']}")
        rows[row['municipality_code']] = row
    if len({r['eik'] for r in rows.values()}) != len(rows):
        raise ShapeError('municipality.csv: един ЕИК за две общини')
    return rows


def place(conn, r, archive=ARCHIVE, raw_dir=RAW):
    """EKATTE and the reference of the municipalities into the landing zone, then core.*
    Every load of EKATTE carries the time of its read, so a source that stays cut short turns stale."""
    file, at, parsed, passed, settlements = newest_whole_ekatte(conn, r, archive)
    ref_raw = (ROOT / 'db' / 'ref' / 'municipality.csv').read_bytes()
    ref = municipality_ref(ref_raw)
    unknown = sorted(parsed['ek_obst.json'].keys() ^ ref.keys())
    if unknown:
        raise ShapeError(f'Общини без съответствие между ЕКАТТЕ и municipality.csv: {unknown[:10]}')
    result = {}
    for name, rows in parsed.items():
        cols = ekatte.FILES[name][3]
        source_file, source_at = settlements if name == 'ek_atte.json' and settlements else (file, at)
        result[name] = pipeline.load(conn, r, 'ekatte', name, rows, writer(EKATTE_TABLE[name], cols),
                                     raw_file_id=source_file.raw_file_id, current=reader(EKATTE_TABLE[name], cols), now=source_at).status
    ref_file = pipeline.save_raw(conn, r, 'municipality-ref', 'municipality.csv', ref_raw, raw_dir, name='municipality.csv',
                                 media_type='text/csv')
    result['municipality.csv'] = pipeline.load(conn, r, 'municipality-ref', 'municipality.csv', ref,
                                               writer('municipality_ref', REF_COLUMNS), raw_file_id=ref_file.raw_file_id,
                                               current=reader('municipality_ref', REF_COLUMNS)).status
    build(conn, 'place')
    r.stats.update(file=file.path.name, passed_over=passed, loads=result)
    return result


def tender_orgs(tender, schema=TENDER_SCHEMA):
    """Every organisation Тендер holds under an ЕИК: the companies and the buyers. Persons are not read.
    Returns the rows with a valid ЕИК, and the counts the reconciliation needs."""
    rows, seen, invalid, unnamed = {}, 0, 0, 0
    for eik, name, legal_form, seat, registered_on, status, public in tender.execute(
            f'''SELECT eik, name, legal_form, seat, registered_on, tr_status, is_public_body
                FROM {schema}.company WHERE eik IS NOT NULL ORDER BY eik'''):
        seen += 1
        if not eik_valid(eik):
            invalid += 1
        elif not (name or '').strip():
            unnamed += 1
        else:
            rows[eik] = dict(eik=eik, name=name.strip(), legal_form=legal_form or None, seat=seat or None,
                             registered_on=registered_on, register_status=status or None,
                             is_public_body=bool(public), is_buyer=False)
    buyers = buyers_valid = tender_says_valid = 0
    for eik, name, says_valid in tender.execute(f'SELECT eik, name, eik_valid FROM {schema}.buyer ORDER BY eik'):
        buyers += 1
        tender_says_valid += bool(says_valid)
        if not eik_valid(eik):
            continue
        buyers_valid += 1
        if eik in rows:
            rows[eik]['is_buyer'] = True
        elif (name or '').strip():
            rows[eik] = dict(eik=eik, name=name.strip(), legal_form=None, seat=None, registered_on=None,
                             register_status=None, is_public_body=False, is_buyer=True)
    return rows, dict(seen=seen, invalid=invalid, unnamed=unnamed, buyers=buyers, buyers_valid=buyers_valid,
                      tender_says_valid=tender_says_valid)


def org(conn, r, tender_dsn=TENDER_DSN, schema=TENDER_SCHEMA):
    """The organisations from the clean tables of Тендер (schema tender of this database; its own database before
    its move) into the landing zone, then core.org."""
    if not schema.isidentifier():
        raise ValueError(f'not a schema name: {schema!r}')
    with psycopg.connect(tender_dsn, autocommit=True) as tender:
        tender.execute('SET default_transaction_read_only = on')
        with tender.transaction():   # one snapshot for both tables
            tender.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
            rows, n = tender_orgs(tender, schema)
            municipal = tender.execute(f'SELECT eik FROM {schema}.buyer WHERE name ILIKE %s', ('%община%',)).fetchall()
    loaded = pipeline.load(conn, r, 'org-tender', 'tender.company+tender.buyer', rows, writer('org_tender', ORG_COLUMNS))
    drop_previous(conn, 'org_tender', loaded)
    build(conn, 'org')
    in_core = conn.execute('SELECT count(*) FROM core.org WHERE gone_at IS NULL').fetchone()[0]
    pipeline.record_check(conn, r, 'org_count_matches_tender', len(rows), in_core)
    pipeline.record_check(conn, r, 'org_invalid_eik', 0, round(10000 * n['invalid'] / max(n['seen'], 1)),
                          f"{n['invalid']} от {n['seen']} реда с ЕИК; без име: {n['unnamed']}")
    pipeline.record_check(conn, r, 'org_buyer_valid_matches_tender', n['tender_says_valid'], n['buyers_valid'])
    known = {e for (e,) in municipal}
    municipalities = [e for (e,) in conn.execute('SELECT eik FROM core.municipality WHERE gone_at IS NULL')]
    if municipalities:
        pipeline.record_check(conn, r, 'municipality_eik_is_buyer', len(municipalities),
                              sum(e in known for e in municipalities),
                              'липсват: ' + ', '.join(sorted(e for e in municipalities if e not in known)[:20]))
    r.stats.update(n, status=loaded.status, orgs=len(rows), in_core=in_core)
    return loaded.status


def licences(conn):
    """db/licences.toml is the only thing that lets a dataset be shown or handed out. `display` puts it in the
    serving layer (the pages); `distribute` also lets it into the API. A dataset that left the list is closed."""
    listed = tomllib.loads((ROOT / 'db' / 'licences.toml').read_text(encoding='utf-8')).get('licence', [])
    show = [x['dataset'] for x in listed if x.get('display') or x.get('distribute')]
    give = [x['dataset'] for x in listed if x.get('distribute')]
    with conn.transaction():
        conn.execute('UPDATE core.dataset SET is_distributable = false WHERE is_distributable AND NOT (dataset = ANY(%s))', (give,))
        conn.execute('UPDATE core.dataset SET is_displayable = false WHERE is_displayable AND NOT (dataset = ANY(%s))', (show,))
        for x in listed:
            if x['dataset'] in give:
                done = conn.execute('''UPDATE core.dataset SET is_displayable = true, is_distributable = true, licence_checked_on = %s
                    WHERE dataset = %s AND personal_data <> 'names' RETURNING 1''', (x['checked_on'], x['dataset'])).fetchone()
            else:
                done = conn.execute('''UPDATE core.dataset SET is_displayable = true, licence_checked_on = %s
                    WHERE dataset = %s AND personal_data <> 'names' RETURNING 1''', (x['checked_on'], x['dataset'])).fetchone()
            if not done and conn.execute('SELECT 1 FROM core.dataset WHERE dataset = %s', (x['dataset'],)).fetchone():
                raise RuntimeError(f"{x['dataset']} holds names of persons: it can be neither shown nor distributed")
    return len(listed)


def persons(conn):
    """db/persons.toml is the one reviewed list of the columns that hold names of people and the decision for each.
    A column that left the list loses its decision, and a serving column without one stops every publication."""
    listed = tomllib.loads((ROOT / 'db' / 'persons.toml').read_text(encoding='utf-8')).get('person', [])
    keys = [x['column'] for x in listed]
    with conn.transaction():
        conn.execute("DELETE FROM core.person_column WHERE NOT (schema_name || '.' || table_name || '.' || column_name = ANY(%s))", (keys,))
        for x in listed:
            schema, table, column = x['column'].split('.')
            conn.execute('''INSERT INTO core.person_column (schema_name, table_name, column_name, kind, shown_as, basis, decided_on)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (schema_name, table_name, column_name) DO UPDATE SET kind=EXCLUDED.kind, shown_as=EXCLUDED.shown_as,
                  basis=EXCLUDED.basis, decided_on=EXCLUDED.decided_on''',
                         (schema, table, column, x['kind'], x['shown_as'], x['basis'], x['decided_on']))
    return len(listed)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--step', choices=['migrate', 'place', 'org', 'check', 'freshness'], required=True)
    a = p.parse_args(argv)
    sha = pipeline.code_sha(ROOT)
    with pipeline.connect(DSN) as conn:
        if a.step == 'migrate':
            result = {'migrations': pipeline.migrate(conn, TOOL, ROOT), 'licences': licences(conn), 'persons': persons(conn)}
        elif a.step == 'freshness':
            result = {'problems': pipeline.interrupted_runs(conn) + pipeline.freshness(conn, TOOL)}
        else:
            try:
                with pipeline.run(conn, TOOL, a.step, sha=sha) as r:
                    if a.step == 'place':
                        place(conn, r)
                    elif a.step == 'org':
                        org(conn, r)
                    licences(conn)   # a tool may have registered a dataset since the last run
                    persons(conn)
                    problems = pipeline.run_checks(conn, r)
                    if not problems:   # nothing is published past a failed rule
                        problems = pipeline.publish(conn, r, ROOT).problems
                    result = {'step': a.step, 'stats': r.stats, 'problems': problems}
            except pipeline.Busy as e:
                result = {'step': a.step, 'status': 'skipped', 'note': str(e)}
            except (ShapeError, pipeline.CorruptRaw) as e:
                result = {'step': a.step, 'problems': [str(e)]}
    return pipeline.report(result)


if __name__ == '__main__':
    raise SystemExit(main())
