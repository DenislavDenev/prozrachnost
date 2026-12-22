"""What the pages read: the serving layer only (pub_zdrave.* and pub.*). One request is one snapshot, so every query of
a request sees the same publication. A missing number stays None: "няма данни" is never 0."""
import contextlib

import psycopg

from ingest.config import DSN

CATEGORIES = ('care', 'drugs', 'devices')


@contextlib.contextmanager
def snapshot():
    with psycopg.connect(DSN) as c:
        c.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        c.read_only = True
        yield c


def version(c):
    return c.execute("""SELECT publication_id, published_at FROM pub.publication
        ORDER BY publication_id DESC LIMIT 1""").fetchone()


def rows(c, sql, params=()):
    cur = c.execute(sql, params)
    names = [d.name for d in cur.description]
    return [dict(zip(names, r)) for r in cur]


def places(c):
    """The oblasts with their region and macro-region codes, and the names of those."""
    obl = rows(c, '''SELECT o.oblast_code, o.label_bg, o.nuts3_code, n3.parent_code AS nuts2, n2.parent_code AS nuts1
        FROM pub.oblast o JOIN pub.nuts n3 ON n3.nuts_code = o.nuts3_code
        JOIN pub.nuts n2 ON n2.nuts_code = n3.parent_code ORDER BY o.label_bg''')
    regions = dict(c.execute('SELECT nuts_code, label_bg FROM pub.nuts WHERE level IN (1, 2)'))
    return obl, regions


def latest(c):
    """The newest report of every category."""
    found = rows(c, '''SELECT DISTINCT ON (category) category, year, as_of, total_eur, hospitals, url
        FROM pub_zdrave.report ORDER BY category, as_of DESC''')
    return {r['category']: r for r in found}


def years(c, category=None):
    return [r[0] for r in c.execute('''SELECT DISTINCT year FROM pub_zdrave.year_total
        WHERE %(k)s::text IS NULL OR category = %(k)s ORDER BY 1 DESC''', dict(k=category))]


def reports(c):
    return rows(c, '''SELECT category, as_of, total_eur, month_eur, hospitals, currency, url, notes
        FROM pub_zdrave.report ORDER BY as_of DESC, category''')


def hospitals(c, year, category=None, oblast=None):
    """One row for a hospital: what it was paid in the year, and in the same months of the year before when that is
    known for every part of it."""
    return rows(c, '''SELECT y.reg_no, h.name, h.numbered, y.oblast_code, o.label_bg AS oblast,
          sum(y.amount_eur) AS amount, max(y.as_of) AS as_of,
          CASE WHEN bool_and(y.previous_eur IS NOT NULL) THEN sum(y.previous_eur) END AS previous,
          sum(y.amount_eur) FILTER (WHERE y.category = 'care') AS care,
          sum(y.amount_eur) FILTER (WHERE y.category = 'drugs') AS drugs,
          sum(y.amount_eur) FILTER (WHERE y.category = 'devices') AS devices
        FROM pub_zdrave.year_total y JOIN pub_zdrave.hospital h USING (reg_no)
        JOIN pub.oblast o ON o.oblast_code = y.oblast_code
        WHERE y.year = %(y)s AND (%(k)s::text IS NULL OR y.category = %(k)s)
          AND (%(o)s::text IS NULL OR y.oblast_code = %(o)s)
        GROUP BY y.reg_no, h.name, h.numbered, y.oblast_code, o.label_bg
        ORDER BY amount DESC, h.name, y.reg_no''', dict(y=year, k=category, o=oblast))


def hospital(c, reg_no):
    found = rows(c, '''SELECT h.reg_no, h.name, h.numbered, h.oblast_code, o.label_bg AS oblast, h.first_year, h.last_year
        FROM pub_zdrave.hospital h JOIN pub.oblast o USING (oblast_code) WHERE h.reg_no = %s''', (reg_no,))
    return found[0] if found else None


def hospital_years(c, reg_no):
    return rows(c, '''SELECT year, category, amount_eur, amount_original, currency, previous_eur, as_of
        FROM pub_zdrave.year_total WHERE reg_no = %s ORDER BY year DESC, category''', (reg_no,))


def months(c, reg_no=None):
    """(month, category, amount) summed over the hospitals, or of one."""
    return c.execute('''SELECT month, category, sum(amount_eur) FROM pub_zdrave.month
        WHERE %(r)s::text IS NULL OR reg_no = %(r)s GROUP BY 1, 2 ORDER BY 1, 2''', dict(r=reg_no)).fetchall()


def corrections(c, reg_no=None):
    return rows(c, '''SELECT x.category, x.month, x.reg_no, h.name, x.difference_eur
        FROM pub_zdrave.correction x JOIN pub_zdrave.hospital h USING (reg_no)
        WHERE %(r)s::text IS NULL OR x.reg_no = %(r)s ORDER BY x.month DESC, abs(x.difference_eur) DESC, h.name''',
                dict(r=reg_no))


def sebra_months(c):
    return c.execute('''SELECT date_trunc('month', day)::date, code, sum(amount_eur), sum(count)::int
        FROM pub_zdrave.sebra GROUP BY 1, 2 ORDER BY 1, 2''').fetchall()


def sebra_codes(c):
    """{code: its newest description}."""
    return dict(c.execute('SELECT DISTINCT ON (code) code, description FROM pub_zdrave.sebra ORDER BY code, day DESC'))


def sebra_days(c, year=None):
    return rows(c, '''SELECT day, code, description, count, amount_eur FROM pub_zdrave.sebra
        WHERE %(y)s::int IS NULL OR extract(year FROM day) = %(y)s ORDER BY day DESC, code''', dict(y=year))


def pls_files(c):
    return rows(c, '''SELECT f.effective, f.url, f.products, f.previous,
          count(*) FILTER (WHERE x.change = 'added') AS added, count(*) FILTER (WHERE x.change = 'removed') AS removed
        FROM pub_zdrave.pls_file f LEFT JOIN pub_zdrave.pls_change x USING (effective)
        GROUP BY f.effective, f.url, f.products, f.previous ORDER BY f.effective DESC''')


def pls_changes(c, effective=None):
    return rows(c, '''SELECT effective, change, atc, inn, product, form, strength, unit, pack, holder
        FROM pub_zdrave.pls_change WHERE %(e)s::date IS NULL OR effective = %(e)s
        ORDER BY effective DESC, change, inn, product, strength, pack''', dict(e=effective))


def source_state(c):
    return rows(c, 'SELECT source, last_read, last_ok, status, error, rows FROM pub_zdrave.source_state ORDER BY source')


def source_problems(c):
    return rows(c, 'SELECT source, ref, status, error, last_read FROM pub_zdrave.source_problem ORDER BY source, ref')


def fresh(c):
    row = c.execute('SELECT max(last_ok) FROM pub_zdrave.source_state').fetchone()
    return row[0] if row else None
