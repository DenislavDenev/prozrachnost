"""What the pages read: the serving layer only (pub_administracia.* and pub.*). One request is one snapshot, so every
query of a request sees the same publication.

A missing number stays None: "няма данни" is never 0."""
import contextlib

import psycopg

from ingest.config import DSN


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
    row = c.execute('SELECT max(last_ok) FROM pub_administracia.source_state').fetchone()
    return row[0] if row else None


# ---------------------------------------------------------------- requests under ЗДОИ

def counter(c):
    found = rows(c, 'SELECT read_on, filed, users, subjects, overdue FROM pub_administracia.counter ORDER BY read_on DESC LIMIT 1')
    return found[0] if found else None


def institutions(c, q=None):
    """Every institution with the platform's own counts and, from the applications read, how the deadlines were kept."""
    return rows(c, '''WITH r AS (SELECT institution, count(*) FILTER (WHERE detailed) AS read,
              count(*) FILTER (WHERE outcome = 'on_time') AS on_time, count(*) FILTER (WHERE outcome = 'late') AS late,
              count(*) FILTER (WHERE outcome = 'overdue') AS overdue,
              avg(decided - submitted) FILTER (WHERE decided IS NOT NULL AND decided >= submitted) AS days
            FROM pub_administracia.request GROUP BY institution)
        SELECT i.*, r.read, r.on_time, r.late, r.overdue, r.days
        FROM pub_administracia.institution i LEFT JOIN r USING (institution)
        WHERE %(q)s::text IS NULL OR i.institution ILIKE '%%' || %(q)s || '%%'
        ORDER BY i.total DESC NULLS LAST, i.institution''', {'q': q})


def institution(c, name):
    found = rows(c, 'SELECT * FROM pub_administracia.institution WHERE institution = %s', (name,))
    return found[0] if found else None


def timeliness(c, name=None):
    row = c.execute('''SELECT count(*) AS total, count(*) FILTER (WHERE detailed) AS read,
          count(*) FILTER (WHERE outcome = 'on_time') AS on_time, count(*) FILTER (WHERE outcome = 'late') AS late,
          count(*) FILTER (WHERE outcome = 'overdue') AS overdue,
          avg(decided - submitted) FILTER (WHERE decided IS NOT NULL AND decided >= submitted) AS days
        FROM pub_administracia.request WHERE %(n)s::text IS NULL OR institution = %(n)s''', {'n': name}).fetchone()
    return dict(zip(('total', 'read', 'on_time', 'late', 'overdue', 'days'), row))


def by_month(c, name=None):
    """Applications by the month filed. A day in the future (a mistake of the source) is in no month."""
    return rows(c, '''SELECT to_char(submitted, 'YYYY-MM') AS month, count(*) AS n FROM pub_administracia.request
        WHERE (%(n)s::text IS NULL OR institution = %(n)s)
          AND submitted <= (SELECT COALESCE(max(read_on), current_date) FROM pub_administracia.counter)
        GROUP BY 1 ORDER BY 1''', {'n': name})


def requests(c, name, limit=None):
    return rows(c, '''SELECT app_id, kind, status, submitted, deadline, decided, outcome, reason, extended, documents
        FROM pub_administracia.request WHERE institution = %s ORDER BY submitted DESC, app_id DESC LIMIT %s''', (name, limit))


# ---------------------------------------------------------------- the register

def structures(c, category=None, district=None, municipality=None):
    return rows(c, '''SELECT s.*, m.name_bg AS municipality_name FROM pub_administracia.structure s
        LEFT JOIN pub.municipality m USING (municipality_code)
        WHERE (%(k)s::text IS NULL OR s.category = %(k)s) AND (%(o)s::text IS NULL OR s.district = %(o)s)
          AND (%(m)s::text IS NULL OR s.municipality_code = %(m)s)
        ORDER BY s.staff_total DESC NULLS LAST, s.name''', {'k': category, 'o': district, 'm': municipality})


def categories(c):
    return rows(c, '''SELECT category, count(*) AS structures, sum(staff_total) AS staff, sum(vacant_total) AS vacant,
          count(staff_total) AS with_staff, max(read_on) AS read_on
        FROM pub_administracia.structure GROUP BY category''')


def districts(c):
    return [d for (d,) in c.execute('''SELECT DISTINCT district FROM pub_administracia.structure
        WHERE district IS NOT NULL ORDER BY district''')]


def district_municipalities(c, district=None):
    return c.execute('''SELECT DISTINCT m.municipality_code, m.name_bg FROM pub_administracia.structure s
        JOIN pub.municipality m USING (municipality_code) WHERE %(o)s::text IS NULL OR s.district = %(o)s
        ORDER BY m.name_bg''', {'o': district}).fetchall()


def places(c):
    """Every municipality with its outline and oblast, the staff of its administration and the requests to it."""
    return rows(c, '''WITH s AS (SELECT municipality_code, sum(staff_total) AS staff, sum(vacant_total) AS vacant
              FROM pub_administracia.structure WHERE municipality_code IS NOT NULL GROUP BY municipality_code),
            i AS (SELECT municipality_code, sum(total) AS total, sum(no_decision) AS no_decision
              FROM pub_administracia.institution WHERE municipality_code IS NOT NULL GROUP BY municipality_code)
        SELECT m.municipality_code, m.name_bg, m.drawn_as_eik, o.oblast_code, o.label_bg AS oblast, o.nuts3_code,
               s.staff, s.vacant, i.total, i.no_decision
        FROM pub.municipality m JOIN pub.oblast o ON o.oblast_code = m.oblast_code
        LEFT JOIN s USING (municipality_code) LEFT JOIN i USING (municipality_code)
        WHERE NOT m.is_gone
        ORDER BY m.name_bg''')


# ---------------------------------------------------------------- the Ombudsman

def complaint_years(c):
    return rows(c, 'SELECT year, sum(n) AS n FROM pub_administracia.complaint GROUP BY year ORDER BY year')


def complaints(c, by, year=None):
    """Counts by one column of the register; an empty value is what the register leaves empty."""
    assert by in ('body_category', 'body', 'right_area', 'state', 'applicant')
    return rows(c, f'''SELECT {by} AS key, sum(n) AS n FROM pub_administracia.complaint
        WHERE %(y)s::int IS NULL OR year = %(y)s GROUP BY 1 ORDER BY 2 DESC, 1''', {'y': year})


def complaint_table(c, year=None):
    return rows(c, '''SELECT year, applicant, body_category, body, right_area, state, n FROM pub_administracia.complaint
        WHERE %(y)s::int IS NULL OR year = %(y)s ORDER BY year DESC, n DESC, right_area''', {'y': year})


# ---------------------------------------------------------------- sources

def source_states(c):
    return rows(c, 'SELECT * FROM pub_administracia.source_state ORDER BY source')


def source_problems(c):
    return rows(c, 'SELECT * FROM pub_administracia.source_problem ORDER BY last_read DESC LIMIT 500')
