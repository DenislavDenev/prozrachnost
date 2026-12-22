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
    ('a name without a legal form is shown as a lender', 'ingest/terms.py', 'or not _LEGAL_FORM.search(value):', ':',
     SOURCES + 'test_a_lender_is_named_only_as_a_legal_entity'),
    ('a sentence about people is shown as a company', 'ingest/terms.py', 'or _SENTENCE.search(value) ', '',
     SOURCES + 'test_terms_never_guess'),
    ('the property of a relative becomes the declarant\'s', 'ingest/declaration.py', "else 'family'", "else 'declarant'",
     SOURCES + 'test_the_property_of_a_real_declaration'),
    ('a wrong ЕИК is linked', 'ingest/terms.py', 'if eik_valid(found):', 'if found:', SOURCES + 'test_terms_never_guess'),
    ('the cells of a table declared empty are stored', 'ingest/declaration.py', "declared == 'False' or ", '',
     SOURCES + 'test_the_rows_of_a_table_declared_empty_are_not_read'),
    ('another certificate is trusted', 'ingest/http.py', 'raise RuntimeError', 'print',
     SOURCES + 'test_another_certificate_in_the_place_of_the_pinned_one_is_refused'),
    ('a line that left the list stays published', 'db/publish/04_pub_deklaracii.entry.sql', 'e.gone_at IS NULL', 'true',
     STORE + 'test_a_line_that_leaves_the_list_is_held_and_then_marked_not_deleted'),
    ('a cut list replaces the stored one at once', 'ingest/run.py', 'pipeline.missing_over(0.005)', 'pipeline.missing_over(1)',
     STORE + 'test_a_line_that_leaves_the_list_is_held_and_then_marked_not_deleted'),
    ('a missing value is shown as zero', 'app/main.py', "return 'няма данни'\n    text", "return '0'\n    text",
     PAGES + 'test_a_value_that_is_missing_is_not_zero'),
    ('a formula in a CSV is run by the spreadsheet', 'app/main.py', "return \"'\" + v", 'return v',
     PAGES + 'test_a_spreadsheet_formula_in_a_name_is_made_text'),
]


def main():
    dsn = os.environ.get('DEKLARACII_TEST_DSN', '')
    if 'test' not in dsn:
        raise SystemExit('DEKLARACII_TEST_DSN with test database required')
    for label, file, old, new, test in CASES:
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / 'deklaracii'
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
