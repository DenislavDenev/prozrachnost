"""Writers of one load: the landing rows of the resource as read, and the clean tables brought to them. A correction
supersedes the row it corrects, it never overwrites it; nothing is deleted."""
from . import courts, vss

SUMMARY_FIELDS = ('grp', 'indicator', 'year', 'value', 'sum_ok', 'n')
LOAD_ROW = ('kind', 'place', 'name', 'n', *vss.LOAD_FIELDS)
TOTAL_FIELDS = ('judges', 'received', 'for_review', 'finished')
MOVEMENT_ROW = ('category', 'grp', 'kind', 'place', 'n', *vss.MOVE_FIELDS, 'consistent')
PRB_ROW = ('indicator', 'year', 'value', 'share', 'footnote', 'mismatch', 'n')


def replace(conn, table, scope, keys, values, rows, load_id, now):
    """The current rows of `table` within `scope` become `rows` {key: values}: an unchanged row stays, a changed one is
    superseded and added anew, one that is gone is superseded."""
    columns = [*keys, *values]
    where = ''.join(f' AND {c} = %s' for c in scope)
    current = {tuple(r[:len(keys)]): tuple(r[len(keys):]) for r in conn.execute(
        f'SELECT {", ".join(columns)} FROM {table} WHERE superseded_at IS NULL{where}', list(scope.values()))}
    for key in [k for k, v in current.items() if rows.get(k) != v]:
        conn.execute(f'UPDATE {table} SET superseded_at = %s WHERE superseded_at IS NULL{where}'
                     + ''.join(f' AND {c} = %s' for c in keys), [now, *scope.values(), *key])
    new = [(k, v) for k, v in rows.items() if current.get(k) != v]
    if new:
        _copy(conn, table, [*scope, *columns, 'load_id', 'first_seen_at'],
              [[*scope.values(), *k, *v, load_id, now] for k, v in new])


def _copy(conn, table, columns, rows):
    with conn.cursor().copy(f'COPY {table} ({", ".join(columns)}) FROM STDIN') as copy:
        for row in rows:
            copy.write_row(row)


def _landing(conn, table, fields, load_id, rows):
    _copy(conn, table, ['load_id', *fields], [[load_id, *(row[f] for f in fields)] for row in rows])


def _read(conn, table, fields, load_id):
    return [dict(zip(fields, r)) for r in conn.execute(
        f'SELECT {", ".join(fields)} FROM {table} WHERE load_id = %s', (load_id,))]


def upsert_courts(conn, registry):
    for (kind, place), oblast in registry.items():
        conn.execute('''INSERT INTO pravosadie.court (court_code, kind, place, title, oblast_code) VALUES (%s,%s,%s,%s,%s)
            ON CONFLICT (court_code) DO UPDATE SET title = EXCLUDED.title, oblast_code = EXCLUDED.oblast_code''',
                     (courts.code(kind, place), kind, place, courts.title(kind, place), oblast))


def list_file(conn, year, table_no, url, now, title=None, kind='error', error=None):
    """What one file of the list is and what happened at its last read. The title of an earlier good read is kept."""
    conn.execute('''INSERT INTO pravosadie.file (year, table_no, url, title, kind, error, read_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (year, table_no) DO UPDATE SET url = EXCLUDED.url,
          title = COALESCE(EXCLUDED.title, pravosadie.file.title), kind = EXCLUDED.kind, error = EXCLUDED.error,
          read_at = EXCLUDED.read_at''', (year, table_no, url, title, kind, error, now))


# ---------------------------------------------------------------- the tables of the judicial council

def vss_rows(kind, title, parsed):
    """The rows of one file under keys that are stable between reads. A file that is only linked has one: itself."""
    rows = {'file': {'title': title, 'kind': kind}}
    if kind == 'load':
        out, total = parsed
        rows.update(out)
        rows['total'] = {f: total[f] for f in TOTAL_FIELDS}
    elif parsed:
        rows.update(parsed)
    return rows


def read_vss(conn, load_id):
    title, kind = conn.execute('SELECT title, kind FROM pravosadie_src.vss_file WHERE load_id = %s', (load_id,)).fetchone()
    rows = {'file': {'title': title, 'kind': kind}}
    if kind == 'summary':
        for r in _read(conn, 'pravosadie_src.summary_row', SUMMARY_FIELDS, load_id):
            rows[f'{r["grp"]}|{r["indicator"]}|{r["year"]}'] = r
    elif kind == 'load':
        for r in _read(conn, 'pravosadie_src.load_row', LOAD_ROW, load_id):
            rows[f'{r["kind"]}|{r["place"]}'] = r
        rows['total'] = _read(conn, 'pravosadie_src.load_total', TOTAL_FIELDS, load_id)[0]
    elif kind == 'movement':
        for r in _read(conn, 'pravosadie_src.movement_row', MOVEMENT_ROW, load_id):
            rows[f'{r["category"]}|{r["kind"]}|{r["place"]}'] = r
    return rows


def write_vss(year, table_no, now):
    def write(conn, load_id, rows):
        meta = rows['file']
        kind = meta['kind']
        conn.execute('INSERT INTO pravosadie_src.vss_file (load_id, title, kind) VALUES (%s,%s,%s)',
                     (load_id, meta['title'], kind))
        data = [v for k, v in rows.items() if k not in ('file', 'total')]
        if kind == 'summary':
            _landing(conn, 'pravosadie_src.summary_row', SUMMARY_FIELDS, load_id, data)
            replace(conn, 'pravosadie.summary', {'year_file': year}, ['grp', 'indicator', 'year'], ['value', 'sum_ok'],
                    {(r['grp'], r['indicator'], r['year']): (r['value'], r['sum_ok']) for r in data}, load_id, now)
        elif kind == 'load':
            _landing(conn, 'pravosadie_src.load_row', LOAD_ROW, load_id, data)
            _landing(conn, 'pravosadie_src.load_total', TOTAL_FIELDS, load_id, [rows['total']])
            replace(conn, 'pravosadie.court_load', {'year': year}, ['court_code'], list(vss.LOAD_FIELDS),
                    {(courts.code(r['kind'], r['place']),): tuple(r[f] for f in vss.LOAD_FIELDS) for r in data},
                    load_id, now)
            replace(conn, 'pravosadie.load_total', {'year': year}, [], list(TOTAL_FIELDS),
                    {(): tuple(rows['total'][f] for f in TOTAL_FIELDS)}, load_id, now)
        elif kind == 'movement':
            _landing(conn, 'pravosadie_src.movement_row', MOVEMENT_ROW, load_id, data)
            values = [*vss.MOVE_FIELDS, 'consistent']
            replace(conn, 'pravosadie.movement', {'year': year, 'table_no': table_no}, ['category', 'court_code'], values,
                    {(r['category'], courts.code(r['kind'], r['place'])): tuple(r[f] for f in values) for r in data},
                    load_id, now)
    return write


# ---------------------------------------------------------------- the prosecution

def read_prb(conn, load_id):
    return {f'{r["year"]}|{r["indicator"]}': r for r in _read(conn, 'pravosadie_src.prb_row', PRB_ROW, load_id)}


def write_prb(report_year, report, now):
    def write(conn, load_id, rows):
        data = list(rows.values())
        _landing(conn, 'pravosadie_src.prb_row', PRB_ROW, load_id, data)
        values = ['value', 'share', 'footnote', 'mismatch', 'n']
        replace(conn, 'pravosadie.prosecution', {'report_year': report_year, 'report': report}, ['indicator', 'year'],
                values, {(r['indicator'], r['year']): tuple(r[f] for f in values) for r in data}, load_id, now)
    return write
