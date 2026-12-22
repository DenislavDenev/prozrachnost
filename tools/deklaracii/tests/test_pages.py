"""The pages, JSON and CSV against a database filled from the fixtures."""
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from app import main, queries

from tests.test_store import read_all

ROOT = Path(__file__).resolve().parent.parent
CATEGORY = 'Народни представители'


@pytest.fixture
def client(conn, dsn, register, monkeypatch):
    read_all(conn, register)
    monkeypatch.setattr(queries, 'DSN', dsn)
    return TestClient(main.app)


def file_with(conn, text):
    return conn.execute('''SELECT xml_file FROM pub_deklaracii.item WHERE year = 2026 AND company_name = %s
                           ORDER BY xml_file LIMIT 1''', (text,)).fetchone()[0]


def test_every_page_renders_with_the_publication_and_the_two_buttons(client, conn):
    file = file_with(conn, 'АЛВА СЪРВИСИС ООД')
    for path in ['/', '/?godina=2026', '/lica', '/lica?q=Примерен', f'/lica?k={quote(CATEGORY)}', f'/kategorii?k={quote(CATEGORY)}',
                 f'/deklaracii/2026/{file}', '/druzhestva', '/druzhestva?q=АЛВА', '/sources', '/how']:
        r = client.get(path)
        assert r.status_code == 200, path
        assert r.headers['X-Publication'], path
        assert 'Обратна връзка' in r.text and 'Подкрепи проекта' in r.text, path
    for path in ['/index.csv', '/lica.csv', '/lica.json', f'/kategorii.csv?k={quote(CATEGORY)}', f'/deklaracii/2026/{file}.csv',
                 '/druzhestva.csv', '/druzhestva.json', '/sources.csv', '/sources.json', '/healthz']:
        assert client.get(path).status_code == 200, path


def test_an_unknown_year_category_or_declaration_is_404(client):
    for path in ['/?godina=1999', '/kategorii?k=няма', '/deklaracii/2026/x.xml']:
        assert client.get(path).status_code == 404, path


def test_a_declaration_shows_its_tables_and_says_nothing_to_declare(client, conn):
    page = client.get(f"/deklaracii/2026/{file_with(conn, 'АЛВА СЪРВИСИС ООД')}").text
    assert 'АЛВА СЪРВИСИС ООД' in page and 'Юробанк България АД' in page and '43\xa0065\xa0BGN' in page
    assert 'Няма нищо за деклариране.' in page
    assert 'член на семейството' in page


def test_no_page_names_a_person_who_is_not_the_declarant_or_an_address(client, conn):
    files = [f for (f,) in conn.execute('SELECT xml_file FROM pub_deklaracii.declaration')]
    declarants = [n for (n,) in conn.execute('SELECT declarant::text FROM pub_deklaracii.declaration UNION SELECT declarant::text FROM pub_deklaracii.entry')]
    for file in files:
        for path in (f'/deklaracii/2026/{file}', f'/deklaracii/2026/{file}.csv'):
            text = client.get(path).text
            for name in declarants:
                text = text.replace(name, '')
            assert 'Примерен' not in text and 'Примерна' not in text, path


def test_a_value_that_is_missing_is_not_zero():
    assert main.number(None) == 'няма данни'
    assert main.cell({'amount': None, 'currency': None}, 'amount') == ''
    assert main.number(0) == '0'


def test_a_spreadsheet_formula_in_a_name_is_made_text():
    assert main.safe('=1+1') == "'=1+1" and main.safe('ООД') == 'ООД' and main.safe(None) == ''


def test_pages_read_only_the_serving_layer():
    text = (ROOT / 'app' / 'queries.py').read_text(encoding='utf-8')
    for schema in ('FROM deklaracii.', 'JOIN deklaracii.', 'FROM deklaracii_src.', 'FROM ops.', 'FROM core.'):
        assert schema not in text
