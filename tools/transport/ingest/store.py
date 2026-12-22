"""Writing what was read: the lines and stops of the timetable, the planned trips of each service day, what the realtime
tracker observed, and the sums by day."""
import datetime as dt

from . import gtfs
from .config import DETAIL_DAYS
from .gtfs import SOFIA, day_start

ON_TIME = 180           # seconds either side of the timetable
FEWER_TRIPS = 0.5       # a timetable with less than this share of the trips planned before is not taken
MORNING, EVENING = 5, 24    # the hours of a service day in which a break in the reading marks it incomplete
ROUTE = ('short_name', 'long_name', 'route_type', 'color')
STOP = ('code', 'name', 'lat', 'lon')


def _write_dimension(table, key, columns, now):
    def write(conn, load_id, rows):
        with conn.cursor().copy(f'COPY transport_src.{table} (load_id, {key}, {", ".join(columns)}) FROM STDIN') as copy:
            for k, row in rows.items():
                copy.write_row([load_id, k, *[row[c] for c in columns]])
        sets = ', '.join(f'{c} = EXCLUDED.{c}' for c in columns)
        with conn.cursor() as cur:
            cur.executemany(f'''INSERT INTO transport.{table} ({key}, {", ".join(columns)}) VALUES (%s{", %s" * len(columns)})
                ON CONFLICT ({key}) DO UPDATE SET {sets}, gone_at = NULL''',
                            [[k, *[row[c] for c in columns]] for k, row in rows.items()])
        conn.execute(f'UPDATE transport.{table} SET gone_at = %s WHERE gone_at IS NULL AND NOT ({key} = ANY(%s))',
                     (now, list(rows)))
    return write


def write_routes(now):
    return _write_dimension('route', 'route_id', ROUTE, now)


def write_stops(now):
    return _write_dimension('stop', 'stop_id', STOP, now)


def read_routes(conn, load_id):
    return {k: dict(zip(ROUTE, v)) for k, *v in conn.execute(
        f'SELECT route_id, {", ".join(ROUTE)} FROM transport_src.route WHERE load_id = %s', (load_id,))}


def read_stops(conn, load_id):
    return {k: {'code': code, 'name': name, 'lat': float(la), 'lon': float(lo)} for k, code, name, la, lo in conn.execute(
        'SELECT stop_id, code, name, lat, lon FROM transport_src.stop WHERE load_id = %s', (load_id,))}


# ---------------------------------------------------------------- the planned trips

def plan(conn, day, trips, now):
    """The trips of one service day from the newest timetable. A trip that has started keeps the timetable it started
    with. Returns a problem text when the timetable is refused, else None."""
    planned = conn.execute('SELECT count(*) FROM transport.trip_day WHERE service_date = %s', (day,)).fetchone()[0]
    usual = planned or conn.execute('SELECT count(*) FROM transport.trip_day WHERE service_date = %s',
                                    (day - dt.timedelta(days=7),)).fetchone()[0]
    if not trips or len(trips) < usual * FEWER_TRIPS:
        return f'разписанието за {day:%d.%m.%Y} има {len(trips)} курса при {usual} обичайно: старото остава'
    keys = {t: gtfs.pattern_key(v[3], v[4]) for t, v in trips.items()}
    patterns = {keys[t]: (v[3], v[4]) for t, v in trips.items()}
    with conn.transaction():
        with conn.cursor() as cur:
            cur.executemany('''INSERT INTO transport.pattern (key, stop_ids, offsets) VALUES (%s,%s,%s)
                ON CONFLICT (key) DO NOTHING''', [(k, list(s), list(o)) for k, (s, o) in patterns.items()])
        ids = dict(conn.execute('SELECT key, pattern_id FROM transport.pattern WHERE key = ANY(%s)', (list(patterns),)))
        passed = int((now - day_start(day)).total_seconds())    # trips that started before this second are settled
        if planned:
            conn.execute('''DELETE FROM transport.trip_day WHERE service_date = %s AND start_s > %s AND NOT seen
                AND NOT cancelled''', (day, passed))
        with conn.cursor() as cur:
            cur.executemany('''INSERT INTO transport.trip_day (service_date, trip_id, route_id, direction, pattern_id, start_s)
                VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (service_date, trip_id) DO NOTHING''',
                            [(day, t, v[0], v[1], ids[keys[t]], v[2]) for t, v in trips.items()
                             if not planned or v[2] > passed])
    return None


def lookup(conn, trip_ids, today):
    out = {}
    for trip_id, day, start_s, stops, offsets in conn.execute('''SELECT t.trip_id, t.service_date, t.start_s, p.stop_ids, p.offsets
            FROM transport.trip_day t JOIN transport.pattern p USING (pattern_id)
            WHERE t.trip_id = ANY(%s) AND t.service_date BETWEEN %s AND %s''',
            (list(trip_ids), today - dt.timedelta(days=1), today + dt.timedelta(days=1))):
        out.setdefault(trip_id, []).append((day, start_s, stops, offsets))
    return out


def running_now(conn, now):
    """How many planned trips should be on the road at `now`."""
    today = now.astimezone(SOFIA).date()
    total = 0
    for day in (today - dt.timedelta(days=1), today):
        at = int((now - day_start(day)).total_seconds())
        total += conn.execute('''SELECT count(*) FROM transport.trip_day t JOIN transport.pattern p USING (pattern_id)
            WHERE t.service_date = %s AND t.start_s <= %s AND t.start_s + p.offsets[cardinality(p.offsets)] >= %s''',
                              (day, at, at)).fetchone()[0]
    return total


# ---------------------------------------------------------------- what was observed

def save_observed(conn, observed):
    """[(day, trip_id, {index: delay}, cancelled)] from Tracker.take()."""
    rows = []
    for day, trip_id, delays, cancelled in observed:
        array = [delays.get(i) for i in range(max(delays) + 1)] if delays else []
        rows.append((array, bool(delays), cancelled, day, trip_id))
    with conn.cursor() as cur:
        cur.executemany('''UPDATE transport.trip_day SET delays = transport.merge_delays(delays, %s::smallint[]),
            seen = seen OR %s, cancelled = cancelled OR %s WHERE service_date = %s AND trip_id = %s''', rows)


def save_reading(conn, w):
    conn.execute('''INSERT INTO transport.reading (from_at, first_ok_at, last_ok_at, polls_ok, polls_failed, matched, unmatched)
        VALUES (%(from_at)s, %(first_ok_at)s, %(last_ok_at)s, %(polls_ok)s, %(polls_failed)s, %(matched)s, %(unmatched)s)''', w)


def add_gap(conn, from_at, to_at):
    conn.execute('''INSERT INTO transport.gap (from_at, to_at) VALUES (%s,%s)
        ON CONFLICT (from_at) DO UPDATE SET to_at = EXCLUDED.to_at''', (from_at, to_at))


def last_ok(conn):
    return conn.execute('SELECT max(last_ok_at) FROM transport.reading').fetchone()[0]


# ---------------------------------------------------------------- the sums

PASSES = '''CREATE TEMP TABLE pz_pass ON COMMIT DROP AS
SELECT t.route_id, p.stop_ids[u.i] AS stop_id, u.d::int AS delay,
       extract(hour FROM (%(base)s::timestamptz + make_interval(secs => t.start_s + p.offsets[u.i])) AT TIME ZONE 'Europe/Sofia')::smallint AS hour
FROM transport.trip_day t JOIN transport.pattern p USING (pattern_id),
     LATERAL unnest(t.delays) WITH ORDINALITY u(d, i)
WHERE t.service_date = %(day)s AND u.d IS NOT NULL'''

# a trip can be judged only if we were reading for the whole of its timetable, and only on a line the feed reports: a line
# without one trip in the feed all day (the metro is never there) cannot be told apart from a line that did not run
TRIPS = '''CREATE TEMP TABLE pz_trip ON COMMIT DROP AS
SELECT x.route_id, x.seen, x.cancelled,
       COALESCE(x.s >= %(first)s AND x.e <= %(last)s AND bool_or(x.seen OR x.cancelled) OVER (PARTITION BY x.route_id)
                AND NOT EXISTS (SELECT 1 FROM transport.gap g WHERE g.from_at < x.e AND g.to_at > x.s), false) AS observable
FROM (SELECT t.route_id, t.seen, t.cancelled,
             %(base)s::timestamptz + make_interval(secs => t.start_s) AS s,
             %(base)s::timestamptz + make_interval(secs => t.start_s + p.offsets[cardinality(p.offsets)]) AS e
      FROM transport.trip_day t JOIN transport.pattern p USING (pattern_id) WHERE t.service_date = %(day)s) x'''

COUNTS = f'''count(*) AS passes, count(*) FILTER (WHERE abs(delay) <= {ON_TIME}) AS on_time,
  count(*) FILTER (WHERE delay < -{ON_TIME}) AS early, count(*) FILTER (WHERE delay > {ON_TIME}) AS late,
  round(percentile_cont(0.5) WITHIN GROUP (ORDER BY delay))::int AS median_s,
  round(percentile_cont(0.9) WITHIN GROUP (ORDER BY delay))::int AS p90_s'''
TRIP_COUNTS = '''count(*) AS planned, count(*) FILTER (WHERE observable) AS observable,
  count(*) FILTER (WHERE observable AND seen) AS seen, count(*) FILTER (WHERE observable AND cancelled AND NOT seen) AS cancelled'''


def gap_seconds(conn, day, first, last):
    """Seconds of the busy hours of a service day in which there was no reading."""
    base = day_start(day)
    start, end = base + dt.timedelta(hours=MORNING), base + dt.timedelta(hours=EVENING)
    missing = max((min(first, end) - start).total_seconds(), 0) + max((end - max(last, start)).total_seconds(), 0)
    for a, b in conn.execute('SELECT from_at, to_at FROM transport.gap WHERE from_at < %s AND to_at > %s', (end, start)):
        missing += max((min(b, end, last) - max(a, start, first)).total_seconds(), 0)
    return int(min(missing, (end - start).total_seconds()))


def aggregate_day(conn, day):
    """Replace the sums of one service day. Returns False when the day was never read."""
    first, last = conn.execute('SELECT min(first_ok_at), max(last_ok_at) FROM transport.reading').fetchone()
    base = day_start(day)
    if not first or last < base or first > base + dt.timedelta(hours=EVENING):
        return False
    params = {'day': day, 'base': base, 'first': first, 'last': last}
    with conn.transaction():
        conn.execute(PASSES, params)
        conn.execute(TRIPS, params)
        for table in ('day', 'route_day', 'route_hour', 'stop_day'):
            conn.execute(f'DELETE FROM transport.{table} WHERE service_date = %s', (day,))
        conn.execute(f'''INSERT INTO transport.route_day (service_date, route_id, planned, observable, seen, cancelled,
                passes, on_time, early, late, median_s, p90_s)
            SELECT %(day)s, t.route_id, planned, observable, seen, cancelled, COALESCE(passes, 0), COALESCE(on_time, 0),
                COALESCE(early, 0), COALESCE(late, 0), median_s, p90_s
            FROM (SELECT route_id, {TRIP_COUNTS} FROM pz_trip GROUP BY route_id) t
            LEFT JOIN (SELECT route_id, {COUNTS} FROM pz_pass GROUP BY route_id) p USING (route_id)''', params)
        conn.execute(f'''INSERT INTO transport.day (service_date, planned, observable, seen, cancelled, passes, on_time,
                early, late, median_s, p90_s, gap_s)
            SELECT %(day)s, t.*, p.*, %(gap)s FROM (SELECT {TRIP_COUNTS} FROM pz_trip) t, (SELECT {COUNTS} FROM pz_pass) p''',
                     dict(params, gap=gap_seconds(conn, day, first, last)))
        conn.execute(f'''INSERT INTO transport.route_hour (service_date, route_id, hour, passes, on_time, median_s)
            SELECT %(day)s, route_id, hour, count(*), count(*) FILTER (WHERE abs(delay) <= {ON_TIME}),
                round(percentile_cont(0.5) WITHIN GROUP (ORDER BY delay))::int
            FROM pz_pass GROUP BY route_id, hour''', params)
        conn.execute(f'''INSERT INTO transport.stop_day (service_date, stop_id, passes, on_time, median_s)
            SELECT %(day)s, stop_id, count(*), count(*) FILTER (WHERE abs(delay) <= {ON_TIME}),
                round(percentile_cont(0.5) WITHIN GROUP (ORDER BY delay))::int
            FROM pz_pass JOIN transport.stop s USING (stop_id) GROUP BY stop_id''', params)
        conn.execute('DROP TABLE pz_pass, pz_trip')
    return True


def aggregate(conn, today, since=None):
    """The finished service days: the two newest again, older ones only if missing. Returns the days written."""
    since = since or today - dt.timedelta(days=DETAIL_DAYS - 1)
    have = {d for (d,) in conn.execute('SELECT service_date FROM transport.day')}
    days = [d for (d,) in conn.execute('''SELECT DISTINCT service_date FROM transport.trip_day
        WHERE service_date >= %s AND service_date < %s ORDER BY 1''', (since, today))]
    return [d for d in days if (d not in have or d >= today - dt.timedelta(days=2)) and aggregate_day(conn, d)]


def retain(conn, today):
    """Drop the detail older than DETAIL_DAYS whose sums are stored. The sums are never removed."""
    old = today - dt.timedelta(days=DETAIL_DAYS)
    removed = conn.execute('''DELETE FROM transport.trip_day t WHERE t.service_date < %s
        AND EXISTS (SELECT 1 FROM transport.day d WHERE d.service_date = t.service_date)''', (old,)).rowcount
    if removed:
        conn.execute('DELETE FROM transport.pattern p WHERE NOT EXISTS (SELECT 1 FROM transport.trip_day t WHERE t.pattern_id = p.pattern_id)')
    conn.execute('DELETE FROM transport.reading WHERE from_at < %s AND from_at > (SELECT min(from_at) FROM transport.reading)',
                 (day_start(old),))
    return removed
