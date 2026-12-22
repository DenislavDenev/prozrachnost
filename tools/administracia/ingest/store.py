"""Writing one read: its rows into the landing zone and into the clean tables, in the transaction of pipeline.load().

A correction never overwrites: the old row gets superseded_at and the new one is added."""
import datetime as dt

APPLICATION = ('reg_no', 'institution', 'eik', 'kind', 'status', 'submitted', 'deadline', 'decided', 'reason', 'extended',
               'documents')
LISTED = ('institution', 'eik', 'kind', 'status', 'submitted')
STRUCTURE = ('name', 'iisda_id', 'eik', 'district', 'municipality', 'staff_total', 'staff_civil', 'staff_labour',
             'vacant_total', 'vacant_civil', 'vacant_labour')
COMPLAINT = ('number', 'filed', 'applicant', 'body_category', 'body', 'right', 'complaint', 'state')
COUNTER = ('filed', 'users', 'subjects', 'overdue')


def _iso(v):
    return v.isoformat() if isinstance(v, dt.date) else v


def replace(conn, table, scope, keys, values, rows, load_id, now):
    """The current rows of `table` within `scope` become `rows` {key: values}: an unchanged row stays, a changed one is
    superseded and added anew, one that is gone is superseded. Returns the keys that are gone."""
    columns = [*keys, *values]
    where = ''.join(f' AND {c} = %s' for c in scope)
    current = {tuple(r[:len(keys)]): tuple(r[len(keys):]) for r in conn.execute(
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
    return [k for k in ended if k not in rows]


def mark_gone(conn, table, scope, keys, gone, now):
    """A row that left the source keeps its last version and says when it was found gone."""
    where = ''.join(f' AND {c} = %s' for c in [*scope, *keys])
    for key in gone:
        conn.execute(f'UPDATE {table} SET gone_at = %s WHERE superseded_at = %s{where}', [now, now, *scope.values(), *key])


def copy_rows(conn, table, columns, rows):
    with conn.cursor().copy(f'COPY {table} ({", ".join(columns)}) FROM STDIN') as copy:
        for row in rows:
            copy.write_row(row)


def read_rows(conn, table, key, columns, load_id):
    return {str(r[0]): dict(zip(columns, map(_iso, r[1:]))) for r in conn.execute(
        f'SELECT {key}, {", ".join(columns)} FROM {table} WHERE load_id = %s', (load_id,))}


# ---------------------------------------------------------------- applications

def read_application(conn, load_id):
    return read_rows(conn, 'administracia_src.pitay_application', 'app_id', APPLICATION, load_id)


def write_application(now):
    def write(conn, load_id, rows):
        copy_rows(conn, 'administracia_src.pitay_application', ['load_id', 'app_id', *APPLICATION],
                  ((load_id, int(k), *(v[c] for c in APPLICATION)) for k, v in rows.items()))
        for key, v in rows.items():
            app_id = int(key)
            values = tuple(dt.date.fromisoformat(v[c]) if c in ('submitted', 'deadline', 'decided') and v[c] else v[c]
                           for c in APPLICATION)
            replace(conn, 'administracia.application', {'app_id': app_id}, ['app_id'], APPLICATION, {(app_id,): values},
                    load_id, now)
    return write


def read_list(conn, load_id):
    return read_rows(conn, 'administracia_src.pitay_list_row', 'app_id', LISTED, load_id)


def write_list(now):
    def write(conn, load_id, rows):
        copy_rows(conn, 'administracia_src.pitay_list_row', ['load_id', 'app_id', *LISTED],
                  ((load_id, int(k), *(v[c] for c in LISTED)) for k, v in rows.items()))
        new = {(int(k),): tuple(dt.date.fromisoformat(v[c]) if c == 'submitted' else v[c] for c in LISTED)
               for k, v in rows.items()}
        gone = replace(conn, 'administracia.listed', {}, ['app_id'], LISTED, new, load_id, now)
        mark_gone(conn, 'administracia.listed', {}, ['app_id'], gone, now)
    return write


# ---------------------------------------------------------------- statistics and counters

def read_stats(conn, load_id):
    return {f'{i}|{k}|{s}': n for i, k, s, n in conn.execute(
        'SELECT institution, kind, status, n FROM administracia_src.pitay_stat WHERE load_id = %s', (load_id,))}


def missing_institutions(old, rows):
    """hold_when of the statistics: held when over 5% of the institutions are gone (a count falling to zero is normal)."""
    before, after = {k.split('|')[0] for k in old}, {k.split('|')[0] for k in rows}
    missing = len(before - after)
    return missing if missing > 0.05 * len(before) else 0


def write_stats(now):
    def write(conn, load_id, rows):
        split = [(*k.rsplit('|', 2), n) for k, n in rows.items()]
        copy_rows(conn, 'administracia_src.pitay_stat', ['load_id', 'institution', 'kind', 'status', 'n'],
                  ((load_id, *row) for row in split))
        replace(conn, 'administracia.stat', {}, ['institution', 'kind', 'status'], ['n'],
                {(i, k, s): (n,) for i, k, s, n in split}, load_id, now)
    return write


def read_counter(conn, load_id):
    row = conn.execute(f'SELECT {", ".join(COUNTER)} FROM administracia_src.pitay_counter WHERE load_id = %s',
                       (load_id,)).fetchone()
    return dict(zip(COUNTER, row))


def write_counter(now):
    def write(conn, load_id, rows):
        values = [rows[c] for c in COUNTER]
        copy_rows(conn, 'administracia_src.pitay_counter', ['load_id', *COUNTER], [(load_id, *values)])
        conn.execute('''INSERT INTO administracia.counter (read_on, filed, users, subjects, overdue, load_id)
            VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (read_on) DO UPDATE SET filed=EXCLUDED.filed, users=EXCLUDED.users,
              subjects=EXCLUDED.subjects, overdue=EXCLUDED.overdue, load_id=EXCLUDED.load_id''', (now.date(), *values, load_id))
    return write


# ---------------------------------------------------------------- the register

def read_category(conn, load_id):
    return {k: {c: (str(v) if c.startswith(('staff', 'vacant')) and v is not None else v) for c, v in row.items()}
            for k, row in read_rows(conn, 'administracia_src.iisda_structure', 'row_key', STRUCTURE, load_id).items()}


def write_category(category, now):
    def write(conn, load_id, rows):
        copy_rows(conn, 'administracia_src.iisda_structure', ['load_id', 'category', 'row_key', *STRUCTURE],
                  ((load_id, category, k, *(v[c] for c in STRUCTURE)) for k, v in rows.items()))
        new = {(k,): tuple(_amount(v[c]) if c.startswith(('staff', 'vacant')) else v[c] for c in STRUCTURE)
               for k, v in rows.items()}
        gone = replace(conn, 'administracia.structure', {'category': category}, ['row_key'], STRUCTURE, new, load_id, now)
        mark_gone(conn, 'administracia.structure', {'category': category}, ['row_key'], gone, now)
    return write


def _amount(v):
    from decimal import Decimal
    return None if v is None else Decimal(v)


# ---------------------------------------------------------------- complaints

def read_month(conn, load_id):
    columns = ('number', 'filed', 'applicant', 'body_category', 'body', 'right_area', 'complaint', 'state')
    return {k: dict(zip(COMPLAINT, v.values())) for k, v in
            read_rows(conn, 'administracia_src.ombudsman_row', 'row_key', columns, load_id).items()}


def write_month(month, now):
    def write(conn, load_id, rows):
        columns = ['number', 'filed', 'applicant', 'body_category', 'body', 'right_area', 'complaint', 'state']
        copy_rows(conn, 'administracia_src.ombudsman_row', ['load_id', 'row_key', *columns],
                  ((load_id, k, *(v[c] for c in COMPLAINT)) for k, v in rows.items()))
        new = {(k,): tuple(dt.date.fromisoformat(v[c]) if c == 'filed' else v[c] for c in COMPLAINT) for k, v in rows.items()}
        replace(conn, 'administracia.complaint', {'month': month}, ['row_key'], columns, new, load_id, now)
    return write
