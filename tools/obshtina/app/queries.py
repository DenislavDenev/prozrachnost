"""What the pages read: the serving layer only (pub_obshtina.* and pub.*). One request is one snapshot: every query of
a request sees the same publication."""
import contextlib

import psycopg

from ingest.config import DSN

POPULATION = 'pop_current'   # the only denominator of „на човек“: Население, with its date


@contextlib.contextmanager
def snapshot():
    """A read-only connection whose every statement sees the database as of its first one."""
    with psycopg.connect(DSN) as c:
        c.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        c.read_only = True
        yield c


def version(c):
    return c.execute('SELECT publication_id, published_at FROM pub.publication ORDER BY publication_id DESC LIMIT 1').fetchone()


def rows(c, sql, params=()):
    with c.cursor(row_factory=psycopg.rows.dict_row) as cur:
        return cur.execute(sql, params).fetchall()


def reference(c):
    """{ЕИК: the municipality with its oblast, region and macro-region}, ordered by name, and the names of the regions."""
    ref = {r['eik']: r for r in rows(c, '''SELECT m.eik, m.municipality_code AS code, m.name_bg AS name, m.oblast_code,
            o.label_bg AS oblast, o.nuts3_code AS nuts3, n3.parent_code AS nuts2, n2.parent_code AS nuts1
        FROM pub.municipality m JOIN pub.oblast o USING (oblast_code) JOIN pub.nuts n3 ON n3.nuts_code = o.nuts3_code
        JOIN pub.nuts n2 ON n2.nuts_code = n3.parent_code WHERE NOT m.is_gone ORDER BY m.name_bg, m.municipality_code''')}
    regions = dict(c.execute('SELECT nuts_code, label_bg FROM pub.nuts WHERE level IN (1, 2)'))
    return ref, regions


def of_municipality(c, code, indicator=None):
    """The points of one municipality, the newest period first."""
    return rows(c, '''SELECT * FROM pub_obshtina.point WHERE municipality_code = %s AND (%s::text IS NULL OR indicator = %s)
        ORDER BY indicator, period_end DESC, bucket DESC, value DESC NULLS LAST, sub''', (code, indicator, indicator))


def buckets(c, indicator):
    """The periods of an indicator, newest first: (bucket, period_start, period_end)."""
    return c.execute('''SELECT bucket, min(period_start), max(period_end) FROM pub_obshtina.point WHERE indicator = %s
        GROUP BY bucket ORDER BY max(period_end) DESC, bucket DESC''', (indicator,)).fetchall()


def of_period(c, indicator, bucket):
    """{municipality code: point} of one period of an indicator that has one value for a municipality."""
    return {r['municipality_code']: r for r in rows(
        c, "SELECT * FROM pub_obshtina.point WHERE indicator = %s AND bucket = %s AND sub = ''", (indicator, bucket))}


def population(c, day):
    """(date, {municipality code: residents}) of the newest table of ГРАО not after `day` and at most 400 days older,
    or (None, {}). Numbers of periods further apart are not divided by each other."""
    found = c.execute('''SELECT bucket, period_end FROM pub_obshtina.point WHERE indicator = %s AND period_end <= %s
        AND period_end >= %s::date - 400 ORDER BY period_end DESC LIMIT 1''', (POPULATION, day, day)).fetchone()
    if not found:
        return None, {}
    return found[1], {code: p['value'] for code, p in of_period(c, POPULATION, found[0]).items()}


def source_state(c):
    return {r['indicator']: r for r in rows(c, 'SELECT * FROM pub_obshtina.source_state')}
