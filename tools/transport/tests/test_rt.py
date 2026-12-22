"""The realtime feed and the tracker on two real answers, 143 seconds apart (tests/fixtures/rt), matched with the real
timetable. The expected delays are the difference between the predicted time in the first answer and the minute of the
timetable, worked out by hand: 1797967980 is 22.12.2026 21:33:00 in Sofia."""
import pytest
from google.transit import gtfs_realtime_pb2

from ingest import gtfs, rt
from ingest.pipeline import ShapeError

from tests.helpers import DAY, FIRST_AT, FIX, SECOND_AT, planned, rt_bytes

TRIP = 'A34-A4476-4-11-23500438211'


def tracker(only=None):
    plans = planned(gtfs.parse((FIX / 'gtfs' / 'static.zip').read_bytes(), [DAY]))
    return rt.Tracker(lambda ids: {i: plans[i] for i in ids if i in plans and (only is None or i in only)})


def read(t, name, at):
    ts, updates = rt.parse(rt_bytes(name), at)
    return t.update(ts, updates)


def test_the_real_answer():
    ts, updates = rt.parse(rt_bytes('first'), FIRST_AT)
    assert ts == FIRST_AT and len(updates) == 7
    u = {x.trip_id: x for x in updates}[TRIP]
    assert u.route_id == 'A34' and not u.cancelled and u.stops[0] == ('A0795', 1797968103)


@pytest.mark.parametrize('data', [b'', b'<html>502</html>', b'\x0a\x02'])
def test_what_is_not_a_feed_is_refused(data):
    with pytest.raises(ShapeError):
        rt.parse(data, FIRST_AT)


def test_an_old_feed_is_not_a_reading():
    with pytest.raises(ShapeError):
        rt.parse(rt_bytes('first'), FIRST_AT + rt.STALE_FEED + 1)


def test_a_passed_stop_keeps_its_last_prediction():
    t = tracker()
    assert read(t, 'first', FIRST_AT) == (7, 0)
    assert not t.trips[TRIP].delays                       # nothing is observed before a stop is passed
    read(t, 'second', SECOND_AT)
    observed = {trip: delays for _, trip, delays, _ in t.take(SECOND_AT)}
    stops = t.trips[TRIP].stops
    assert {stops[i]: d for i, d in observed[TRIP].items()} == {'A0795': 123}
    early = observed['A34-A4477-6-14-23500438211']
    names = t.trips['A34-A4477-6-14-23500438211'].stops
    assert {names[i]: d for i, d in early.items()} == {'A2531': -35, 'A0897': -35}
    # a trip that left the feed: the stops whose time had come are kept
    gone = observed['A105-A4086-4-21-14079846631']
    assert len(gone) == 2


def test_a_prediction_that_leaves_before_its_time_is_not_an_observation():
    t = tracker()
    ts, updates = rt.parse(rt_bytes('first'), FIRST_AT)
    t.update(ts, updates)
    t.update(ts + 1, [])                                  # everything leaves the feed one second later
    observed = {trip: delays for _, trip, delays, _ in t.take(ts + 1)}
    stops = t.trips[TRIP].stops
    # A1387 was predicted 176 s ahead, A2534 231 s: neither was passed
    assert {stops[i] for i in observed[TRIP]} == {'A0795'}


def test_a_trip_outside_the_timetable_is_counted_not_guessed():
    t = tracker(only={TRIP})
    assert read(t, 'first', FIRST_AT) == (1, 6)
    assert list(t.trips) == [TRIP]


def test_the_service_day_is_the_one_whose_timetable_fits():
    plans = planned(gtfs.parse((FIX / 'gtfs' / 'static.zip').read_bytes(), [DAY]))
    day, start, stops, offsets = plans[TRIP][0]
    yesterday = (day.fromordinal(day.toordinal() - 1), start, stops, offsets)
    t = rt.Tracker(lambda ids: {TRIP: [yesterday, (day, start, stops, offsets)]})
    read(t, 'first', FIRST_AT)
    assert t.trips[TRIP].day == DAY


def test_a_cancelled_trip_is_marked():
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(rt_bytes('first'))
    feed.entity[0].trip_update.trip.schedule_relationship = gtfs_realtime_pb2.TripDescriptor.CANCELED
    cancelled = feed.entity[0].trip_update.trip.trip_id
    t = tracker()
    t.update(*rt.parse(feed.SerializeToString(), FIRST_AT))
    assert [trip for _, trip, _, c in t.take(FIRST_AT) if c] == [cancelled]
