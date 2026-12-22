"""The pages, JSON and CSV over a published read of the fixtures: every page renders, the filters give the same scope
to the table and the CSV, and nothing of a person is shown."""
import csv
import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from .test_store import source, step

PROJECT = 'BG05SFOP001-5.001-0001'


@pytest.fixture
def client(conn, dsn, monkeypatch):
    from app import main, queries
    problems, _, _ = step(conn, source())
    assert problems == []
    monkeypatch.setattr(queries, 'DSN', dsn)
    return TestClient(main.app)


def rows(response):
    assert response.status_code == 200
    return list(csv.reader(io.StringIO(response.text.lstrip('﻿'))))[1:]


def test_every_page_renders(client):
    eik = rows(client.get('/organizatsii.csv?role=beneficiary'))[0][0]
    for path in ('/', '/karta', '/karta?l=oblasti&p=1', '/karta?l=rayoni', '/karta?l=makrorayoni', '/proekti',
                 '/proekti?p=1&sort=paid&oblast=VRC', f'/proekt/{PROJECT}', '/organizatsii', '/organizatsii?role=contractor',
                 '/organizatsii?role=sub', f'/organizatsii/{eik}', '/sources', '/how', '/healthz'):
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.headers.get('x-publication'), path
        assert 'Лице' not in response.text and 'Примерно' not in response.text, path
    home = client.get('/').text
    assert 'Обратна връзка' in home and 'Подкрепи проекта' in home
    assert '30,2\xa0млн.\xa0€' in home   # 30 157 785,21 € of the two programmes


def test_unknown_things_are_not_found_or_refused(client):
    assert client.get('/proekt/NQMA').status_code == 404
    assert client.get('/organizatsii/123456789').status_code == 404
    assert client.get('/proekti?p=999').status_code == 404
    assert client.get('/proekti?oblast=XXX').status_code == 404
    assert client.get('/proekti?p=abc').status_code == 400
    assert client.get('/proekti?sort=x').status_code == 400
    assert client.get('/karta?l=x').status_code == 400
    assert client.get('/organizatsii?role=x').status_code == 400


def test_the_csv_has_the_scope_of_the_filters(client):
    every = rows(client.get('/proekti.csv'))
    assert len(every) == 13
    assert len(rows(client.get('/proekti.csv?p=8010777'))) == 4
    vratsa = rows(client.get('/proekti.csv?oblast=VRC'))
    assert [r[0] for r in vratsa] == ['BG05SFOP001-4.001-0024']
    # a municipality of another oblast is dropped together with the choice of the old oblast
    assert rows(client.get('/proekti.csv?oblast=VRC&obshtina=BLG03')) == vratsa
    none = next(r for r in every if r[0] == 'BG05SFOP001-2.006-0023')
    assert none[9] == ''   # no payments: empty, not 0
    assert len(rows(client.get(f'/dogovori.csv?proekt={PROJECT}'))) > 1
    assert len(rows(client.get('/sources.csv'))) == 2


def test_the_tables_of_an_organisation_have_csv(client):
    eik = rows(client.get('/organizatsii.csv?role=contractor'))[0][0]
    assert rows(client.get(f'/organizatsii/{eik}/dogovori.csv'))
    for table in ('izpalniteli', 'vazlozhiteli', 'podizpalnitel'):
        rows(client.get(f'/organizatsii/{eik}/{table}.csv'))
    assert client.get(f'/organizatsii/{eik}/x.csv').status_code == 404
    assert client.get('/organizatsii/000000000/dogovori.csv').status_code == 404


def test_the_map_counts_projects_once_in_each_area(client):
    towns = {i['code']: i['v'] for i in client.get('/api/karta.json?l=obshtini').json()['items']}
    assert len(towns) == 265 and sum(towns.values()) > 0
    oblasts = client.get('/api/karta.json?l=oblasti').json()['items']
    assert len(oblasts) == 28
    assert client.get('/api/obshtini/SOF46.json').json()['projects'] == towns['000696327']
    # every code of every level has its outline, or the area would be in the list and missing from the map
    static = Path(__file__).resolve().parent.parent / 'app' / 'static'
    shapes = json.loads((static / 'europe.json').read_text(encoding='utf-8'))['bg']
    shapes['4'] = json.loads((static / 'bg-municipalities.json').read_text(encoding='utf-8'))['shapes']
    for level, depth in (('obshtini', '4'), ('oblasti', '3'), ('rayoni', '2'), ('makrorayoni', '1')):
        assert {i['code'] for i in client.get(f'/api/karta.json?l={level}').json()['items']} <= set(shapes[depth]), level
    assert len(rows(client.get('/karta.csv?l=oblasti'))) == 28


def test_a_formula_in_the_source_stays_text(client):
    from app import main
    assert main.cell('=1+1') == "'=1+1" and main.cell(None) == ''
    assert json.dumps(client.get('/sources.json').json())
