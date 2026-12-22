"""Break one data guard at a time and see that a test fails. Run against a test database only.
The guards of the shared module (hold, idempotent load, corrupt file) are broken in tools/danni/tests/mutations.py."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GTFS = 'tests/test_gtfs.py::'
RT = 'tests/test_rt.py::'
STORE = 'tests/test_store.py::'
CASES = [
    ('times-past-midnight-refused', 'ingest/gtfs.py', 'int(m[1]) > 47', 'int(m[1]) > 23', GTFS + 'test_times_pass_midnight'),
    ('clock-change-ignored', 'ingest/gtfs.py', "return noon.astimezone(dt.timezone.utc) - dt.timedelta(hours=12)",
     "return dt.datetime(day.year, day.month, day.day, tzinfo=SOFIA).astimezone(dt.timezone.utc)",
     GTFS + 'test_the_service_day_keeps_its_times_across_a_change_of_the_clock'),
    ('unknown-column-read', 'ingest/gtfs.py', 'if header != expected:', 'if False:', GTFS + 'test_a_changed_shape_stops_the_read'),
    ('old-feed-read', 'ingest/rt.py', 'if now - header.timestamp > STALE_FEED', 'if False and now - header.timestamp > STALE_FEED',
     RT + 'test_an_old_feed_is_not_a_reading'),
    ('future-prediction-observed', 'ingest/rt.py', 'if predicted is None or predicted > ts + PASSED_GRACE:',
     'if predicted is None:', RT + 'test_a_prediction_that_leaves_before_its_time_is_not_an_observation'),
    ('gap-counted-as-missed', 'ingest/store.py', 'AND NOT EXISTS (SELECT 1 FROM transport.gap g',
     'AND true OR EXISTS (SELECT 1 FROM transport.gap g', STORE + 'test_trips_during_a_gap_are_not_counted_as_missed'),
    ('untracked-line-missed', 'ingest/store.py', 'bool_or(x.seen OR x.cancelled) OVER (PARTITION BY x.route_id)', 'true',
     STORE + 'test_a_line_the_feed_never_reports_is_not_counted_as_missed'),
    ('small-timetable-taken', 'ingest/store.py', 'if not trips or len(trips) < usual * FEWER_TRIPS:', 'if not trips:',
     STORE + 'test_a_timetable_with_far_fewer_trips_is_not_taken'),
    ('sums-lost-with-detail', 'ingest/store.py', 'AND EXISTS (SELECT 1 FROM transport.day d WHERE d.service_date = t.service_date)', '',
     STORE + 'test_old_detail_goes_and_the_sums_stay'),
    ('pages-read-the-clean-tables', 'app/queries.py', 'FROM pub_transport.stop WHERE stop_id', 'FROM transport.stop WHERE stop_id',
     'tests/test_pages.py::test_pages_read_only_the_serving_layer'),
    ('no-data-as-zero', 'app/main.py', "    if v is None:\n        return 'няма данни'\n    return f'{v:,.{digits}f}'",
     "    if v is None:\n        return '0'\n    return f'{v:,.{digits}f}'", 'tests/test_pages.py::test_no_value_is_not_zero'),
]


def main():
    dsn = os.environ.get('TRANSPORT_TEST_DSN', '')
    if 'test' not in dsn:
        raise SystemExit('TRANSPORT_TEST_DSN with test database required')
    for label, file, old, new, test in CASES:
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / 'transport'
            for name in ('ingest', 'app', 'db', 'tests'):
                shutil.copytree(ROOT / name, dest / name, ignore=shutil.ignore_patterns('__pycache__'))
            # the tests need the foundation beside the tool, with its EKATTE fixture
            shutil.copytree(ROOT.parent / 'danni', Path(td) / 'danni', ignore=shutil.ignore_patterns('__pycache__'))
            src = dest / file
            text = src.read_text(encoding='utf-8')
            if text.count(old) != 1:
                raise SystemExit(f'{label}: mutation anchor changed')
            src.write_text(text.replace(old, new), encoding='utf-8', newline='\n')
            p = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-rs', test], cwd=dest,
                               env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}, capture_output=True, text=True)
            if p.returncode == 0 or 'failed' not in p.stdout:
                print(p.stdout[-1500:], p.stderr[-500:])
                raise SystemExit(f'{label}: test did not catch the mutation')
            print(f'{label}: caught')


if __name__ == '__main__':
    main()
