"""What the pages read: the serving layer only (pub_pravosadie.* and pub.*). One request is one snapshot, so every
query of a request sees the same publication. A missing number stays None: "няма данни" is never 0."""
import contextlib

import psycopg

from ingest.config import DSN

SHARE = 'CASE WHEN finished > 0 THEN within_3m / finished END'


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


def oblasts(c):
    return rows(c, 'SELECT oblast_code, label_bg FROM pub.oblast ORDER BY label_bg')


def years(c):
    """The years with a workload table, newest first."""
    return [y for (y,) in c.execute('SELECT DISTINCT year FROM pub_pravosadie.court_year ORDER BY year DESC')]


def courts(c, year, kinds=None, oblast=None):
    """The courts of one year with their figures; the share finished within three months is None without both."""
    return rows(c, f'''SELECT ct.court_code, ct.kind, ct.title, ct.oblast_code, o.label_bg AS oblast, y.*,
          {SHARE} AS share_3m
        FROM pub_pravosadie.court_year y JOIN pub_pravosadie.court ct USING (court_code)
        JOIN pub.oblast o ON o.oblast_code = ct.oblast_code
        WHERE y.year = %(year)s AND (%(kinds)s::text[] IS NULL OR ct.kind = ANY(%(kinds)s))
          AND (%(oblast)s::text IS NULL OR ct.oblast_code = %(oblast)s)
        ORDER BY ct.title''', dict(year=year, kinds=list(kinds) if kinds else None, oblast=oblast))


def court(c, code):
    found = rows(c, '''SELECT ct.court_code, ct.kind, ct.title, ct.oblast_code, o.label_bg AS oblast
        FROM pub_pravosadie.court ct JOIN pub.oblast o ON o.oblast_code = ct.oblast_code WHERE ct.court_code = %s''',
                 (code,))
    return found[0] if found else None


def court_years(c, code):
    return rows(c, f'SELECT *, {SHARE} AS share_3m FROM pub_pravosadie.court_year WHERE court_code = %s ORDER BY year',
                (code,))


def court_movement(c, code):
    return rows(c, f'''SELECT *, {SHARE} AS share_3m FROM pub_pravosadie.movement WHERE court_code = %s
        ORDER BY year, category''', (code,))


def national(c):
    """{(group, indicator, year): row} of the comparative tables."""
    return {(r['grp'], r['indicator'], r['year']): r for r in rows(c, 'SELECT * FROM pub_pravosadie.national')}


def prosecution(c, report):
    return rows(c, '''SELECT indicator, year, value, share, footnote, mismatch, revised, report_year, n
        FROM pub_pravosadie.prosecution WHERE report = %s ORDER BY report_year DESC, n, indicator, year''', (report,))


def files(c):
    return rows(c, 'SELECT year, table_no, url, title, kind, error FROM pub_pravosadie.file ORDER BY year DESC, table_no')


def source_state(c):
    return rows(c, 'SELECT source, last_read, last_ok, status, error FROM pub_pravosadie.source_state ORDER BY source')


def source_problems(c):
    return rows(c, 'SELECT source, ref, status, error, last_read FROM pub_pravosadie.source_problem ORDER BY source, ref')


def fresh(c):
    row = c.execute('SELECT max(last_ok) FROM pub_pravosadie.source_state').fetchone()
    return row[0] if row else None
