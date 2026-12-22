"""The pages, JSON and CSV against a database filled from the fixtures."""
import datetime as dt
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main, queries

from ingest import run
from tests.conftest import NOW, Source, fixture
from tests.test_store import read_app, register_source, step

MARK = 'ТЕКСТ-КОЙТО-НЕ-СЕ-ПАЗИ'
MVR = 'Министерство на вътрешните работи'
PAGES = ['/', '/karta', '/karta?m=nezaeti', '/karta?m=zayavleniya&l=oblasti', '/karta?m=prosrocheni', '/zdoi',
         f'/zdoi/institutsiya?i={MVR}', '/administracii', '/administracii?k=district_administrations', '/ombudsman',
         '/ombudsman?y=2026', '/sources', '/how']


@pytest.fixture
def client(conn, dsn, monkeypatch):
    monkeypatch.setattr(queries, 'DSN', dsn)
    assert step(conn, 'foi-list', run.read_list, get=Source().listing([1, 2, 3, 4]), now=NOW)[:2] == ([], [])
    read_app(conn, Source().app(1, 'extended'), 1)
    assert step(conn, 'foi-stats', run.read_stats, get=Source().statistics(), now=NOW)[:2] == ([], [])
    register = register_source()
    register.pages['/ras/adm_structures/municipality_administrations'] = fixture('iisda/category_district.html')
    assert step(conn, 'iisda', run.read_iisda, get=register, now=NOW,
                categories=['municipality_administrations', 'district_administrations'])[0] == []
    complaints = Source({'docDateOt=01.12.2026&docDateDo=22.12.2026': fixture('ombudsman/latest.html')})
    assert step(conn, 'ombudsman', run.read_ombudsman, get=complaints, limit=1, day=dt.date(2026, 12, 22))[0] == []
    return TestClient(main.app)


def test_every_page_renders_with_the_shared_header_and_footer(client):
    for url in PAGES:
        r = client.get(url)
        assert r.status_code == 200, url
        assert 'Обратна връзка' in r.text and 'Подкрепи проекта' in r.text, url
        assert 'Всички инструменти' in r.text and chr(0x2014) not in r.text and MARK not in r.text, url
    assert client.get('/healthz').json()['ok'] is True
    assert client.get('/favicon.svg').status_code == 200


@pytest.mark.parametrize('url', ['/zdoi/institutsiya?i=Няма такава', '/administracii?k=x', '/administracii?o=Никъде',
                                 '/ombudsman?y=1999', '/karta?m=x', '/karta?l=x', '/api/series.json?k=x'])
def test_what_does_not_exist_is_not_a_page(client, url):
    assert client.get(url).status_code in (400, 404), url


def test_the_map_is_second_and_names_its_source_of_borders(client):
    text = client.get('/karta').text
    menu = re.search(r'<nav class="menu".*?</nav>', text, re.S)[0]
    assert re.findall(r'<a href="([^"]+)"', menu)[:2] == ['/', '/karta']
    assert '© EuroGeographics за административните граници' in text


def test_the_map_places_and_its_levels(client):
    municipalities = client.get('/api/karta.json').json()['items']
    oblasts = client.get('/api/karta.json', params={'l': 'oblasti'}).json()['items']
    assert len(oblasts) == 28 and 260 <= len(municipalities) <= 265
    total = lambda items: sum(r['v'] for r in items if r['v'] is not None)
    assert total(municipalities) == total(oblasts) > 0
    assert any(r['v'] is None for r in municipalities)


def test_the_oblast_narrows_the_municipalities(client):
    text = client.get('/administracii', params={'o': 'Благоевград'}).text
    select = re.search(r'<select name="m".*?</select>', text, re.S)[0]
    assert 'Банско' in select and 'Варна' not in select
    other = client.get('/administracii', params={'o': 'Благоевград', 'm': 'VAR06'})
    assert other.status_code == 200


def test_csv_has_the_same_scope_as_the_page(client):
    head = client.get('/zdoi/institutsiya.csv', params={'i': MVR}).text
    assert head.startswith(chr(0xfeff)) and MARK not in head
    assert len(client.get('/zdoi.csv', params={'q': 'вътрешните'}).text.strip().splitlines()) == 2
    assert len(client.get('/administracii.csv', params={'k': 'district_administrations'}).text.strip().splitlines()) == 29
    assert len(client.get('/administracii.csv').text.strip().splitlines()) == 57
    assert sum(int(l.rsplit(',', 1)[1]) for l in client.get('/ombudsman.csv').text.strip().splitlines()[1:]) == 12
    for url in ['/karta.csv', '/sources.csv']:
        r = client.get(url)
        assert r.status_code == 200 and r.text.startswith(chr(0xfeff)), url
    assert {r['source'] for r in client.get('/sources.json').json()['sources']} >= {'foi-list', 'foi-stats', 'iisda'}


def test_no_value_is_not_zero(client):
    assert main.number(None) == 'няма данни' and main.number(0) == '0' and main.share(1, 0) is None
    text = client.get('/zdoi/institutsiya', params={'i': MVR}).text
    assert 'няма данни' in text


def test_every_answer_names_its_publication(client, conn):
    first = client.get('/api/karta.json')
    number = first.headers['X-Publication']
    assert first.headers['ETag'] == f'W/"pub-{number}"' and first.headers['Last-Modified']
    conn.execute('DELETE FROM administracia.structure')       # the clean tables change, the pages do not
    assert client.get('/api/karta.json').json() == first.json()


def test_an_empty_site_says_so_and_shows_no_zeros(conn, dsn, monkeypatch):
    monkeypatch.setattr(queries, 'DSN', dsn)
    client = TestClient(main.app)
    for url in ['/', '/karta', '/zdoi', '/administracii', '/ombudsman', '/sources', '/how']:
        assert client.get(url).status_code == 200, url
    assert 'Източниците още не са прочетени.' in client.get('/').text


def test_pages_read_only_the_serving_layer():
    """The source of the queries names no schema but the serving ones: the web role has no right to any other."""
    text = (Path(queries.__file__).parent / 'queries.py').read_text(encoding='utf-8')
    assert set(re.findall(r'(?:FROM|JOIN)\s+\(?([a-z_0-9]+)\.', text)) == {'pub', 'pub_administracia'}
    assert 'execute(' not in (Path(queries.__file__).parent / 'main.py').read_text(encoding='utf-8')
