"""The API against a real database: what it hands out, and what it must never hand out."""
import csv
import io
import re

import psycopg
import pytest

from app import registry

RESOURCES = registry.load()


def test_every_resource_is_named_after_a_set_that_may_be_handed_out(client, conn):
    handed = {d for d, in conn.execute('SELECT dataset FROM core.dataset WHERE is_distributable')}
    assert {r.dataset for r in RESOURCES.values()} <= handed
    assert conn.execute('SELECT count(*) FROM core.api_licence_violation').fetchone()[0] == 0


def test_the_key_of_a_resource_is_the_key_of_its_first_table(conn, dsn):
    """A key that is not unique would drop rows between two pages."""
    for r in RESOURCES.values():
        table = re.search(r'\bFROM (pub_\w+\.\w+)', r.sql).group(1)
        pk = [c for c, in conn.execute(
            'SELECT a.attname FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) '
            'WHERE i.indrelid = %s::regclass AND i.indisprimary', (table,))]
        assert sorted(pk) == sorted(r.key), r.name


def test_a_view_over_a_set_that_may_not_be_handed_out_is_refused_and_nothing_changes(conn, tmp_path, monkeypatch):
    from ingest import run
    (tmp_path / 'a_new_view.sql').write_text('-- dataset: byudzhet.mf\n-- title: x\n-- key: kind, period_end\n'
                                             'SELECT kind, period_end FROM pub_byudzhet.report\n', encoding='utf-8')
    (tmp_path / 'places.sql').write_text('-- dataset: byudzhet.mf\n-- title: x\n-- key: municipality_code\n'
                                         'SELECT municipality_code FROM pub.municipality\n', encoding='utf-8')
    monkeypatch.setattr(registry, 'VIEWS', tmp_path)
    with pytest.raises(run.Refused, match='places'):
        run.views(conn)
    assert conn.execute("SELECT to_regclass('api_v1.places'), to_regclass('api_v1.a_new_view')").fetchone() == (None, None)


def test_the_role_of_the_service_reads_nothing_outside_the_api(dsn):
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute('SET ROLE api_ro')
        c.execute('SELECT count(*) FROM api_v1.byudzhet_state_lines')
        for table in ('pub_byudzhet.state_line', 'pub.municipality', 'core.dataset'):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(f'SELECT 1 FROM {table}')


def test_the_datasets_say_their_licence_and_only_the_handed_ones_have_resources(client):
    body = client.get('/v1/datasets').json()
    assert body['licence'] == 'CC BY 4.0' and body['publication']
    by = {d['dataset']: d for d in body['datasets']}
    assert 'byudzhet_state_lines' in by['byudzhet.mf']['resources']
    assert by['danni.municipality']['resources'] == [] and not by['danni.municipality']['is_distributable']
    one = client.get('/v1/datasets/byudzhet.mf').json()
    lines = next(r for r in one['resources'] if r['name'] == 'byudzhet_state_lines')
    assert lines['key'] == ['period_end', 'row_no'] and {'name': 'row_no', 'type': 'integer'} in lines['columns']
    assert client.get('/v1/datasets/nqma.takav').status_code == 404


def test_the_pages_walk_every_row_once(client):
    seen, url = [], '/v1/data/byudzhet_state_lines?limit=3&fields=line'
    for _ in range(10):   # a cursor that does not move would go on for ever
        body = client.get(url).json()
        assert body['source'] == 'Министерство на финансите' and body['licence'] == 'CC BY 4.0'
        assert all(list(r) == ['line'] for r in body['rows'])
        seen += body['rows']
        url = body['next']
        if not url:
            break
    assert not url and len(seen) == 8


def test_the_filters(client):
    get = lambda q: client.get('/v1/data/byudzhet_state_lines?' + q).json()['rows']
    assert len(get('currency=EUR')) == 4
    assert len(get('row_no=1&row_no=2')) == 4
    assert len(get('period_end_from=2026-01-01')) == 4
    assert len(get('period_end_to=2025-12-31&row_no_from=3')) == 2
    assert get('currency=EUR&row_no=2')[0]['actual_amount'] == -2001
    assert get('currency=EUR&row_no=1')[0]['actual_amount'] == -1000.5


def test_a_wrong_request_is_a_problem_not_an_empty_answer(client):
    for url in ('/v1/data/byudzhet_state_lines?curency=EUR', '/v1/data/byudzhet_state_lines?fields=nqma',
                '/v1/data/byudzhet_state_lines?period_end=vchera', '/v1/data/byudzhet_state_lines?limit=0',
                '/v1/data/byudzhet_state_lines?limit=1001', '/v1/data/byudzhet_state_lines?after=%25%25',
                '/v1/data/byudzhet_state_lines?format=xml', '/v1/data/byudzhet_state_lines?limit=many'):
        r = client.get(url)
        assert r.status_code == 400 and r.headers['content-type'] == 'application/problem+json', url
    r = client.get('/v1/data/nqma')
    assert r.status_code == 404 and r.json()['status'] == 404
    assert client.get('/v1/nqma').headers['content-type'] == 'application/problem+json'


def test_the_csv_has_the_rows_the_licence_and_no_formulas(client):
    for url in ('/v1/data/byudzhet_state_lines?format=csv&period_end=2025-12-31', '/v1/dumps/byudzhet_state_lines.csv'):
        r = client.get(url)
        assert r.status_code == 200 and r.content.startswith(b'\xef\xbb\xbf'), url
        assert 'creativecommons.org/licenses/by/4.0' in r.headers['link'] and 'data.egov.bg' in r.headers['link']
        rows = list(csv.DictReader(io.StringIO(r.content.decode('utf-8-sig'), newline='')))
        assert len(rows) == (4 if 'format=csv' in url else 8), url
        assert rows[0]['line'] == '\'=HYPERLINK("x")' and rows[1]['line'] == 'Разходи, "общо"'
        assert rows[0]['actual_amount'] == '-1000.5' and rows[0]['law_amount'] == ''
    first = client.get('/v1/data/byudzhet_state_lines?format=csv&limit=2')
    assert 'rel="next"' in first.headers['link']


def test_an_answer_is_kept_until_the_publication_moves(client, conn):
    first = client.get('/v1/data/byudzhet_reports')
    tag = first.headers['etag']
    assert first.headers['x-publication'] and first.headers['access-control-allow-origin'] == '*'
    assert client.get('/v1/data/byudzhet_reports', headers={'If-None-Match': tag}).status_code == 304
    conn.execute("INSERT INTO pub.publication (tool, changes) VALUES ('zakoni', '{}')")
    second = client.get('/v1/data/byudzhet_reports', headers={'If-None-Match': tag})
    assert second.status_code == 200 and second.headers['etag'] != tag
    tools = {t['tool']: t['publication_id'] for t in client.get('/v1/status').json()['tools']}
    assert tools['zakoni'] > tools['byudzhet']


def test_one_address_has_a_limit(client, monkeypatch):
    from app import main
    monkeypatch.setattr(main, 'RATE', 3)
    monkeypatch.setattr(main, 'DUMP_RATE', 1)
    assert [client.get('/v1/indicators').status_code for _ in range(4)] == [200, 200, 200, 429]
    assert int(client.get('/v1/indicators').headers['retry-after']) > 0
    assert [client.get('/v1/dumps/byudzhet_reports.csv').status_code for _ in range(2)] == [200, 429]
    assert client.get('/healthz').json()['ok'] is True


def test_every_resource_answers_and_is_in_the_description(client):
    paths = client.get('/v1/openapi.json').json()['paths']
    assert {'/v1/datasets', '/v1/datasets/{dataset}', '/v1/data/{name}', '/v1/dumps/{name}.csv', '/v1/indicators',
            '/v1/status'} <= set(paths)
    for name in RESOURCES:
        page = client.get(f'/v1/data/{name}?limit=2')
        assert page.status_code == 200 and isinstance(page.json()['rows'], list), name


def test_the_page_about_the_api(client):
    r = client.get('/')
    assert r.status_code == 200 and r.headers['x-publication']
    assert 'byudzhet_state_lines' in r.text and 'Подкрепи проекта' in r.text and 'Обратна връзка' in r.text
    assert 'None' not in r.text
    assert not re.findall(r'<(?:script|link)[^>]+(?:src|href)="https?://', r.text)
    assert client.get('/static/app.css').status_code == 200 and client.get('/favicon.svg').status_code == 200
