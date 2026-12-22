"""Writing one read: its rows into the landing zone and into the clean tables, in the transaction of pipeline.load().

A correction never overwrites: the old row gets superseded_at and the new one is added."""
import datetime as dt

from .pipeline import ShapeError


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
        names = [*scope, *[c for c in columns if c not in scope], 'load_id', 'first_seen_at']
        with conn.cursor().copy(f'COPY {table} ({", ".join(names)}) FROM STDIN') as copy:
            for key, value in new:
                row = dict(zip(columns, (*key, *value)))
                copy.write_row([scope[c] if c in scope else row[c] for c in names[:-2]] + [load_id, now])


def copy_rows(conn, table, columns, rows):
    with conn.cursor().copy(f'COPY {table} ({", ".join(columns)}) FROM STDIN') as copy:
        for row in rows:
            copy.write_row(row)


# ---------------------------------------------------------------- payments by hospital

FILE = '_file'   # the row of the file itself among the rows of its hospitals


def bmp_rows(parsed):
    """The parsed file as {reg_no: row} for the ledger, with one more row for what the file says about itself."""
    ytd = parsed['form'] == 'ytd'
    rows = {}
    for key, h in parsed['hospitals'].items():
        months = {str(parsed['month']): h.get('month')} if ytd else \
            {k[1:]: v for k, v in h.items() if k[0] == 'm' and k[1:].isdigit()}
        rows[key] = {'name': h['name'], 'rzok': h['oblast'], 'total': h['total'], 'm': months}
    total = parsed['total']
    rows[FILE] = {'form': parsed['form'], 'currency': parsed['currency'], 'total': total['total'],
                  'month': total.get('month'), 'count': total.get('count'), 'notes': parsed['notes']}
    return rows


def read_bmp(conn, load_id):
    head = conn.execute('''SELECT form, currency, stated_total, stated_month, stated_count, notes FROM zdrave_src.bmp_file
        WHERE load_id = %s''', (load_id,)).fetchone()
    rows = {FILE: dict(zip(('form', 'currency', 'total', 'month', 'count', 'notes'), head))}
    for reg, name, rzok, total in conn.execute('''SELECT reg_no, name, rzok_name, total FROM zdrave_src.bmp_row
            WHERE load_id = %s''', (load_id,)):
        rows[reg] = {'name': name, 'rzok': rzok, 'total': total, 'm': {}}
    for reg, month, amount in conn.execute('SELECT reg_no, month, amount FROM zdrave_src.bmp_month WHERE load_id = %s',
                                           (load_id,)):
        rows[reg]['m'][str(month)] = amount
    return rows


def write_bmp(category, as_of, url, now):
    def write(conn, load_id, rows):
        head = rows[FILE]
        hospitals = {k: v for k, v in rows.items() if k != FILE}
        codes = dict(conn.execute('SELECT name, rzok_code FROM zdrave.rzok'))
        if unknown := sorted({h['rzok'] for h in hospitals.values()} - set(codes)):
            raise ShapeError(f'непозната РЗОК: {unknown}')
        conn.execute('''INSERT INTO zdrave_src.bmp_file (load_id, category, as_of, form, currency, url, stated_total,
              stated_month, stated_count, notes) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                     (load_id, category, as_of, head['form'], head['currency'], url, head['total'], head['month'],
                      head['count'], head['notes']))
        copy_rows(conn, 'zdrave_src.bmp_row', ['load_id', 'reg_no', 'rzok_name', 'name', 'total'],
                  ((load_id, k, h['rzok'], h['name'], h['total']) for k, h in hospitals.items()))
        copy_rows(conn, 'zdrave_src.bmp_month', ['load_id', 'reg_no', 'month', 'amount'],
                  ((load_id, k, int(m), v) for k, h in hospitals.items() for m, v in h['m'].items()))
        scope = {'category': category, 'as_of': as_of}
        replace(conn, 'zdrave.report', scope, ['year'],
                ['form', 'currency', 'url', 'stated_total', 'stated_month', 'stated_count', 'hospitals', 'notes'],
                {(as_of.year,): (head['form'], head['currency'], url, head['total'], head['month'],
                                 None if head['count'] is None else int(head['count']), len(hospitals), head['notes'])},
                load_id, now)
        replace(conn, 'zdrave.report_row', scope, ['reg_no'], ['rzok_code', 'name', 'total'],
                {(k,): (codes[h['rzok']], h['name'], h['total']) for k, h in hospitals.items()}, load_id, now)
        replace(conn, 'zdrave.report_month', scope, ['reg_no', 'month'], ['amount'],
                {(k, dt.date(as_of.year, int(m), 1)): (v,) for k, h in hospitals.items() for m, v in h['m'].items()},
                load_id, now)
    return write


# ---------------------------------------------------------------- SEBRA

SEBRA = ('day', 'code', 'seq', 'description', 'count', 'amount', 'currency')


def read_sebra(conn, load_id):
    return {f'{r[0].isoformat()}|{r[1]}|{r[2]}': dict(zip(SEBRA, r)) for r in conn.execute(
        'SELECT day, code, seq, description, count, amount, currency FROM zdrave_src.sebra_row WHERE load_id = %s',
        (load_id,))}


def write_sebra(month, now):
    def write(conn, load_id, rows):
        copy_rows(conn, 'zdrave_src.sebra_row', ['load_id', *SEBRA],
                  ((load_id, *(row[c] for c in SEBRA)) for row in rows.values()))
        start = dt.date.fromisoformat(month + '-01')
        replace(conn, 'zdrave.sebra', {'month': start}, ['day', 'code', 'seq'],
                ['description', 'count', 'amount', 'currency'],
                {(r['day'], r['code'], r['seq']): (r['description'], r['count'], r['amount'], r['currency'])
                 for r in rows.values()}, load_id, now)
    return write


# ---------------------------------------------------------------- the drug list

DRUG = ('atc', 'inn', 'product', 'form', 'strength', 'unit', 'pack', 'holder')


def read_pls(conn, load_id):
    return {r[0]: dict(zip(DRUG, r[1:])) for r in conn.execute(
        f'SELECT key, {", ".join(DRUG)} FROM zdrave_src.pls_row WHERE load_id = %s', (load_id,))}


def write_pls(effective, url, now):
    def write(conn, load_id, rows):
        copy_rows(conn, 'zdrave_src.pls_row', ['load_id', 'key', *DRUG],
                  ((load_id, k, *(v[c] for c in DRUG)) for k, v in rows.items()))
        replace(conn, 'zdrave.pls_file', {'effective': effective}, ['url'], ['products'], {(url,): (len(rows),)},
                load_id, now)
        replace(conn, 'zdrave.pls_product', {'effective': effective}, ['key'], list(DRUG),
                {(k,): tuple(v[c] for c in DRUG) for k, v in rows.items()}, load_id, now)
    return write


def pls_hold(old, rows):
    """A list changes by a few products: entries leave it. Only a list that lost a tenth is held."""
    return len(old.keys() - rows.keys()) if len(rows) < 0.9 * len(old) else 0
