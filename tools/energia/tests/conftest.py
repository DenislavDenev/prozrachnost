"""The test database: the foundation of tools/danni migrated, then the tables of Енергия. Built once for the session;
every test starts with them empty. The tests also build a small archive of Наблюдател from the fixtures."""
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest

from ingest import pipeline

ROOT = Path(__file__).resolve().parent.parent
DANNI = ROOT.parent / 'danni'   # the foundation is not copied into the tool: the tests need the sibling folder
FIX = ROOT / 'tests' / 'fixtures'
SCHEMAS = ('api_v1', 'pub_energia', 'pub', 'energia', 'energia_src', 'danni_src', 'core', 'ops', 'live', 'old_ops')
TABLES = '''energia.load_hour, energia.forecast_hour, energia.gen_hour, energia.gas_price, energia_src.load_row,
    energia_src.gen_row, energia_src.gas_row, pub_energia.fuel, pub_energia.load_hour, pub_energia.load_day,
    pub_energia.gen_hour, pub_energia.gen_day, pub_energia.gas_price, pub_energia.source_state,
    pub_energia.source_problem'''


def at(text):
    return dt.datetime.fromisoformat(text).replace(tzinfo=dt.timezone.utc)


def stamp(t):
    return t.strftime('%Y-%m-%dT%H:%M:%SZ')


class Archive:
    """index.jsonl, the files and state/urls.json, as the archive of Наблюдател writes them."""

    def __init__(self, root):
        self.root = Path(root)
        (self.root / 'state').mkdir(parents=True, exist_ok=True)

    def load(self, name, read='T02:10:00', data=None):
        """Put the fixture of the load `name` as read at that time of its day."""
        data = data or (FIX / 'eso-load' / f'{name}.json').read_bytes()
        read_at = at(name[:10] + read)
        sha = hashlib.sha256(data).hexdigest()
        rel = f'eso_load/{name[:10]}.{sha[:12]}.json'
        (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.root / rel).write_bytes(data)
        with open(self.root / 'index.jsonl', 'a', encoding='utf-8') as f:
            f.write(json.dumps({'at': stamp(read_at), 'source': 'eso_load', 'key': 'latest', 'file': rel, 'sha256': sha,
                                'bytes': len(data)}) + '\n')
        (self.root / 'state' / 'urls.json').write_text(json.dumps({'last_ok': stamp(read_at)}), encoding='utf-8')
        return read_at


@pytest.fixture
def archive(tmp_path):
    return Archive(tmp_path / 'archive')


def rebuild(dsn, tmp):
    with pipeline.connect(dsn) as c:
        pipeline.require_test_db(c)
        for schema in SCHEMAS:
            c.execute(f'DROP SCHEMA IF EXISTS {schema} CASCADE')
        c.execute('DROP TABLE IF EXISTS public.schema_migrations')
    env = {**os.environ, 'DANNI_DSN': dsn, 'DANNI_ARCHIVE': str(tmp / 'archive'), 'DANNI_DATA': str(tmp / 'danni')}
    subprocess.run([sys.executable, '-m', 'ingest.run', '--step', 'migrate'], cwd=DANNI, env=env, check=True,
                   capture_output=True)
    with pipeline.connect(dsn) as c:
        pipeline.require_core(c, '0008')
        pipeline.migrate(c, 'energia', ROOT)
    # danni again, now that the datasets of this tool are registered: their right to be shown comes from its licence list
    subprocess.run([sys.executable, '-m', 'ingest.run', '--step', 'check'], cwd=DANNI, env=env, capture_output=True)
    with pipeline.connect(dsn) as c:
        assert c.execute("SELECT count(*) FROM core.dataset WHERE tool = 'energia' AND is_displayable").fetchone()[0] == 3


@pytest.fixture(scope='session')
def dsn(tmp_path_factory):
    dsn = os.environ.get('ENERGIA_TEST_DSN')
    if not dsn:
        pytest.skip('ENERGIA_TEST_DSN required')
    assert 'test' in psycopg.conninfo.conninfo_to_dict(dsn).get('dbname', '')
    rebuild(dsn, tmp_path_factory.mktemp('foundation'))
    return dsn


@pytest.fixture
def conn(dsn, tmp_path, monkeypatch):
    from ingest import run
    monkeypatch.setattr(run, 'RAW', tmp_path / 'raw')
    with pipeline.connect(dsn) as c:
        pipeline.require_test_db(c)
        c.execute(f'TRUNCATE {TABLES} RESTART IDENTITY CASCADE')
        c.execute("DELETE FROM pub.publication WHERE tool = 'energia'")
        for table in ('check_result', 'change_log', 'hold', 'fetch', 'load', 'run'):
            c.execute(f"DELETE FROM ops.{table} WHERE tool = 'energia'")
        yield c
