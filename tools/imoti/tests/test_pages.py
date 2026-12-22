"""The pages, JSON and CSV against a database filled from the fixtures."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main, queries

from tests.conftest import AUGUST, NOW
from tests.test_store import EXTRACT, JULY, PAGE, pages, step

PAGES = ['/', '/karta', '/karta?l=oblasti&m=ipoteki', '/karta?l=rayoni', '/karta?l=makrorayoni&m=vazbrani', '/sdelki',
         '/sdelki?o=VAR&v=obekt', '/sdelki?o=VAR&ob=VAR05', '/obshtini', '/obshtini/VAR05', '/prinuditelni',
         '/prinuditelni?o=PAZ', '/sources', '/how']


@pytest.fixture
def client(conn, dsn, archive, monkeypatch):
    archive.register([(AUGUST, '2026-08', EXTRACT), (JULY, '2026-07', b'{"success":true}')])
    assert step(conn, 'register', root=archive.root, now=NOW)[1] == []
    assert step(conn, 'sales', get=pages(PAGE), now=NOW)[1] == []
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


@pytest.mark.parametrize('url', ['/obshtini/ZZZ01', '/sdelki?o=ZZZ', '/sdelki?v=x', '/sdelki?t=1999-01', '/karta?m=x',
                                 '/karta?y=2026-07', '/prinuditelni?o=ZZZ', '/api/series.json?k=x', '/aktove.csv?t=2026-07'])
def test_what_does_not_exist_is_not_a_page(client, url):
    assert client.get(url).status_code in (400, 404), url


def test_the_map_is_second_and_names_its_source_of_borders(client):
    text = client.get('/karta').text
    menu = re.search(r'<nav class="menu".*?</nav>', text, re.S)[0]
    assert re.findall(r'<a href="([^"]+)"', menu)[:2] == ['/', '/karta']
    assert '© EuroGeographics за административните граници' in text


def test_the_map_levels_add_up(client):
    totals = []
    for level, n in (('obshtini', 265), ('oblasti', 28), ('rayoni', 6), ('makrorayoni', 2)):
        d = client.get('/api/karta.json', params={'l': level}).json()
        assert len(d['items']) == n
        totals.append(sum(r['v'] for r in d['items']))
    assert len(set(totals)) == 1 and totals[0] >= 43


def test_a_month_without_data_is_not_zero(client):
    rows = client.get('/sdelki.csv').text.lstrip(chr(0xfeff)).strip().splitlines()
    july = next(r for r in rows if r.startswith('2026-07'))
    assert july.endswith(',,,,,')
    points = client.get('/api/series.json?k=acts&g=prodazhbi').json()['series'][0]['points']
    assert points == [['2026-07', None], ['2026-08', 43]]       # a break in the line, never a zero
    assert 'порталът не дава файла' in client.get('/how').text


def test_a_municipality_outside_the_chosen_oblast_is_dropped(client):
    assert client.get('/sdelki.csv?o=SOF&ob=VAR05').text == client.get('/sdelki.csv?o=SOF').text
    assert 'Бяла' in client.get('/sdelki.csv?o=VAR&ob=VAR05').text


def test_no_address_and_no_name_reach_the_pages(client):
    for url in ('/prinuditelni', '/prinuditelni.csv'):
        text = client.get(url).text
        assert 'заличен адрес' not in text and 'Заличено име' not in text


def test_every_answer_names_its_publication(client, conn):
    first = client.get('/api/karta.json')
    number = first.headers['X-Publication']
    assert first.headers['ETag'] == f'W/"pub-{number}"' and first.headers['Last-Modified']
    conn.execute('DELETE FROM imoti.place_count')                    # the clean tables change, the pages do not
    assert client.get('/api/karta.json').json() == first.json()


def test_an_empty_site_says_so_and_shows_no_zeros(conn, dsn, monkeypatch):
    monkeypatch.setattr(queries, 'DSN', dsn)
    client = TestClient(main.app)
    for url in ['/', '/karta', '/sdelki', '/obshtini', '/prinuditelni', '/sources', '/how']:
        assert client.get(url).status_code == 200, url
    assert 'Източниците още не са прочетени.' in client.get('/').text


def test_no_value_is_not_zero():
    assert main.number(None) == 'няма данни' and main.number(0) == '0'


def test_pages_read_only_the_serving_layer():
    """The source of the queries names no schema but the serving ones: the web role has no right to any other."""
    text = (Path(queries.__file__).parent / 'queries.py').read_text(encoding='utf-8')
    assert set(re.findall(r'(?:FROM|JOIN)\s+\(?([a-z_0-9]+)\.', text)) == {'pub', 'pub_imoti'}
    assert 'execute(' not in (Path(queries.__file__).parent / 'main.py').read_text(encoding='utf-8')
