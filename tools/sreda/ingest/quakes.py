"""The earthquakes of НИГГГ-БАН (https://ndc.niggg.bas.bg/data.xml): the events of the last 30 days, one <marker> each.

The file ends with a <key> element: the time it was generated, different on every read, so it is not data.

The file is not fetched here: Наблюдател reads it every day and keeps every distinct answer (niggg/<date>.<sha12>.xml).

`time` is UTC (the page of НИГГГ says GMT; three events agree with EMSC to the second). `date` is a display text with
a broken encoding and `type` only marks the newest event on their map, so neither is read. `id` is the number of the
event and stays when a later read corrects its magnitude or place."""
import datetime as dt
import re
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation

from .pipeline import ShapeError

ATTRIBUTES = {'id', 'type', 'lat', 'lon', 'depth', 'mag', 'date', 'time', 'label', 'area', 'location'}
WINDOW_DAYS = 30


def _decimal(value, low, high, what):
    try:
        v = Decimal(value)
    except InvalidOperation:
        raise ShapeError(f'{what}: не е число: {value!r}') from None
    if not v.is_finite() or not low <= v <= high:
        raise ShapeError(f'{what} извън границите: {value}')
    return v


def parse(raw, now=None):
    """{event id: {'time', 'lat', 'lon', 'depth', 'mag', 'region'}}; the time as an ISO text in UTC."""
    head = raw[:200].lstrip().lower()
    if head.startswith((b'<!doctype', b'<html')):
        raise ShapeError('Върната е HTML страница вместо XML')
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        raise ShapeError(f'XML-ът не се чете: {e}') from None
    markers = [m for m in root if m.tag == 'marker']
    keys = [m for m in root if m.tag == 'key']
    if root.tag != 'markers' or len(markers) + len(keys) != len(root) or len(keys) > 1 or not markers:
        raise ShapeError('Не е списък със земетресения')
    out = {}
    latest = (now or dt.datetime.now(dt.timezone.utc)) + dt.timedelta(hours=1)
    for m in markers:
        a = m.attrib
        if set(a) != ATTRIBUTES:
            raise ShapeError(f'Непознати или липсващи полета: {sorted(set(a) ^ ATTRIBUTES)}')
        if not re.fullmatch(r'[1-9][0-9]{0,11}', a['id']) or a['id'] in out:
            raise ShapeError(f'Невалиден или повторен номер: {a["id"]!r}')
        try:
            when = dt.datetime.strptime(a['time'], '%Y-%m-%d %H:%M:%S').replace(tzinfo=dt.timezone.utc)
        except ValueError:
            raise ShapeError(f'Невалиден час: {a["time"]!r}') from None
        if when > latest:
            raise ShapeError(f'Земетресение в бъдещето: {a["time"]}')
        region = a['label'].strip()
        if not region:
            raise ShapeError(f'{a["id"]}: без име на район')
        out[a['id']] = {'time': when.isoformat(), 'lat': _decimal(a['lat'], -90, 90, 'Ширина'),
                        'lon': _decimal(a['lon'], -180, 180, 'Дължина'), 'depth': _decimal(a['depth'], 0, 800, 'Дълбочина'),
                        'mag': _decimal(a['mag'], -2, 10, 'Магнитуд'), 'region': region}
    return out


def recent(events, read_at):
    """The ids of the events the file of `read_at` should still hold: younger than the window, with a day to spare."""
    cutoff = (read_at - dt.timedelta(days=WINDOW_DAYS - 1)).isoformat()
    return {k for k, e in events.items() if e['time'] >= cutoff}


def hold_when(read_at):
    """An older event leaves the file when it is 30 days old: that is not a loss. A file that lost a fifth of the
    events that are still within the window (and more than five) looks cut off and waits for a second read."""
    def rule(old, new):
        should = recent(old, read_at)
        missing = len(should - new.keys())
        return missing if missing > max(5, 0.2 * len(should)) else 0
    return rule
