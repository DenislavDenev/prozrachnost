"""What the pages read: the serving layer only (pub_deklaracii.* and pub.*). One request is one snapshot, so every query
of a request sees the same publication. A missing value stays None: "няма данни" is never 0.

Entries are lines of the yearly lists. A name is never used to join lines into a person."""
import contextlib

import psycopg

from ingest.config import DSN

LIMIT = 300


@contextlib.contextmanager
def snapshot():
    with psycopg.connect(DSN) as c:
        c.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        c.read_only = True
        yield c


def version(c):
    return c.execute('SELECT publication_id, published_at FROM pub.publication ORDER BY publication_id DESC LIMIT 1').fetchone()


def rows(c, sql, params=()):
    cur = c.execute(sql, params)
    names = [d.name for d in cur.description]
    return [dict(zip(names, r)) for r in cur]


def fresh(c):
    return c.execute('SELECT max(last_ok) FROM pub_deklaracii.source_state').fetchone()[0]


def year_stats(c):
    return rows(c, 'SELECT * FROM pub_deklaracii.year_stat ORDER BY year DESC')


def categories(c, year):
    return rows(c, 'SELECT * FROM pub_deklaracii.category_stat WHERE year = %s ORDER BY category', (year,))


def like(text):
    return '%' + text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


def entries(c, year, category=None, q=None, limit=LIMIT):
    """The lines of one list, and how many match before the limit."""
    where = 'year = %(year)s'
    if category:
        where += ' AND category = %(category)s'
    if q:
        where += ' AND (declarant ILIKE %(q)s OR institution ILIKE %(q)s OR position ILIKE %(q)s)'
    params = dict(year=year, category=category, q=like(q) if q else None, limit=limit)
    total = c.execute(f'SELECT count(*) FROM pub_deklaracii.entry WHERE {where}', params).fetchone()[0]
    found = rows(c, f'''SELECT category, institution, declarant, position, xml_file, listed, read, failed
        FROM pub_deklaracii.entry WHERE {where} ORDER BY category, institution, declarant, entry_id
        LIMIT %(limit)s''', params)
    return found, total


def category_entries(c, year, category):
    """Each line of a category with what its declaration holds, as counts of rows. Not a ranking."""
    return rows(c, '''WITH n AS (
          SELECT i.xml_file, count(*) FILTER (WHERE i.section = 'property') AS property,
                 count(*) FILTER (WHERE i.section = 'vehicle') AS vehicle, count(*) FILTER (WHERE i.section = 'debt') AS debt,
                 count(*) FILTER (WHERE i.section IN ('share', 'company', 'manager', 'sole_trader')) AS company
          FROM pub_deklaracii.item i
          WHERE i.year = %(year)s AND i.xml_file IN (SELECT xml_file FROM pub_deklaracii.entry
                WHERE year = %(year)s AND category = %(category)s AND xml_file IS NOT NULL)
          GROUP BY i.xml_file)
        SELECT e.institution, e.declarant, e.position, e.xml_file, e.read, n.property, n.vehicle, n.debt, n.company
        FROM pub_deklaracii.entry e LEFT JOIN n USING (xml_file)
        WHERE e.year = %(year)s AND e.category = %(category)s ORDER BY e.institution, e.declarant, e.entry_id''',
                dict(year=year, category=category))


def file_entries(c, year, xml_file):
    return rows(c, '''SELECT category, institution, declarant, position, read, failed FROM pub_deklaracii.entry
        WHERE year = %s AND xml_file = %s ORDER BY category, institution''', (year, xml_file))


def declaration(c, year, xml_file):
    found = rows(c, 'SELECT * FROM pub_deklaracii.declaration WHERE year = %s AND xml_file = %s', (year, xml_file))
    return found[0] if found else None


def tables(c, year, xml_file):
    """The tables in the order of the form, each with its rows."""
    found = rows(c, '''SELECT table_num, section, description, declared, disabled FROM pub_deklaracii.tbl
        WHERE year = %s AND xml_file = %s''', (year, xml_file))
    found.sort(key=lambda t: tuple(int(x) for x in t['table_num'].split('.')))
    items = rows(c, 'SELECT * FROM pub_deklaracii.item WHERE year = %s AND xml_file = %s ORDER BY table_num, row_no',
                 (year, xml_file))
    for t in found:
        t['rows'] = [i for i in items if i['table_num'] == t['table_num']]
    return found


def companies(c, year, q=None, limit=LIMIT):
    """Declared stakes and roles in companies written with a legal form."""
    params = dict(year=year, q=like(q) if q else None, limit=limit)
    where = '''i.year = %(year)s AND i.company_name IS NOT NULL
        AND i.section IN ('share', 'share_transfer', 'company', 'manager', 'sole_trader')'''
    if q:
        where += ' AND i.company_name ILIKE %(q)s'
    total = c.execute(f'SELECT count(*) FROM pub_deklaracii.item i WHERE {where}', params).fetchone()[0]
    found = rows(c, f'''SELECT i.company_name, i.declared_eik, i.section, i.share, i.role, i.belongs_to, i.xml_file,
               d.declarant, d.position, d.work
        FROM pub_deklaracii.item i JOIN pub_deklaracii.declaration d USING (year, xml_file)
        WHERE {where} ORDER BY i.company_name, d.declarant, i.xml_file, i.table_num, i.row_no LIMIT %(limit)s''', params)
    return found, total


def source_state(c):
    return rows(c, 'SELECT * FROM pub_deklaracii.source_state ORDER BY source')


def source_problems(c, limit=LIMIT):
    total = c.execute('SELECT count(*) FROM pub_deklaracii.source_problem').fetchone()[0]
    return rows(c, 'SELECT * FROM pub_deklaracii.source_problem ORDER BY last_read DESC, ref LIMIT %s', (limit,)), total
