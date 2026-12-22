"""Reading the static timetable (GTFS) of Sofia. The headers are the ones the source has: an unknown or missing column
stops the read, so a change of format is seen at once. Times are seconds from the start of the service day and may pass
24:00."""
import array
import csv
import datetime as dt
import hashlib
import io
import re
import zipfile
from zoneinfo import ZoneInfo

from .pipeline import ShapeError

SOFIA = ZoneInfo('Europe/Sofia')
HEADERS = {
    'routes.txt': 'route_id,agency_id,route_short_name,route_long_name,route_desc,route_type,route_url,route_color,'
                  'route_text_color,route_sort_order,continuous_pickup,continuous_drop_off',
    'stops.txt': 'stop_id,stop_code,stop_name,stop_desc,stop_lat,stop_lon,location_type,parent_station,stop_timezone,level_id',
    'trips.txt': 'trip_id,route_id,service_id,trip_headsign,trip_short_name,direction_id,block_id,shape_id,wheelchair_accessible,'
                 'bikes_allowed',
    'stop_times.txt': 'trip_id,arrival_time,departure_time,stop_id,stop_sequence,stop_headsign,pickup_type,drop_off_type,'
                      'shape_dist_traveled,continuous_pickup,continuous_drop_off,timepoint',
    'calendar_dates.txt': 'service_id,date,exception_type',
    'feed_info.txt': 'feed_publisher_name,feed_publisher_url,feed_lang,default_lang,feed_start_date,feed_end_date,'
                     'feed_version,feed_contact_email,feed_contact_url',
}
TIME = re.compile(r'^(\d{1,2}):([0-5]\d):([0-5]\d)$')


def seconds(text):
    m = TIME.match(text)
    if not m or int(m[1]) > 47:
        raise ShapeError(f'неочакван час в разписанието: {text!r}')
    return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])


def day_start(day):
    """The instant a GTFS service day counts from: noon minus 12 hours, local time, so a change of the clock does not
    move the times of the day."""
    noon = dt.datetime(day.year, day.month, day.day, 12, tzinfo=SOFIA)
    return noon.astimezone(dt.timezone.utc) - dt.timedelta(hours=12)


def date(text):
    try:
        return dt.datetime.strptime(text, '%Y%m%d').date()
    except ValueError:
        raise ShapeError(f'неочаквана дата: {text!r}') from None


def _rows(z, name):
    try:
        f = z.open(name)
    except KeyError:
        raise ShapeError(f'в разписанието няма {name}') from None
    with f:
        reader = csv.reader(io.TextIOWrapper(f, 'utf-8-sig', newline=''))
        try:
            header = next(reader, [])
            expected = HEADERS[name].split(',')
            if header != expected:
                raise ShapeError(f'{name}: колоните са {",".join(header)}')
            for line, row in enumerate(reader, 2):
                if len(row) != len(expected):
                    raise ShapeError(f'{name}, ред {line}: {len(row)} полета вместо {len(expected)}')
                yield row
        except (csv.Error, UnicodeDecodeError, zipfile.BadZipFile) as e:
            raise ShapeError(f'{name} не се чете: {e}') from None


def parse(path_or_bytes, days):
    """{'version', 'routes': {id: row}, 'stops': {id: row}, 'trips': {day: {trip_id: (route, direction, start, stops,
    offsets)}}} for the service days asked for. Every reference inside the feed is checked."""
    source = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, bytes) else path_or_bytes
    try:
        z = zipfile.ZipFile(source)
    except zipfile.BadZipFile:
        raise ShapeError('разписанието не е ZIP') from None
    with z:
        info = list(_rows(z, 'feed_info.txt'))
        if len(info) != 1:
            raise ShapeError('feed_info.txt трябва да има един ред')
        version = dict(zip(HEADERS['feed_info.txt'].split(','), info[0]))

        routes = {}
        for r in _rows(z, 'routes.txt'):
            route_id, _, short, long_name, _, kind, _, color, *_ = r
            if not route_id or route_id in routes or not kind.isdigit() or not short:
                raise ShapeError(f'routes.txt: неочакван ред {route_id!r}')
            routes[route_id] = {'short_name': short, 'long_name': long_name, 'route_type': int(kind), 'color': color}

        stops = {}
        for r in _rows(z, 'stops.txt'):
            stop_id, code, name, _, lat, lon, location_type, *_ = r
            if not stop_id or stop_id in stops:
                raise ShapeError(f'stops.txt: неочакван ред {stop_id!r}')
            try:
                la, lo = float(lat), float(lon)
            except ValueError:
                raise ShapeError(f'stops.txt: спирка {stop_id} няма координати') from None
            if not (41 < la < 44.5 and 22 < lo < 29):
                raise ShapeError(f'stops.txt: спирка {stop_id} е извън България ({lat}, {lon})')
            stops[stop_id] = {'code': code, 'name': name, 'lat': round(la, 6), 'lon': round(lo, 6)}

        wanted = {d.strftime('%Y%m%d'): d for d in days}
        services = {}
        for service_id, day, kind in _rows(z, 'calendar_dates.txt'):
            if kind not in ('1', '2'):
                raise ShapeError(f'calendar_dates.txt: непознат exception_type {kind!r}')
            date(day)
            if kind == '1' and day in wanted:
                services.setdefault(service_id, []).append(wanted[day])

        trips, ids = {}, set()
        for r in _rows(z, 'trips.txt'):
            trip_id, route_id, service_id, _, _, direction, *_ = r
            if trip_id in ids:
                raise ShapeError(f'trips.txt: повторен курс {trip_id}')
            ids.add(trip_id)
            if route_id not in routes:
                raise ShapeError(f'trips.txt: курс {trip_id} е по несъществуваща линия {route_id}')
            if direction not in ('', '0', '1'):
                raise ShapeError(f'trips.txt: неочаквана посока {direction!r}')
            if service_id in services:
                trips[trip_id] = (route_id, int(direction) if direction else None, service_id)

        stop_ids = {s: s for s in stops}   # one object for each stop, not one per row
        times = {}
        for r in _rows(z, 'stop_times.txt'):
            trip_id, arrival, departure, stop_id, sequence = r[:5]
            if stop_id not in stop_ids:
                raise ShapeError(f'stop_times.txt: спирка {stop_id} липсва в stops.txt')
            if trip_id not in ids:
                raise ShapeError(f'stop_times.txt: курс {trip_id} липсва в trips.txt')
            if trip_id not in trips:
                continue
            at = seconds(arrival)
            seconds(departure)
            seq, sid, at_ = times.get(trip_id) or times.setdefault(trip_id, (array.array('i'), [], array.array('i')))
            seq.append(int(sequence))
            sid.append(stop_ids[stop_id])
            at_.append(at)

    out = {d: {} for d in days}
    for trip_id, (route_id, direction, service_id) in trips.items():
        if trip_id not in times:
            raise ShapeError(f'курс {trip_id} няма спирки')
        seq, sid, at = times[trip_id]
        order = sorted(range(len(seq)), key=seq.__getitem__)
        if len({seq[i] for i in order}) != len(order):
            raise ShapeError(f'курс {trip_id}: повторен stop_sequence')
        ordered = [at[i] for i in order]
        if any(b < a for a, b in zip(ordered, ordered[1:])):
            raise ShapeError(f'курс {trip_id}: часовете не растат')
        row = (route_id, direction, ordered[0], tuple(sid[i] for i in order), tuple(t - ordered[0] for t in ordered))
        for day in services[service_id]:
            out[day][trip_id] = row
    return {'version': version, 'routes': routes, 'stops': stops, 'trips': out}


def pattern_key(stops, offsets):
    """The same stops at the same minutes after the start are one pattern, whatever the trip."""
    return hashlib.sha1(';'.join(f'{s}:{o}' for s, o in zip(stops, offsets)).encode()).hexdigest()
