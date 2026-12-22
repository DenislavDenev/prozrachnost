"""The test database: the foundation of tools/danni migrated and its places loaded from the real EKATTE archive by
danni's own step, then the tables of Еврофондове. Built once for the session; every test starts with them empty."""
import datetime as dt
import gzip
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
FIX = ROOT / 'tests' / 'fixtures' / 'isun'
SCHEMAS = ('api_v1', 'pub_evrofondove', 'pub', 'evrofondove', 'evrofondove_src', 'danni_src', 'core', 'ops', 'live', 'old_ops')
TABLES = ', '.join(f'evrofondove.{t}' for t in ('programme', 'project', 'contract', 'entity', 'project_place')) + ', ' + ', '.join(
    f'evrofondove_src.{t}' for t in ('project', 'contract', 'entity')) + ', ' + ', '.join(
    f'pub_evrofondove.{t}' for t in ('programme', 'project', 'project_place', 'partner', 'contract', 'contract_sub', 'org',
                                     'pair', 'source_state', 'source_problem'))
NOW = dt.datetime(2026, 12, 22, 21, 0, tzinfo=dt.timezone.utc)   # the day the fixtures were read


class Source:
    """ИСУН as the fixtures: get(url, kind) returns the gzipped answer. `answers` replaces some, by programme id,
    'criteria' or 'totals'; a callable or an exception is used as it is."""

    def __init__(self, **answers):
        self.answers = {'criteria': (FIX / 'criteria.json').read_bytes(), 'totals': (FIX / 'totals.xml').read_bytes(),
                        '1': (FIX / 'programme-1.json').read_bytes(), '8010777': (FIX / 'programme-8010777.json').read_bytes()}
        self.answers.update(answers)
        self.asked = []

    def __call__(self, url, kind='json'):
        key = 'criteria' if url.endswith('criteria') else 'totals' if url.endswith('ExportToXml') else url.rsplit('=', 1)[1]
        self.asked.append(key)
        value = self.answers[key]
        if isinstance(value, Exception):
            raise value
        return gzip.compress(value, mtime=0)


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
        pipeline.require_core(c, '0009')
        pipeline.migrate(c, 'evrofondove', ROOT)
    # danni again, now that the dataset of this tool is registered: its right to be shown comes from the licence
    # list of danni, and the places are published into the serving layer
    subprocess.run([sys.executable, '-m', 'ingest.run', '--step', 'check'], cwd=DANNI, env=env, capture_output=True)
    with pipeline.connect(dsn) as c:
        assert c.execute("SELECT count(*) FROM core.dataset WHERE tool = 'evrofondove' AND is_displayable").fetchone()[0] == 1
        assert c.execute('SELECT count(*) FROM pub.municipality').fetchone()[0] == 265


@pytest.fixture(scope='session')
def dsn(tmp_path_factory):
    dsn = os.environ.get('EVROFONDOVE_TEST_DSN')
    if not dsn:
        pytest.skip('EVROFONDOVE_TEST_DSN required')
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
        c.execute("DELETE FROM pub.publication WHERE tool = 'evrofondove'")
        c.execute("UPDATE ops.check_rule SET is_active = true WHERE tool = 'evrofondove'")
        for table in ('check_result', 'change_log', 'hold', 'fetch', 'load', 'run'):
            c.execute(f"DELETE FROM ops.{table} WHERE tool = 'evrofondove'")
        yield c
