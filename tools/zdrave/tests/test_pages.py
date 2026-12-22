"""The pages, JSON and CSV against a database filled from the fixtures."""
import re
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from app import main, queries

from .conftest import FIX
from .test_sources import edited
from .test_store import newer_list

PAGES = ['/', '/karta', '/karta?m=lekarstva&l=rayoni', '/karta?m=bolnichna&l=makrorayoni', '/bolnici',
         '/bolnici?o=BLG&k=care&y=2026', '/bolnitsa?r=0103211001', '/sebra', '/sebra?y=2025', '/lekarstva',
         '/lekarstva?t=2026-12-16', '/sources', '/how']


@pytest.fixture
def client(conn, dsn, step, source, monkeypatch):
    source.bmp_file('care_2026-07', 100)
    source.bmp_file('care_2026-08', 101)
    source.bmp_file('drugs_2026-08', 102, category='лекарствени продукти')
    for upload, month in ((100, '2025-12'), (101, '2026-08')):
        source.add('sebra', upload, f'{month}.xlsx', (FIX / 'sebra' / f'{month}.xlsx').read_bytes())
    source.add('pls', 100, 'PLS 16 12 2026.xlsx', (FIX / 'pls' / '2026-12-16.xlsx').read_bytes())
    source.add('pls', 101, 'PLS 01 01 2027.xlsx', edited(('pls', '2026-12-16.xlsx'), newer_list))
    for name in ('bmp', 'sebra', 'pls'):
        assert step(name)['problems'] == []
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


@pytest.mark.parametrize('url', ['/bolnici?o=ZZZ', '/bolnici?k=x', '/bolnici?y=1999', '/bolnitsa?r=0000000000',
                                 '/sebra?y=1999', '/lekarstva?t=2020-01-01', '/karta?m=x', '/api/series.json?k=x',
                                 '/api/series.json?k=hospital&r=x'])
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
        d = client.get('/api/karta.json', params={'m': 'bolnichna', 'l': level}).json()
        assert len(d['items']) == n
        totals.append(sum(r['v'] or 0 for r in d['items']))
    assert totals == [1517851297] * 3   # the sum of the rows; the total row of the file is rounded apart


def test_the_start_page_gives_each_kind_with_its_own_date(client):
    text = client.get('/').text
    assert 'Болнична помощ от 1 януари до 31.08.2026: <b>1,52' in text
    assert 'Лекарства от 1 януари до 31.08.2026' in text


def test_csv_has_the_same_scope_as_the_page(client):
    everything = client.get('/bolnici.csv').text.strip().splitlines()
    blagoevgrad = client.get('/bolnici.csv?o=BLG&k=care').text.strip().splitlines()
    assert len(everything) > len(blagoevgrad) == 1 + 13
    assert all(',Благоевград,2026,Болнична помощ,' in line for line in blagoevgrad[1:])
    assert '0103211001,МБАЛ Благоевград АД,Благоевград,2026,Болнична помощ,2026-08-31,7467607' in '\n'.join(blagoevgrad)
    for url in ['/karta.csv', '/sebra.csv', '/lekarstva.csv', '/popravki.csv', '/otcheti.csv', '/sources.csv',
                '/bolnitsa.csv?r=0103211001']:
        r = client.get(url)
        assert r.status_code == 200 and r.text.startswith(chr(0xfeff)), url
    changes = client.get('/lekarstva.csv?t=2027-01-01').text
    assert 'влиза' in changes and 'SALOFALK NEW' in changes and 'излиза' in changes
    assert {r['status'] for r in client.get('/sources.json').json()} == {'ok'}


def test_no_value_is_not_zero(client):
    # no report of August 2025 is read: the year before is unknown, never a zero or a growth of 100%
    row = re.search(r'<tr><td><a class="l" href="/bolnitsa\?r=' + quote('0103211001') + r'">.*?</tr>',
                    client.get('/bolnici?k=care').text, re.S)[0]
    assert row.count('няма данни') == 2 and '>0<' not in row
    one = client.get('/bolnitsa?r=0103211001').text
    assert 'няма данни' in one   # medical devices were not read at all


def test_charts(client):
    months = client.get('/api/series.json?k=months').json()
    care = next(s for s in months['series'] if s['name'].startswith('Болнична помощ'))
    assert care['points'] == [['2026-07', 192.972], ['2026-08', 191.8]]
    assert client.get('/api/series.json?k=sebra').json()['series'][0]['points'][-1] == ['2026-08', 423.111]
    assert client.get('/api/series.json?k=hospital&r=0103211001').status_code == 200


def test_every_answer_names_its_publication(client, conn):
    first = client.get('/api/karta.json')
    number = first.headers['X-Publication']
    assert first.headers['ETag'] == f'W/"pub-{number}"' and first.headers['Last-Modified']
    conn.execute('DELETE FROM zdrave.report_row')   # the clean tables change, the pages do not
    assert client.get('/api/karta.json').json() == first.json()


def test_an_empty_site_says_so_and_shows_no_zeros(conn, dsn, monkeypatch):
    monkeypatch.setattr(queries, 'DSN', dsn)
    client = TestClient(main.app)
    for url in ['/', '/karta', '/bolnici', '/sebra', '/lekarstva', '/sources']:
        r = client.get(url)
        assert r.status_code == 200, url
    text = client.get('/').text
    assert 'Източниците още не са прочетени.' in text and '0 €' not in text


def test_pages_read_only_the_serving_layer():
    """The source of the queries names no schema but the serving ones: the web role has no right to any other."""
    text = (Path(queries.__file__).parent / 'queries.py').read_text(encoding='utf-8')
    assert set(re.findall(r'(?:FROM|JOIN)\s+\(?([a-z_0-9]+)\.', text)) == {'pub', 'pub_zdrave'}
    assert 'execute(' not in (Path(queries.__file__).parent / 'main.py').read_text(encoding='utf-8')
