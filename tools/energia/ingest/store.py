"""Writing one read: its rows into the landing zone and into the clean tables, in the transaction of pipeline.load().

A correction never overwrites: the old row gets superseded_at and the new one is added."""
import datetime as dt
from decimal import Decimal

from . import eso_load, hours


def _same(v):
    # times come back in the zone of the session; compared as moments, also inside the repeated autumn hour
    return v.astimezone(dt.timezone.utc) if isinstance(v, dt.datetime) else v


def replace(conn, table, scope, keys, values, rows, load_id, now):
    """The current rows of `table` within `scope` become `rows` {key: values}: an unchanged row stays, a changed one is
    superseded and added anew, one that is gone is superseded."""
    columns = [*keys, *values]
    where = ''.join(f' AND {c} = %s' for c in scope)
    current = {tuple(r[:len(keys)]): tuple(_same(v) for v in r[len(keys):]) for r in conn.execute(
        f'SELECT {", ".join(columns)} FROM {table} WHERE superseded_at IS NULL{where}', list(scope.values()))}
    ended = [k for k, v in current.items() if rows.get(k) != v]
    for key in ended:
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


# ---------------------------------------------------------------- load and forecast (one landing table)

def read_load(conn, load_id):
    return {str(h): {'mw': str(mw)} for h, mw in
            conn.execute('SELECT hour, mw FROM energia_src.load_row WHERE load_id = %s', (load_id,))}


def write_load(day, now, forecast=False):
    def write(conn, load_id, rows):
        starts = hours.of_day(day)
        copy_rows(conn, 'energia_src.load_row', ['load_id', 'day', 'hour', 'mw'],
                  ((load_id, day, int(k), v['mw']) for k, v in rows.items()))
        clean = {(int(k),): (starts[int(k) - 1], Decimal(v['mw'])) for k, v in rows.items()}
        if forecast:
            replace(conn, 'energia.forecast_hour', {'day': day}, ['hour'], ['at', 'mw'], clean, load_id, now)
        else:
            replace(conn, 'energia.load_hour', {'day': day}, ['hour'], ['at', 'mw', 'suspect'],
                    {k: (*v, eso_load.suspect(v[1])) for k, v in clean.items()}, load_id, now)
    return write


# ---------------------------------------------------------------- production

def read_gen(conn, load_id):
    return {f'{fuel}|{h}': {'mw': None if mw is None else str(mw)} for fuel, h, mw in
            conn.execute('SELECT fuel, hour, mw FROM energia_src.gen_row WHERE load_id = %s', (load_id,))}


def write_gen(day, now):
    def write(conn, load_id, rows):
        starts = hours.of_day(day)
        parsed = [(*k.split('|'), v['mw']) for k, v in rows.items()]
        copy_rows(conn, 'energia_src.gen_row', ['load_id', 'day', 'fuel', 'hour', 'mw'],
                  ((load_id, day, fuel, int(h), mw) for fuel, h, mw in parsed))
        replace(conn, 'energia.gen_hour', {'day': day}, ['fuel', 'hour'], ['at', 'mw'],
                {(fuel, int(h)): (starts[int(h) - 1], None if mw is None else Decimal(mw)) for fuel, h, mw in parsed},
                load_id, now)
    return write


# ---------------------------------------------------------------- gas

def read_gas(conn, load_id):
    return {f'{m:%Y-%m}': {'eur': str(e), 'bgn': None if b is None else str(b), 'decision': d} for m, e, b, d in
            conn.execute('SELECT month, eur_mwh, bgn_mwh, decision FROM energia_src.gas_row WHERE load_id = %s', (load_id,))}


def write_gas(now):
    def write(conn, load_id, rows):
        parsed = [(dt.date.fromisoformat(m + '-01'), Decimal(v['eur']), None if v['bgn'] is None else Decimal(v['bgn']),
                   v['decision']) for m, v in rows.items()]
        copy_rows(conn, 'energia_src.gas_row', ['load_id', 'month', 'eur_mwh', 'bgn_mwh', 'decision'],
                  ((load_id, *r) for r in parsed))
        replace(conn, 'energia.gas_price', {}, ['month'], ['eur_mwh', 'bgn_mwh', 'decision'],
                {(r[0],): r[1:] for r in parsed}, load_id, now)
    return write
