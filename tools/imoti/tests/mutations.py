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
    ('act-counted-per-property', 'ingest/register.py', "            national[(act, mask)] += 1\n",
     "            national[(act, mask)] += len(doc['properties'])\n", SOURCES + 'test_every_document_goes_to_exactly_one_output'),
    ('other-month-counted', 'ingest/register.py', "if (date.year, date.month) != (month.year, month.month):", 'if False:',
     SOURCES + 'test_an_act_of_another_month_is_not_counted'),
    ('two-byala-as-one', 'ingest/register.py', 'found = [f for f in found if f[1] == BYALA.get(office)]', 'found = found[:1]',
     SOURCES + 'test_places_are_the_municipalities_of_core'),
    ('dobrich-grad-unknown', 'ingest/register.py', "ALIASES = {'ДОБРИЧ-ГРАД': 'ДОБРИЧ'}", 'ALIASES = {}',
     SOURCES + 'test_places_are_the_municipalities_of_core'),
    ('cut-file-accepted', 'ingest/register.py', "if (buf[pos:] + f.read()).strip() != ']}}':", 'if False:',
     SOURCES + 'test_a_broken_or_empty_file_stops'),
    ('new-field-accepted', 'ingest/register.py', 'set(doc) != DOC_KEYS', 'not set(doc) >= DOC_KEYS',
     SOURCES + 'test_an_unknown_shape_stops'),
    ('short-page-accepted', 'ingest/bcpea.py', 'or (page < pages and len(items) != SALES_PAGE_SIZE)', '',
     SOURCES + 'test_a_short_page_in_the_middle_stops'),
    ('unknown-sale-field', 'ingest/bcpea.py', 'elif label not in DROPPED:', 'elif False:',
     SOURCES + 'test_a_changed_sales_page_stops'),
    ('small-extract-replaces', 'ingest/register.py', "< 0.6 * old['stat']['documents']", "< 0 * old['stat']['documents']",
     STORE + 'test_a_much_smaller_extract_is_held_until_a_second_read'),
    ('gone-sale-unmarked', 'ingest/store.py', "'UPDATE imoti.forced_sale SET gone_at = %s WHERE gone_at IS NULL AND NOT id = ANY(%s)'",
     "'UPDATE imoti.forced_sale SET gone_at = gone_at WHERE %s::timestamptz IS NULL AND id = ANY(%s)'",
     STORE + 'test_sales_are_stored_and_a_gone_one_is_kept'),
    ('pages-read-the-clean-tables', 'app/queries.py', 'FROM pub_imoti.month ORDER BY', 'FROM imoti.month ORDER BY',
     'tests/test_pages.py::test_pages_read_only_the_serving_layer'),
    ('no-data-as-zero', 'app/main.py', "    if v is None:\n        return 'няма данни'\n",
     "    if v is None:\n        return '0'\n", 'tests/test_pages.py::test_no_value_is_not_zero'),
]


def main():
    dsn = os.environ.get('IMOTI_TEST_DSN', '')
    if 'test' not in dsn:
        raise SystemExit('IMOTI_TEST_DSN with test database required')
    for label, file, old, new, test in CASES:
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / 'imoti'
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
