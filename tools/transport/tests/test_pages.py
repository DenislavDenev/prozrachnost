"""The pages, JSON and CSV against a database filled from the fixtures."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main, queries
from ingest import store

from tests.test_store import NEXT_DAY, evening, publish, whole_day

PAGES = ['/', '/karta', '/karta?p=1', '/linii', '/linii?p=30', '/linii/A34', '/linii/A34/dni.csv', '/spirki',
         '/spirki/A0795', '/sources', '/how']


@pytest.fixture
def client(conn, dsn, archive, tmp_path, monkeypatch):
    evening(conn, archive, tmp_path)
    whole_day(conn)
    store.aggregate(conn, NEXT_DAY)
    assert publish(conn).problems == []
    monkeypatch.setattr(queries, 'DSN', dsn)
    return TestClient(main.app)


def test_every_page_renders_with_the_shared_header_and_footer(client):
    for url in PAGES:
        r = client.get(url)
        assert r.status_code == 200, url
        assert 'X-Publication' in r.headers, url
        if not url.endswith('.csv'):
            assert 'Обратна връзка' in r.text and 'Подкрепи проекта' in r.text and 'Всички инструменти' in r.text, url
        assert chr(0x2014) not in r.text, url
    assert client.get('/healthz').json()['ok'] is True
    assert client.get('/favicon.svg').status_code == 200


@pytest.mark.parametrize('url', ['/linii/NONE', '/spirki/NONE', '/linii?p=5', '/api/series.json?k=x',
                                 '/api/series.json?k=route-days&id=NONE'])
def test_what_does_not_exist_is_not_a_page(client, url):
    assert client.get(url).status_code in (400, 404), url


def test_the_map_is_second_and_the_licence_is_on_every_page(client):
    text = client.get('/karta').text
    menu = re.search(r'<nav class="menu".*?</nav>', text, re.S)[0]
    assert re.findall(r'<a href="([^"]+)"', menu)[:2] == ['/', '/karta']
    assert 'CC BY-SA' in text and 'OpenStreetMap' in text


def test_the_numbers_on_the_pages_and_in_the_csv(client):
    home = client.get('/').text
    assert '22.12.2026' in home and 'непълни' not in home
    csv = client.get('/linii.csv').text.splitlines()
    assert len(csv) == 4 and all('CC BY-SA' in line for line in csv[1:])
    spirki = client.get('/spirki.csv').text
    assert any(',0795,' in line and ',1,1,123,' in line for line in spirki.splitlines())
    assert '2,0' in client.get('/spirki/A0795').text     # 123 s is 2,0 minutes
    features = client.get('/api/spirki.json').json()['features']
    a0795 = next(f for f in features if f['properties']['id'] == 'A0795')
    assert a0795['properties']['median'] == 123 and a0795['properties']['passes'] == 1
    assert client.get('/api/series.json', params={'k': 'days'}).json()['series'][0]['points']


def test_no_value_is_not_zero():
    assert main.number(None) == 'няма данни' and main.minutes(None) == 'няма данни'
    assert main.share(0, 0) is None and main.percent(main.share(0, 0)) == 'няма данни'
    assert main.percent(main.share(0, 4)) == '0,0%'
    assert main.missed({'observable': 0, 'seen': 0, 'cancelled': 0}) is None


def test_pages_read_only_the_serving_layer():
    text = (Path(__file__).resolve().parent.parent / 'app' / 'queries.py').read_text(encoding='utf-8')
    schemas = set(re.findall(r'(?:FROM|JOIN)\s+([a-z_]+)\.', text))
    assert schemas <= {'pub', 'pub_transport'}
