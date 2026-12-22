"""The pages, JSON and CSV against a database filled from the fixtures."""
import datetime as dt
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main, queries

from tests.test_store import gas_step, gen_step, load_step, page

PAGES = ['/', '/proizvodstvo', '/proizvodstvo?v=dni', '/proizvodstvo?v=meseci', '/proizvodstvo?v=chasove&d=2026-10-25',
         '/tovar', '/tovar?d=2026-10-06', '/ceni', '/godini', '/sources', '/how']


@pytest.fixture
def client(conn, dsn, archive, monkeypatch):
    load_step(conn, archive, archive.load('2026-10-07'))
    days = [dt.date(2026, 10, 25), dt.date(2026, 12, 17), dt.date(2026, 12, 20)]
    gen_step(conn, {d: page(d) for d in days}, today=dt.date(2026, 10, 26))
    gen_step(conn, {d: page(d) for d in days}, today=dt.date(2026, 12, 18))
    gen_step(conn, {d: page(d) for d in days}, today=dt.date(2026, 12, 21))
    gas_step(conn)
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


def test_every_page_renders_before_anything_is_read(conn, dsn, monkeypatch):
    monkeypatch.setattr(queries, 'DSN', dsn)
    empty = TestClient(main.app)
    for url in ['/', '/proizvodstvo', '/proizvodstvo?v=dni', '/proizvodstvo?v=meseci', '/tovar', '/ceni', '/godini',
                '/sources', '/how', '/tovar.csv', '/godini.csv', '/api/series.json?k=load-days']:
        assert empty.get(url).status_code == 200, url


@pytest.mark.parametrize('url', ['/proizvodstvo?v=x', '/proizvodstvo?d=1999-01-01', '/proizvodstvo?v=dni&m=1999-01',
                                 '/tovar?d=abc', '/tovar?d=1999-01-01', '/api/series.json?k=x'])
def test_what_does_not_exist_is_not_a_page(client, url):
    assert client.get(url).status_code in (400, 404), url


def test_the_hours_of_the_autumn_day_are_25_and_different(client):
    series = client.get('/api/series.json?k=production&v=chasove&d=2026-10-25').json()['series']
    labels = [x for x, _ in series[0]['points']]
    assert len(labels) == 25 and len(set(labels)) == 25 and labels[3:5] == ['03:00', '03:00′']
    assert client.get('/proizvodstvo.csv?v=chasove&d=2026-10-25').text.count('\n') == 26


def test_days_are_summed_in_energy_and_the_csv_has_the_scope_of_the_page(client):
    text = client.get('/proizvodstvo.csv?v=dni&m=2026-12').text
    lines = text.lstrip(chr(0xfeff)).split('\r\n')
    assert lines[0].startswith('Период,АЕЦ, GWh') or lines[0].startswith('Период,"АЕЦ, GWh"')
    assert [line[:10] for line in lines[1:3]] == ['2026-12-17', '2026-12-20']
    nuclear = float(lines[2].split(',')[1])
    assert 48 < nuclear < 50, 'GWh of one day, not MW added up'


def test_the_share_of_renewables_leaves_out_the_batteries():
    fuels = [dict(fuel='solar', generation=True, renewable=True), dict(fuel='nuclear', generation=True, renewable=False),
             dict(fuel='battery', generation=False, renewable=False)]
    assert main.shares(fuels, {'solar': 1, 'nuclear': 3, 'battery': 100}) == (4, 25)
    assert main.shares(fuels, {'solar': None, 'nuclear': None, 'battery': 5}) == (None, None)


def test_no_value_is_not_zero(client):
    assert main.number(None) == 'няма данни' and main.number(0) == '0'
    assert main.gwh(None) is None and main.total([None, None]) is None
    # the solar value the source broke on 17.12 at 10:00 is empty in the CSV
    rows = client.get('/proizvodstvo.csv?v=chasove&d=2026-12-17').text.split('\r\n')
    head = rows[0].lstrip(chr(0xfeff))
    ten = next(r for r in rows if r.startswith('2026-12-17 10:00')).split(',')
    assert head.split(',"')[8].startswith('Слънчеви') and ten[8] == '' and ten[1] != ''


def test_the_impossible_value_is_shown_marked_and_left_out_of_the_chart(client):
    assert 'извън възможното' in client.get('/tovar?d=2026-10-06').text
    series = client.get('/api/series.json?k=load-day&d=2026-10-06').json()['series']
    assert series[0]['points'][2] == ['02:00', None]
    assert '255923' in client.get('/tovar-chasove.csv?d=2026-10-06').text


def test_pages_read_only_the_serving_layer():
    sql = Path(queries.__file__).read_text(encoding='utf-8')
    used = set(re.findall(r'(?:FROM|JOIN)\s+([a-z_]+)\.[a-z_]+', sql))
    assert used == {'pub_energia', 'pub'}
