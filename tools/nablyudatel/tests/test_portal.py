"""The parser of the portal and of the answers of the tools, on real answers (names and e-mails replaced)."""
import datetime as dt
import json
import urllib.error
from pathlib import Path

import pytest

from ingest import portal, tools
from ingest.pipeline import ShapeError

FIX = Path(__file__).resolve().parent / "fixtures" / "portal"
DATASETS = (FIX / "datasets.json").read_bytes()
ORGS = (FIX / "organisations.json").read_bytes()


class Fake:
    """The portal: one page of organisations and the data sets split into pages."""

    def __init__(self, datasets=DATASETS, per=2):
        d = json.loads(datasets)
        self.rows, self.total, self.per, self.calls = d["datasets"], d["total_records"], per, []

    def post(self, method, body):
        self.calls.append((method, body["page_number"]))
        if method == "listOrganisations":
            return ORGS
        n = body["page_number"]
        return json.dumps({"success": True, "total_records": self.total,
                           "datasets": self.rows[(n - 1) * self.per:n * self.per]}).encode()


@pytest.fixture(autouse=True)
def small_pages(monkeypatch):
    monkeypatch.setattr(portal, "PER_PAGE", 2)


def test_sweep_of_real_answers_reads_every_page_and_keeps_no_personal_data():
    data = portal.sweep(Fake())
    assert data["total_records"] == 5 and len(data["datasets"]) == 5 and len(data["orgs"]) == 3
    raw = portal.encode(data).decode()
    assert "@" not in raw and "Примерно Лице" not in raw and "author" not in raw and "support" not in raw
    d = next(x for x in data["datasets"] if x["uri"] == "5d6a1858-d317-4430-9e97-5ecf17a17458")
    assert d["org_id"] == 358 and d["terms_id"] == 1 and len(d["resources"]) == 1
    # the portal's clock is in Sofia: 16:23:26 in December is 14:23:26 UTC
    assert dt.datetime.fromisoformat(d["updated"]).astimezone(dt.timezone.utc).hour == 14


def test_an_unknown_field_stops_the_sweep():
    d = json.loads(DATASETS)
    d["datasets"][0]["owner_phone"] = "0888"
    with pytest.raises(ShapeError, match="owner_phone"):
        portal.sweep(Fake(json.dumps(d).encode()))


def test_a_sweep_that_does_not_cover_the_counter_is_refused():
    fake = Fake()
    fake.total = 9   # the portal says 9, five were given
    with pytest.raises(ShapeError, match="прочетени 5"):
        portal.sweep(fake)


@pytest.mark.parametrize("raw", [b"<!DOCTYPE html><html>", b'{"success": false}', b"", DATASETS[:300],
                                 b'{"success": true, "total_records": 0, "datasets": []}'])
def test_what_is_not_a_list_is_refused(raw):
    with pytest.raises(ShapeError):
        portal.page(raw, "datasets", portal.slim_dataset)


@pytest.mark.parametrize("code,headers,refused", [(403, {}, True), (429, {}, True), (429, {"Retry-After": "7"}, False)])
def test_403_is_final_and_retry_after_is_honoured(monkeypatch, code, headers, refused):
    waits, calls = [], []

    def opener(req, timeout):
        calls.append(req.headers["User-agent"])
        raise urllib.error.HTTPError(req.full_url, code, "no", headers, None)

    monkeypatch.setattr(portal.urllib.request, "urlopen", opener)
    http = portal.Http(pause=0, sleep=waits.append)
    with pytest.raises(portal.Refused if refused else urllib.error.HTTPError):
        http.post("listDatasets", {})
    assert len(calls) == (1 if refused else 3) and calls[0] == portal.UA
    if not refused:
        assert 7 in waits


def test_the_answers_of_the_tools():
    listed = [{"source": "iag", "label": "ИАГ", "last_ok": "2026-12-22T06:25:00+00:00", "status": "loaded", "rows": 3, "url": "u"}]
    [row] = tools.parse(json.dumps(listed).encode(), "sreda")
    assert row["rows"] == 3 and row["last_ok"].year == 2026
    [row] = tools.parse(json.dumps({"tool": "pazar", "problems": ["x"], "days": []}).encode(), "pazar")
    assert row["status"] == "error" and row["last_ok"] is None   # the tool gives no time: none is invented
    [row] = tools.parse(json.dumps({"data": [{"resource": "r1", "status": "ok", "last_ok": None}]}).encode(), "zakoni")
    assert row["source"] == "r1"
    for bad in (b"<html>", b"[]", b'{"a": 1}', json.dumps(listed * 2).encode(), b'[{"status": "ok"}]'):
        with pytest.raises(ShapeError):
            tools.parse(bad, "x")


def test_only_working_tools_of_the_hub_are_read():
    reg = {"tools": [{"slug": "a", "status": "active", "url_default": "https://a.example/"}, {"slug": "b", "status": "soon"},
                     {"slug": "nablyudatel", "status": "new", "url_default": "https://n.example"}]}
    assert tools.tool_urls(json.dumps(reg).encode()) == {"a": "https://a.example"}
