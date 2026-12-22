"""The test database: the foundation of tools/danni migrated and its places loaded from the real EKATTE archive by
danni's own step, then the tables of Имоти. Built once for the session; every test starts with them empty.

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
from ingest.config import DATASET

ROOT = Path(__file__).resolve().parent.parent
DANNI = ROOT.parent / 'danni'   # the foundation is not copied into the tool: the tests need the sibling folder
FIX = ROOT / 'tests' / 'fixtures'
SCHEMAS = ('api_v1', 'pub_imoti', 'pub', 'imoti', 'imoti_src', 'danni_src', 'core', 'ops', 'live', 'old_ops')
TABLES = '''imoti_src.extract, imoti_src.act_count, imoti_src.sale_row, imoti.month, imoti.act_count, imoti.place_count,
    imoti.act_type, imoti.forced_sale, pub_imoti.act_type, pub_imoti.month, pub_imoti.act_count, pub_imoti.place_count,
    pub_imoti.forced_sale, pub_imoti.source_state, pub_imoti.source_problem'''
NOW = dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.timezone.utc)   # the day the fixtures were read
AUGUST = 'c414ca0d-b631-4b2f-ad96-29e7b9a0fa2b'
NOMENCLATURES = {'e4bd6f37-786e-4b73-b93b-01b572b938b0': ('Номенклатура на службите по вписвания', 'offices'),
                 '2c04c0a5-8e2b-49a8-8a68-6759a4cc9ad1': ('Номенклатура на видовете актове', 'act_types'),
                 '9dc2ae48-d3ef-4f94-a2e5-0b946998a2be': ('Номенклатура на видовете имоти', 'property_types')}


def stamp(t):
    return t.strftime('%Y-%m-%dT%H:%M:%SZ')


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
            f.write(json.dumps({'at': stamp(at), 'source': 'egov', 'key': key, 'file': rel, 'sha256': sha,
                                'bytes': len(data)}, ensure_ascii=False) + '\n')

    def state(self, ok=NOW):
        (self.root / 'state' / 'egov.json').write_text(json.dumps({'seen': {}, 'last_ok': stamp(ok)}), encoding='utf-8')

    def register(self, months=None, at=NOW):
        """The catalogue with the three nomenclatures and `months`: [(uri, 'YYYY-MM', data or None for not kept)]."""
        months = [(AUGUST, '2026-08', (FIX / 'register' / '2026-08.json').read_bytes())] if months is None else months
        listing = [{'uri': uri, 'name': name, 'created_at': '2020-02-14 00:00:00'} for uri, (name, _) in NOMENCLATURES.items()]
        for uri, (_, file) in NOMENCLATURES.items():
            self.put(uri, (FIX / 'register' / f'{file}.json').read_bytes(), at)
        for uri, month, data in months:
            first = dt.date.fromisoformat(month + '-01')
            last = (first + dt.timedelta(32)).replace(day=1) - dt.timedelta(1)
            listing.append({'uri': uri, 'name': f'Месечен екстракт за {first:%Y%m%d}-{last:%Y%m%d}',
                            'created_at': '2026-09-04 00:00:00'})
            if data is not None:
                self.put(uri, data, at)
        self.put(f'{DATASET}/list', json.dumps(listing, ensure_ascii=False).encode(), at)
        self.state(at)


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
        pipeline.migrate(c, 'imoti', ROOT)
    # danni again, now that the datasets of this tool are registered: their right to be shown comes from the licence
    # list of danni, and the places are published into the serving layer
    subprocess.run([sys.executable, '-m', 'ingest.run', '--step', 'check'], cwd=DANNI, env=env, capture_output=True)
    with pipeline.connect(dsn) as c:
        assert c.execute("SELECT count(*) FROM core.dataset WHERE tool = 'imoti' AND is_displayable").fetchone()[0] == 2
        assert c.execute('SELECT count(*) FROM pub.municipality').fetchone()[0] == 265


@pytest.fixture(scope='session')
def dsn(tmp_path_factory):
    dsn = os.environ.get('IMOTI_TEST_DSN')
    if not dsn:
        pytest.skip('IMOTI_TEST_DSN required')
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
        c.execute("DELETE FROM pub.publication WHERE tool = 'imoti'")
        for table in ('check_result', 'change_log', 'hold', 'fetch', 'load', 'run'):
            c.execute(f"DELETE FROM ops.{table} WHERE tool = 'imoti'")
        yield c
