"""The pages, JSON and CSV against a database filled from the fixtures."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main, queries
from ingest import pipeline, run

from tests.test_store import fixture_files, prb_get, vss_get

PAGES = ['/', '/?k=os', '/sadilishta', '/sadilishta?y=2025&k=as', '/sadilishta?y=2008&o=PDV', '/sadilishta/as-sofiya',
         '/sadilishta/rs-ihtiman', '/sadilishta/as-sofiya?y=2025', '/prokuratura', '/prokuratura?r=1',
         '/prokuratura?r=4&m=2', '/prokuratura?r=6', '/vss', '/sources', '/how']


@pytest.fixture
def client(conn, dsn, monkeypatch):
    get, _ = vss_get(fixture_files())
    with pipeline.run(conn, 'pravosadie', 'vss') as r:
        run.read_vss(conn, r, get=get)
    with pipeline.run(conn, 'pravosadie', 'prb') as r:
        assert run.read_prb(conn, r, get=prb_get()) == []
        assert pipeline.run_checks(conn, r) == []
        assert pipeline.publish(conn, r, run.ROOT).problems == []
    monkeypatch.setattr(queries, 'DSN', dsn)
    return TestClient(main.app)


def test_every_page_renders_with_the_shared_header_and_footer(client):
    for url in PAGES:
        r = client.get(url)
        assert r.status_code == 200, url
        header = re.search(r'<header.*?</header>', r.text, re.S)[0]
        footer = re.search(r'<footer.*?</footer>', r.text, re.S)[0]
        assert header.index('Всички инструменти') < header.index('Обратна връзка'), url
        assert 'Подкрепи проекта' in footer and chr(0x2014) not in r.text, url
    assert client.get('/healthz').json()['ok'] is True
    assert client.get('/favicon.svg').status_code == 200


@pytest.mark.parametrize('url', ['/sadilishta/rs-nyama', '/sadilishta?y=1999', '/sadilishta?k=x', '/sadilishta?o=ZZZ',
                                 '/prokuratura?r=9', '/prokuratura?r=4&m=7', '/api/series.json?k=x',
                                 '/api/series.json?k=court-cases&code=x'])
def test_what_does_not_exist_is_not_a_page(client, url):
    assert client.get(url).status_code in (400, 404), url


def test_the_start_page_says_the_figures_of_the_report(client):
    text = client.get('/').text
    lede = re.search(r'<p class="lede">.*?</p>', text, re.S)[0].replace(chr(0xa0), ' ')
    assert 'През 2025 г.' in lede and '544 035' in lede and 'спрямо 2024 г.' in lede


def test_a_row_of_shares_is_shown_as_percentages_and_not_charted(client):
    text = client.get('/prokuratura?r=1').text
    row = re.search(r'<tr><td>Съотношение[^<]*</td>.*?</tr>', text, re.S)[0]
    assert '%' in row
    assert 'value="Съотношение' not in text


def test_csv_has_the_same_courts_as_the_page(client):
    text = client.get('/sadilishta?y=2025&k=as').text
    on_page = re.findall(r'href="/sadilishta/(as-[a-z-]+)"', text)
    csv_rows = client.get('/sadilishta.csv?y=2025&k=as').text.strip().splitlines()
    assert csv_rows[0].startswith(chr(0xfeff) + 'Година')
    assert len(csv_rows) - 1 == len(on_page) == 5
    assert all(any(f',{code},' in line for line in csv_rows[1:]) for code in on_page)
    data = client.get('/api/sadilishta.json?y=2025&k=as').json()
    assert sorted(c['court_code'] for c in data['courts']) == sorted(on_page)
    for url in ['/vss.csv', '/sources.csv', '/prokuratura.csv?r=4&m=0', '/sadilishta/as-sofiya/csv',
                '/sadilishta/as-sofiya/dela.csv']:
        r = client.get(url)
        assert r.status_code == 200 and r.text.startswith(chr(0xfeff)), url
    assert {r['source'] for r in client.get('/sources.json').json()} == {'vss', 'prb'}


def test_no_value_is_not_zero(client):
    # no movement table of the district courts is among the fixtures: their share within three months is unknown
    text = client.get('/sadilishta/rs-ihtiman').text
    row = re.search(r'<tbody>\s*<tr><td>2025</td>.*?</tr>', text, re.S)[0]
    assert row.count('няма данни') == 2 and '>0<' not in row   # the share and the pending cases
    line = next(x for x in client.get('/sadilishta.csv?y=2025&k=rs').text.splitlines() if ',rs-ihtiman,' in x)
    assert ',,' in line
    assert client.get('/api/series.json?k=court-speed&code=rs-ihtiman').json()['series'][0]['points'] == []


def test_the_charts_have_their_series(client):
    national = client.get('/api/series.json?k=national').json()['series']
    assert [s['name'] for s in national] == ['Постъпили дела', 'Свършени дела'] and national[1]['points'][-1] == ['2025', 544035.0]
    speed = client.get('/api/series.json?k=speed&i=all').json()['series'][0]['points']
    assert speed[-1][0] == '2025' and 80 < speed[-1][1] < 83
    acts = client.get('/api/series.json', params={'k': 'prb', 'r': 3, 'i': 'Прокурорски актове, внесени в съда'}).json()
    assert acts['series'][0]['points'][-1] == ['2024', 27750.0]


def test_every_answer_names_its_publication(client, conn):
    first = client.get('/api/sadilishta.json')
    number = first.headers['X-Publication']
    assert first.headers['ETag'] == f'W/"pub-{number}"' and first.headers['Last-Modified']
    conn.execute('DELETE FROM pravosadie.court_load')          # the clean tables change, the pages do not
    again = client.get('/api/sadilishta.json')
    assert again.json() == first.json() and again.headers['X-Publication'] == number


def test_pages_read_only_the_serving_layer():
    sql = Path(queries.__file__).read_text(encoding='utf-8').split('import psycopg', 1)[1]
    assert not re.search(r'(FROM|JOIN)\s+(pravosadie\.|pravosadie_src\.|core\.|ops\.)', sql)
