"""Breaks the rules of the archive and of its register one at a time; each must make the tests fail.

    python tests/mutations.py    # from tools/nablyudatel; exit 1 when a mutation survives
"""
import subprocess
import sys
from pathlib import Path

MUTATIONS = [
    ("archive/core.py", 'if seen.get(key, {}).get("sha") == sha:', "if False:"),                     # the same answer twice
    ("archive/core.py", 'if fmt != "html" and (head.startswith', "if False and (head.startswith"),   # an error page kept
    ("archive/run.py", "if err and err >= ok:", 'if err and err > "9":'),                            # a failure not reported
    ("archive/sources.py", "if data == home:", "if False:"),                                          # ЕРИК's home page as a report
    ("archive/sources.py", 'return m.group(3) if m.group(1) == m.group(2) else (m.group(4) or "")', "return m.group(0)"),
    ("archive/sources.py", "if newest is None or date.fromisoformat(newest) < last - timedelta(days=3):", "if newest is None:"),
    # the register (these need NABLYUDATEL_TEST_DSN; without it the tests skip and the mutation survives)
    ("archive/register.py", "if have[k] > 0:", "if have[k] >= 0:"),                                     # a line never registered
    ("archive/register.py", 'expect_sha=e["sha256"])', "expect_sha=None)"),                              # a file that is not its line
    ("archive/register.py", "        lines.pop()   # cut: written while we read", "        pass"),         # a half-written line read
    ("archive/register.py", "            missing += 1", "            pass"),                              # parity blind to a missing line
    ("archive/register.py", "max(finished_at) FILTER (WHERE status = 'failed')", "max(finished_at) FILTER (WHERE false)"),  # failed runs unseen
    ("archive/register.py", "if conn.execute(\"SELECT 1 FROM ops.run", "if False and conn.execute(\"SELECT 1 FROM ops.run"),  # state imported twice
    ("archive/sources.py", "        except Exception as e:   # one address down", "        except (Bad, Blocked) as e:   # one address down"),
    ("archive/run.py", 'if c["missing"] or c["extra"] or c["size_differs"]:', "if False:"),            # register lag not reported
    ("archive/run.py", "                if r is not None:", "                if False:"),                 # a run's new lines not registered
    ("archive/register.py", "                    if path.stat().st_size != e[\"bytes\"]:", "                    if False:"),   # the move blind to a changed file
    ("archive/sources.py", "and max(years) >= IAOS_FROM", ""),                                        # old or other sets read
    ("archive/sources.py", "    if seen < int(answer.get(\"total_records\") or 0):", "    if False:"),   # a cut listing taken as whole
    # the catalogue (these need NABLYUDATEL_TEST_DSN too)
    ("ingest/portal.py", "    if new or missing:", "    if missing:"),                                     # a new field, maybe of persons, passes
    ("ingest/portal.py", 'return {"uri": _text(d["uri"], "uri"),', 'return {"author": d.get("author_email"), "uri": _text(d["uri"], "uri"),'),
    ("ingest/portal.py", "    if not min(totals) <= len(rows) <= max(totals):", "    if False:"),          # a cut crawl taken as whole
    ("ingest/portal.py", "if e.code == 403 or (e.code == 429 and not retry):", "if False:"),             # a refusal retried
    ("ingest/store.py", "CONFIRM = dt.timedelta(hours=20)", "CONFIRM = dt.timedelta(0)"),                 # gone on the same day
    ("ingest/store.py", "datasets >= (1 - DROP) * last[1]:", "datasets >= 0:"),                           # a large drop taken at once
    ("db/publish/03_pub_nablyudatel.dataset.sql", "> 3 * c.median_days", "> 100 * c.median_days"),       # a stopped set called late
    ("db/migrations/0001_catalogue.sql", "(percentile_cont(0.5) WITHIN GROUP (ORDER BY gap))", "(min(gap))"),  # rhythm not the median
    ("archive/register.py", 'CATALOGUE = ["catalog", "tools"]', "CATALOGUE = []"),                        # its raw files break the parity
    ("ingest/store.py", "if not hit:", "if True:"),                                                       # a silent tool loses its history
    ("app/main.py", "return 'няма данни' if v is None else f'{v:,.0f}'", "return '0' if v is None else f'{v:,.0f}'"),
]


def pytest():
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"], capture_output=True).returncode


if __name__ == "__main__":
    assert pytest() == 0, "the tests fail before any mutation"
    survived = 0
    for f, a, b in MUTATIONS:
        p = Path(f)
        s = p.read_text(encoding="utf-8")
        assert a in s, f"not found in {f}: {a}"
        try:
            p.write_text(s.replace(a, b), encoding="utf-8")
            caught = pytest() != 0
        finally:
            p.write_text(s, encoding="utf-8")
        survived += not caught
        print("caught  " if caught else "SURVIVED", f, a[:60])
    sys.exit(1 if survived else 0)
