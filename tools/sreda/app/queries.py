"""What the pages read: the serving layer only (pub_sreda.* and pub.*). One request is one snapshot, so every query of
a request sees the same publication.

A missing number stays None: "няма данни" is never 0. A zero is written only where the source says zero (a month
without fires, a bulletin without exceedances)."""
import contextlib
import datetime as dt

import psycopg

from ingest.config import DSN

# days without an exceedance are in the bulletins; days without a bulletin are not zero
AIR_POLLUTANTS = ('PM10', 'SO2', 'NO2', 'CO', 'O3')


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
    """The oblasts with their region and macro-region codes, and the names of those."""
    obl = rows(c, '''SELECT o.oblast_code, o.label_bg, o.nuts3_code, n3.parent_code AS nuts2, n2.parent_code AS nuts1
        FROM pub.oblast o JOIN pub.nuts n3 ON n3.nuts_code = o.nuts3_code
        JOIN pub.nuts n2 ON n2.nuts_code = n3.parent_code ORDER BY o.label_bg''')
    regions = dict(c.execute('SELECT nuts_code, label_bg FROM pub.nuts WHERE level IN (1, 2)'))
    return obl, regions


def municipality_names(c):
    return {code: (name, obl) for code, name, obl in
            c.execute('SELECT municipality_code, name_bg, oblast_code FROM pub.municipality')}


# ---------------------------------------------------------------- earthquakes

def quakes(c, oblast=None, min_mag=None, days=None):
    """The events the source still lists or once listed and aged out (not the ones it took back), newest first. `days`
    counts back from the newest event kept, which is as fresh as the archive."""
    return rows(c, '''WITH q AS (SELECT q.*, m.name_bg AS municipality, m.oblast_code, o.label_bg AS oblast
            FROM pub_sreda.quake q LEFT JOIN pub.municipality m USING (municipality_code)
            LEFT JOIN pub.oblast o ON o.oblast_code = m.oblast_code WHERE q.gone_at IS NULL)
        SELECT event_id, occurred_at, lat, lon, depth_km, mag, region, municipality_code, municipality, oblast_code, oblast,
               map_x, map_y FROM q
        WHERE (%(oblast)s::text IS NULL OR oblast_code = %(oblast)s) AND (%(mag)s::numeric IS NULL OR mag >= %(mag)s)
          AND (%(days)s::int IS NULL OR occurred_at > (SELECT max(occurred_at) FROM q) - make_interval(days => %(days)s))
        ORDER BY occurred_at DESC, event_id DESC''', dict(oblast=oblast, mag=min_mag, days=days))


def quake_days(c, oblast=None, min_mag=None):
    """(day in Bulgaria, number of events) for every day from the first event kept; a day without events is 0."""
    return c.execute('''WITH q AS (SELECT (q.occurred_at AT TIME ZONE 'Europe/Sofia')::date AS day, q.mag, m.oblast_code
            FROM pub_sreda.quake q LEFT JOIN pub.municipality m USING (municipality_code) WHERE q.gone_at IS NULL)
        SELECT d::date, count(q.day) FROM generate_series((SELECT min(day) FROM q), (SELECT max(day) FROM q), '1 day') d
        LEFT JOIN q ON q.day = d::date AND (%(oblast)s::text IS NULL OR q.oblast_code = %(oblast)s)
          AND (%(mag)s::numeric IS NULL OR q.mag >= %(mag)s)
        GROUP BY 1 ORDER BY 1''', dict(oblast=oblast, mag=min_mag)).fetchall()


# ---------------------------------------------------------------- fires

def fire_years(c, oblast=None):
    """(year, fires, area, crown, months read) for every year; the oblast's numbers when given."""
    table, where = ('pub_sreda.fire_oblast', 'WHERE oblast_code = %(o)s') if oblast else ('pub_sreda.fire_month', '')
    return rows(c, f'''SELECT extract(year FROM month)::int AS year, sum(fires)::int AS fires, sum(area_dka) AS area,
          sum(crown_dka) AS crown, count(*)::int AS months, max(month) AS last_month
        FROM {table} {where} GROUP BY 1 ORDER BY 1''', dict(o=oblast))


def fire_months(c, year=None, oblast=None):
    table, where = ('pub_sreda.fire_oblast', 'oblast_code = %(o)s') if oblast else ('pub_sreda.fire_month', 'TRUE')
    return rows(c, f'''SELECT month, fires, area_dka AS area, crown_dka AS crown FROM {table}
        WHERE {where} AND (%(y)s::int IS NULL OR extract(year FROM month) = %(y)s) ORDER BY month''',
                dict(o=oblast, y=year))


def fire_by_oblast(c, year):
    """{oblast_code: (fires, area, crown)} of a year, only the oblasts ИАГ lists."""
    return {r[0]: r[1:] for r in c.execute('''SELECT oblast_code, sum(fires)::int, sum(area_dka), sum(crown_dka)
        FROM pub_sreda.fire_oblast WHERE extract(year FROM month) = %s GROUP BY 1''', (year,))}


def fire_breakdown(c, year):
    out = {}
    for section, category, value in c.execute('''SELECT section, category, sum(value) FROM pub_sreda.fire_breakdown
            WHERE extract(year FROM month) = %s GROUP BY 1, 2 ORDER BY 1, 3 DESC, 2''', (year,)):
        out.setdefault(section, []).append((category, value))
    return out


# ---------------------------------------------------------------- gamma

def gamma_latest(c):
    """The newest reading of every station, with its network."""
    return rows(c, '''SELECT DISTINCT ON (network, station) network, station, value_usvh, note, measured_at, measured_on
        FROM pub_sreda.gamma ORDER BY network, station, measured_on DESC''')


def gamma_series(c, network, stations):
    return rows(c, '''SELECT measured_on, station, value_usvh, note FROM pub_sreda.gamma
        WHERE network = %s AND station = ANY(%s) ORDER BY measured_on, station''', (network, list(stations)))


def gamma_history(c, network=None):
    return rows(c, '''SELECT measured_on, network, station, value_usvh, note FROM pub_sreda.gamma
        WHERE %(n)s::text IS NULL OR network = %(n)s ORDER BY measured_on DESC, network, station''', dict(n=network))


# ---------------------------------------------------------------- air

def air_latest_day(c):
    row = c.execute('SELECT day, exceedances FROM pub_sreda.air_day ORDER BY day DESC LIMIT 1').fetchone()
    return row


def air_exceedances(c, station=None, days=None, pollutant=None):
    return rows(c, '''SELECT day, station, pollutant, averaging, ratio, threshold, unit FROM pub_sreda.air_exceedance
        WHERE (%(s)s::text IS NULL OR station = %(s)s) AND (%(p)s::text IS NULL OR pollutant = %(p)s)
          AND (%(d)s::int IS NULL OR day > (SELECT max(day) FROM pub_sreda.air_day) - %(d)s)
        ORDER BY day DESC, ratio DESC, station''', dict(s=station, d=days, p=pollutant))


def air_months(c, station=None):
    """(month, {pollutant: exceedances}, bulletins): the exceedances of each month with at least one bulletin."""
    days = c.execute('''SELECT date_trunc('month', day)::date, count(*) FROM pub_sreda.air_day GROUP BY 1 ORDER BY 1''').fetchall()
    found = {}
    for month, pollutant, n in c.execute('''SELECT date_trunc('month', day)::date, pollutant, count(*)
            FROM pub_sreda.air_exceedance WHERE %(s)s::text IS NULL OR station = %(s)s GROUP BY 1, 2''', dict(s=station)):
        found.setdefault(month, {})[pollutant] = n
    return [(m, found.get(m, {}), n) for m, n in days]


def air_station_days(c, days=365):
    """The stations with exceedances in the last `days` days of bulletins: days with one, by pollutant."""
    return rows(c, '''SELECT station, pollutant, count(DISTINCT day)::int AS days, max(ratio) AS worst, max(day) AS last
        FROM pub_sreda.air_exceedance WHERE day > (SELECT max(day) FROM pub_sreda.air_day) - %s
        GROUP BY 1, 2 ORDER BY 3 DESC, 1, 2''', (days,))


def air_periods(c):
    return [(r[0], r[1]) for r in c.execute('SELECT DISTINCT period_from, period_to FROM pub_sreda.air_stat ORDER BY 1 DESC')]


def air_pollutants(c, period_from):
    return c.execute('''SELECT DISTINCT pollutant, averaging FROM pub_sreda.air_stat WHERE period_from = %s
        ORDER BY 1, 2''', (period_from,)).fetchall()


def air_stats(c, period_from=None, pollutant=None, averaging=None, station=None):
    return rows(c, '''SELECT period_from, period_to, pollutant, averaging, unit, station, metric, threshold, value, dataset_uri
        FROM pub_sreda.air_stat WHERE (%(f)s::date IS NULL OR period_from = %(f)s)
          AND (%(p)s::text IS NULL OR pollutant = %(p)s) AND (%(a)s::text IS NULL OR averaging = %(a)s)
          AND (%(s)s::text IS NULL OR station = %(s)s)
        ORDER BY period_from DESC, pollutant, averaging, station, metric''',
                dict(f=period_from, p=pollutant, a=averaging, s=station))


def air_stations(c):
    return [r[0] for r in c.execute('''SELECT station FROM pub_sreda.air_exceedance UNION
        SELECT station FROM pub_sreda.air_stat ORDER BY 1''')]


# ---------------------------------------------------------------- sources

def source_state(c):
    return rows(c, 'SELECT source, last_read, last_ok, status, error, rows FROM pub_sreda.source_state ORDER BY source')


def source_problems(c):
    return rows(c, 'SELECT source, ref, status, error, last_read FROM pub_sreda.source_problem ORDER BY source, ref')


def fresh(c):
    row = c.execute('SELECT max(last_ok) FROM pub_sreda.source_state').fetchone()
    return row[0] if row else None
