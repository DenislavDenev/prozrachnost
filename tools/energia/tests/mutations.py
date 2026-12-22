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
PAGES = 'tests/test_pages.py::'
CASES = [
    ('24-values-in-a-day-of-25', 'ingest/eso_gen.py', 'if wrong:', 'if False:',
     SOURCES + 'test_24_values_are_not_a_day_of_25_hours'),
    ('day-with-a-hole-taken', 'ingest/eso_load.py', 'if len(values) != len(hours.of_day(day)):', 'if False:',
     SOURCES + 'test_a_day_with_a_value_missing_waits'),
    ('negative-cut-to-zero', 'ingest/eso_gen.py', 'return Decimal(token)', 'return max(Decimal(token), Decimal(0))',
     SOURCES + 'test_a_negative_value_is_kept'),
    ('broken-value-as-zero', 'ingest/eso_gen.py', "        return None\n    if not NUMBER", "        return Decimal(0)\n    if not NUMBER",
     SOURCES + 'test_a_value_the_source_broke_is_missing_not_zero'),
    ('lost-day-without-alert', 'ingest/run.py', 'if missing > min(have) and missing not in have:', 'if False:',
     STORE + 'test_a_day_that_was_not_read_is_reported_while_it_can_be_saved_and_once_lost'),
    ('impossible-value-summed', 'db/publish/03_pub_energia.load_day.sql', 'sum(mw) FILTER (WHERE NOT suspect) AS mwh',
     'sum(mw) AS mwh', STORE + 'test_an_impossible_value_is_stored_marked_and_counted_in_no_sum'),
    ('lost-values-not-held', 'ingest/eso_gen.py', "return sum(1 for k, v in old.items() if v['mw'] is not None and",
     "return 0 * sum(1 for k, v in old.items() if v['mw'] is not None and",
     STORE + 'test_a_read_that_lost_values_waits_and_nothing_is_replaced'),
    ('correction-deletes', 'ingest/store.py', "f'UPDATE {table} SET superseded_at = %s WHERE superseded_at IS NULL{where}'",
     "f'DELETE FROM {table} WHERE %s::timestamptz IS NOT NULL AND superseded_at IS NULL{where}'",
     STORE + 'test_a_corrected_value_keeps_the_earlier_one'),
    ('stale-archive-read', 'ingest/archive.py', 'if now - t > dt.timedelta(hours=STALE_HOURS):', 'if False:',
     SOURCES + 'test_an_old_archive_is_not_read'),
    ('megawatts-summed-as-day', 'app/main.py', 'return None if mwh is None else mwh / 1000', 'return mwh',
     PAGES + 'test_days_are_summed_in_energy_and_the_csv_has_the_scope_of_the_page'),
    ('batteries-as-production', 'app/main.py', "if f['generation'])", ')', PAGES + 'test_the_share_of_renewables_leaves_out_the_batteries'),
    ('pages-read-the-clean-tables', 'app/queries.py', 'FROM pub_energia.gas_price', 'FROM energia.gas_price',
     PAGES + 'test_pages_read_only_the_serving_layer'),
    ('no-data-as-zero', 'app/main.py', "    if v is None:\n        return 'няма данни'\n    q = Decimal",
     "    if v is None:\n        return '0'\n    q = Decimal", PAGES + 'test_no_value_is_not_zero'),
]


def main():
    dsn = os.environ.get('ENERGIA_TEST_DSN', '')
    if 'test' not in dsn:
        raise SystemExit('ENERGIA_TEST_DSN with test database required')
    for label, file, old, new, test in CASES:
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / 'energia'
            for name in ('ingest', 'app', 'db', 'tests'):
                shutil.copytree(ROOT / name, dest / name, ignore=shutil.ignore_patterns('__pycache__'))
            # the tests need the foundation beside the tool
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
