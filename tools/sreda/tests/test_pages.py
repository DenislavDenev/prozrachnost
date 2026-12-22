"""The pages, JSON and CSV against a database filled from the fixtures."""
import datetime as dt
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main, queries

from tests.conftest import NOW
from tests.test_store import air_step, august, fire_step, gamma_step, quake_step

PAGES = ['/', '/karta', '/karta?m=plosht', '/karta?m=broy&l=rayoni', '/karta?m=plosht&l=makrorayoni', '/vazduh',
         '/vazduh?p=SO2', '/vazduh/stantsiya?s=Видин 2', '/zemetreseniya', '/zemetreseniya?mag=3', '/pozhari',
         '/pozhari?o=SOF', '/radiatsiya', '/radiatsiya?n=kozloduy', '/sources', '/how']


@pytest.fixture
def client(conn, dsn, archive, monkeypatch):
    archive.quakes()
    archive.air()
    assert quake_step(conn, archive)[0] == []
    assert fire_step(conn, august())[0] == []
    assert gamma_step(conn)[0] == []
    assert air_step(conn, archive)[0] == []
    monkeypatch.setattr(queries, 'DSN', dsn)
    return TestClient(main.app)


def test_every_page_renders_with_the_shared_header_and_footer(client):
    for url in PAGES:
        r = client.get(url)
        assert r.status_code == 200, url
        assert 'Обратна връзка' in r.text and 'Подкрепи проекта' in r.text, url
        assert 'Всички инструменти' in r.text and chr(0x2014) not in r.text, url
    assert client.get('/healthz').json()['ok'] is True
    assert client.get('/favicon.svg').status_code == 200


@pytest.mark.parametrize('url', ['/vazduh/stantsiya?s=Няма такава', '/zemetreseniya?o=ZZZ', '/pozhari?y=1999',
                                 '/radiatsiya?n=x', '/karta?m=x', '/vazduh?z=NO2-9h', '/api/series.json?k=x'])
def test_what_does_not_exist_is_not_a_page(client, url):
    assert client.get(url).status_code in (400, 404), url


def test_the_map_is_second_and_names_its_source_of_borders(client):
    text = client.get('/karta').text
    menu = re.search(r'<nav class="menu".*?</nav>', text, re.S)[0]
    assert re.findall(r'<a href="([^"]+)"', menu)[:2] == ['/', '/karta']
    assert '© EuroGeographics за административните граници' in text


def test_the_map_levels_add_up(client):
    totals = []
    for level, n in (('oblasti', 28), ('rayoni', 6), ('makrorayoni', 2)):
        d = client.get('/api/karta.json', params={'m': 'broy', 'l': level, 'y': 2012}).json()
        assert len(d['items']) == n
        totals.append(sum(r['v'] for r in d['items']))
    assert totals == [223, 223, 223]
    names = {r['name'] for r in client.get('/api/karta.json', params={'m': 'broy'}).json()['items']}
    assert {'София област', 'София (столица)'} <= names
    quake = client.get('/api/karta.json').json()
    assert len(quake['items']) == 12 and all(0 < r['x'] < 1012 and r['y'] > 0 for r in quake['items'])


def test_csv_has_the_same_scope_as_the_page(client):
    everything = client.get('/zemetreseniya.csv').text.strip().splitlines()
    strong = client.get('/zemetreseniya.csv?mag=3').text.strip().splitlines()
    assert len(everything) == 13 and len(strong) == 1 + sum(float(l.split(',')[1]) >= 3 for l in everything[1:])
    assert client.get('/vazduh.csv?s=Видин 2').text.count('Видин 2') == 1
    assert 'София (столица)' in client.get('/pozhari.csv?o=SOF&y=2012').text
    for url in ['/karta.csv', '/vazduh-obobshteniya.csv', '/radiatsiya.csv', '/sources.csv', '/pozhari.csv']:
        r = client.get(url)
        assert r.status_code == 200 and r.text.startswith(chr(0xfeff)), url
    assert {r['status'] for r in client.get('/sources.json').json()} == {'ok'}


def test_no_value_is_not_zero(client):
    text = client.get('/radiatsiya').text
    row = re.search(r'<tr><td>Лом</td>.*?</tr>', text, re.S)[0]
    assert 'няма данни' in row and 'сервиз' in row and '>0<' not in row
    assert ',Страната,Лом,,сервиз' in client.get('/radiatsiya.csv').text


def test_every_answer_names_its_publication(client, conn, archive):
    first = client.get('/api/karta.json')
    number = first.headers['X-Publication']
    assert first.headers['ETag'] == f'W/"pub-{number}"' and first.headers['Last-Modified']
    conn.execute('DELETE FROM sreda.quake')                    # the clean tables change, the pages do not
    assert client.get('/api/karta.json').json() == first.json()


def test_an_empty_site_says_so_and_shows_no_zeros(conn, dsn, monkeypatch):
    monkeypatch.setattr(queries, 'DSN', dsn)
    client = TestClient(main.app)
    for url in ['/', '/karta', '/karta?m=plosht', '/vazduh', '/zemetreseniya', '/pozhari', '/radiatsiya', '/sources']:
        r = client.get(url)
        assert r.status_code == 200, url
    text = client.get('/').text
    assert 'Източниците още не са прочетени.' in text and '0 декара' not in text


def test_pages_read_only_the_serving_layer():
    """The source of the queries names no schema but the serving ones: the web role has no right to any other."""
    text = (Path(queries.__file__).parent / 'queries.py').read_text(encoding='utf-8')
    assert set(re.findall(r'(?:FROM|JOIN)\s+\(?([a-z_0-9]+)\.', text)) == {'pub', 'pub_sreda'}
    assert 'execute(' not in (Path(queries.__file__).parent / 'main.py').read_text(encoding='utf-8')
