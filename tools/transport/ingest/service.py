"""The realtime reader: one request every POLL_SECONDS, one connection. Delays are kept in memory until a stop is passed
and written every FLUSH_SECONDS, so the database takes a few thousand small updates an hour instead of one for every
prediction. A break of more than five minutes is recorded as a gap: trips in it are not judged."""
import datetime as dt
import gzip
import http.client
import os
import signal
import socket
import time
import urllib.error
import urllib.request

from . import pipeline, rt, store
from .config import FLUSH_SECONDS, POLL_SECONDS, ROOT, RT_RAW, RT_RAW_DAYS, TOOL, TRIP_UPDATES_URL, USER_AGENT
from .gtfs import SOFIA

GAP = 300               # seconds without a good read before it is a gap
BUSY = 20               # an empty feed while this many trips should run is not a reading


def fetch():
    req = urllib.request.Request(TRIP_UPDATES_URL, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def notify(text):
    """sd_notify for the watchdog of systemd; does nothing outside it."""
    address = os.environ.get('NOTIFY_SOCKET')
    if address:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.sendto(text.encode(), '\0' + address[1:] if address.startswith('@') else address)


def utc(epoch):
    return dt.datetime.fromtimestamp(epoch, dt.timezone.utc)


class Reader:
    def __init__(self, conn, get=fetch, clock=time.time, raw_dir=None):
        self.conn, self.get, self.clock = conn, get, clock
        self.raw_dir = raw_dir if raw_dir is not None else RT_RAW
        self.tracker = rt.Tracker(lambda ids: store.lookup(conn, ids, utc(self.clock()).astimezone(SOFIA).date()))
        self.last_ok = store.last_ok(conn)
        self.sampled = None
        self.error = None
        self.wait = 0           # extra seconds the source asked for
        self._new_window()

    def _new_window(self):
        self.window = {'from_at': utc(self.clock()), 'first_ok_at': None, 'last_ok_at': None, 'polls_ok': 0,
                       'polls_failed': 0, 'matched': 0, 'unmatched': 0}

    def poll(self):
        self.wait = 0
        raw = None
        try:
            raw = self.get()
            now = self.clock()
            ts, updates = rt.parse(raw, now)
            if not updates and store.running_now(self.conn, utc(now)) >= BUSY:
                raise pipeline.ShapeError('празен набор, докато по разписание има курсове')
        except urllib.error.HTTPError as e:
            retry = e.headers.get('Retry-After') if e.headers else None
            # a refusal is final for now: no quick retry, no other way in
            self.wait = int(retry) if retry and retry.isdigit() else 600 if e.code in (403, 404, 429) else 0
            return self._failed(f'HTTP {e.code}', raw)
        except (pipeline.ShapeError, OSError, http.client.HTTPException) as e:   # a cut answer is the last kind
            return self._failed(str(e), raw)
        at = utc(now)
        if self.last_ok and (at - self.last_ok).total_seconds() > GAP:
            store.add_gap(self.conn, self.last_ok, at)
        matched, unmatched = self.tracker.update(ts, updates)
        self.last_ok = at
        self.error = None
        w = self.window
        w['first_ok_at'] = w['first_ok_at'] or at
        w['last_ok_at'] = at
        w['polls_ok'] += 1
        w['matched'] += matched
        w['unmatched'] += unmatched
        self._sample(raw, at)
        return True

    def _failed(self, reason, raw):
        self.window['polls_failed'] += 1
        self.error = reason
        if raw and self.raw_dir:
            self._write('bad.pb.gz', raw)
        return False

    def _write(self, name, raw):
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        (self.raw_dir / name).write_bytes(gzip.compress(raw))

    def _sample(self, raw, at):
        """One answer an hour is kept as it came, for RT_RAW_DAYS: all of them would be about 1 GB a day."""
        hour = at.strftime('%Y%m%dT%H')
        if not self.raw_dir or hour == self.sampled:
            return
        self._write(f'{hour}.pb.gz', raw)
        self.sampled = hour
        for old in self.raw_dir.glob('*.pb.gz'):
            if old.name[0].isdigit() and old.name[:8] < (at - dt.timedelta(days=RT_RAW_DAYS)).strftime('%Y%m%d'):
                old.unlink()

    def flush(self):
        """Write what has been observed. The heartbeat in ops.load is what makes the source fresh; a window without one
        good read writes none."""
        now = self.clock()
        with pipeline.run(self.conn, TOOL, 'rt', sha=pipeline.code_sha(ROOT)) as r:
            observed = self.tracker.take(now)
            w = self.window
            with self.conn.transaction():
                store.save_observed(self.conn, observed)
                if w['polls_ok'] or w['polls_failed']:
                    store.save_reading(self.conn, w)
            if w['polls_ok']:
                pipeline.load(self.conn, r, 'rt', 'heartbeat', {'window': {k: str(v) for k, v in w.items()}},
                              lambda conn, load_id, rows: None)
            elif w['polls_failed']:     # nothing was asked (a stop right after a write): nothing to report
                pipeline.reject(self.conn, r, 'rt', 'heartbeat', self.error or 'няма успешно четене')
            r.stats.update(trips=len(observed), polls_ok=w['polls_ok'], polls_failed=w['polls_failed'],
                           unmatched=w['unmatched'], absurd=self.tracker.absurd)
        self.tracker.absurd = 0
        self._new_window()


def serve(conn, reader=None, sleep=time.sleep):
    reader = reader or Reader(conn)
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(True))
    signal.signal(signal.SIGINT, lambda *_: stop.append(True))
    notify('READY=1')
    flushed = time.monotonic()
    while not stop:
        began = time.monotonic()
        reader.poll()
        notify('WATCHDOG=1')
        if time.monotonic() - flushed >= FLUSH_SECONDS:
            reader.flush()
            flushed = time.monotonic()
        until = began + max(POLL_SECONDS, reader.wait)
        while not stop and time.monotonic() < until:
            sleep(min(5, max(until - time.monotonic(), 0)))
            notify('WATCHDOG=1')
    reader.flush()
