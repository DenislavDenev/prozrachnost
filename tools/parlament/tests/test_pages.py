"""Every page rendered through the app, on an empty database and on two real sittings (AGENTS 4): a template error is a
500 for everyone, "няма данни" is never a 0, and every value in the lede is bold (AGENTS 7).

Runs only when PARLAMENT_TEST_DSN points at a disposable database (it is wiped). The pages read the serving layer
pub_parlament only, so every test publishes what it loaded.
"""
import os
import re

import pytest

DSN = os.environ.get("PARLAMENT_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="PARLAMENT_TEST_DSN not set")

PAGES = ["/", "/glasuvaniya", "/glasuvaniya?q=кодекс", "/glasuvaniya?ns=52", "/deputati", "/grupi", "/sources", "/how",
         "/zasedaniya", "/tarsene", "/sabraniya", "/zakonoproekti"]
# the pages of the sittings, the stenogram and the people, on the two real sittings (31.07.2026 with its stenogram)
MORE = ["/zasedaniya?g=2026", "/zasedaniya?ns=52", "/zasedanie/11159", "/zasedanie/11174", "/zasedanie/11159/stenograma",
        "/izkazvane/11159/3", "/tarsene?q=заседание", "/tarsene?q=заседание&ns=52", "/tarsene?q=нищо-такова", "/grupa/52/ПБ",
        "/grupi?ns=52&date=2026-08-01", "/chovek/5237", "/chovek/4842", "/zakonoproekti", "/zakonoproekti?q=кодекс&st=neprieti",
        "/zakonoproekt/167546"]


def publish(conn):
    from ingest import run
    assert run.publish(conn) == []


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from app import main
    return TestClient(main.app)


@pytest.fixture
def loaded(conn):
    """The two real sittings, the people and the bills, published: the pages read the serving layer only."""
    from tests.test_store import FX, Source, everyone, run
    src = Source()
    src.files["pl-sten/11159"] = (FX / "sten-310726-text.json").read_bytes()
    run(conn, src)
    everyone(conn, src)
    publish(conn)
    return conn


def test_every_page_renders_on_an_empty_database(client, conn):
    publish(conn)
    for path in [p for p in PAGES if "ns=" not in p]:
        r = client.get(path)
        assert r.status_code == 200, path
        assert "Още няма" in r.text or path in ("/sources", "/how", "/tarsene", "/sabraniya"), path
    assert client.get("/glasuvane/1/1").status_code == 404 and client.get("/glasuvaniya?ns=52").status_code == 404
    assert client.get("/deputati/52/1").status_code == 404
    for path in ("/zasedanie/1", "/zasedanie/1/stenograma", "/izkazvane/1/1", "/chovek/1", "/grupa/52/ПБ", "/zasedaniya?ns=52"):
        assert client.get(path).status_code == 404, path
    assert client.get("/healthz").json() == {"ok": True}


def test_every_page_renders_on_real_sittings(client, loaded):
    for path in PAGES + MORE + ["/glasuvane/11174/2", "/deputati/52/3839", "/glasuvaniya?ns=52&q=нищо такова"]:
        r = client.get(path)
        assert r.status_code == 200, path
        assert "None" not in r.text and "nan" not in r.text, path
    assert client.get("/glasuvaniya?ns=40").status_code == 404
    assert client.get("/glasuvane/11174/99").status_code == 404
    for path in ("/zasedanie/11174/stenograma", "/izkazvane/11159/999", "/grupa/52/НЯМА", "/zasedaniya?g=1700"):
        assert client.get(path).status_code == 404, path


def test_the_lede_says_every_value_in_bold(client, loaded):
    for path in ("/", "/glasuvaniya", "/deputati", "/grupi", "/glasuvane/11174/2", "/deputati/52/3839", "/zasedaniya",
                 "/zasedanie/11159", "/grupa/52/ПБ", "/chovek/5237", "/chovek/4842", "/zakonoproekti", "/zakonoproekt/167546"):
        lede = re.search(r'<p class="lede">(.*?)</p>', client.get(path).text, re.S).group(1)
        # what is not a value: the dates, the years, the assembly's number
        rest = re.sub(r"<b>.*?</b>|\b\d\d\.\d\d\.\d{4}\b|\b\d{1,2} [а-я]+ (18|19|20)\d\d\b|\b(18|19|20)\d\d\b|\d+-(во|ро|о) ", "",
                      re.sub(r"<(?!/?b>)[^>]+>", "", re.sub(r"<span[^>]*>.*?</span>", "", lede)))
        assert "<b>" in lede and not re.search(r"\d", rest), (path, lede)


def test_the_vote_page_the_hall_and_the_csv(client, loaded):
    html = client.get("/glasuvane/11174/2").text
    assert "ЗИД на Наказателния кодекс – първо гласуване" in html and "<b>183 за</b>" in html
    assert 'data-vote="/api/glasuvane/11174/2.json"' in html
    j = client.get("/api/glasuvane/11174/2.json").json()
    assert j["totals"] == {"yes": 183, "no": 10, "abstain": 0, "voted": 193} and len(j["seats"]) == 240
    assert j["groups"][0] == {"grp": "ПБ", "name": "Прогресивна България", "color": "#034A3F"}
    assert {s["code"] for s in j["seats"]} <= {"+", "-", "=", "0"}
    assert next(s for s in j["seats"] if s["mp"] == 3839) == {"mp": 3839, "name": "Стефан Апостолов Апостолов", "grp": "ГЕРБ-СДС", "code": "+"}
    assert html.count('class="v0"') == 183 and html.count('class="v2"') == 10          # a dot per MP: for, against
    rows = client.get("/csv/glasuvane/11174/2.csv").text.splitlines()
    assert len(rows) == 241 and rows[0].lstrip("﻿") == "депутат,група,код,вот"
    assert len(client.get("/csv/glasuvaniya-52.csv").text.splitlines()) == 1 + 15
    assert len(client.get("/csv/deputati-52.csv").text.splitlines()) == 1 + 240


def test_the_mp_page_and_its_strip(client, loaded):
    html = client.get("/deputati/52/3839").text
    assert "Стефан Апостолов Апостолов" in html and 'data-strip="/api/deputat/52/3839.json"' in html
    v = client.get("/api/deputat/52/3839.json").json()["votes"]
    assert len(v) == 15 and v[0][2] == "2026-07-31" and v[-1][2] == "2026-09-24"
    assert [x[3] for x in v if x[2] == "2026-09-24"] == list("++++=000000")


def test_the_hall_of_the_assembly(client, loaded):
    j = client.get("/api/zala/52.json").json()
    assert sum(g["n"] for g in j["groups"]) == 240
    assert j["groups"][0] == {"grp": "ПБ", "n": 131, "name": "Прогресивна България", "color": "#034A3F"}
    assert client.get("/api/zala/40.json").status_code == 404
    assert client.get("/api/grupi/52/edinstvo.json").status_code == 200


def test_the_sitting_its_video_and_its_stenogram(client, loaded):
    html = client.get("/zasedanie/11159").text
    assert "Заседание от 31 юли 2026 г." in html and "archive-2026_07_31_1.mp4" in html
    assert 'href="/zasedanie/11159/stenograma" target="_blank"' in html              # the stenogram opens in a new tab
    assert html.count('class="sp') == 39 and 'id="i1"' in html and 'href="/chovek/5237"' in html   # the chair is linked
    assert '<em class="stage">' in html                                            # "(Звъни.)" and the like set apart
    assert "/glasuvane/11159/" in html                                             # the votes of the day
    steno = client.get("/zasedanie/11159/stenograma").text
    assert steno.count('class="sp') == 39
    one = client.get("/izkazvane/11159/3").text
    assert 'id="i3"' in one and 'id="i2"' in one and 'id="i4"' in one            # with the one before and after
    empty = client.get("/zasedanie/11174").text                                    # not published yet
    assert "до 7 дни" in empty and 'class="sp' not in empty
    assert "/zasedanie/11159" in client.get("/zasedaniya?g=2026").text


def test_the_search_the_person_and_the_group(client, loaded):
    html = client.get("/tarsene?q=заседани").text                                  # by the beginning of the word
    assert "<mark>" in html and "/izkazvane/11159/" in html
    assert "Няма изказвания" in client.get("/tarsene?q=нищо-такова").text
    p = client.get("/chovek/4842").text                                            # Атанас Атанасов: the 51st and the 52nd
    assert "Атанас Петров Атанасов" in p and "51-во НС" in p and "52-ро НС" in p
    g = client.get("/grupa/52/ПБ").text
    assert "Прогресивна България" in g and 'data-src="/api/grupa/52/%D0%9F%D0%91.json"' in g
    j = client.get("/api/grupa/52/ПБ.json").json()["series"][0]
    assert j["color"] == "#034A3F" and [x[0] for x in j["points"]] == ["2026-07-31", "2026-09-24"]
    assert client.get("/api/zala/52.json?date=2026-08-01").json()["date"] == "2026-08-01"


def test_the_bill_page_and_its_link_from_the_vote(client, loaded):
    html = client.get("/zakonoproekt/167546").text
    assert "Министерския съвет" in html and "Позицията на групите" in html and "/glasuvane/11174/2" in html
    assert 'href="/zakonoproekt/167546"' in client.get("/glasuvane/11174/2").text
    assert client.get("/zakonoproekt/1").status_code == 404


def test_the_pages_read_the_serving_layer_only_and_say_its_version(client, loaded):
    """No query of the app names the ingest side; every answer says the publication it is of, and the number moves only
    when a publication changes something."""
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "app" / "main.py").read_text(encoding="utf-8")
    assert not re.search(r"(parlament|parlament_src|ops|core|live)\.", src)
    first = client.get("/glasuvane/11174/2")
    n = int(first.headers["X-Publication"])
    assert first.headers["ETag"] == f'W/"pub-{n}"' and "Last-Modified" in first.headers
    publish(loaded)                                                                  # nothing changed: no new number
    assert client.get("/").headers["X-Publication"] == str(n)
    loaded.execute("UPDATE parlament.item SET topic = 'друга тема' WHERE sitting = 11174 AND no = 2")
    assert "друга тема" not in client.get("/glasuvane/11174/2").text              # not before it is published
    publish(loaded)
    after = client.get("/glasuvane/11174/2")
    assert int(after.headers["X-Publication"]) > n and "друга тема" in after.text


def test_a_name_of_someone_who_is_not_an_mp_has_no_key(loaded):
    """A minister, the president or a guest who speaks keeps the name the stenogram gives, never a profile: the database
    refuses it on both sides."""
    import psycopg
    for schema in ("parlament", "pub_parlament"):
        with pytest.raises(psycopg.errors.CheckViolation):
            with loaded.transaction():
                loaded.execute(f"UPDATE {schema}.speech SET role = 'министър', profile = 5237 WHERE sitting = 11159 AND no = 3")


def test_a_daily_step_compares_only_the_sittings_it_read(loaded):
    """The step `sittings` reads the months from `since` on and publishes the large tables only for their sittings: a
    change of an older sitting waits for a publication of the whole layer (people, recheck, build, a deploy)."""
    import datetime as dt
    from ingest import run
    loaded.execute("UPDATE parlament.vote SET code = '-' WHERE sitting = 11174 AND item = 2 AND mp = 3839")      # 24.09.2026
    loaded.execute("UPDATE parlament.speech SET text = 'друг текст' WHERE sitting = 11159 AND no = 3")          # 31.07.2026
    assert run.publish(loaded, {"since": dt.date(2026, 9, 1)}) == []
    one = lambda sql: loaded.execute(sql).fetchone()[0]   # noqa: E731
    assert one("SELECT code FROM pub_parlament.vote WHERE sitting = 11174 AND item = 2 AND mp = 3839") == "-"
    assert one("SELECT text FROM pub_parlament.speech WHERE sitting = 11159 AND no = 3") != "друг текст"
    assert run.publish(loaded) == []
    assert one("SELECT text FROM pub_parlament.speech WHERE sitting = 11159 AND no = 3") == "друг текст"


# the lists whose rows can be equal in everything the reader sees: a namesake, two votes of one minute
TIES = ["/", "/glasuvaniya", "/deputati", "/grupi", "/grupa/52/ПБ", "/glasuvane/11174/2", "/deputati/52/3839", "/sources",
        "/zakonoproekti", "/zakonoproekt/167546", "/chovek/5237", "/sabraniya", "/csv/deputati-52.csv",
        "/csv/glasuvane-11174-2.csv", "/api/glasuvane/11174/2.json", "/api/grupa/52/ПБ.json"]


def reverse_rows(conn):
    """Every serving table written again, the last row first: what a rebuild of the layer may do."""
    from tests.conftest import SERVING
    for t in SERVING:
        conn.execute(f"CREATE TEMP TABLE keep AS SELECT * FROM pub_parlament.{t}")
        conn.execute(f"TRUNCATE pub_parlament.{t}")
        conn.execute(f"INSERT INTO pub_parlament.{t} SELECT * FROM keep ORDER BY ctid DESC")
        conn.execute("DROP TABLE keep")


def test_the_order_does_not_depend_on_where_the_rows_lie(client, loaded, monkeypatch):
    # read in the order of the table, not of an index: the sort alone decides between equal rows
    monkeypatch.setenv("PGOPTIONS", "-c enable_indexscan=off -c enable_indexonlyscan=off")
    loaded.execute("UPDATE pub_parlament.mp SET name = 'Иван Иванов Иванов'")
    loaded.execute("UPDATE pub_parlament.mp_stat SET name = 'Иван Иванов Иванов'")
    loaded.execute("UPDATE pub_parlament.item SET at = date_trunc('day', at)")
    before = {p: client.get(p).text for p in TIES}
    reverse_rows(loaded)
    after = {p: client.get(p).text for p in TIES}
    assert [p for p in TIES if before[p] != after[p]] == []
