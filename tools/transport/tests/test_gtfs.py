"""The timetable parser on a cut of the real GTFS of Sofia read on 22.12.2026 (tests/fixtures/gtfs/static.zip: three lines,
13 trips, their stops). The values were checked against the same files of the full feed."""
import datetime as dt
import io
import zipfile

import pytest

from ingest import gtfs
from ingest.pipeline import ShapeError

from tests.helpers import DAY, FIX, changed

TRIP = 'A34-A4476-4-11-23500438211'


def feed(data=None):
    return gtfs.parse(data or (FIX / 'gtfs' / 'static.zip').read_bytes(), [DAY])


def test_the_real_feed():
    f = feed()
    assert (len(f['routes']), len(f['stops']), len(f['trips'][DAY])) == (3, 129, 13)
    assert f['version']['feed_start_date'] == '20261222'
    route, direction, start, stops, offsets = f['trips'][DAY][TRIP]
    assert route == 'A34' and len(stops) == 41 == len(offsets) and offsets[0] == 0
    at = dict(zip(stops, offsets))
    assert [start + at[s] for s in ('A0795', 'A1387', 'A2534')] == [21 * 3600 + 33 * 60, 21 * 3600 + 35 * 60, 21 * 3600 + 36 * 60]
    assert 42 < f['stops']['A0795']['lat'] < 43


def test_times_pass_midnight():
    assert gtfs.seconds('25:10:00') == 90600 and gtfs.seconds('30:01:00') == 108060
    for bad in ('9:5:00', '48:00:00', '', '10:61:00'):
        with pytest.raises(ShapeError):
            gtfs.seconds(bad)


def test_the_service_day_keeps_its_times_across_a_change_of_the_clock():
    # 25.10.2026 the clock goes back and 28.03.2027 forward: 08:00 of the timetable is 08:00 on the clock either day
    for day, utc in ((dt.date(2026, 10, 25), 6), (dt.date(2027, 3, 28), 5)):
        at = gtfs.day_start(day) + dt.timedelta(hours=8)
        assert at == dt.datetime(day.year, day.month, day.day, utc, tzinfo=dt.timezone.utc)


@pytest.mark.parametrize('name,old,new', [
    ('stops.txt', 'level_id', 'level_id,new_column'),          # a column we do not know
    ('routes.txt', 'route_sort_order,', ''),                   # one that is gone
    ('trips.txt', 'A34-A4476-4-11-23500438211,A34,', 'A34-A4476-4-11-23500438211,A999,'),
    ('stop_times.txt', ',A0795,', ',A9999999,'),
    ('stop_times.txt', '21:35:00,21:35:00', '21:31:00,21:31:00'),   # times that go back
    ('calendar_dates.txt', ',1\n', ',7\n'),
])
def test_a_changed_shape_stops_the_read(name, old, new):
    with pytest.raises(ShapeError):
        feed(changed(name, old, new))


def test_what_is_not_a_timetable_is_refused():
    whole = (FIX / 'gtfs' / 'static.zip').read_bytes()
    for data in (b'<html>error</html>', whole[: len(whole) // 2]):
        with pytest.raises(ShapeError):
            feed(data)
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('readme.txt', 'x')
    with pytest.raises(ShapeError):
        feed(out.getvalue())


def test_the_same_stops_at_the_same_minutes_are_one_pattern():
    assert gtfs.pattern_key(('A', 'B'), (0, 60)) == gtfs.pattern_key(('A', 'B'), (0, 60))
    assert gtfs.pattern_key(('A', 'B'), (0, 60)) != gtfs.pattern_key(('A', 'B'), (0, 120))
