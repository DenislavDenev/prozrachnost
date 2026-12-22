"""The landing rows of a list or of one declaration, and the clean rows that follow from them, in one transaction
(pipeline.load calls write()). current() gives the rows of the version in force, in the shape the parsers give."""
from . import declaration as form
from .declaration import ITEM

LIST = ('main_category', 'category', 'institution', 'person_first', 'declarant', 'position', 'xml_file', 'sent',
        'title', 'listed', 'seq')
HEAD = ('form', 'export_version', 'declarant', 'work', 'position', 'entry_number', 'entry_date', 'decl_type',
        'decl_year', 'decl_date', 'reversal', 'control_hash')
TABLE = ('table_num', 'section', 'description', 'declared', 'disabled')
NUMERIC = ('area', 'built_m2', 'amount', 'equivalent', 'family_amount', 'interest_pct', 'holdings')
# the municipality_name stays in the landing row only; the clean row points to core.municipality
CLEAN_ITEM = tuple(c for c in ITEM if c != 'municipality_name')


def insert(conn, table, columns, rows):
    with conn.cursor() as cur:
        cur.executemany(f'INSERT INTO {table} ({", ".join(columns)}) VALUES ({", ".join(["%s"] * len(columns))})', rows)


def dicts(cur):
    names = [d.name for d in cur.description]
    return [dict(zip(names, r)) for r in cur]


# ---------------------------------------------------------------- lists

def write_list(year, now):
    def write(conn, load_id, rows):
        insert(conn, 'deklaracii_src.list_entry', ('load_id', 'row_key', 'year', *LIST),
               [(load_id, key, year, *(r[c] for c in LIST)) for key, r in rows.items()])
        src = 'FROM deklaracii_src.list_entry s WHERE s.load_id = %(load)s'
        same = '''e.year = %(year)s AND e.category = s.category AND e.institution = s.institution
              AND e.declarant = s.declarant AND e.position = s.position
              AND COALESCE(e.xml_file, '') = COALESCE(s.xml_file, '') AND e.seq = s.seq'''
        p = {'load': load_id, 'year': year, 'now': now}
        columns = ', '.join(LIST)
        conn.execute(f'''UPDATE deklaracii.entry e SET load_id = %(load)s, gone_at = NULL, main_category = s.main_category,
              person_first = s.person_first, sent = s.sent, title = s.title, listed = s.listed
            {src} AND {same}''', p)
        conn.execute(f'''INSERT INTO deklaracii.entry (year, {columns}, load_id, first_seen_at)
            SELECT %(year)s, {", ".join("s." + c for c in LIST)}, %(load)s, %(now)s {src}
              AND NOT EXISTS (SELECT 1 FROM deklaracii.entry e WHERE {same})''', p)
        conn.execute('UPDATE deklaracii.entry SET gone_at = %(now)s WHERE year = %(year)s AND gone_at IS NULL AND load_id <> %(load)s', p)
    return write


def read_list(conn, load_id):
    cur = conn.execute(f'SELECT row_key, {", ".join(LIST)} FROM deklaracii_src.list_entry WHERE load_id = %s', (load_id,))
    return {r.pop('row_key'): r for r in dicts(cur)}


# ---------------------------------------------------------------- one declaration

def parts(rows):
    head = rows['head']
    tables = [r for k, r in rows.items() if k.startswith('t:')]
    items = [r for k, r in rows.items() if k.startswith('r:')]
    return head, tables, items


def write_declaration(year, xml_file, now):
    def write(conn, load_id, rows):
        head, tables, items = parts(rows)
        insert(conn, 'deklaracii_src.declaration', ('load_id', 'year', 'xml_file', *HEAD),
               [(load_id, year, xml_file, *(head[c] for c in HEAD))])
        insert(conn, 'deklaracii_src.decl_table', ('load_id', *TABLE), [(load_id, *(t[c] for c in TABLE)) for t in tables])
        insert(conn, 'deklaracii_src.item', ('load_id', 'table_num', 'row_no', *ITEM),
               [(load_id, i['table_num'], i['row_no'], *(i[c] for c in ITEM)) for i in items])
        conn.execute('''UPDATE deklaracii.declaration SET superseded_at = %s
            WHERE year = %s AND xml_file = %s AND superseded_at IS NULL''', (now, year, xml_file))
        columns = [c for c in HEAD if c != 'export_version']
        declaration_id = conn.execute(f'''INSERT INTO deklaracii.declaration (year, xml_file, {", ".join(columns)}, load_id, read_at)
            VALUES (%s, %s, {", ".join(["%s"] * len(columns))}, %s, %s) RETURNING declaration_id''',
                                      (year, xml_file, *(head[c] for c in columns), load_id, now)).fetchone()[0]
        insert(conn, 'deklaracii.decl_table', ('declaration_id', *TABLE),
               [(declaration_id, *(t[c] for c in TABLE)) for t in tables])
        known = set()
        eiks = [i['declared_eik'] for i in items if i['declared_eik']]
        if eiks:
            known = {e for (e,) in conn.execute('SELECT eik FROM core.org WHERE eik = ANY(%s)', (eiks,))}
        insert(conn, 'deklaracii.item', ('declaration_id', 'table_num', 'row_no', 'company_eik', *CLEAN_ITEM),
               [(declaration_id, i['table_num'], i['row_no'], i['declared_eik'] if i['declared_eik'] in known else None,
                 *(i[c] for c in CLEAN_ITEM)) for i in items])
    return write


def read_declaration(conn, load_id):
    head = dicts(conn.execute(f'SELECT {", ".join(HEAD)} FROM deklaracii_src.declaration WHERE load_id = %s', (load_id,)))
    rows = {'head': plain(head[0])}
    for t in dicts(conn.execute(f'SELECT {", ".join(TABLE)} FROM deklaracii_src.decl_table WHERE load_id = %s', (load_id,))):
        rows[f't:{t["table_num"]}'] = t
    for i in dicts(conn.execute(f'SELECT table_num, row_no, {", ".join(ITEM)} FROM deklaracii_src.item WHERE load_id = %s',
                                (load_id,))):
        rows[f'r:{i["table_num"]}:{i["row_no"]:04d}'] = plain(i)
    return rows


def plain(row):
    """A row as the parser writes it: dates as text, numbers without the padding of the column's scale."""
    out = dict(row)
    for key, value in out.items():
        if key in ('entry_date', 'decl_date') and value is not None:
            out[key] = value.isoformat()
        elif key in NUMERIC and value is not None:
            out[key] = value.normalize()
    return out


def municipalities(conn):
    """{name_key: (code, name)}; a name two municipalities share (Бяла) resolves to none."""
    found = {}
    for code, name in conn.execute('SELECT municipality_code, name_bg FROM core.municipality'):
        key = form.municipality_key(name)
        found[key] = None if key in found else (code, name)
    return {k: v for k, v in found.items() if v}
