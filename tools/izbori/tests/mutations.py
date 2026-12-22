"""Break one data guard at a time and see that a test fails. Run against a test database only.
The guards of the shared module (idempotent load, corrupt file) are broken in tools/danni/tests/mutations.py."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CIK = 'tests/test_cik.py::'
STORE = 'tests/test_store.py::'
PAGES = 'tests/test_pages.py::'
CASES = [
    ('paper-and-machine-swapped', 'ingest/cik.py', 'total, paper, machine = values[0], values[1], values[2]',
     'total, machine, paper = values[0], values[1], values[2]',
     CIK + 'test_protocol_columns_come_from_the_readme'),
    ('machine-rows-as-paper', 'ingest/cik.py', 'paper, machine = (0, total) if machine_row else (total, 0)',
     'paper, machine = (total, 0)', CIK + 'test_the_older_layout_splits_paper_and_machine_by_the_form'),
    ('wrong-code-page', 'ingest/cik.py', "metadata_encoding='cp866'", "metadata_encoding='cp437'",
     CIK + 'test_the_folder_of_the_export_is_read_as_cyrillic'),
    ('abroad-with-a-place', 'ingest/cik.py', '        if abroad:\n            ekatte = None\n',
     "        if abroad:\n            ekatte = '68134'\n", CIK + 'test_abroad_sections_have_no_place_code'),
    ('official-totals-unchecked', 'ingest/run.py', '        if wrong:\n', '        if False:\n',
     STORE + 'test_figures_that_are_not_the_official_ones_write_nothing'),
    ('smaller-export-not-held', 'ingest/store.py', "    out = {}\n    for row in conn.execute(f'SELECT section_id",
     "    return {}\n    out = {}\n    for row in conn.execute(f'SELECT section_id",
     STORE + 'test_an_export_with_fewer_sections_waits'),
    ('runoff-compared-with-first-round', 'ingest/store.py', 'WHERE e.round = 1 AND NOT s.abroad', 'WHERE NOT s.abroad',
     STORE + 'test_a_runoff_is_not_compared_for_a_jump'),
    ('section-linked-by-number-only', 'ingest/store.py', 'PARTITION BY kind, section_id, source_ekatte ORDER BY held_on',
     'PARTITION BY kind, section_id ORDER BY held_on',
     STORE + 'test_a_jump_of_turnout_compares_the_same_section_in_the_same_place'),
    ('unknown-code-left-without-municipality', 'ingest/store.py', 'coalesce(t.municipality_code, x.municipality_code)',
     't.municipality_code', STORE + 'test_a_code_that_the_register_lacks_gets_the_municipality_of_its_neighbours'),
    ('pages-read-the-clean-tables', 'app/queries.py', 'SELECT * FROM pub_izbori.section WHERE',
     'SELECT * FROM izbori.section WHERE', PAGES + 'test_pages_read_only_the_serving_layer'),
    ('no-data-as-zero', 'app/main.py', "    if v is None:\n        return 'няма данни'\n    q = Decimal",
     "    if v is None:\n        return '0'\n    q = Decimal", PAGES + 'test_no_value_is_not_zero'),
    ('old-municipality-kept', 'app/main.py', "if oblast and place['oblast_code'] != oblast['oblast_code']:", 'if False:',
     PAGES + 'test_a_new_oblast_clears_the_old_municipality'),
]


def main():
    dsn = os.environ.get('IZBORI_TEST_DSN', '')
    if 'test' not in dsn:
        raise SystemExit('IZBORI_TEST_DSN with test database required')
    for label, file, old, new, test in CASES:
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / 'izbori'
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
