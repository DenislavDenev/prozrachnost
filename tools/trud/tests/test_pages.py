"""The pages, JSON and CSV against a database filled from the fixtures."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main, queries
from ingest import run

from tests.conftest import FIX, NOW
from tests.test_store import month, step

PAGES = ['/', '/karta', '/karta?m=zaplata&l=rayoni', '/karta?m=pensioneri&l=makrorayoni', '/bezrabotica',
         '/bezrabotica?m=2026-07', '/pensii', '/pensii?d=unemployment&y=2023', '/zaplati', '/zaplati?y=2020', '/sources', '/how']


@pytest.fixture
def client(conn, dsn, archive, monkeypatch):
    assert month(conn, 2026, 7, '2026-07-ei1.pdf', 'pdf')[0] == []
    assert month(conn, 2026, 10, '2026-10-ei1.xlsx', 'xlsx')[0] == []
    archive.noi()
    assert step(conn, 'noi', lambda r: run.read_noi(conn, r, root=archive.root, now=NOW))[0] == []
    raw = (FIX / 'nsi' / 'Labour_2.2.2_EUR.xlsx').read_bytes()
    assert step(conn, 'wages', lambda r: run.read_wages(conn, r, get=lambda url: raw))[0] == []
    monkeypatch.setattr(queries, 'DSN', dsn)
    return TestClient(main.app)


def varna(conn):
    return conn.execute("SELECT oblast_code FROM core.oblast WHERE label_bg = 'Варна'").fetchone()[0]


def test_every_page_renders_with_the_shared_header_and_footer(client, conn):
    code = varna(conn)
    for url in [*PAGES, f'/oblasti/{code}', f'/bezrabotica?o={code}']:
        r = client.get(url)
        assert r.status_code == 200, url
        assert 'Обратна връзка' in r.text and 'Подкрепи проекта' in r.text, url
        assert 'Всички инструменти' in r.text and chr(0x2014) not in r.text, url
    assert client.get('/healthz').json()['ok'] is True
    assert client.get('/favicon.svg').status_code == 200


@pytest.mark.parametrize('url', ['/oblasti/ZZZ', '/bezrabotica?m=1999-01', '/pensii?d=x', '/pensii?y=1999', '/zaplati?y=1999',
                                 '/karta?m=x', '/karta?m=bezrabotica&l=rayoni', '/karta?m=zaplata&y=x', '/api/series.json?k=x'])
def test_what_does_not_exist_is_not_a_page(client, url):
    assert client.get(url).status_code in (400, 404), url


def test_the_map_is_second_and_names_its_source_of_borders(client):
    text = client.get('/karta').text
    menu = re.search(r'<nav class="menu".*?</nav>', text, re.S)[0]
    assert re.findall(r'<a href="([^"]+)"', menu)[:2] == ['/', '/karta']
    assert '© EuroGeographics за административните граници' in text


def test_the_map_levels(client):
    rate = client.get('/api/karta.json').json()
    assert len(rate['items']) == 28 and rate['y'] == '2026-10' and rate['linear'] is True
    totals = []
    for level, n in (('oblasti', 28), ('rayoni', 6), ('makrorayoni', 2)):
        d = client.get('/api/karta.json', params={'m': 'pensioneri', 'l': level}).json()
        assert len(d['items']) == n
        totals.append(sum(r['v'] for r in d['items']))
    assert totals == [2058008 - 27641] * 3     # without the international agreements, which are in no oblast
    regions = client.get('/api/karta.json', params={'m': 'zaplata', 'l': 'rayoni', 'y': 2025}).json()['items']
    assert len(regions) == 6 and max(r['v'] for r in regions) == 20012   # the region's own number, not a sum


def test_csv_and_json_have_the_scope_of_the_page(client, conn):
    code = varna(conn)
    lines = client.get('/bezrabotica.csv?m=2026-07').text.strip().splitlines()
    assert len(lines) == 30 and lines[0].startswith(chr(0xfeff)) and '154051' in lines[1] and 'свободни места' in lines[1]
    history = client.get(f'/bezrabotica.json?o={code}').json()
    assert [r['Месец'] for r in history] == ['2026-07', '2026-10'] and {r['Място'] for r in history} == {'Варна'}
    assert len(client.get('/pensii.json?d=pensions&y=2025').json()) == 30
    assert len(client.get(f'/pensii.csv?o={code}').text.strip().splitlines()) == 1 + 6 * 16
    assert len(client.get('/zaplati.csv?y=2025').text.strip().splitlines()) == 35
    assert len(client.get(f'/zaplati.json?o={code}').json()) == 6
    for url in ['/karta.csv', '/sources.csv', '/pensii.csv', '/zaplati.csv']:
        r = client.get(url)
        assert r.status_code == 200 and r.text.startswith(chr(0xfeff)), url
    assert {r['status'] for r in client.get('/sources.json').json()} == {'ok'}


def test_what_the_original_does_not_add_up_is_said_on_the_page(client):
    assert 'в самия оригинал' in client.get('/bezrabotica?m=2026-07').text
    assert 'в самия оригинал' not in client.get('/bezrabotica?m=2026-10').text
    assert 'не включва реда' in client.get('/pensii?d=unemployment&y=2025').text
    assert 'не включва реда' not in client.get('/pensii?d=unemployment&y=2024').text


def test_no_value_is_not_zero(client):
    assert main.number(None) == 'няма данни' and main.money(None) == 'няма данни'
    text = client.get('/pensii?d=unemployment&y=2019').text
    row = re.search(r'<tr><td>Граждани на други държави</td>.*?</tr>', text, re.S)[0]
    assert 'няма данни' in row and '>0<' not in row


def test_every_answer_names_its_publication(client, conn):
    first = client.get('/api/karta.json')
    number = first.headers['X-Publication']
    assert first.headers['ETag'] == f'W/"pub-{number}"' and first.headers['Last-Modified']
    conn.execute('DELETE FROM trud.unemployment')              # the clean tables change, the pages do not
    assert client.get('/api/karta.json').json() == first.json()


def test_an_empty_site_says_so(conn, dsn, monkeypatch):
    monkeypatch.setattr(queries, 'DSN', dsn)
    client = TestClient(main.app)
    for url in ['/', '/karta', '/karta?m=zaplata', '/karta?m=pensioneri', '/bezrabotica', '/pensii', '/zaplati', '/sources']:
        assert client.get(url).status_code == 200, url
    assert 'Източниците още не са прочетени.' in client.get('/').text
    assert 'не е четен' in client.get('/sources').text


def test_pages_read_only_the_serving_layer():
    """The source of the queries names no schema but the serving ones: the web role has no right to any other."""
    text = (Path(queries.__file__).parent / 'queries.py').read_text(encoding='utf-8')
    assert set(re.findall(r'(?:FROM|JOIN)\s+\(?([a-z_0-9]+)\.', text)) == {'pub', 'pub_trud'}
    assert 'execute(' not in (Path(queries.__file__).parent / 'main.py').read_text(encoding='utf-8')
