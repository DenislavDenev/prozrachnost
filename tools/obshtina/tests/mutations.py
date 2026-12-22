"""Break one data guard at a time and see that a test fails. Run against a test database only.
The guards of the shared module (hold, idempotent load, publication) are broken in tools/danni/tests/mutations.py."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASES = [
    ('licence-not-checked', 'ingest/store.py', "    if not displayable(conn, ind['dataset']):", "    if False:",
     'tests/test_sources.py::test_a_dataset_without_the_right_to_be_shown_is_neither_read_nor_published'),
    ('unlicensed-published', 'db/publish/01_pub_obshtina.point.sql', ' AND d.is_displayable', '',
     'tests/test_sources.py::test_a_dataset_without_the_right_to_be_shown_is_neither_read_nor_published'),
    ('lost-rows-accepted', 'ingest/store.py', "hold_when=hold_when)", "hold_when=lambda old, new: 0)",
     'tests/test_sources.py::test_a_tool_that_lost_rows_is_held_and_the_old_numbers_stay'),
    ('failing-tool-stops-the-rest', 'ingest/store.py', "            continue\n        hold_when", "            raise\n        hold_when",
     'tests/test_sources.py::test_a_tool_that_fails_is_recorded_and_the_others_go_on'),
    ('history-overwritten', 'ingest/store.py', "UPDATE obshtina.observation o SET superseded_at = now()",
     "DELETE FROM obshtina.observation o", 'tests/test_sources.py::test_a_changed_value_keeps_the_old_one'),
    ('nothing-yet-is-an-error', 'ingest/store.py', "    rows[COUNT] = {'rows': len(found)}\n    return rows\n\n\ndef current",
     "    return rows\n\n\ndef current", 'tests/test_sources.py::test_an_indicator_with_nothing_yet_is_a_successful_read'),
    ('frameworks-summed', 'ingest/contract.py', "value='sum(c.amount_eur) FILTER (WHERE NOT c.is_framework)'",
     "value='sum(c.amount_eur)'", 'tests/test_sources.py::test_values_from_the_sources'),
    ('leva-as-euro', 'ingest/contract.py', "round(v.amount / 1.95583, 2)", "v.amount",
     'tests/test_sources.py::test_values_from_the_sources'),
    ('failed-read-of-dfz-shown', 'ingest/contract.py', "FROM pub_subsidii.build WHERE ok GROUP BY fy",
     "FROM pub_subsidii.build GROUP BY fy", 'tests/test_sources.py::test_values_from_the_sources'),
    ('old-population-divides', 'app/queries.py', "%s::date - 400", "%s::date - 40000",
     'tests/test_pages.py::test_a_population_older_than_400_days_is_not_used'),
    ('name-without-oblast', 'app/main.py', "    return same or [", "    return same[:1] or [",
     'tests/test_pages.py::test_a_name_alone_does_not_choose_between_two_municipalities'),
    ('no-data-as-zero', 'app/main.py', "[col['values'].get(r['code']) if col else None", "[col['values'].get(r['code'], 0) if col else 0",
     'tests/test_pages.py::test_no_data_is_never_zero'),
]


def main():
    dsn = os.environ.get('OBSHTINA_TEST_DSN', '')
    if 'test' not in dsn:
        raise SystemExit('OBSHTINA_TEST_DSN with test database required')
    with tempfile.TemporaryDirectory() as td:
        # the tests need the foundation and the migrations of the tools this one reads beside it: copy them all once
        shutil.copytree(ROOT.parent, Path(td) / 'tools', ignore=shutil.ignore_patterns('__pycache__', '.pytest_cache', 'node_modules'))
        dest = Path(td) / 'tools' / ROOT.name
        for label, file, old, new, test in CASES:
            src = dest / file
            text = src.read_text(encoding='utf-8')
            if text.count(old) != 1:
                raise SystemExit(f'{label}: mutation anchor changed')
            src.write_text(text.replace(old, new), encoding='utf-8', newline='\n')
            p = subprocess.run([sys.executable, '-m', 'pytest', '-q', test], cwd=dest,
                               env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}, capture_output=True, text=True)
            src.write_text(text, encoding='utf-8', newline='\n')
            if p.returncode == 0 or 'failed' not in p.stdout:
                print(p.stdout[-2500:], p.stderr[-800:])
                raise SystemExit(f'{label}: test did not catch the mutation')
            print(f'{label}: caught')


if __name__ == '__main__':
    main()
