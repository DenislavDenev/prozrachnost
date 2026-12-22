"""Writing one read: its rows into the landing zone and into the clean tables, in the transaction of pipeline.load().

A correction never overwrites: the old row gets superseded_at and the new one is added."""

COUNTS = ('registered', 'delta', 'hired', 'youth', 'long_term', 'vacancies')
AZ = ('registered', 'delta', 'hired', 'youth', 'long_term', 'vacancies', 'rate', 'rate_delta', 'mismatch')
NOI = ('tp_name', 'oblast', 'value', 'excludes_foreign')
WAGE = ('nuts', 'oblast', 'wage')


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
        names = [*scope, *columns, 'load_id', 'first_seen_at']
        copy_rows(conn, table, names, ([*scope.values(), *k, *v, load_id, now] for k, v in new))


def copy_rows(conn, table, columns, rows):
    with conn.cursor().copy(f'COPY {table} ({", ".join(columns)}) FROM STDIN') as copy:
        for row in rows:
            copy.write_row(row)


def oblast_codes(conn):
    return dict(conn.execute('SELECT label_bg, oblast_code FROM core.oblast'))


# ---------------------------------------------------------------- АЗ

def read_az(conn, load_id):
    return {r[0]: dict(zip(AZ, r[1:])) for r in conn.execute(
        f'SELECT row_key, {", ".join(AZ)} FROM trud_src.az_row WHERE load_id = %s', (load_id,))}


def write_az(month, file_url, now):
    def write(conn, load_id, rows):
        copy_rows(conn, 'trud_src.az_row', ['load_id', 'month', 'row_key', *AZ],
                  ((load_id, month, k, *(r[c] for c in AZ)) for k, r in rows.items()))
        codes = oblast_codes(conn)
        replace(conn, 'trud.unemployment', {'month': month}, ['place'], ['oblast_code', *AZ, 'file_url'],
                {('BG' if k == 'country' else codes[k],): (None if k == 'country' else codes[k], *(r[c] for c in AZ), file_url)
                 for k, r in rows.items()}, load_id, now)
    return write


# ---------------------------------------------------------------- НОИ

def read_noi(conn, load_id):
    return {f'{r[0]}/{r[1]}': dict(zip(('tp_no', 'year', *NOI), r)) for r in conn.execute(
        f'SELECT tp_no, year, {", ".join(NOI)} FROM trud_src.noi_row WHERE load_id = %s', (load_id,))}


def write_noi(dataset, now):
    def write(conn, load_id, rows):
        copy_rows(conn, 'trud_src.noi_row', ['load_id', 'dataset', 'tp_no', 'year', *NOI],
                  ((load_id, dataset, r['tp_no'], r['year'], *(r[c] for c in NOI)) for r in rows.values()))
        codes = oblast_codes(conn)
        replace(conn, 'trud.noi', {'dataset': dataset}, ['tp_no', 'year'],
                ['tp_name', 'oblast_code', 'value', 'excludes_foreign'],
                {(r['tp_no'], r['year']): (r['tp_name'], codes.get(r['oblast']), r['value'], r['excludes_foreign'])
                 for r in rows.values()}, load_id, now)
    return write


# ---------------------------------------------------------------- НСИ

def read_wages(conn, load_id):
    return {f'{r[0]}/{r[1]}/{r[2]}': dict(zip(('level', 'name', 'year', *WAGE), r)) for r in conn.execute(
        f'SELECT level, name, year, {", ".join(WAGE)} FROM trud_src.wage_row WHERE load_id = %s', (load_id,))}


def write_wages(now):
    def write(conn, load_id, rows):
        copy_rows(conn, 'trud_src.wage_row', ['load_id', 'level', 'name', 'year', *WAGE],
                  ((load_id, r['level'], r['name'], r['year'], *(r[c] for c in WAGE)) for r in rows.values()))
        codes = oblast_codes(conn)
        replace(conn, 'trud.wage', {}, ['level', 'name', 'year'], ['nuts2_code', 'oblast_code', 'wage_eur'],
                {(r['level'], r['name'], r['year']): (r['nuts'], codes.get(r['oblast']), r['wage']) for r in rows.values()},
                load_id, now)
    return write
