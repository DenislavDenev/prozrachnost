"""Break one data guard at a time and see that a test fails. Run against a test database only.
The guards of the shared module (hold, idempotent load, corrupt file) are broken in tools/danni/tests/mutations.py."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = 'tests/test_sources.py::'
STORE = 'tests/test_store.py::'
CASES = [
    ('quake-date-for-time', 'ingest/quakes.py', ".replace(tzinfo=dt.timezone.utc)\n        except ValueError:",
     ".replace(hour=0, minute=0, second=0, tzinfo=dt.timezone.utc)\n        except ValueError:",
     SOURCES + 'test_quakes_of_the_real_file'),
    ('quake-taken-back-unmarked', 'ingest/store.py', 'if key not in rows and old[-1] is None:', 'if False:',
     STORE + 'test_a_correction_keeps_the_earlier_value_and_a_missing_event_is_not_deleted'),
    ('quake-old-marked-gone', 'ingest/store.py', 'OR occurred_at >= %s)', 'OR occurred_at >= %s OR true)',
     STORE + 'test_an_event_older_than_the_window_stays'),
    ('no-exceedance-as-station', 'ingest/air.py', "if body[0][0].strip().rstrip('.') == NO_EXCEEDANCE:", 'if False:',
     SOURCES + 'test_no_exceedance_is_a_day_without_rows_not_a_station'),
    ('word-as-zero', 'ingest/gamma.py', 'out.append((name, None, text))', 'out.append((name, Decimal(0), text))',
     SOURCES + 'test_gamma_of_the_real_page'),
    ('fire-totals-unchecked', 'ingest/fires.py', 'if gap < -ROUNDING or gap > limits[key] + ROUNDING:', 'if False:',
     SOURCES + 'test_fires_refuse_oblasts_that_do_not_fit_the_total'),
    ('fire-loss-not-held', 'ingest/fires.py', 'return max(missing, lost)', 'return 0',
     SOURCES + 'test_a_month_that_lost_fires_waits'),
    ('correction-deletes', 'ingest/store.py', "f'UPDATE {table} SET superseded_at = %s WHERE superseded_at IS NULL{where}'",
     "f'DELETE FROM {table} WHERE %s::timestamptz IS NOT NULL AND superseded_at IS NULL{where}'",
     STORE + 'test_a_corrected_bulletin_keeps_the_earlier_rows'),
    ('stale-archive-read', 'ingest/archive.py', 'if now - t > dt.timedelta(hours=STALE_HOURS):', 'if False:',
     SOURCES + 'test_an_old_archive_is_not_read'),
    ('published-history', 'db/publish/01_pub_sreda.quake.sql', 'WHERE superseded_at IS NULL', '',
     STORE + 'test_a_correction_keeps_the_earlier_value_and_a_missing_event_is_not_deleted'),
    ('pages-read-the-clean-tables', 'app/queries.py', 'FROM pub_sreda.air_day ORDER BY', 'FROM sreda.air_day ORDER BY',
     'tests/test_pages.py::test_pages_read_only_the_serving_layer'),
    ('no-data-as-zero', 'app/main.py', "    if v is None:\n        return 'няма данни'\n    q = Decimal",
     "    if v is None:\n        return '0'\n    q = Decimal", 'tests/test_pages.py::test_no_value_is_not_zero'),
]


def main():
    dsn = os.environ.get('SREDA_TEST_DSN', '')
    if 'test' not in dsn:
        raise SystemExit('SREDA_TEST_DSN with test database required')
    for label, file, old, new, test in CASES:
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / 'sreda'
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
