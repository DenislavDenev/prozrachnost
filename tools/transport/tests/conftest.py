"""The test database: the foundation of tools/danni migrated and its places loaded by danni's own step, then the tables of
Транспорт. Built once for the session; every test starts with them empty.

The tests also build a small archive of Наблюдател from the fixtures, laid out as it writes it."""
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

from ingest import pipeline

from tests.helpers import FIX

ROOT = Path(__file__).resolve().parent.parent
DANNI = ROOT.parent / 'danni'   # the foundation is not copied into the tool: the tests need the sibling folder
SCHEMAS = ('api_v1', 'pub_transport', 'pub', 'transport', 'transport_src', 'danni_src', 'core', 'ops', 'live', 'old_ops')
TABLES = '''transport_src.route, transport_src.stop, transport.route, transport.stop, transport.pattern, transport.trip_day,
    transport.reading, transport.gap, transport.day, transport.route_day, transport.route_hour, transport.stop_day,
    pub_transport.route, pub_transport.stop, pub_transport.day, pub_transport.route_day, pub_transport.route_hour,
    pub_transport.stop_day, pub_transport.source_state'''
NOW = dt.datetime(2026, 12, 22, 3, 0, tzinfo=dt.timezone.utc)   # the morning the fixtures were read, before the service


def stamp(t):
    return t.strftime('%Y-%m-%dT%H:%M:%SZ')


class Archive:
    """index.jsonl, the files and state/<source>.json, as the archive of Наблюдател writes them."""

    def __init__(self, root):
        self.root = Path(root)
        (self.root / 'state').mkdir(parents=True, exist_ok=True)

    def timetable(self, data=None, at=NOW):
        data = data or (FIX / 'gtfs' / 'static.zip').read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        rel = f'gtfs_sofia/{at.date()}.{sha[:12]}.zip'
        (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.root / rel).write_bytes(data)
        with open(self.root / 'index.jsonl', 'a', encoding='utf-8') as f:
            f.write(json.dumps({'at': stamp(at), 'source': 'gtfs_sofia', 'key': 'latest', 'file': rel, 'sha256': sha,
                                'bytes': len(data)}) + '\n')
        (self.root / 'state' / 'urls.json').write_text(json.dumps({'seen': {}, 'last_ok': stamp(at)}), encoding='utf-8')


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
        pipeline.migrate(c, 'transport', ROOT)
    # danni again, now that the dataset of this tool is registered: its right to be shown comes from the licence list of danni
    subprocess.run([sys.executable, '-m', 'ingest.run', '--step', 'check'], cwd=DANNI, env=env, capture_output=True)
    with pipeline.connect(dsn) as c:
        assert c.execute("SELECT is_displayable, is_distributable FROM core.dataset WHERE dataset = 'transport.gtfs'").fetchone() == (True, True)


@pytest.fixture(scope='session')
def dsn(tmp_path_factory):
    dsn = os.environ.get('TRANSPORT_TEST_DSN')
    if not dsn:
        pytest.skip('TRANSPORT_TEST_DSN required')
    assert 'test' in psycopg.conninfo.conninfo_to_dict(dsn).get('dbname', '')
    rebuild(dsn, tmp_path_factory.mktemp('foundation'))
    return dsn


@pytest.fixture
def conn(dsn):
    with pipeline.connect(dsn) as c:
        pipeline.require_test_db(c)
        c.execute(f'TRUNCATE {TABLES} RESTART IDENTITY')
        c.execute("DELETE FROM pub.publication WHERE tool = 'transport'")
        for table in ('check_result', 'change_log', 'hold', 'fetch', 'load', 'run'):
            c.execute(f"DELETE FROM ops.{table} WHERE tool = 'transport'")
        yield c
