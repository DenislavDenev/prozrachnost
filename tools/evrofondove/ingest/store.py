"""Writing one read of a programme: into the landing zone, then into the clean tables, in the transaction of
pipeline.load().

A correction never overwrites: the old row gets superseded_at and the new one is added. A record that left the source
gets gone_at."""
import re

# (table, key columns, value columns): the same names in evrofondove_src and in evrofondove
TABLES = (
    ('project', ['project_id'], ['beneficiary_entity_id', 'fund', 'start_date', 'end_date', 'decision_date', 'total_eur',
                                 'own_eur', 'paid_parts', 'months', 'name', 'description', 'status', 'places',
                                 'partner_ids']),
    ('contract', ['contract_id', 'occurrence'], ['project_id', 'entity_id', 'signed_on', 'start_date', 'end_date',
                                                 'amount_eur', 'description', 'sub_ids']),
    ('entity', ['entity_id'], ['kind', 'eik', 'name', 'city', 'municipality', 'district']),
)
# the keys of the parsed rows, in the order of the value columns
FIELDS = {
    'project': ['beneficiary', 'fund', 'start', 'end', 'decision', 'total', 'own', 'paid', 'months', 'name',
                'description', 'status', 'places', 'partners'],
    'contract': ['project', 'entity', 'signed', 'start', 'end', 'amount', 'description', 'subs'],
    'entity': ['kind', 'eik', 'name', 'city', 'municipality', 'district'],
}
NUMERIC = {'total', 'own', 'amount'}


def _values(rows):
    """{table: [(key values..., field values...)]} from the parsed rows."""
    out = {'project': [], 'contract': [], 'entity': []}
    for key, row in rows.items():
        if key == '#':
            continue
        prefix, ident = key.split(':', 1)
        table = {'p': 'project', 'c': 'contract', 'e': 'entity'}[prefix]
        if table == 'contract':
            number, occurrence = ident.rsplit('#', 1)
            head = (number, int(occurrence))
        else:
            head = (ident,)
        out[table].append((*head, *(row[f] for f in FIELDS[table])))
    return out


def _plain(value):
    """A value read back from the database in the form the parser gives."""
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if hasattr(value, 'isoformat'):
        return value.isoformat()
    if value is None or isinstance(value, (str, int)):
        return value
    return str(value)   # Decimal with two places


def read(conn, load_id):
    """The rows of an accepted load, keyed as the parser keys them."""
    rows, numbers = {}, {}
    for table, keys, values in TABLES:
        with conn.cursor(name=f'pz_{table}') as cur:
            cur.execute(f'SELECT {", ".join(keys + values)} FROM evrofondove_src.{table} WHERE load_id = %s', (load_id,))
            n = 0
            for record in cur:
                n += 1
                data = {f: _plain(v) for f, v in zip(FIELDS[table], record[len(keys):])}
                if table == 'contract':
                    rows[f'c:{record[0]}#{record[1]}'] = data
                else:
                    rows[f'{table[0]}:{record[0]}'] = data
        numbers[table] = n
    rows['#'] = {'projects': numbers['project'], 'contracts': numbers['contract'], 'entities': numbers['entity']}
    return rows


def merge(conn, table, keys, values, programme_id, load_id, now):
    """The current rows of one programme become the rows of the load."""
    same_key = ' AND '.join(f's.{k} = c.{k}' for k in keys)
    args = {'p': programme_id, 'l': load_id, 'now': now}
    mine = 'c.programme_id = %(p)s AND c.superseded_at IS NULL'
    landed = f'SELECT 1 FROM evrofondove_src.{table} s WHERE s.load_id = %(l)s AND {same_key}'
    changed = (f'ROW({", ".join("s." + v for v in values)}) IS DISTINCT FROM ROW({", ".join("c." + v for v in values)})')
    conn.execute(f'UPDATE evrofondove.{table} c SET superseded_at = %(now)s WHERE {mine} AND EXISTS ({landed} AND {changed})', args)
    conn.execute(f'UPDATE evrofondove.{table} c SET gone_at = %(now)s WHERE {mine} AND c.gone_at IS NULL AND NOT EXISTS ({landed})', args)
    conn.execute(f'UPDATE evrofondove.{table} c SET gone_at = NULL WHERE {mine} AND c.gone_at IS NOT NULL AND EXISTS ({landed})', args)
    columns = ', '.join(keys + values)
    conn.execute(f'''INSERT INTO evrofondove.{table} (programme_id, {columns}, load_id, first_seen_at)
        SELECT %(p)s, {", ".join("s." + c for c in keys + values)}, s.load_id, %(now)s FROM evrofondove_src.{table} s
        WHERE s.load_id = %(l)s AND NOT EXISTS (SELECT 1 FROM evrofondove.{table} c WHERE {mine} AND {same_key})''', args)


# ---------------------------------------------------------------- places

MACRO = {'северна и югоизточна българия', 'югозападна и южно-централна българия'}


def _norm(name):
    return re.sub(r'\s+', ' ', re.sub(r'\s*\(BG[0-9]*\)$', '', name)).strip().lower()


def places_index(conn):
    """{oblast name: oblast code}, {(oblast code, municipality name): municipality code}."""
    oblasts = {}
    for code, name, label in conn.execute('SELECT oblast_code, name_bg, label_bg FROM core.oblast'):
        oblasts[_norm(name)] = oblasts[_norm(label)] = code
    # ИСУН writes the two oblasts of Sofia its own way
    oblasts.update({'софия-град': 'SOF', 'софия-област': 'SFO'})
    municipalities = {(oblast, _norm(name)): code for code, oblast, name in conn.execute(
        'SELECT municipality_code, oblast_code, name_bg FROM core.municipality')}
    return oblasts, municipalities


def place(text, oblasts, municipalities):
    """(level, oblast code, municipality code) of one place of execution. ИСУН writes a path:
    България, макрорайон, район, област, община, населено място; with or without NUTS codes."""
    parts = [p.strip() for p in text.split(', ')]
    if _norm(parts[0]) == 'територията на ес' or (parts[0] != 'България' and len(parts) == 1):
        return 'outside', None, None
    if parts[0] != 'България':
        return 'other', None, None
    if len(parts) == 1:
        return 'country', None, None
    if _norm(parts[1]) not in MACRO:
        return 'other', None, None
    if len(parts) == 2:
        return 'macroregion', None, None
    if len(parts) == 3:
        return 'region', None, None
    oblast = oblasts.get(_norm(parts[3]))
    if oblast is None:
        return 'other', None, None
    if len(parts) == 4:
        return 'oblast', oblast, None
    code = municipalities.get((oblast, _norm(parts[4])))
    return ('municipality', oblast, code) if code else ('other', oblast, None)


def rebuild_places(conn, programme_id, rows):
    oblasts, municipalities = places_index(conn)
    conn.execute('DELETE FROM evrofondove.project_place WHERE programme_id = %s', (programme_id,))
    with conn.cursor().copy('''COPY evrofondove.project_place (programme_id, project_id, n, place, level, oblast_code,
            municipality_code) FROM STDIN''') as copy:
        for key, row in rows.items():
            if key.startswith('p:'):
                for n, text in enumerate(row['places'], 1):
                    copy.write_row((programme_id, key[2:], n, text, *place(text, oblasts, municipalities)))


# ----------------------------------------------------------------

def write(programme_id, ref, now):
    def inner(conn, load_id, rows):
        for table, keys, values in TABLES:   # the landing zone keeps the latest accepted read of a programme
            conn.execute(f'''DELETE FROM evrofondove_src.{table} WHERE load_id IN (SELECT load_id FROM ops.load
                WHERE tool = 'evrofondove' AND source = 'isun' AND ref = %s AND load_id <> %s)''', (ref, load_id))
        for table, records in _values(rows).items():
            keys, values = next((k, v) for t, k, v in TABLES if t == table)
            with conn.cursor().copy(f'COPY evrofondove_src.{table} (load_id, {", ".join(keys + values)}) FROM STDIN') as copy:
                for record in records:
                    copy.write_row((load_id, *record))
        for table, keys, values in TABLES:
            conn.execute(f'ANALYZE evrofondove_src.{table}')
            merge(conn, table, keys, values, programme_id, load_id, now)
        rebuild_places(conn, programme_id, rows)
    return inner


def programmes(conn, listed, now):
    """The programmes of criteria; one that left the list gets gone_at."""
    for p in listed:
        conn.execute('''INSERT INTO evrofondove.programme (programme_id, name, period_id, period_name)
            VALUES (%s,%s,%s,%s) ON CONFLICT (programme_id) DO UPDATE SET name = EXCLUDED.name,
              period_id = EXCLUDED.period_id, period_name = EXCLUDED.period_name, gone_at = NULL''',
                     (p['id'], p['name'], p['period_id'], p['period_name']))
    conn.execute('UPDATE evrofondove.programme SET gone_at = %s WHERE gone_at IS NULL AND NOT programme_id = ANY(%s)',
                 (now, [p['id'] for p in listed]))


def accepted(conn, programme_id, source, now, diff=(0, 0, 0)):
    """A read of the programme was taken in (or found unchanged): when, and the source's own totals for it."""
    projects, total, paid = source or (None, None, None)
    conn.execute('''UPDATE evrofondove.programme SET read_at = %s, source_projects = %s, source_total_eur = %s,
        source_paid_eur = %s, diff_projects = %s, diff_total_eur = %s, diff_paid_eur = %s WHERE programme_id = %s''',
                 (now, projects, total, paid, *diff, programme_id))
