"""The test database: the foundation of tools/danni migrated and its places loaded from the real EKATTE archive by
danni's own step, then the tables of Труд и пенсии. Built once for the session; every test starts with them empty."""
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest

from ingest import noi, pipeline

ROOT = Path(__file__).resolve().parent.parent
DANNI = ROOT.parent / 'danni'   # the foundation is not copied into the tool: the tests need the sibling folder
FIX = ROOT / 'tests' / 'fixtures'
SCHEMAS = ('api_v1', 'pub_trud', 'pub', 'trud', 'trud_src', 'danni_src', 'core', 'ops', 'live', 'old_ops')
TABLES = '''trud.unemployment, trud.noi, trud.wage, trud_src.az_row, trud_src.noi_row, trud_src.wage_row,
    pub_trud.unemployment, pub_trud.noi, pub_trud.wage, pub_trud.source_state, pub_trud.source_problem'''
NOW = dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.timezone.utc)   # the day the fixtures were read


def az_file(name):
    return (FIX / 'az' / name).read_bytes()


class Archive:
    """index.jsonl, the files and state/egov.json, as the archive of Наблюдател writes them."""

    def __init__(self, root):
        self.root = Path(root)
        (self.root / 'state').mkdir(parents=True, exist_ok=True)

    def put(self, key, data, at=NOW):
        sha = hashlib.sha256(data).hexdigest()
        rel = f'egov/{key.replace("/", "_")}.{sha[:12]}.json'
        (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.root / rel).write_bytes(data)
        with open(self.root / 'index.jsonl', 'a', encoding='utf-8') as f:
            f.write(json.dumps({'at': at.strftime('%Y-%m-%dT%H:%M:%SZ'), 'source': 'egov', 'key': key, 'file': rel,
                                'sha256': sha, 'bytes': len(data)}, ensure_ascii=False) + '\n')

    def noi(self, changed=None, at=NOW):
        """The six sets of НОИ; `changed` replaces the answer of some."""
        index = json.loads((FIX / 'noi' / 'resources.json').read_text(encoding='utf-8'))
        for key, (uri, _) in noi.DATASETS.items():
            resource = index[key]['resource']
            self.put(f'{uri}/list', json.dumps([{'uri': resource}]).encode(), at)
            self.put(resource, (changed or {}).get(key) or (FIX / 'noi' / f'{key}.json').read_bytes(), at)
        (self.root / 'state' / 'egov.json').write_text(json.dumps({'last_ok': at.strftime('%Y-%m-%dT%H:%M:%SZ')}),
                                                       encoding='utf-8')


@pytest.fixture
def archive(tmp_path):
    return Archive(tmp_path / 'archive')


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
        pipeline.migrate(c, 'trud', ROOT)
    # danni again, now that the datasets of this tool are registered: their right to be shown comes from the licence
    # list of danni, and the places are published into the serving layer
    subprocess.run([sys.executable, '-m', 'ingest.run', '--step', 'check'], cwd=DANNI, env=env, capture_output=True)
    with pipeline.connect(dsn) as c:
        assert c.execute("SELECT count(*) FROM core.dataset WHERE tool = 'trud' AND is_displayable").fetchone()[0] == 3
        assert c.execute('SELECT count(*) FROM pub.oblast').fetchone()[0] == 28


@pytest.fixture(scope='session')
def dsn(tmp_path_factory):
    dsn = os.environ.get('TRUD_TEST_DSN')
    if not dsn:
        pytest.skip('TRUD_TEST_DSN required')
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
        c.execute("DELETE FROM pub.publication WHERE tool = 'trud'")
        c.execute("UPDATE ops.check_rule SET is_active = true WHERE tool = 'trud'")
        for table in ('check_result', 'change_log', 'hold', 'fetch', 'load', 'run'):
            c.execute(f"DELETE FROM ops.{table} WHERE tool = 'trud'")
        yield c
