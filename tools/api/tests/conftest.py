"""The test database: the foundation of tools/danni, the tables of the tools the API reads, the views of the API,
and a few rows in the serving layer. The API itself connects with the rights of the role api_ro and nothing more.
Built once for the session; the rows are never changed by a test."""
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT.parent
DANNI = TOOLS / 'danni'
SCHEMAS = ('api_v1', 'pub_byudzhet', 'pub_naselenie', 'pub_obrazovanie', 'pub_zakoni', 'pub', 'byudzhet', 'byudzhet_src',
           'naselenie', 'naselenie_src', 'obrazovanie', 'obrazovanie_src', 'zakoni', 'zakoni_src', 'danni_src', 'core', 'ops')

ROWS = """
INSERT INTO pub_byudzhet.report (kind, period_end, uri, version, currency, reconciliation)
VALUES ('state', '2025-12-31', 'res-1', '1', 'BGN', 'ok'), ('state', '2026-01-31', 'res-2', '1', 'EUR', 'ok');
INSERT INTO pub_byudzhet.state_line (period_end, row_no, line, law_original, actual_original, source_unit, currency,
                                     law_amount, actual_amount, pct)
SELECT d, n, CASE n WHEN 1 THEN '=HYPERLINK("x")' WHEN 2 THEN 'Разходи, "общо"' ELSE 'перо ' || n END,
       NULL, n, 'хил.', c, NULL, -n * 1000.5, 0
FROM (VALUES ('2025-12-31'::date, 'BGN'), ('2026-01-31', 'EUR')) p(d, c), generate_series(1, 4) n;
INSERT INTO pub_zakoni.act (pris_id, doc_num, accepted, year, act_type, about, about_original, active, confidential, origin,
                            relations, source, source_url, raw_sha256, first_seen, last_seen)
VALUES (7, '1', '2025-03-01', 2025, 'Решение', 'за нещо', 'за нещо', true, false, 'x', 0, 's', 'https://x.bg/7', 'a',
        '2025-03-02', '2025-03-02');
INSERT INTO pub.publication (tool, changes) VALUES ('byudzhet', '{}');
"""


def build(dsn, tmp):
    from ingest import run
    spec = importlib.util.spec_from_file_location('pipeline', DANNI / 'pipeline.py')   # the one shared module
    pipeline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pipeline)
    with pipeline.connect(dsn) as c:
        pipeline.require_test_db(c)
        for schema in SCHEMAS:
            c.execute(f'DROP SCHEMA IF EXISTS {schema} CASCADE')
        if not c.execute("SELECT 1 FROM pg_roles WHERE rolname = 'api_ro'").fetchone():
            c.execute('CREATE ROLE api_ro')
    (tmp / 'archive' / 'ekatte').mkdir(parents=True)
    shutil.copy(DANNI / 'tests' / 'fixtures' / 'ekatte.zip', tmp / 'archive' / 'ekatte' / '2026-09-29.002862bf0655.zip')
    env = {**os.environ, 'DANNI_DSN': dsn, 'DANNI_ARCHIVE': str(tmp / 'archive'), 'DANNI_DATA': str(tmp / 'danni')}
    for step in ('migrate', 'place'):
        subprocess.run([sys.executable, '-m', 'ingest.run', '--step', step], cwd=DANNI, env=env, check=True, capture_output=True)
    with pipeline.connect(dsn) as c:
        for tool in ('naselenie', 'byudzhet', 'obrazovanie', 'zakoni'):
            pipeline.migrate(c, tool, TOOLS / tool)
    # danni again, now that the datasets of the tools are registered: their rights come from its licence list
    subprocess.run([sys.executable, '-m', 'ingest.run', '--step', 'check'], cwd=DANNI, env=env, capture_output=True)
    with psycopg.connect(dsn, autocommit=True) as c:
        made, missing = run.views(c)
        assert not missing, missing
        c.execute(ROWS)
    return made


@pytest.fixture(scope='session')
def dsn(tmp_path_factory):
    dsn = os.environ.get('API_TEST_DSN')
    if not dsn:
        pytest.skip('API_TEST_DSN required')
    assert 'test' in psycopg.conninfo.conninfo_to_dict(dsn).get('dbname', '')
    build(dsn, tmp_path_factory.mktemp('foundation'))
    return dsn


@pytest.fixture
def conn(dsn):
    with psycopg.connect(dsn, autocommit=True) as c:
        yield c


@pytest.fixture
def client(dsn, monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    monkeypatch.setattr(main, 'DSN', psycopg.conninfo.make_conninfo(dsn, options='-c role=api_ro'))
    main._hits.clear()
    main._columns.clear()
    return TestClient(main.app)
