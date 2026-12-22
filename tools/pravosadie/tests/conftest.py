"""The test database: the foundation of tools/danni migrated and its places loaded from the real EKATTE archive by
danni's own step, then the tables of Правосъдие. Built once for the session; every test starts with them empty.

The sources are stood in for by the fixtures: real files of the judicial council and the prosecution, cut to a few."""
import datetime as dt
import os
import shutil
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest

from ingest import pipeline

ROOT = Path(__file__).resolve().parent.parent
DANNI = ROOT.parent / 'danni'   # the foundation is not copied into the tool: the tests need the sibling folder
FIX = ROOT / 'tests' / 'fixtures'
SCHEMAS = ('api_v1', 'pub_pravosadie', 'pub', 'pravosadie', 'pravosadie_src', 'danni_src', 'core', 'ops', 'live', 'old_ops')
TABLES = '''pravosadie.court, pravosadie.file, pravosadie.summary, pravosadie.court_load, pravosadie.load_total,
    pravosadie.movement, pravosadie.prosecution, pravosadie_src.vss_file, pravosadie_src.summary_row,
    pravosadie_src.load_row, pravosadie_src.load_total, pravosadie_src.movement_row, pravosadie_src.prb_row,
    pub_pravosadie.court, pub_pravosadie.court_year, pub_pravosadie.movement, pub_pravosadie.national,
    pub_pravosadie.prosecution, pub_pravosadie.file, pub_pravosadie.source_state, pub_pravosadie.source_problem'''


def rebuild(dsn, tmp):
    with pipeline.connect(dsn) as c:
        pipeline.require_test_db(c)
        for schema in SCHEMAS:
            c.execute(f'DROP SCHEMA IF EXISTS {schema} CASCADE')
        c.execute('DROP TABLE IF EXISTS public.schema_migrations')
    (tmp / 'archive' / 'ekatte').mkdir(parents=True)
    shutil.copy(DANNI / 'tests' / 'fixtures' / 'ekatte.zip', tmp / 'archive' / 'ekatte' / '2026-09-29.002862bf0655.zip')
    env = {**os.environ, 'DANNI_DSN': dsn, 'DANNI_ARCHIVE': str(tmp / 'archive'), 'DANNI_DATA': str(tmp / 'danni')}
    for step in ('migrate', 'place'):
        subprocess.run([sys.executable, '-m', 'ingest.run', '--step', step], cwd=DANNI, env=env, check=True, capture_output=True)
    with pipeline.connect(dsn) as c:
        pipeline.require_core(c, '0008')
        pipeline.migrate(c, 'pravosadie', ROOT)
    # danni again, now that the datasets of this tool are registered: their right to be shown comes from the licence
    # list of danni, and the places are published into the serving layer
    subprocess.run([sys.executable, '-m', 'ingest.run', '--step', 'check'], cwd=DANNI, env=env, capture_output=True)
    with pipeline.connect(dsn) as c:
        assert c.execute("SELECT count(*) FROM core.dataset WHERE tool = 'pravosadie' AND is_displayable").fetchone()[0] == 2
        assert c.execute('SELECT count(*) FROM pub.municipality').fetchone()[0] == 265


@pytest.fixture(scope='session')
def dsn(tmp_path_factory):
    dsn = os.environ.get('PRAVOSADIE_TEST_DSN')
    if not dsn:
        pytest.skip('PRAVOSADIE_TEST_DSN required')
    assert 'test' in psycopg.conninfo.conninfo_to_dict(dsn).get('dbname', '')
    rebuild(dsn, tmp_path_factory.mktemp('foundation'))
    return dsn


@pytest.fixture
def conn(dsn, tmp_path, monkeypatch):
    from ingest import run
    monkeypatch.setattr(run, 'RAW', tmp_path / 'raw')
    with pipeline.connect(dsn) as c:
        pipeline.require_test_db(c)
        c.execute(f'TRUNCATE {TABLES} RESTART IDENTITY')
        c.execute("DELETE FROM pub.publication WHERE tool = 'pravosadie'")
        c.execute("UPDATE ops.check_rule SET is_active = true WHERE tool = 'pravosadie'")
        for table in ('check_result', 'change_log', 'hold', 'fetch', 'load', 'run'):
            c.execute(f"DELETE FROM ops.{table} WHERE tool = 'pravosadie'")
        yield c
