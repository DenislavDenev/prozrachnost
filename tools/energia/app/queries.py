"""What the pages read: the serving layer only (pub_energia.* and pub.*). One request is one snapshot, so every query of
a request sees the same publication.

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
    return c.execute('SELECT max(last_ok) FROM pub_energia.source_state').fetchone()[0]


def fuels(c):
    return rows(c, 'SELECT fuel, name_bg, renewable, generation FROM pub_energia.fuel ORDER BY ord')


def gen_days(c):
    """The days with production, newest first."""
    return [d for (d,) in c.execute('SELECT DISTINCT day FROM pub_energia.gen_day ORDER BY day DESC')]


def latest_full_day(c):
    """The newest day with a value for every hour of the nuclear plant, which the source always gives."""
    return c.execute("SELECT max(day) FROM pub_energia.gen_day WHERE fuel = 'nuclear' AND hours = expected").fetchone()[0]


def gen_hours(c, day):
    return rows(c, 'SELECT hour, at, fuel, mw FROM pub_energia.gen_hour WHERE day = %s ORDER BY hour', (day,))


def load_hours(c, day):
    return rows(c, 'SELECT hour, at, mw, suspect, forecast_mw FROM pub_energia.load_hour WHERE day = %s ORDER BY hour', (day,))


PERIODS = {'dni': 'day', 'meseci': 'month', 'godini': 'year'}


def production(c, by, month=None):
    """{period start: {'fuels': {fuel: MWh}, 'days': n, 'partial': days with a missing hour}}, oldest first. `month`
    (first day) limits the days to one month."""
    out = {}
    for period, fuel, mwh, days, partial in c.execute('''SELECT date_trunc(%(by)s, day)::date, fuel, sum(mwh),
              count(*), count(*) FILTER (WHERE hours < expected AND NOT (fuel = 'battery' AND hours = 0))
            FROM pub_energia.gen_day
            WHERE %(month)s::date IS NULL OR date_trunc('month', day) = %(month)s::date
            GROUP BY 1, 2 ORDER BY 1''', {'by': PERIODS[by], 'month': month}):
        p = out.setdefault(period, {'fuels': {}, 'days': 0, 'partial': 0})
        p['fuels'][fuel] = mwh
        p['days'], p['partial'] = max(p['days'], days), max(p['partial'], partial)
    return out


def load_days(c):
    """Every day from the first to the last one kept, so a day that was not read shows as a day without data."""
    return rows(c, '''SELECT d::date AS day, l.expected, l.hours, l.mwh, l.forecast_mwh
        FROM (SELECT min(day) a, max(day) b FROM pub_energia.load_day) r
        CROSS JOIN generate_series(r.a, r.b, interval '1 day') d
        LEFT JOIN pub_energia.load_day l ON l.day = d::date ORDER BY 1''')


def gas(c):
    return rows(c, 'SELECT month, eur_mwh, bgn_mwh, decision FROM pub_energia.gas_price ORDER BY month')


def source_state(c):
    return {r['source']: r for r in rows(c, 'SELECT * FROM pub_energia.source_state')}


def source_problems(c):
    return rows(c, 'SELECT * FROM pub_energia.source_problem ORDER BY last_read DESC, ref DESC LIMIT 500')
