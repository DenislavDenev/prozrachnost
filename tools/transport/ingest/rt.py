"""The realtime feed (GTFS-RT trip-updates) and the tracker that turns a stream of predictions into observed delays.

The feed gives, for every running trip, the predicted time of each stop still ahead. A stop leaves the list once the
vehicle has passed it, so the last prediction seen for it is the best observation there is. A stop whose prediction was
still in the future when it left (a shortened or rerouted trip) is not an observation."""
import dataclasses
import datetime as dt

from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2

from .gtfs import day_start
from .pipeline import ShapeError

STALE_FEED = 300        # a feed whose own time is this old is not a reading
PASSED_GRACE = 90       # seconds: a prediction this close to now that disappears was passed
MAX_DELAY = 3 * 3600    # more than this is not a delay of this trip
MATCH_WINDOW = 6 * 3600     # how far the first prediction may be from the timetable to belong to that service day


@dataclasses.dataclass(frozen=True)
class Update:
    trip_id: str
    route_id: str
    cancelled: bool
    stops: tuple   # ((stop_id, predicted_epoch), ...)


def parse(raw, now):
    """(feed time, [Update]). `now` is the time of the read, epoch seconds. Anything else than a full, recent feed is a
    ShapeError."""
    if not raw:
        raise ShapeError('Празен отговор')
    feed = gtfs_realtime_pb2.FeedMessage()
    try:
        feed.ParseFromString(raw)
    except DecodeError as e:
        raise ShapeError(f'отговорът не е GTFS-RT: {e}') from None
    header = feed.header
    if not header.gtfs_realtime_version or not header.timestamp:
        raise ShapeError('GTFS-RT без заглавие или без час')
    if header.incrementality != gtfs_realtime_pb2.FeedHeader.FULL_DATASET:
        raise ShapeError('GTFS-RT вече не е пълен набор (incrementality)')
    if now - header.timestamp > STALE_FEED or header.timestamp - now > STALE_FEED:
        raise ShapeError(f'часът на GTFS-RT е с {int(now - header.timestamp)} s от нашия')
    out, seen = [], set()
    for entity in feed.entity:
        if not entity.HasField('trip_update'):
            raise ShapeError(f'запис {entity.id} не е trip_update')
        tu = entity.trip_update
        trip = tu.trip
        if not trip.trip_id:
            raise ShapeError('trip_update без trip_id')
        if trip.trip_id in seen:
            raise ShapeError(f'курс {trip.trip_id} е два пъти в отговора')
        seen.add(trip.trip_id)
        cancelled = trip.schedule_relationship == gtfs_realtime_pb2.TripDescriptor.CANCELED
        stops = []
        for s in tu.stop_time_update:
            if s.schedule_relationship == gtfs_realtime_pb2.TripUpdate.StopTimeUpdate.SKIPPED:
                continue
            event = s.arrival if s.HasField('arrival') else s.departure
            if not s.stop_id or not event.time:
                raise ShapeError(f'курс {trip.trip_id}: спирка без номер или без час')
            stops.append((s.stop_id, event.time))
        out.append(Update(trip.trip_id, trip.route_id, cancelled, tuple(stops)))
    return header.timestamp, out


@dataclasses.dataclass
class Trip:
    """One trip of one service day being followed."""
    day: dt.date
    trip_id: str
    stops: tuple            # stop ids of the timetable, in order
    scheduled: tuple        # epoch seconds of each stop
    pending: dict = dataclasses.field(default_factory=dict)     # index -> predicted epoch
    delays: dict = dataclasses.field(default_factory=dict)      # index -> seconds, passed stops not stored yet
    cancelled: bool = False
    dirty: bool = False
    last_in_feed: float = 0


class Tracker:
    def __init__(self, lookup):
        """lookup(trip_ids) -> {trip_id: [(service_date, start_s, stops, offsets), ...]} of the planned trips."""
        self.lookup = lookup
        self.trips = {}         # trip_id -> Trip
        self.unknown = {}       # trip_id -> time it was last looked up in vain
        self.absurd = 0

    def _start(self, update, plans, ts):
        stop, predicted = update.stops[0] if update.stops else (None, ts)
        best = None
        for day, start_s, stops, offsets in plans:
            start = day_start(day).timestamp() + start_s
            times = [start + o for i, o in enumerate(offsets) if stops[i] == stop] or [start]
            gap = min(abs(predicted - t) for t in times)
            if gap <= MATCH_WINDOW and (best is None or gap < best[0]):
                best = (gap, Trip(day, update.trip_id, tuple(stops), tuple(start + o for o in offsets)))
        return best and best[1]

    def update(self, ts, updates):
        """Take one reading. Returns (matched, unmatched)."""
        new = [u.trip_id for u in updates if u.trip_id not in self.trips and ts - self.unknown.get(u.trip_id, 0) > 600]
        plans = self.lookup(new) if new else {}
        matched = unmatched = 0
        for u in updates:
            trip = self.trips.get(u.trip_id)
            if trip is None:
                trip = self._start(u, plans[u.trip_id], ts) if u.trip_id in plans else None
                if trip is None:
                    if u.trip_id in new:
                        self.unknown[u.trip_id] = ts
                    unmatched += 1
                    continue
                self.trips[u.trip_id] = trip
                self.unknown.pop(u.trip_id, None)
            matched += 1
            trip.last_in_feed = ts
            if u.cancelled and not trip.cancelled:
                trip.cancelled = trip.dirty = True
            self._pending(trip, u.stops, ts)
        present = {u.trip_id for u in updates}
        for trip_id, trip in self.trips.items():
            if trip_id not in present and trip.pending:
                self._pass(trip, list(trip.pending), ts)
        return matched, unmatched

    def _pending(self, trip, stops, ts):
        found, floor = {}, 0
        for stop_id, predicted in stops:
            # a loop passes a stop twice: the occurrence nearest to the prediction, after the ones already matched
            choices = [i for i in range(floor, len(trip.stops)) if trip.stops[i] == stop_id]
            if not choices:
                continue
            i = min(choices, key=lambda i: abs(predicted - trip.scheduled[i]))
            found[i] = predicted
            floor = i + 1
        first = min(found, default=len(trip.stops))
        # only a stop ahead of the next one in the list has been passed; one missing in the middle is not
        self._pass(trip, [i for i in trip.pending if i not in found and (i < first or not found)], ts)
        trip.pending = found

    def _pass(self, trip, indexes, ts):
        for i in indexes:
            predicted = trip.pending.pop(i, None)
            if predicted is None or predicted > ts + PASSED_GRACE:
                continue
            delay = int(predicted - trip.scheduled[i])
            if abs(delay) > MAX_DELAY:
                self.absurd += 1
                continue
            trip.delays[i] = delay
            trip.dirty = True

    def take(self, now, gone_after=900):
        """What is to be stored: [(day, trip_id, {index: delay}, cancelled)]. Trips gone from the feed for `gone_after`
        seconds are forgotten."""
        out = []
        for trip_id, trip in list(self.trips.items()):
            if trip.dirty:
                out.append((trip.day, trip_id, dict(trip.delays), trip.cancelled))
                trip.delays.clear()
                trip.dirty = False
            if now - trip.last_in_feed > gone_after:
                del self.trips[trip_id]
        self.unknown = {k: v for k, v in self.unknown.items() if now - v < 3600}
        return out
