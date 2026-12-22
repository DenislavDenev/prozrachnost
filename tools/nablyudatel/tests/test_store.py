"""The store against the test database: disappearance after two reads, the hold of a large drop, rewrites, the rhythm."""
import copy
import datetime as dt
import gzip
import json

import pytest

from ingest import pipeline, portal, run

from tests.conftest import ROOT
from tests.test_portal import DATASETS, ORGS, Fake

T0 = dt.datetime(2026, 12, 22, 22, 30, tzinfo=dt.timezone.utc)
DAY = dt.timedelta(days=1)


def data(total=None, drop=(), change=None):
    """The sweep of the fixtures; `drop` removes data sets by position, `change` edits the data."""
    orgs = [portal.slim_org(o) for o in json.loads(ORGS)["organisations"]]
    sets = [portal.slim_dataset(d) for d in json.loads(DATASETS)["datasets"]]
    sets = [d for i, d in enumerate(sets) if i not in drop]
    if total:   # many invented copies, so that one missing set is below the 1% of the hold
        sets += [dict(copy.deepcopy(sets[0]), uri=f"made-{i}", resources=[]) for i in range(total - len(sets))]
    out = {"total_records": len(sets), "org_records": 3, "orgs": orgs, "datasets": sets}
    if change:
        change(out)
    return out


def take(conn, sweep, at):
    with pipeline.run(conn, "nablyudatel", "catalog") as r:
        problems = run.apply_catalog(conn, r, sweep, at)
        problems += pipeline.run_checks(conn, r)
        published = pipeline.publish(conn, r, ROOT)
    return problems + published.problems


def one(conn, sql, *params):
    return conn.execute(sql, params).fetchone()


def test_a_data_set_is_gone_only_after_the_second_read(catalogue):
    conn = catalogue
    assert take(conn, data(200), T0) == []
    assert take(conn, data(200, change=lambda s: s["datasets"].pop()), T0 + DAY) == []
    assert one(conn, "SELECT count(*) FROM pub_nablyudatel.dataset WHERE gone_at IS NOT NULL")[0] == 0
    assert one(conn, "SELECT count(*) FROM pub_nablyudatel.event")[0] == 0
    assert take(conn, data(200, change=lambda s: s["datasets"].pop()), T0 + 2 * DAY) == []
    assert one(conn, "SELECT uri FROM pub_nablyudatel.dataset WHERE status = 'gone'")[0] == "made-194"
    assert one(conn, "SELECT kind, dataset_uri FROM pub_nablyudatel.event") == ("gone", "made-194")
    # and it comes back
    assert take(conn, data(200), T0 + 3 * DAY) == []
    assert one(conn, "SELECT count(*) FROM pub_nablyudatel.dataset WHERE gone_at IS NOT NULL")[0] == 0
    assert one(conn, "SELECT count(*) FROM nablyudatel.event WHERE kind = 'back'")[0] == 1


def test_a_second_read_the_same_day_confirms_nothing(catalogue):
    conn = catalogue
    take(conn, data(200), T0)
    short = lambda: data(200, change=lambda s: s["datasets"].pop())
    take(conn, short(), T0 + DAY)
    take(conn, short(), T0 + DAY + dt.timedelta(hours=2))
    assert one(conn, "SELECT count(*) FROM nablyudatel.dataset WHERE gone_at IS NOT NULL")[0] == 0


def test_a_large_drop_is_held_until_a_second_read(catalogue):
    conn = catalogue
    take(conn, data(200), T0)
    problems = take(conn, data(200, change=lambda s: s.update(datasets=s["datasets"][:100], total_records=100)), T0 + DAY)
    assert any("паднаха от 200 на 100" in p for p in problems)
    assert one(conn, "SELECT count(*) FROM nablyudatel.dataset WHERE missing_since IS NOT NULL OR gone_at IS NOT NULL")[0] == 0
    assert one(conn, "SELECT datasets, held_at IS NOT NULL FROM pub_nablyudatel.sweep") == (200, True)
    short = data(200, change=lambda s: s.update(datasets=s["datasets"][:100], total_records=100))
    assert take(conn, short, T0 + 2 * DAY) == []
    assert one(conn, "SELECT status FROM nablyudatel.sweep ORDER BY sweep_id DESC LIMIT 1")[0] == "confirmed"
    # the hold is over, but each set still waits for its own second read
    assert one(conn, "SELECT count(*) FROM nablyudatel.dataset WHERE gone_at IS NOT NULL")[0] == 0
    assert take(conn, short, T0 + 3 * DAY) == []
    assert one(conn, "SELECT count(*) FROM nablyudatel.dataset WHERE gone_at IS NOT NULL")[0] == 100


def test_a_rewritten_resource_is_recorded_and_told_only_for_the_sets_we_use(catalogue, monkeypatch):
    conn = catalogue
    base = data()
    ours = base["datasets"][0]
    monkeypatch.setattr(run.sources, "EGOV_SETS", {ours["uri"]: "за теста"})
    take(conn, base, T0)

    def rewrite(s):
        for d in s["datasets"][:2]:
            d["resources"][0]["version"] = "9"

    problems = take(conn, data(change=rewrite), T0 + DAY)
    assert len(problems) == 1 and "пренаписан" in problems[0] and ours["name"] in problems[0]
    assert one(conn, "SELECT count(*) FROM pub_nablyudatel.event WHERE kind = 'rewritten'")[0] == 2
    assert one(conn, "SELECT count(*) FROM nablyudatel_src.portal_resource")[0] == 7   # five new and two changed


def dates(*days):
    """Resources added on the given days before the sweep."""
    def change(s):
        d = s["datasets"][0]
        d["resources"] = [{"uri": f"r{n}", "name": "р", "version": "1", "updated": None,
                           "created": (T0 - dt.timedelta(days=n, hours=10)).isoformat()} for n in days]
    return change


@pytest.mark.parametrize("days,status,median", [
    # gaps 7, 7, 7, 1: the median is 7 days; the last gap alone (1) would call it stopped
    ((31, 24, 17, 10, 9), "ok", 7),
    ((40, 33, 26, 19, 12), "late", 7),
    ((100, 93, 86, 79), "stopped", 7),
    ((100, 93, 86), "unknown", 7),
])
def test_the_rhythm_is_the_median_of_the_gaps(catalogue, days, status, median):
    conn = catalogue
    sweep = data(change=dates(*days))
    assert take(conn, sweep, T0) == []
    got = one(conn, "SELECT status, median_days, updates FROM pub_nablyudatel.dataset WHERE uri = %s", sweep["datasets"][0]["uri"])
    assert got == (status, median, len(days))


def test_the_catalogue_is_read_from_the_portal_and_the_raw_file_has_no_personal_data(catalogue, tmp_path, monkeypatch):
    conn = catalogue
    monkeypatch.setattr(portal, "PER_PAGE", 2)
    (tmp_path / "index.jsonl").write_text(json.dumps({"at": "2026-12-22T02:50:00Z", "source": "egov",
        "key": json.loads(DATASETS)["datasets"][0]["resource"].popitem()[0], "file": "egov/x", "sha256": "a" * 64, "bytes": 1}) + "\n",
        encoding="utf-8")
    with pipeline.run(conn, "nablyudatel", "catalog") as r:
        assert run.read_catalog(conn, r, http=Fake(), now=T0, archive=tmp_path, raw_dir=tmp_path / "raw") == []
        pipeline.publish(conn, r, ROOT)
    path = one(conn, "SELECT f.path FROM ops.load l JOIN ops.raw_file f USING (raw_file_id) WHERE l.tool = 'nablyudatel'")[0]
    assert "@" not in gzip.open(path, "rt", encoding="utf-8").read()
    assert one(conn, "SELECT datasets, orgs, total_records FROM pub_nablyudatel.sweep") == (5, 3, 5)
    assert one(conn, "SELECT count(*) FROM pub_nablyudatel.resource WHERE copies = 1")[0] == 1


def test_the_register_of_the_archive_does_not_count_the_raw_files_of_the_catalogue(catalogue, tmp_path, monkeypatch):
    from archive import register
    conn = catalogue
    (tmp_path / "index.jsonl").write_text("", encoding="utf-8")
    monkeypatch.setattr(portal, "PER_PAGE", 2)
    with pipeline.run(conn, "nablyudatel", "catalog") as r:
        run.read_catalog(conn, r, http=Fake(), now=T0, archive=tmp_path, raw_dir=tmp_path / "raw")
    assert register.compare(conn, tmp_path)["extra"] == 0


def test_the_tools_keep_what_was_known_when_one_stops_answering(catalogue):
    conn = catalogue
    hub = json.dumps({"tools": [{"slug": "sreda", "status": "new", "url_default": "https://s.example"}]}).encode()
    listed = json.dumps([{"source": "iag", "label": "ИАГ", "last_ok": "2026-12-22T06:25:00Z", "status": "ok", "rows": 3}]).encode()

    def answers(sources_json):
        def get(url):
            if url.endswith("/tools.json"):
                return hub
            if sources_json is None:
                raise OSError("connection refused")
            return sources_json
        return get

    def step(get, at):
        with pipeline.run(conn, "nablyudatel", "tools") as r:
            problems = run.read_tools(conn, r, get=get, now=at, hub="https://hub.example")
            pipeline.publish(conn, r, ROOT)
        return problems

    assert step(answers(listed), T0) == []
    problems = step(answers(None), T0 + dt.timedelta(hours=1))
    assert len(problems) == 1 and "sreda" in problems[0]
    status, last_ok = one(conn, "SELECT status, last_ok FROM pub_nablyudatel.tool_source")
    assert status == "unreachable" and last_ok == dt.datetime(2026, 12, 22, 6, 25, tzinfo=dt.timezone.utc)


def test_the_tools_step_publishes_before_the_first_sweep(catalogue):
    """The rules of the catalogue hold on an empty catalogue: the hourly lane runs before the daily one."""
    with pipeline.run(catalogue, "nablyudatel", "check") as r:
        assert pipeline.run_checks(catalogue, r) == []
