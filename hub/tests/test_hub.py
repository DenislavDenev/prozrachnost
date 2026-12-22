import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app as hub  # noqa: E402

client = TestClient(hub.app)
REG = json.loads((ROOT / "tools.json").read_text(encoding="utf-8"))


@pytest.fixture
def soon(monkeypatch):
    """Every tool works now; the page of a tool in preparation is still tested, on one marked so for the test."""
    monkeypatch.setitem(hub.TOOLS["obshtina"], "status", "soon")


def test_registry_shape():
    tools = REG["tools"]
    assert len(tools) == 27
    assert len({t["slug"] for t in tools}) == 27
    keys = {g["key"] for g in REG["groups"]}
    assert keys == {"pari", "vlast", "obshtestvo", "sreda", "pazari", "obshti"}
    for t in tools:
        assert t["group"] in keys and t["status"] in ("active", "new", "soon")
        if t["status"] == "soon":
            assert len(t["questions"]) >= 3 and t["sources"]


def test_home_lists_every_tool_by_category():
    html = client.get("/").text
    for g in REG["groups"]:
        assert f'id="{g["key"]}"' in html and f'href="#{g["key"]}"' in html
    for t in REG["tools"]:
        assert t["name"] in html
        if t["status"] == "soon":
            assert f'href="/instrumenti/{t["slug"]}"' in html
    assert "brand-mark" not in html  # the header is the name and a green dot, nothing else
    assert 'прозрачност<span class="brand-dot">.</span>' in html


def test_live_cards_link_out():
    html = client.get("/").text
    assert 'href="https://tender.denev.work"' in html
    assert 'href="https://obrazovanie.denev.work"' in html
    assert "localhost" not in html                       # every card that works has its address in the network
    assert hub.TOOLS["obrazovanie"]["status"] == "new"
    assert 'href="https://byudzhet.denev.work"' in html
    assert hub.TOOLS["byudzhet"]["status"] == "active"


def test_tool_page_and_404(soon):
    r = client.get("/instrumenti/obshtina")
    assert r.status_code == 200
    for s in next(t for t in REG["tools"] if t["slug"] == "obshtina")["sources"]:
        assert s["url"] in r.text
    assert client.get("/instrumenti/nyama").status_code == 404
    assert client.get("/instrumenti/tender").status_code == 404  # working tools have their own site


def test_json_and_health():
    assert client.get("/tools.json").json()["groups"] == REG["groups"]
    assert client.get("/healthz").json()["tools"] == 27


@pytest.mark.parametrize("t", REG["tools"], ids=lambda t: t["slug"])
def test_illustrations(t):
    from PIL import Image
    p = ROOT / "static" / "illustrations" / f"{t['slug']}.webp"
    im = Image.open(p)
    assert im.format == "WEBP" and im.size == (1200, 720)  # 5:3, the card and page boxes
    assert im.mode == "RGBA" and im.getpixel((2, 2))[3] == 0  # transparent ground, the card gives the colour
    assert p.stat().st_size < 150_000


def test_broken_registry_refuses_to_start(tmp_path):
    bad = dict(REG, tools=REG["tools"] + [dict(REG["tools"][1])])  # duplicate slug
    p = tmp_path / "tools.json"
    p.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(AssertionError):
        hub.load_registry(p)


@pytest.mark.parametrize("path", ["/", "/instrumenti/obshtina", "/podkrepi"])
def test_feedback_is_last_in_the_header_and_support_last_in_the_footer(soon, path):
    html = client.get(path).text
    header = html.split("<header", 1)[1].split("</header>", 1)[0]
    assert header.rstrip().endswith("</script></div>") and 'popovertarget="fb-pop"' in header
    footer = html.split("<footer", 1)[1].split("</footer>", 1)[0]
    assert footer.endswith('<a class="fb-support" href="/podkrepi">Подкрепи проекта</a>')


def test_support_page_waits_for_stripe_then_redirects(monkeypatch):
    assert "Stripe" in client.get("/podkrepi").text
    monkeypatch.setenv("SUPPORT_URL", "https://donate.stripe.com/test")
    r = client.get("/podkrepi", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "https://donate.stripe.com/test"


def test_feedback_post_answers_json_and_plain_form(monkeypatch, tmp_path):
    import feedback
    sent = []
    monkeypatch.setattr(feedback, "post", lambda repo, p: sent.append((repo, p)) or True)
    feedback._hits.clear()
    r = client.post("/feedback", data={"kind": "idea", "text": "още един инструмент", "page": "http://hub/"},
                    headers={"Accept": "application/json"})
    assert r.status_code == 200 and r.json()["ok"] and sent[0][0] == "DenislavDenev/prozrachnost"
    r = client.post("/feedback", data={"kind": "idea", "text": "x"}, headers={"Referer": "http://hub/"})
    assert r.status_code == 400 and 'href="http://hub/"' in r.text
    feedback._hits.clear()



def test_letter_links_ask_first_then_confirm_or_forget(tmp_path):
    import feedback
    from test_feedback import follower
    r = feedback.router("o/r", tmp_path)
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()
    app.include_router(r)
    c = TestClient(app)
    follower(tmp_path, confirmed=False, created=10**10)
    assert "Потвърждавам" in c.get("/feedback/confirm/tok").text                 # a scanner's GET changes nothing
    with feedback.closing(feedback.db(tmp_path)) as con:
        assert con.execute("SELECT confirmed FROM follower").fetchone()[0] is None
    assert "Потвърдено" in c.post("/feedback/confirm/tok").text
    with feedback.closing(feedback.db(tmp_path)) as con:
        assert con.execute("SELECT confirmed FROM follower").fetchone()[0]
    assert "изтрит" in c.post("/feedback/stop/tok").text
    with feedback.closing(feedback.db(tmp_path)) as con:
        assert con.execute("SELECT count(*) FROM follower").fetchone()[0] == 0
    assert "не е валидна" in c.post("/feedback/stop/tok").text
