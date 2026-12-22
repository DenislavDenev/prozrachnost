"""The pages, JSON and CSV against a database filled from the fixtures."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main, queries

from .exports import export
from .test_store import BANSKO, listed, step

PAGES = ['/', '/karta', '/karta?m=dyal&l=oblasti', '/karta?m=dyal&p=2&l=rayoni', '/karta?m=nedeystvitelni&l=makrorayoni',
         '/rezultati', '/rezultati?o=BLG', f'/rezultati?o=BLG&obsht={BANSKO}', '/rezultati?o=abroad', '/signali',
         '/signali?k=one_party&o=BLG', '/preferentsii', '/preferentsii?mir=01', '/sektsia?e=pe202604&id=010100001',
         '/sektsia?e=pe202604&id=321360492', '/sources', '/how']
CSVS = ['/karta.csv', '/rezultati.csv', f'/rezultati.csv?obsht={BANSKO}', '/mesta.csv', f'/mesta.csv?obsht={BANSKO}',
        '/sektsii.csv', f'/sektsii.csv?obsht={BANSKO}', '/signali.csv', '/preferentsii.csv', '/sources.csv']


@pytest.fixture
def client(conn, dsn, monkeypatch):
    assert step(conn, export('ns2023'), listed('ns2023', '2023-04-02'))[0] == []
    assert step(conn, export('pe202604'))[0] == []
    monkeypatch.setattr(queries, 'DSN', dsn)
    return TestClient(main.app)


def test_every_page_renders_with_the_shared_header_and_footer(client):
    ekatte = client.get('/api/obshtini/BLG01.json').status_code
    assert ekatte == 200
    for url in PAGES:
        r = client.get(url)
        assert r.status_code == 200, url
        assert 'Обратна връзка' in r.text and 'Подкрепи проекта' in r.text, url
        assert 'Всички инструменти' in r.text and chr(0x2014) not in r.text, url
    assert client.get('/healthz').json()['ok'] is True
    assert client.get('/favicon.svg').status_code == 200
    assert client.get('/').headers['X-Publication']


def test_every_csv_has_a_header_and_rows(client):
    for url in CSVS:
        r = client.get(url)
        assert r.status_code == 200, url
        # the trimmed fixtures may hold no unusual section: the list of signals may be its header alone
        assert r.text.startswith('﻿') and len(r.text.splitlines()) >= (1 if 'signali' in url else 2), url


def test_a_settlement_shows_its_elections(client):
    code = re.search(r'/myasto\?ekatte=(\d{5})', client.get(f'/rezultati?obsht={BANSKO}').text).group(1)
    r = client.get(f'/myasto?ekatte={code}')
    assert r.status_code == 200 and '02.04.2023' in r.text and '19.04.2026' in r.text
    assert client.get(f'/api/series.json?k=turnout&ekatte={code}').json()['series'][0]['points']
    for url in (f'/myasto.csv?ekatte={code}', '/sektsia.csv?e=pe202604&id=010100001'):
        assert len(client.get(url).text.splitlines()) >= 2, url


def test_abroad_is_not_on_the_map(client):
    d = client.get('/api/karta.json?l=oblasti').json()
    # the sections of the fixture are in Blagoevgrad and in the city of Sofia; the one in Tokyo colours nothing
    assert sum(1 for r in d['items'] if r['v'] is not None) == 2 and len(d['items']) == 28
    assert 'Чужбина не е на картата' in d['lede']
    by_municipality = client.get('/api/karta.json?m=dyal&l=obshtini').json()
    assert sum(1 for r in by_municipality['items'] if r['v'] is not None) == 2 and len(by_municipality['items']) == 265


def test_the_turnout_of_a_place_is_computed_from_its_protocols(client, conn):
    voted, listed_, added = conn.execute('''SELECT sum(voted), sum(voters_list), sum(added) FROM pub_izbori.section
        WHERE election_code = 'pe202604' AND municipality_code = %s''', (BANSKO,)).fetchone()
    d = client.get('/api/karta.json?l=obshtini').json()
    outline = conn.execute('SELECT drawn_as_eik FROM pub.municipality WHERE municipality_code = %s', (BANSKO,)).fetchone()[0]
    value = next(r['v'] for r in d['items'] if r['code'] == outline)
    assert value == round(100 * voted / (listed_ + (added or 0)), 2)


def test_a_new_oblast_clears_the_old_municipality(client):
    r = client.get(f'/rezultati?o=SOF&obsht={BANSKO}')
    assert r.status_code == 200 and 'Банско' not in r.text.split('<h1>')[1].split('</h1>')[0]


def test_an_unknown_place_or_election_is_not_found(client):
    for url in ('/rezultati?e=pvr1900', '/rezultati?o=XXX', '/rezultati?obsht=XXX', '/sektsia?e=pe202604&id=999999999',
                '/myasto?ekatte=99999', '/signali?k=nothing', '/preferentsii?mir=99'):
        assert client.get(url).status_code == 404, url


def test_no_value_is_not_zero():
    assert main.number(None) == 'няма данни' and main.percent(None) == 'няма данни'
    assert main.turnout_of({'voted': None, 'voters_list': 10, 'added': 0}) is None
    assert main.turnout_of({'voted': 0, 'voters_list': 10, 'added': None}) == 0
    assert main.share(0, 0) is None


def test_pages_before_the_first_read_say_there_is_nothing(conn, dsn, monkeypatch):
    monkeypatch.setattr(queries, 'DSN', dsn)
    empty = TestClient(main.app)
    for url in ('/', '/karta', '/rezultati', '/signali', '/preferentsii', '/sources', '/how'):
        assert empty.get(url).status_code == 200, url


def test_pages_read_only_the_serving_layer():
    text = (Path(__file__).resolve().parent.parent / 'app' / 'queries.py').read_text(encoding='utf-8')
    assert not re.search(r'\b(izbori|izbori_src|ops|core)\.[a-z_]', text)
