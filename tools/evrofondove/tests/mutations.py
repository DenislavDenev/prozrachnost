"""Breaks one rule at a time and expects a test to fail. EVROFONDOVE_TEST_DSN=... python tests/mutations.py"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MUTATIONS = [
    ('the refusal page accepted as data', 'ingest/http.py', "if b'Request Rejected' in head:", 'if False:'),
    ('a ten digit number accepted as EIK', 'ingest/parse.py', r"re.fullmatch(r'\d{9}|\d{13}', e)", r"re.fullmatch(r'\d{9,13}', e)"),
    ('a person with BULSTAT named', 'ingest/parse.py', "if eik_valid(uin) and name and not person_like(name):", 'if eik_valid(uin) and name:'),
    ('the counts of the answer not checked', 'ingest/parse.py', 'if seen[name] != totals[total]:', 'if False:'),
    ('no payments read as zero', 'db/publish/02_pub_evrofondove.project.sql', '(SELECT sum(a) FROM unnest(p.paid_parts) a)', 'COALESCE((SELECT sum(a) FROM unnest(p.paid_parts) a), 0)'),
    ('any difference taken for the pinned one', 'ingest/run.py', 'if agreement(rows, source, known) is not None:', 'if known or agreement(rows, source, known) is not None:'),
    ('the totals of the source not compared', 'ingest/run.py', 'if projects != s_projects:', 'return None\n    if projects != s_projects:'),
    ('a smaller answer not held', 'ingest/run.py', 'return missing\n', 'return 0\n'),
    ('a gone record not marked', 'ingest/store.py', "SET gone_at = %(now)s WHERE", "SET gone_at = NULL WHERE"),
    ('the text of a person published', 'db/publish/05_pub_evrofondove.contract.sql', "CASE WHEN e.kind = 'person' THEN NULL ELSE c.description END", 'c.description'),
]


def main():
    failed = []
    for title, path, old, new in MUTATIONS:
        file = ROOT / path
        text = file.read_text(encoding='utf-8')
        assert old in text, f'{title}: the code to break is not there'
        file.write_text(text.replace(old, new, 1), encoding='utf-8')
        try:
            code = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-x', '-p', 'no:cacheprovider', 'tests'], cwd=ROOT,
                                  capture_output=True).returncode
        finally:
            file.write_text(text, encoding='utf-8')
        print(('caught ' if code == 1 else 'MISSED ') + title)
        if code != 1:
            failed.append(title)
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
