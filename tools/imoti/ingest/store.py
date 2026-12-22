"""Writing what the parsers return into imoti_src and imoti. A correction never overwrites a count: the old rows of
the month get superseded_at. A listing that is gone keeps its row and gets gone_at."""
from decimal import Decimal

from .bcpea import SOFIA
from .pipeline import utcnow

# ---------------------------------------------------------------- the register


def write_act_types(conn, acts):
    with conn.cursor() as cur:
        cur.executemany('''INSERT INTO imoti.act_type (act_type_id, book, act_name) VALUES (%s,%s,%s)
            ON CONFLICT (act_type_id) DO UPDATE SET book=EXCLUDED.book, act_name=EXCLUDED.act_name
            WHERE (imoti.act_type.book, imoti.act_type.act_name) IS DISTINCT FROM (EXCLUDED.book, EXCLUDED.act_name)''',
                        [(code, v[0], v[1]) for code, v in acts.items()])


def _supersede(conn, month, now):
    for table in ('month', 'act_count', 'place_count'):
        conn.execute(f'UPDATE imoti.{table} SET superseded_at = %s WHERE month = %s AND superseded_at IS NULL', (now, month))


def write_month(month, resource, now=None):
    def write(conn, load_id, rows):
        stamp = now or utcnow()
        stat = rows['stat']
        conn.execute('''INSERT INTO imoti_src.extract (load_id, month, resource_uri, documents, in_month, other_month, no_date,
              multi_municipality, no_municipality, unmatched_municipality, identical) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                     (load_id, month, resource, stat['documents'], stat['in_month'], stat['other_month'], stat['no_date'],
                      stat['multi_municipality'], stat['no_municipality'], stat['unmatched_municipality'], stat['identical']))
        counts = []
        for key, row in rows.items():
            if key == 'stat':
                continue
            parts = key.split('|')
            counts.append((load_id, parts[0], parts[1] if parts[0] == 'm' else '', parts[-2], int(parts[-1]), row['n']))
        with conn.cursor() as cur:
            cur.executemany('''INSERT INTO imoti_src.act_count (load_id, scope, municipality_code, act_type_id, kinds, n)
                VALUES (%s,%s,%s,%s,%s,%s)''', counts)
        _supersede(conn, month, stamp)
        conn.execute('''INSERT INTO imoti.month (month, resource_uri, has_data, documents, in_month, other_month, no_date,
              multi_municipality, no_municipality, identical, loaded_at) VALUES (%s,%s,true,%s,%s,%s,%s,%s,%s,%s,%s)''',
                     (month, resource, stat['documents'], stat['in_month'], stat['other_month'], stat['no_date'],
                      stat['multi_municipality'], stat['no_municipality'], stat['identical'], stamp))
        conn.execute('''INSERT INTO imoti.act_count (month, act_type_id, kinds, n)
            SELECT %s, act_type_id, kinds, n FROM imoti_src.act_count WHERE load_id = %s AND scope = 'a' ''', (month, load_id))
        conn.execute('''INSERT INTO imoti.place_count (month, municipality_code, act_type_id, kinds, n)
            SELECT %s, NULLIF(municipality_code, '-'), act_type_id, kinds, n FROM imoti_src.act_count
            WHERE load_id = %s AND scope = 'm' ''', (month, load_id))
    return write


def read_month(conn, load_id):
    """The rows of a load in the shape of register.parse()."""
    row = conn.execute('''SELECT documents, in_month, other_month, no_date, multi_municipality, no_municipality,
        unmatched_municipality, identical FROM imoti_src.extract WHERE load_id = %s''', (load_id,)).fetchone()
    stat = dict(zip(('documents', 'in_month', 'other_month', 'no_date', 'multi_municipality', 'no_municipality',
                     'unmatched_municipality', 'identical'), row))
    out = {'stat': stat}
    for scope, code, act, kinds, n in conn.execute(
            'SELECT scope, municipality_code, act_type_id, kinds, n FROM imoti_src.act_count WHERE load_id = %s', (load_id,)):
        out[f'a|{act}|{kinds}' if scope == 'a' else f'm|{code}|{act}|{kinds}'] = {'n': n}
    return out


def mark_missing(conn, month, resource, now=None):
    """A month of the catalogue for which the portal gives no documents. A month read before keeps its counts."""
    conn.execute('''INSERT INTO imoti.month (month, resource_uri, has_data, loaded_at)
        SELECT %s, %s, false, %s WHERE NOT EXISTS (SELECT 1 FROM imoti.month WHERE month = %s AND superseded_at IS NULL)''',
                 (month, resource, now or utcnow(), month))


# ---------------------------------------------------------------- the sales of the bailiffs

SALE = ('id', 'kind', 'area_m2', 'price', 'currency', 'settlement', 'court', 'term_from', 'term_to', 'announce_at',
        'published_at')


class Places:
    """The municipality of a settlement written as "с. Баня", within the oblast of the court."""

    def __init__(self, conn):
        oblasts = {name.upper(): code for code, name in conn.execute('SELECT oblast_code, name_bg FROM core.oblast')}
        oblasts.update({'СОФИЯ ГРАД': 'SOF', 'СОФИЯ ОКРЪГ': 'SFO'})
        self.courts = oblasts
        self.found = {}
        for oblast, prefix, name, code in conn.execute('''SELECT m.oblast_code, s.kind_prefix, s.name_bg, s.municipality_code
                FROM core.settlement s JOIN core.municipality m USING (municipality_code) WHERE s.gone_at IS NULL'''):
            self.found.setdefault((oblast, prefix.strip().lower(), name.lower()), set()).add(code)

    def municipality(self, court, settlement):
        if not settlement or ' ' not in settlement:
            return None
        prefix, name = settlement.split(' ', 1)
        codes = self.found.get((self.courts.get(court.upper()), prefix.lower(), name.strip().lower()), set())
        return next(iter(codes)) if len(codes) == 1 else None


def write_sales(places, now=None):
    def write(conn, load_id, rows):
        stamp = now or utcnow()
        values = [[r[c] for c in SALE] for r in rows.values()]
        with conn.cursor() as cur:
            cur.executemany(f'''INSERT INTO imoti_src.sale_row (load_id, {", ".join(SALE)})
                VALUES (%s{", %s" * len(SALE)})''', [[load_id, *v] for v in values])
            cur.executemany(f'''INSERT INTO imoti.forced_sale ({", ".join(SALE)}, municipality_code, first_seen_at, last_seen_at)
                VALUES ({", ".join(["%s"] * (len(SALE) + 3))})
                ON CONFLICT (id) DO UPDATE SET {", ".join(f"{c}=EXCLUDED.{c}" for c in SALE[1:])},
                  municipality_code=EXCLUDED.municipality_code, last_seen_at=EXCLUDED.last_seen_at, gone_at=NULL''',
                            [[*v, places.municipality(r['court'], r['settlement']), stamp, stamp]
                             for v, r in zip(values, rows.values())])
        conn.execute('UPDATE imoti.forced_sale SET gone_at = %s WHERE gone_at IS NULL AND NOT id = ANY(%s)',
                     (stamp, [r['id'] for r in rows.values()]))
    return write


def read_sales(conn, load_id):
    out = {}
    for r in conn.execute(f'SELECT {", ".join(SALE)} FROM imoti_src.sale_row WHERE load_id = %s', (load_id,)):
        row = dict(zip(SALE, r))
        for c in ('term_from', 'term_to'):
            row[c] = row[c].isoformat()
        for c in ('announce_at', 'published_at'):
            row[c] = row[c].astimezone(SOFIA).isoformat() if row[c] else None
        for c in ('area_m2', 'price'):
            row[c] = f'{row[c]:.2f}' if isinstance(row[c], Decimal) else row[c]
        out[str(row['id'])] = row
    return out
