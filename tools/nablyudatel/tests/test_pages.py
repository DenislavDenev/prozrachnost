"""The pages, JSON and CSV against a database filled from the fixtures."""
import inspect
import re

import pytest

pytest.importorskip("httpx2")
from fastapi.testclient import TestClient

from app import main, queries

from tests.test_store import DAY, T0, data, dates, take

PAGES = ["/", "/organizacii", "/organizacii/358", "/nabori", "/nabori?s=ok", "/nabori?s=unknown", "/izchezvashti", "/nashite",
         "/sources", "/how"]


@pytest.fixture
def client(catalogue, dsn, monkeypatch):
    take(catalogue, data(200, change=dates(100, 93, 86, 79)), T0)
    for n in (1, 2):
        take(catalogue, data(200, change=lambda s: s["datasets"].pop()), T0 + n * DAY)
    monkeypatch.setattr(queries, "DSN", dsn)
    return TestClient(main.app)


def test_every_page_renders_with_the_shared_header_and_footer(client):
    uri = data()["datasets"][0]["uri"]
    for url in PAGES + [f"/nabori/{uri}", "/nabori/made-194"]:
        r = client.get(url)
        assert r.status_code == 200, url
        assert "Обратна връзка" in r.text and "Подкрепи проекта" in r.text and "Всички инструменти" in r.text, url
        assert chr(0x2014) not in r.text, url
        assert r.headers["X-Publication"], url
    assert client.get("/healthz").json()["ok"] is True
    assert client.get("/favicon.svg").status_code == 200


def test_every_table_has_a_csv_and_the_json_of_the_sources(client):
    uri = data()["datasets"][0]["uri"]
    for url in ["/organizacii.csv", "/organizacii/358/nabori.csv", "/nabori.csv?s=stopped", f"/nabori/{uri}/resursi.csv",
                "/events.csv", "/izchezvashti.csv", "/resursi-izcheznali.csv", "/nashite.csv", "/nashite-nabori.csv", "/sources.csv"]:
        r = client.get(url)
        assert r.status_code == 200 and r.text.startswith("﻿"), url
    assert "made-194" in client.get("/izchezvashti.csv").text
    [s] = client.get("/sources.json").json()
    assert s["source"] == "catalog" and s["rows"] == 199 and s["status"] == "ok"
    series = client.get("/api/series.json").json()["series"]
    assert series[0]["points"] == [["2026-12-25", 1]]


def test_the_search_by_state_narrows_the_page_and_the_csv_alike(client, monkeypatch):
    assert "made-194" in client.get("/nabori?s=gone").text
    monkeypatch.setattr(main, "SHOWN", 1)
    assert "Показани са първите 1" in client.get("/nabori?s=unknown").text
    name = data()["datasets"][0]["name"]
    assert len(client.get("/nabori.csv", params={"s": "gone", "q": name[:20].upper()}).text.splitlines()) == 2
    assert len(client.get("/nabori.csv", params={"s": "gone", "q": "няма такова"}).text.splitlines()) == 1


def test_a_formula_in_a_name_stays_text():
    assert main.cell("=1+1") == "'=1+1"


@pytest.mark.parametrize("url", ["/organizacii/1", "/nabori/none", "/nabori?s=x", "/organizacii/1/nabori.csv"])
def test_what_does_not_exist_is_not_a_page(client, url):
    assert client.get(url).status_code == 404, url


def test_no_value_is_not_zero():
    assert main.number(None) == "няма данни" and main.days(None) == "няма данни"


def test_pages_read_only_the_serving_layer():
    sql = inspect.getsource(queries)
    assert not re.search(r"(FROM|JOIN)\s+(nablyudatel|nablyudatel_src|ops|core)\.", sql)
