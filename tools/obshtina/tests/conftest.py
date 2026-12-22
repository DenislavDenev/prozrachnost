"""The test database: the foundation of tools/danni with its places from the real EKATTE archive, then the migrations
of every tool this one reads, as they are in this repository, then our own. So a change in the serving layer of any of
those tools that breaks a query here fails this CI.

The rows of the other tools are written by hand into their real serving tables (seed.py): the numbers are made up for
the tests, the shapes are theirs. Built once for the session; every test starts with them empty."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest

from ingest import pipeline

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT.parent   # the other tools are not copied into this one: the tests need the sibling folders
SOURCES = ['naselenie', 'byudzhet', 'tender', 'subsidii', 'evrofondove', 'obrazovanie', 'izbori', 'imoti', 'pazar',
           'administracia', 'zakoni', 'kontrol', 'trud', 'sigurnost']
EKATTE = TOOLS / 'naselenie' / 'tests' / 'fixtures' / 'ekatte.zip'


def rebuild(dsn, tmp):
    with pipeline.connect(dsn) as c:
        pipeline.require_test_db(c)
        for (schema,) in c.execute("""SELECT nspname FROM pg_namespace WHERE nspname !~ '^pg_'
                AND nspname NOT IN ('information_schema', 'public')""").fetchall():
            c.execute(f'DROP SCHEMA IF EXISTS {schema} CASCADE')
        c.execute('DROP TABLE IF EXISTS public.schema_migrations')
    (tmp / 'archive' / 'ekatte').mkdir(parents=True)
    shutil.copy(EKATTE, tmp / 'archive' / 'ekatte' / '2026-09-29.002862bf0655.zip')
    env = {**os.environ, 'DANNI_DSN': dsn, 'DANNI_ARCHIVE': str(tmp / 'archive'), 'DANNI_DATA': str(tmp / 'danni')}
    danni = TOOLS / 'danni'
    for step in ('migrate', 'place'):
        subprocess.run([sys.executable, '-m', 'ingest.run', '--step', step], cwd=danni, env=env, check=True, capture_output=True)
    with pipeline.connect(dsn) as c:
        for tool in SOURCES:
            pipeline.migrate(c, tool, TOOLS / tool)
    subprocess.run([sys.executable, '-m', 'ingest.run', '--step', 'migrate'], cwd=ROOT,
                   env={**os.environ, 'OBSHTINA_DSN': dsn}, check=True, capture_output=True)
    # danni again, now that every dataset is registered: the right to be shown comes from its licence list, and the
    # places are published into the serving layer
    subprocess.run([sys.executable, '-m', 'ingest.run', '--step', 'check'], cwd=danni, env=env, capture_output=True)
    with pipeline.connect(dsn) as c:
        assert c.execute("SELECT is_displayable FROM core.dataset WHERE dataset = 'obshtina.facts'").fetchone()[0]
        assert c.execute('SELECT count(*) FROM pub.municipality').fetchone()[0] == 265


@pytest.fixture(scope='session')
def dsn(tmp_path_factory):
    dsn = os.environ.get('OBSHTINA_TEST_DSN')
    if not dsn:
        pytest.skip('OBSHTINA_TEST_DSN required')
    assert 'test' in psycopg.conninfo.conninfo_to_dict(dsn).get('dbname', '')
    rebuild(dsn, tmp_path_factory.mktemp('foundation'))
    return dsn


@pytest.fixture
def conn(dsn):
    with pipeline.connect(dsn) as c:
        pipeline.require_test_db(c)
        for (schema,) in c.execute("SELECT nspname FROM pg_namespace WHERE nspname ~ '^pub_'").fetchall():
            tables = [f'{schema}.{t}' for (t,) in c.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = %s", (schema,)).fetchall()]
            if tables:
                c.execute(f'TRUNCATE {", ".join(tables)} CASCADE')
        c.execute('TRUNCATE obshtina.observation, obshtina_src.row RESTART IDENTITY')
        c.execute("DELETE FROM pub.publication WHERE tool = 'obshtina'")
        c.execute("UPDATE ops.check_rule SET is_active = true WHERE tool = 'obshtina'")
        c.execute("UPDATE core.dataset SET is_displayable = true WHERE dataset IN "
                  "('naselenie.grao', 'byudzhet.mf', 'tender.eop')")
        for table in ('check_result', 'change_log', 'hold', 'fetch', 'load', 'run'):
            c.execute(f"DELETE FROM ops.{table} WHERE tool = 'obshtina'")
        yield c
