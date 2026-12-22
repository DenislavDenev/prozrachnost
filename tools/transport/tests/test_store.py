"""The timetable into the database, what the tracker observed, the sums by day and the publication, on the real fixtures."""
import datetime as dt
import http.client

from ingest import pipeline, run, service, store

from tests.conftest import NOW
from tests.helpers import DAY, FIRST_AT, SECOND_AT, changed, rt_bytes

TRIP = 'A34-A4476-4-11-23500438211'
EVENING = dt.datetime(2026, 12, 22, 19, 34, 27, tzinfo=dt.timezone.utc)   # the first realtime answer
NEXT_DAY = dt.date(2026, 12, 23)


def static_step(conn, archive, now=NOW):
    with pipeline.run(conn, 'transport', 'static') as r:
        return run.read_static(conn, r, root=archive.root, now=now)


def planned_step(conn, archive, now=NOW):
    """The cut timetable has no trip on 24.12, the third day asked for: that one is named, nothing else."""
    problems = static_step(conn, archive, now)
    assert len(problems) == 1 and '24.12.2026' in problems[0], problems


def reading(conn, answers, tmp_path):
    """A reader fed with the given (time, bytes) answers; returns it after flushing."""
    queue = list(answers)
    reader = service.Reader(conn, get=lambda: queue[0][1], clock=lambda: queue[0][0], raw_dir=tmp_path / 'rt')
    while queue:
        reader.poll()
        if len(queue) == 1:
            reader.flush()
        queue.pop(0)
    return reader


def evening(conn, archive, tmp_path):
    archive.timetable()
    planned_step(conn, archive)
    return reading(conn, [(FIRST_AT, rt_bytes('first')), (SECOND_AT, rt_bytes('second'))], tmp_path)


def delays(conn, trip=TRIP):
    return conn.execute('''SELECT p.stop_ids[u.i], u.d FROM transport.trip_day t JOIN transport.pattern p USING (pattern_id),
        LATERAL unnest(t.delays) WITH ORDINALITY u(d, i) WHERE t.trip_id = %s AND u.d IS NOT NULL ORDER BY u.i''',
                        (trip,)).fetchall()


def test_the_timetable_becomes_planned_trips(conn, archive):
    archive.timetable()
    planned_step(conn, archive)
    assert conn.execute('SELECT count(*) FROM transport.route').fetchone()[0] == 3
    assert conn.execute('SELECT count(*) FROM transport.stop').fetchone()[0] == 129
    assert conn.execute('SELECT count(*) FROM transport.trip_day WHERE service_date = %s', (DAY,)).fetchone()[0] == 13
    # the second run of the same file writes no new load and no new trip
    before = conn.execute('SELECT count(*) FROM transport.trip_day').fetchone()[0]
    planned_step(conn, archive)
    assert conn.execute('SELECT count(*) FROM transport.trip_day').fetchone()[0] == before
    assert conn.execute("SELECT count(*) FROM ops.change_log WHERE tool = 'transport' AND cause <> 'new-record'").fetchone()[0] == 0


def test_a_broken_timetable_leaves_the_old_one(conn, archive):
    archive.timetable()
    static_step(conn, archive)
    archive.timetable(changed('stop_times.txt', ',A0795,', ',A9999999,'), at=NOW + dt.timedelta(hours=1))
    assert static_step(conn, archive, now=NOW + dt.timedelta(hours=1))
    assert conn.execute('SELECT count(*) FROM transport.trip_day WHERE service_date = %s', (DAY,)).fetchone()[0] == 13


def test_a_timetable_with_far_fewer_trips_is_not_taken(conn, archive):
    archive.timetable()
    static_step(conn, archive)
    with pipeline.run(conn, 'transport', 'static'):
        problem = store.plan(conn, DAY, {}, NOW)
        few = store.plan(conn, DAY, {'x': ('A34', 0, 0, ('A0795',), (0,))}, NOW)
    assert problem and few
    assert conn.execute('SELECT count(*) FROM transport.trip_day WHERE service_date = %s', (DAY,)).fetchone()[0] == 13


def test_what_was_passed_is_stored_and_merged(conn, archive, tmp_path):
    evening(conn, archive, tmp_path)
    assert delays(conn) == [('A0795', 123)]
    assert conn.execute('SELECT seen FROM transport.trip_day WHERE trip_id = %s AND service_date = %s', (TRIP, DAY)).fetchone()[0]
    # a later write adds, and never erases what was seen
    store.save_observed(conn, [(DAY, TRIP, {0: 5}, False)])
    assert ('A0795', 123) in delays(conn) and len(delays(conn)) == 2
    assert conn.execute("SELECT count(*) FROM ops.load WHERE tool = 'transport' AND source = 'rt'").fetchone()[0] == 1


def test_the_raw_sample_is_one_an_hour(conn, archive, tmp_path):
    evening(conn, archive, tmp_path)
    assert [p.name for p in (tmp_path / 'rt').iterdir()] == ['20261222T19.pb.gz']


def test_a_break_in_the_reading_is_a_gap_and_not_a_missed_trip(conn, archive, tmp_path):
    evening(conn, archive, tmp_path)
    reader = service.Reader(conn, get=lambda: b'<html>', clock=lambda: SECOND_AT + 30, raw_dir=tmp_path / 'bad')
    assert not reader.poll() and reader.window['polls_failed'] == 1
    assert store.last_ok(conn) == dt.datetime.fromtimestamp(SECOND_AT, dt.timezone.utc)
    later = SECOND_AT + 1200
    reader.get, reader.clock = lambda: rt_bytes('second'), lambda: later
    assert not reader.poll()                                # the feed is 20 minutes old by now: not a reading
    reader.clock = lambda: SECOND_AT + 250
    assert reader.poll()
    assert conn.execute('SELECT count(*) FROM transport.gap').fetchone()[0] == 0   # 250 s is no gap


def cut():
    raise http.client.IncompleteRead(b'')


def test_a_cut_answer_is_a_failed_read_and_an_idle_stop_reports_nothing(conn, tmp_path):
    reader = service.Reader(conn, get=cut, clock=lambda: FIRST_AT, raw_dir=tmp_path / 'bad')
    reader.flush()
    assert conn.execute("SELECT count(*) FROM ops.load WHERE tool = 'transport'").fetchone()[0] == 0
    assert not reader.poll() and reader.window['polls_failed'] == 1


def day_row(conn):
    return conn.execute('SELECT planned, observable, seen, passes, gap_s FROM transport.day WHERE service_date = %s',
                        (DAY,)).fetchone()


def whole_day(conn, gaps=()):
    """We read from the start of the service day to its end, except in `gaps`."""
    start = dt.datetime(2026, 12, 22, 2, 0, tzinfo=dt.timezone.utc)
    conn.execute('DELETE FROM transport.reading')
    store.save_reading(conn, {'from_at': start, 'first_ok_at': start, 'last_ok_at': start + dt.timedelta(hours=22),
                              'polls_ok': 1, 'polls_failed': 0, 'matched': 0, 'unmatched': 0})
    for a, b in gaps:
        store.add_gap(conn, a, b)


def test_a_day_is_summed(conn, archive, tmp_path):
    evening(conn, archive, tmp_path)
    whole_day(conn)
    assert store.aggregate(conn, NEXT_DAY) == [DAY]
    planned, observable, seen, passes, gap = day_row(conn)
    assert (planned, observable, gap) == (13, 13, 0) and seen == 7 and passes == sum(
        len(delays(conn, t)) for (t,) in conn.execute('SELECT trip_id FROM transport.trip_day WHERE service_date = %s', (DAY,)))
    assert conn.execute('SELECT sum(planned), sum(passes) FROM transport.route_day').fetchone() == (13, passes)
    assert conn.execute('SELECT sum(passes) FROM transport.route_hour').fetchone()[0] == passes
    assert conn.execute('SELECT sum(passes) FROM transport.stop_day').fetchone()[0] == passes
    a34 = conn.execute("SELECT on_time, late, early FROM transport.route_day WHERE route_id = 'A34'").fetchone()
    assert a34[1] == 0 and a34[2] == 0


def test_trips_during_a_gap_are_not_counted_as_missed(conn, archive, tmp_path):
    evening(conn, archive, tmp_path)
    whole_day(conn, [(dt.datetime(2026, 12, 22, 2, 30, tzinfo=dt.timezone.utc), EVENING - dt.timedelta(hours=2))])
    store.aggregate_day(conn, DAY)
    planned, observable, seen, passes, gap = day_row(conn)
    assert planned == 13 and observable < 13 and seen <= observable and gap > 1800


def test_a_line_the_feed_never_reports_is_not_counted_as_missed(conn, archive, tmp_path):
    evening(conn, archive, tmp_path)
    whole_day(conn)
    conn.execute("UPDATE transport.trip_day SET seen = false, delays = NULL WHERE route_id = 'A12'")
    store.aggregate_day(conn, DAY)
    assert conn.execute("SELECT planned, observable FROM transport.route_day WHERE route_id = 'A12'").fetchone()[1] == 0
    planned, observable, seen, _, _ = day_row(conn)
    assert planned == 13 and observable < 13


def test_a_day_never_read_has_no_sums(conn, archive):
    archive.timetable()
    static_step(conn, archive)
    assert store.aggregate(conn, NEXT_DAY) == []
    assert conn.execute('SELECT count(*) FROM transport.day').fetchone()[0] == 0


def test_old_detail_goes_and_the_sums_stay(conn, archive, tmp_path):
    evening(conn, archive, tmp_path)
    whole_day(conn)
    # a day whose sums are not stored is kept, however old
    assert store.retain(conn, DAY + dt.timedelta(days=91)) == 0
    store.aggregate(conn, NEXT_DAY)
    assert store.retain(conn, DAY + dt.timedelta(days=90)) == 0
    assert store.retain(conn, DAY + dt.timedelta(days=91)) == 13
    assert day_row(conn)[0] == 13
    # the next day is not old yet
    assert conn.execute('SELECT count(*) FROM transport.trip_day WHERE service_date > %s', (DAY,)).fetchone()[0] > 0


def publish(conn):
    with pipeline.run(conn, 'transport', 'aggregate') as r:
        assert pipeline.run_checks(conn, r) == []
        return pipeline.publish(conn, r, run.ROOT, window={'since': DAY - dt.timedelta(days=10)})


def test_publication(conn, archive, tmp_path):
    evening(conn, archive, tmp_path)
    whole_day(conn)
    store.aggregate(conn, NEXT_DAY)
    done = publish(conn)
    assert done.problems == [] and done.publication_id
    assert conn.execute('SELECT count(*) FROM pub_transport.stop').fetchone()[0] == 129
    assert conn.execute('SELECT planned FROM pub_transport.day').fetchone()[0] == 13
    assert publish(conn).publication_id is None             # nothing changed, no new version


def test_freshness_names_a_silent_reader(conn, archive, tmp_path):
    evening(conn, archive, tmp_path)
    conn.execute("UPDATE ops.load SET loaded_at = now() - interval '31 minutes' WHERE tool = 'transport' AND source = 'rt'")
    assert any('реално време' in p for p in pipeline.freshness(conn, 'transport'))
    conn.execute('DELETE FROM transport.reading')      # the readings of the fixtures are dated by the fixtures
    assert run.unmatched(conn) == []
    store.save_reading(conn, {'from_at': pipeline.utcnow(), 'first_ok_at': None, 'last_ok_at': None, 'polls_ok': 1,
                              'polls_failed': 0, 'matched': 8, 'unmatched': 2})
    assert run.unmatched(conn)
