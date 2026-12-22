"""What the pages read: the serving layer only (pub_trud.* and pub.*). One request is one snapshot, so every query of
a request sees the same publication. A missing number stays None: "няма данни" is never 0."""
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


def places(c):
    """The oblasts with their NUTS codes and the names of the regions."""
    obl = rows(c, '''SELECT o.oblast_code, o.label_bg, o.nuts3_code, n3.parent_code AS nuts2, n2.parent_code AS nuts1
        FROM pub.oblast o JOIN pub.nuts n3 ON n3.nuts_code = o.nuts3_code
        JOIN pub.nuts n2 ON n2.nuts_code = n3.parent_code ORDER BY o.label_bg''')
    regions = dict(c.execute('SELECT nuts_code, label_bg FROM pub.nuts WHERE level IN (1, 2)'))
    return obl, regions


def months(c):
    """The months with data, newest first."""
    return [m for (m,) in c.execute('SELECT DISTINCT month FROM pub_trud.unemployment ORDER BY month DESC')]


def month_rows(c, month):
    return rows(c, '''SELECT u.*, o.label_bg FROM pub_trud.unemployment u LEFT JOIN pub.oblast o USING (oblast_code)
        WHERE u.month = %s ORDER BY u.oblast_code IS NOT NULL, o.label_bg''', (month,))


def history(c, place):
    return rows(c, 'SELECT * FROM pub_trud.unemployment WHERE place = %s ORDER BY month', (place,))


def noi_years(c, dataset):
    return [y for (y,) in c.execute('SELECT DISTINCT year FROM pub_trud.noi WHERE dataset = %s ORDER BY year DESC', (dataset,))]


def noi(c, dataset=None, year=None, oblast=None, total=False):
    return rows(c, '''SELECT dataset, tp_no, year, tp_name, oblast_code, value, excludes_foreign FROM pub_trud.noi
        WHERE (%(d)s::text IS NULL OR dataset = %(d)s) AND (%(y)s::int IS NULL OR year = %(y)s)
          AND (%(o)s::text IS NULL OR oblast_code = %(o)s) AND (NOT %(t)s OR tp_no = 0)
        ORDER BY dataset, year, tp_no = 0 DESC, tp_no''', dict(d=dataset, y=year, o=oblast, t=total))


def wage_years(c):
    return [y for (y,) in c.execute('SELECT DISTINCT year FROM pub_trud.wage ORDER BY year DESC')]


def wages(c, year=None, oblast=None, level=None):
    return rows(c, '''SELECT w.level, w.name, w.year, w.nuts2_code, w.oblast_code, w.wage_eur, o.label_bg
        FROM pub_trud.wage w LEFT JOIN pub.oblast o USING (oblast_code)
        WHERE (%(y)s::int IS NULL OR w.year = %(y)s) AND (%(o)s::text IS NULL OR w.oblast_code = %(o)s)
          AND (%(l)s::text IS NULL OR w.level = %(l)s)
        ORDER BY w.year, w.wage_eur DESC NULLS LAST, w.name''', dict(y=year, o=oblast, l=level))


def source_state(c):
    return rows(c, 'SELECT source, last_read, last_ok, status, error, rows FROM pub_trud.source_state ORDER BY source')


def source_problems(c):
    return rows(c, 'SELECT source, ref, status, error, last_read FROM pub_trud.source_problem ORDER BY source, ref')


def fresh(c):
    row = c.execute('SELECT max(last_ok) FROM pub_trud.source_state').fetchone()
    return row[0] if row else None
