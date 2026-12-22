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
    ('minus-lost', 'ingest/az.py', "s = text(v).replace(' ', '')", "s = text(v).replace('- ', '').replace(' ', '')",
     SOURCES + 'test_the_pdf_of_july_2026'),
    ('sum-unchecked', 'ingest/az.py', 'if total != rows[\'country\'][f]:', 'if False:', SOURCES + 'test_a_changed_file_is_refused'),
    ('country-counted-as-oblast', 'ingest/az.py', "if key != 'country':\n            oblasts.append(key)", 'oblasts.append(key)',
     SOURCES + 'test_the_workbooks'),
    ('columns-by-position', 'ingest/az.py', "    if 'свободни' in top:\n        return None if 'за едно работно място' in sub else 'vacancies'",
     "    if 'свободни' in top:\n        return 'vacancies'", SOURCES + 'test_the_workbooks'),
    ('other-month', 'ingest/az.py', "if not re.search(rf'{MONTHS[month - 1]}\\s*{year}', stated):", 'if False:',
     SOURCES + 'test_the_month_of_the_file_must_be_the_month_asked_for'),
    ('certificate-off-for-the-weak-key', 'ingest/http.py', "        ctx.set_ciphers('DEFAULT:@SECLEVEL=1')\n",
     "        ctx.check_hostname = False\n        ctx.verify_mode = ssl.CERT_NONE\n",
     SOURCES + 'test_the_weak_key_is_accepted_without_giving_up_the_certificate'),
    ('robots-ignored', 'ingest/run.py', 'if not http.allowed(robots, file_url, override):', 'if False:',
     STORE + 'test_the_files_are_not_fetched_while_robots_say_no'),
    ('noi-total-unchecked', 'ingest/noi.py', "        raise ShapeError(f'{dataset} {year}:", "        print(f'{dataset} {year}:",
     SOURCES + 'test_a_changed_answer_of_noi_is_refused'),
    ('noi-empty-as-zero', 'ingest/noi.py', "[int(v) if v != '' else None for v in r[1:]]", "[int(v or 0) for v in r[1:]]",
     SOURCES + 'test_every_set_adds_up_and_only_two_known_years_leave_the_foreigners_out'),
    ('published-history', 'db/publish/01_pub_trud.unemployment.sql', 'WHERE superseded_at IS NULL', '',
     STORE + 'test_a_revised_month_keeps_the_earlier_rows'),
    ('pages-read-the-clean-tables', 'app/queries.py', 'FROM pub_trud.source_problem', 'FROM trud.source_problem',
     'tests/test_pages.py::test_pages_read_only_the_serving_layer'),
    ('no-data-as-zero', 'app/main.py', "    if v is None:\n        return 'няма данни'\n    q = Decimal",
     "    if v is None:\n        return '0'\n    q = Decimal", 'tests/test_pages.py::test_no_value_is_not_zero'),
]


def main():
    if 'test' not in os.environ.get('TRUD_TEST_DSN', ''):
        raise SystemExit('TRUD_TEST_DSN with test database required')
    for label, file, old, new, test in CASES:
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / 'trud'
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
