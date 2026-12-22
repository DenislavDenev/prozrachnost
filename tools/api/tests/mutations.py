"""Mutation check of the tests (STANDARD 1А.7): each rule that guards the data is broken on purpose in a copy of
the tool and the named tests must fail. Run from the tool folder, with the test database:

    API_TEST_DSN=dbname=api_test python tests/mutations.py

Prints one line per mutation and exits 1 when a mutation survives (the tests did not notice it).
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
T = "tests/test_api.py"
# the tests build the database from these folders beside the tool
BESIDE = ("danni", "naselenie", "byudzhet", "obrazovanie", "zakoni")

MUTATIONS = [
    ("a view over a set that may not be handed out is refused", "ingest/run.py",
     "        if bad:\n", "        if False:\n",
     f"{T}::test_a_view_over_a_set_that_may_not_be_handed_out_is_refused_and_nothing_changes"),
    ("the key of a resource is unique", "db/views/byudzhet_state_lines.sql",
     "-- key: period_end, row_no", "-- key: period_end",
     f"{T}::test_the_key_of_a_resource_is_the_key_of_its_first_table {T}::test_the_pages_walk_every_row_once"),
    ("the next page starts after the last key", "app/main.py",
     "'({}) > ({})'", "'({}) >= ({})'",
     f"{T}::test_the_pages_walk_every_row_once"),
    ("an unknown filter is an error, not ignored", "app/main.py",
     "    if unknown:\n", "    if False:\n",
     f"{T}::test_a_wrong_request_is_a_problem_not_an_empty_answer"),
    ("a CSV cell is not a formula", "app/main.py",
     '        return "\'" + value\n', "        return value\n",
     f"{T}::test_the_csv_has_the_rows_the_licence_and_no_formulas"),
    ("an answer is kept only for the same version", "app/main.py",
     "request.headers.get('if-none-match') == headers['ETag']", "request.headers.get('if-none-match')",
     f"{T}::test_an_answer_is_kept_until_the_publication_moves"),
    ("one address has a limit", "app/main.py",
     "        if len(q) >= most:\n", "        if False:\n",
     f"{T}::test_one_address_has_a_limit"),
]


def pytest(root, tests):
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *tests], cwd=root,
                          capture_output=True, text=True)


def main():
    # the same tests on the unbroken code must pass and none be skipped, else a broken environment (no database,
    # a missing package) would count every mutation as caught
    tests = sorted({t for *_, ts in MUTATIONS for t in ts.split()})
    r = pytest(ROOT, tests)
    if r.returncode != 0 or "SKIPPED" in r.stdout:
        print("the tests do not pass on the unbroken code, no mutation is checked:\n" + r.stdout[-2000:] + r.stderr[-1000:])
        sys.exit(1)
    print(f"baseline {r.stdout.strip().splitlines()[-1]}")
    survived = 0
    for name, path, old, new, tests in MUTATIONS:
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "api"
            ignore = shutil.ignore_patterns("__pycache__", ".pytest_cache", "data")
            shutil.copytree(ROOT, copy, ignore=ignore)
            for other in BESIDE:
                shutil.copytree(ROOT.parent / other, Path(tmp) / other, ignore=ignore)
            f = copy / path
            src = f.read_text(encoding="utf-8")
            assert src.count(old) == 1, f"{name}: the code to break is not found once in {path}"
            f.write_text(src.replace(old, new), encoding="utf-8")
            r = pytest(copy, tests.split())
            caught = r.returncode != 0
            survived += not caught
            print(f"{'caught  ' if caught else 'SURVIVED'} {name}: {r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-200:]}")
    sys.exit(1 if survived else 0)


if __name__ == "__main__":
    main()
