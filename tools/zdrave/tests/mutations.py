"""Break one data guard at a time and see that a test fails. Run against a test database only.
The guards of the shared module (hold, idempotent load, corrupt file) are broken in tools/danni/tests/mutations.py."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BMP = 'tests/test_bmp.py'
SOURCES = 'tests/test_sources.py::'
STORE = 'tests/test_store.py::'
CASES = [
    ('oblast-sum-unchecked', 'ingest/bmp.py', 'if not close(', 'if False and not close(', BMP),
    ('lost-row-unnoticed', 'ingest/bmp.py', 'if lost := in_text - set(hospitals):', 'if lost := set():', BMP),
    ('sebra-total-unchecked', 'ingest/sebra.py', "if (count, amount) != whole['total']:", 'if False:',
     SOURCES + 'test_sebra_row_that_does_not_add_up_stops'),
    ('cut-drug-list-taken', 'ingest/pls.py', 'if len(products) < 500:', 'if False:',
     SOURCES + 'test_a_cut_drug_list_stops'),
    ('earlier-upload-wins', 'ingest/run.py', 'if current and upload(current[0]) > upload(url):', 'if False:',
     STORE + 'test_an_earlier_upload_never_replaces_a_later_one'),
    ('correction-deletes', 'ingest/store.py', "f'UPDATE {table} SET superseded_at = %s WHERE superseded_at IS NULL{where}'",
     "f'DELETE FROM {table} WHERE %s::timestamptz IS NOT NULL AND superseded_at IS NULL{where}'",
     STORE + 'test_a_corrected_amount_replaces_and_keeps_the_old'),
    ('report-sum-not-gating', 'db/checks.toml', '> (r.hospitals + 1) / 2.0"', '> 1e18"',
     STORE + 'test_rows_that_do_not_give_the_total_stop_the_publication'),
    ('pages-read-the-clean-tables', 'app/queries.py', 'FROM pub_zdrave.report ORDER BY', 'FROM zdrave.report ORDER BY',
     'tests/test_pages.py::test_pages_read_only_the_serving_layer'),
    ('no-data-as-zero', 'app/main.py', "    if v is None:\n        return 'няма данни'\n    q = Decimal",
     "    if v is None:\n        return '0'\n    q = Decimal", 'tests/test_pages.py::test_no_value_is_not_zero'),
]


def main():
    dsn = os.environ.get('ZDRAVE_TEST_DSN', '')
    if 'test' not in dsn:
        raise SystemExit('ZDRAVE_TEST_DSN with test database required')
    for label, file, old, new, test in CASES:
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / 'zdrave'
            for name in ('ingest', 'app', 'db', 'tests'):
                shutil.copytree(ROOT / name, dest / name, ignore=shutil.ignore_patterns('__pycache__'))
            # the tests need the foundation beside the tool, with its EKATTE fixture
            shutil.copytree(ROOT.parent / 'danni', Path(td) / 'danni', ignore=shutil.ignore_patterns('__pycache__'))
            src = dest / file
            text = src.read_text(encoding='utf-8')
            if old not in text:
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
