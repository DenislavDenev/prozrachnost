"""The pages as they are rendered, on one publication of the serving layer."""
import csv
import io

import pytest
from fastapi.testclient import TestClient

from app import main, queries
from ingest.config import ROOT
from ingest.contract import INDICATORS

from . import seed
from .test_sources import refresh


@pytest.fixture
def client(conn, dsn, monkeypatch):
    monkeypatch.setattr(queries, 'DSN', dsn)
    seed.everything(conn)
    assert refresh(conn) == []
    return TestClient(main.app)


def eik(conn, code):
    return seed.eik(conn, code)


def cells(response):
    return list(csv.reader(io.StringIO(response.text.lstrip('\ufeff'))))


def test_every_page_renders(client, conn):
    varna, burgas = eik(conn, seed.VARNA), eik(conn, seed.BURGAS)
    paths = ['/', '/karta', '/sravni', f'/sravni?a={varna}&b={burgas}', '/sources', '/how', '/nameri?q=', f'/obshtini/{varna}',
             f'/obshtini/{seed.VARNA}', f'/obshtini/{eik(conn, seed.BYALA_RUSE)}', '/healthz', '/favicon.svg',
             '/sources.json', '/static/karta.js', '/static/state-help.js']
    for path in paths:
        response = client.get(path)
        assert response.status_code == 200, (path, response.text[:2000])
    page = client.get('/')
    assert page.headers['X-Publication'] and 'Обратна връзка' in page.text and 'Подкрепи проекта' in page.text


def test_a_municipality_shows_each_fact_with_its_period_and_its_tool(client, conn):
    text = client.get(f'/obshtini/{eik(conn, seed.VARNA)}').text
    for expected in ('310 000 души', '250 000 €', '31.03.2026', 'виж в Бюджет', 'https://byudzhet.denev.work/obshtini/',
                     'ФГ 2025', 'учебна 2024/2025', 'за областта, не за общината', 'Одит на община Варна', 'Партия 1'):
        assert expected in text, expected
    assert 'Друг' not in text, 'a report without the EIK of the municipality is not its report'


def test_per_person_uses_the_population_of_its_date_and_compares_the_same_period(client, conn):
    data = client.get(f'/api/obshtini/{eik(conn, seed.VARNA)}.json').json()
    assert {f['key'] for f in data['facts']} >= {'pop_current', 'debt', 'tender_amount'}
    assert all(f['as_of'] and f['unit'] and f['dataset'] and f['source_url'].startswith('https://') for f in data['facts'])
    rows = cells(client.get('/karta.csv?m=debt_pp'))
    by_name = {r[0]: r[1] for r in rows[1:]}
    assert by_name['Варна'] == '0.81'          # 250 000 € of March 2026 over 310 000 residents of December 2025
    assert by_name['Бургас'] == ''              # no figure in the quarter: no number, not 0
    assert '31.03.2026' in rows[1][3]
    rows = cells(client.get('/karta.csv?m=debt&l=makrorayoni'))
    assert sorted(r[1] for r in rows[1:]) == ['', '250000.0']


def test_a_population_older_than_400_days_is_not_used(client, conn):
    conn.execute("DELETE FROM pub_obshtina.point WHERE indicator = 'pop_current'")
    conn.execute("""INSERT INTO pub_obshtina.point (indicator, municipality_code, bucket, sub, dataset, period_end, value, url)
        VALUES ('pop_current', %s, '2020-12-15', '', 'naselenie.grao', '2020-12-15', 5, '/x')""", (seed.VARNA,))
    assert cells(client.get('/karta.csv?m=debt_pp'))[1][1] == ''


def test_a_name_alone_does_not_choose_between_two_municipalities(client, conn):
    response = client.get('/nameri?q=Бяла', follow_redirects=False)
    assert response.status_code == 200 and 'област Варна' in response.text and 'област Русе' in response.text
    response = client.get('/nameri?q=Бяла, област Русе', follow_redirects=False)
    assert response.status_code == 302 and response.headers['location'] == f'/obshtini/{eik(conn, seed.BYALA_RUSE)}'
    assert client.get('/sravni?a=Бяла').status_code == 404
    assert client.get('/obshtini/Бяла').status_code == 404


def test_no_data_is_never_zero(client, conn):
    rows = cells(client.get('/export.csv'))
    assert len(rows) == 266
    by_name = {(r[0], r[1]): r[3:] for r in rows[1:]}
    assert by_name[('Бяла', 'Русе')] == [''] * len(main.TABLE)
    text = client.get(f'/obshtini/{eik(conn, seed.BYALA_RUSE)}').text
    assert 'Още няма данни за тази община.' in text


def test_the_oblast_narrows_the_table_and_its_csv(client):
    rows = cells(client.get('/export.csv?oblast=Варна'))
    assert {r[1] for r in rows[1:]} == {'Варна'} and len(rows) == 13
    assert client.get('/export.csv?oblast=Няма').status_code == 404


def test_the_map_has_every_measure_and_level(client):
    for key, _ in main.facts.measures():
        for level in main.NUTS:
            data = client.get(f'/api/karta.json?m={key}&l={level}')
            assert data.status_code == 200, (key, level, data.text[:500])
            assert data.json()['items']
    assert client.get('/api/karta.json?m=parties').status_code == 400
    assert client.get('/api/karta.json?m=chains_pp').status_code == 400


def test_an_old_cache_is_shown_with_a_note(client, conn):
    conn.execute("DELETE FROM pub_byudzhet.municipal_value WHERE measure = 'debt'")
    refresh(conn)
    text = client.get(f'/obshtini/{eik(conn, seed.VARNA)}').text
    assert 'задържан до второ четене' in text and '250 000 €' in text


def test_pages_read_only_the_serving_layer():
    import re
    for name in ('queries.py', 'facts.py', 'main.py'):
        text = (ROOT / 'app' / name).read_text(encoding='utf-8')
        for schema in re.findall(r'(?:FROM|JOIN)\s+([a-z_]+)\.', text):
            assert schema == 'pub' or schema.startswith('pub_'), (name, schema)


def test_the_queries_of_the_contract_read_only_serving_layers():
    import re
    for ind in INDICATORS:
        text = re.sub(r'extract\(\w+ FROM [\w.]+\)', '', ind['sql'])
        for schema in re.findall(r'(?:FROM|JOIN)\s+([a-z_]+)\.', text):
            assert schema == 'pub' or schema.startswith('pub_'), (ind['code'], schema)
