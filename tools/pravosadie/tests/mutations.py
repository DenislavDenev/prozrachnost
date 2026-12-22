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
    ('spaced-thousands-lost', 'ingest/vss.py', "text = cell.replace('\\xa0', '').replace(' ', '')", "text = cell.split(' ')[0]",
     STORE + 'test_a_corrected_figure_supersedes_the_old_one_and_is_logged'),
    ('cut-off-file-read', 'ingest/vss.py', "if not raw.endswith((b'\\n', b'\\r')):", 'if False:',
     STORE + 'test_a_broken_file_is_listed_and_the_figures_stay'),
    ('one-bad-file-stops-all', 'ingest/run.py', "store.list_file(conn, year, n, url, now, error=str(e)[:500])", 'raise',
     STORE + 'test_a_whole_read_of_the_council_passes_its_checks_and_is_published'),
    ('down-source-asked-on', 'ingest/run.py', 'if failed >= GIVE_UP:\n            problems.append(\'ВСС', 'if False:\n            problems.append(\'ВСС',
     STORE + 'test_three_requests_without_an_answer_end_the_read'),
    ('correction-deletes', 'ingest/store.py', "f'UPDATE {table} SET superseded_at = %s WHERE superseded_at IS NULL{where}'",
     "f'DELETE FROM {table} WHERE %s::timestamptz IS NOT NULL AND superseded_at IS NULL{where}'",
     STORE + 'test_a_corrected_figure_supersedes_the_old_one_and_is_logged'),
    ('revision-added-beside', 'db/publish/04_pub_pravosadie.national.sql',
     'SELECT DISTINCT ON (grp, indicator, year) grp', 'SELECT grp',
     STORE + 'test_a_later_publication_revises_the_year_instead_of_adding_it'),
    ('wrong-total-preferred', 'db/publish/04_pub_pravosadie.national.sql', 'sum_ok DESC, year_file DESC', 'year_file DESC',
     STORE + 'test_a_total_that_is_not_the_sum_gives_way_to_one_that_is'),
    ('total-unchecked', 'db/checks.toml', 'OR abs(t.finished - s.d) > 0)', 'OR false)',
     STORE + 'test_a_workload_total_that_is_not_the_sum_stops_the_publication'),
    ('report-acts-unchecked', 'ingest/prb.py', 'if whole != parts:', 'if False:', SOURCES + 'test_the_acts_must_add_up'),
    ('pages-read-the-clean-tables', 'app/queries.py', 'FROM pub_pravosadie.court_year ORDER BY',
     'FROM pravosadie.court_load ORDER BY', 'tests/test_pages.py::test_pages_read_only_the_serving_layer'),
    ('no-data-as-zero', 'app/main.py', "    if v is None:\n        return 'няма данни'\n    q = Decimal",
     "    if v is None:\n        return '0'\n    q = Decimal", 'tests/test_pages.py::test_no_value_is_not_zero'),
]


def main():
    dsn = os.environ.get('PRAVOSADIE_TEST_DSN', '')
    if 'test' not in dsn:
        raise SystemExit('PRAVOSADIE_TEST_DSN with test database required')
    for label, file, old, new, test in CASES:
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / 'pravosadie'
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
