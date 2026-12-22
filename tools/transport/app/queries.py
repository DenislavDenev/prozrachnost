"""What the pages read: the serving layer only (pub_transport.* and pub.*). One request is one snapshot, so every query of
a request sees the same publication. A missing number stays None: "няма данни" is never 0."""
import contextlib
import datetime as dt

import psycopg

from ingest.config import DSN

# sums of days add up; the middle of several days is the middle of their daily middles, and is named so on the pages
SUMS = '''sum(passes)::int AS passes, sum(on_time)::int AS on_time,
  round(percentile_cont(0.5) WITHIN GROUP (ORDER BY median_s))::int AS median_s'''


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


def last_day(c):
    return c.execute('SELECT max(service_date) FROM pub_transport.day').fetchone()[0]


def since(c, days):
    last = last_day(c)
    return (last or dt.date.min) - dt.timedelta(days=days - 1) if last else dt.date.min


def days(c, limit=None):
    """Newest first."""
    return rows(c, 'SELECT * FROM pub_transport.day ORDER BY service_date DESC LIMIT %s', (limit,))


def routes(c, start):
    return rows(c, f'''SELECT r.route_id, r.short_name, r.long_name, r.route_type, sum(d.planned)::int AS planned,
          sum(d.observable)::int AS observable, sum(d.seen)::int AS seen, sum(d.cancelled)::int AS cancelled,
          sum(d.early)::int AS early, sum(d.late)::int AS late,
          round(percentile_cont(0.5) WITHIN GROUP (ORDER BY d.p90_s))::int AS p90_s, {SUMS}
        FROM pub_transport.route_day d JOIN pub_transport.route r USING (route_id)
        WHERE d.service_date >= %s GROUP BY r.route_id ORDER BY r.route_type, r.short_name, r.route_id''', (start,))


def route(c, route_id):
    found = rows(c, 'SELECT * FROM pub_transport.route WHERE route_id = %s', (route_id,))
    return found[0] if found else None


def route_days(c, route_id):
    return rows(c, 'SELECT * FROM pub_transport.route_day WHERE route_id = %s ORDER BY service_date DESC', (route_id,))


def route_hours(c, route_id, start):
    return rows(c, f'''SELECT hour, {SUMS} FROM pub_transport.route_hour WHERE route_id = %s AND service_date >= %s
        GROUP BY hour ORDER BY hour''', (route_id, start))


def stops(c, start):
    return rows(c, f'''SELECT s.stop_id, s.code, s.name, s.lat, s.lon, {SUMS}
        FROM pub_transport.stop_day d JOIN pub_transport.stop s USING (stop_id)
        WHERE d.service_date >= %s GROUP BY s.stop_id ORDER BY s.name, s.code''', (start,))


def stop(c, stop_id):
    found = rows(c, 'SELECT * FROM pub_transport.stop WHERE stop_id = %s', (stop_id,))
    return found[0] if found else None


def stop_days(c, stop_id):
    return rows(c, 'SELECT * FROM pub_transport.stop_day WHERE stop_id = %s ORDER BY service_date DESC', (stop_id,))


def counts(c):
    return c.execute('''SELECT (SELECT count(*) FROM pub_transport.route WHERE gone_at IS NULL),
        (SELECT count(*) FROM pub_transport.stop WHERE gone_at IS NULL)''').fetchone()


def source_state(c):
    return rows(c, 'SELECT * FROM pub_transport.source_state ORDER BY source')


def fresh(c):
    return c.execute('SELECT max(last_ok) FROM pub_transport.source_state').fetchone()[0]
