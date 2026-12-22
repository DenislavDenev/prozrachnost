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
    ('request-text-kept', 'ingest/pitay.py', "    return {'reg_no': reg_no,", "    return {'text': main, 'reg_no': reg_no,",
     SOURCES + 'test_nothing_of_the_request_or_answer_text_survives'),
    ('applicant-name-taken', 'ingest/pitay.py', 'if kind not in KINDS:', 'if False:',
     SOURCES + 'test_an_unknown_shape_stops_the_page'),
    ('deadline-computed', 'ingest/pitay.py',
     "'deadline': day(x['deadline'], 'Срок').isoformat() if x['deadline'] else None,",
     "'deadline': (day(x['submitted'], 'Дата') + dt.timedelta(days=14)).isoformat(),",
     SOURCES + 'test_an_extended_deadline_is_the_one_the_platform_gives'),
    ('404-stops-the-run', 'ingest/run.py', 'except http.Missing:\n        missing(', 'except ():\n        missing(',
     STORE + 'test_a_404_does_not_stop_the_run_and_a_timeout_is_not_a_404'),
    ('timeout-as-404', 'ingest/run.py', 'except http.Missing:\n        missing(',
     'except (http.Missing, http.Unreachable):\n        missing(',
     STORE + 'test_a_404_does_not_stop_the_run_and_a_timeout_is_not_a_404'),
    ('gone-at-the-first-404', 'ingest/run.py', 'if now - since >= pipeline.HOLD:', 'if True:',
     STORE + 'test_a_missing_application_is_gone_only_after_two_reads_a_day_apart'),
    ('short-list-accepted', 'ingest/run.py', 'if len(items) < total * 0.998:', 'if False:',
     STORE + 'test_a_list_short_of_the_platforms_count_is_not_stored'),
    ('list-loss-not-held', 'ingest/run.py', 'hold_when=pipeline.missing_over(0.01))', 'hold_when=lambda old, new: 0)',
     STORE + 'test_a_list_that_lost_applications_is_held_until_a_day_later'),
    ('statistics-unchecked', 'ingest/run.py', 'pitay.check_stats(counts, pitay.parse_stats(by_institution, False))', 'pass',
     STORE + 'test_statistics_that_disagree_are_not_stored'),
    ('category-count-unchecked', 'ingest/run.py', 'if len(items) != total or', 'if False and',
     STORE + 'test_a_category_short_of_its_own_count_is_refused'),
    ('no-staff-as-zero', 'ingest/iisda.py', "out[f'staff_{key}'] = out[f'vacant_{key}'] = None",
     "out[f'staff_{key}'] = out[f'vacant_{key}'] = '0.00'", SOURCES + 'test_a_missing_staff_section_is_no_data_not_zero'),
    ('full-answer-not-split', 'ingest/ombudsman.py', 'if len(rows) < CAP:', 'if True:',
     SOURCES + 'test_a_full_answer_is_split_until_it_is_not'),
    ('value-outside-the-form', 'ingest/ombudsman.py', 'if value and value not in form[name]:', 'if False:',
     SOURCES + 'test_a_value_the_form_does_not_offer_stops'),
    ('no-decision-as-open', 'db/migrations/0001_shared.sql', "WHEN r.status = 'no_decision' THEN 'overdue'",
     "WHEN r.status = 'no_decision' THEN 'open'", STORE + 'test_the_deadline_of_the_platform_decides'),
    ('gone-published', 'db/publish/01_pub_administracia.request.sql', 'WHERE gone_at IS NULL', '',
     STORE + 'test_a_missing_application_is_gone_only_after_two_reads_a_day_apart'),
    ('pages-read-the-clean-tables', 'app/queries.py', 'FROM pub_administracia.counter ORDER BY', 'FROM administracia.counter ORDER BY',
     'tests/test_pages.py::test_pages_read_only_the_serving_layer'),
    ('no-data-as-zero', 'app/main.py', "    if v is None:\n        return 'няма данни'\n    q = Decimal",
     "    if v is None:\n        return '0'\n    q = Decimal", 'tests/test_pages.py::test_no_value_is_not_zero'),
]


def main():
    dsn = os.environ.get('ADMINISTRACIA_TEST_DSN', '')
    if 'test' not in dsn:
        raise SystemExit('ADMINISTRACIA_TEST_DSN with test database required')
    for label, file, old, new, test in CASES:
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / 'administracia'
            for name in ('ingest', 'app', 'db', 'tests'):
                shutil.copytree(ROOT / name, dest / name, ignore=shutil.ignore_patterns('__pycache__'))
            # the tests need the foundation beside the tool, with its EKATTE fixture
            shutil.copytree(ROOT.parent / 'danni', Path(td) / 'danni', ignore=shutil.ignore_patterns('__pycache__'))
            src = dest / file
            text = src.read_text(encoding='utf-8')
            if text.count(old) != 1:
                raise SystemExit(f'{label}: mutation anchor changed ({text.count(old)})')
            src.write_text(text.replace(old, new), encoding='utf-8', newline='\n')
            p = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-rs', test], cwd=dest,
                               env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}, capture_output=True, text=True)
            if p.returncode == 0 or 'failed' not in p.stdout:
                print(p.stdout[-1500:], p.stderr[-500:])
                raise SystemExit(f'{label}: test did not catch the mutation')
            print(f'{label}: caught')


if __name__ == '__main__':
    main()
