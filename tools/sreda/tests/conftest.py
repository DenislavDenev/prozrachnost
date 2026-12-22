"""The test database: the foundation of tools/danni migrated and its places loaded from the real EKATTE archive by
danni's own step, then the tables of Околна среда. Built once for the session; every test starts with them empty.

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

ROOT = Path(__file__).resolve().parent.parent
DANNI = ROOT.parent / 'danni'   # the foundation is not copied into the tool: the tests need the sibling folder
FIX = ROOT / 'tests' / 'fixtures'
SCHEMAS = ('api_v1', 'pub_sreda', 'pub', 'sreda', 'sreda_src', 'danni_src', 'core', 'ops', 'live', 'old_ops')
TABLES = '''sreda.quake, sreda.fire_month, sreda.fire_oblast, sreda.fire_breakdown, sreda.gamma_reading, sreda.air_day,
    sreda.air_exceedance, sreda.air_stat, sreda_src.niggg_event, sreda_src.iag_row, sreda_src.gamma_row,
    sreda_src.air_bulletin, sreda_src.air_bulletin_row, sreda_src.air_stat_row, pub_sreda.quake, pub_sreda.fire_month,
    pub_sreda.fire_oblast, pub_sreda.fire_breakdown, pub_sreda.gamma, pub_sreda.air_day, pub_sreda.air_exceedance,
    pub_sreda.air_stat, pub_sreda.source_state, pub_sreda.source_problem'''
NOW = dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.timezone.utc)   # the day the fixtures were read


def stamp(t):
    return t.strftime('%Y-%m-%dT%H:%M:%SZ')


class Archive:
    """index.jsonl, the files and state/<source>.json, as the archive of Наблюдател writes them."""

    def __init__(self, root):
        self.root = Path(root)
        (self.root / 'state').mkdir(parents=True, exist_ok=True)

    def put(self, source, key, data, ext='json', at=NOW):
        sha = hashlib.sha256(data).hexdigest()
        rel = f'{source}/{key.replace("/", "_")}.{sha[:12]}.{ext}'
        (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.root / rel).write_bytes(data)
        with open(self.root / 'index.jsonl', 'a', encoding='utf-8') as f:
            f.write(json.dumps({'at': stamp(at), 'source': source, 'key': key, 'file': rel, 'sha256': sha, 'bytes': len(data)},
                               ensure_ascii=False) + '\n')

    def state(self, source, ok=NOW, error=None, error_at=None):
        s = {'seen': {}, 'last_ok': stamp(ok)}
        if error:
            s.update(last_error=error, last_error_at=stamp(error_at or ok))
        (self.root / 'state' / f'{source}.json').write_text(json.dumps(s, ensure_ascii=False), encoding='utf-8')

    def quakes(self, data=None, at=NOW):
        self.put('niggg', 'latest', data or (FIX / 'quakes' / 'data.xml').read_bytes(), 'xml', at)
        self.state('urls', ok=at)

    def air(self, labels=None, changed=None, at=NOW):
        """The catalogue and the answers of the fixtures named in `labels` (all by default); `changed` replaces the
        answer of some."""
        index = json.loads((FIX / 'air' / 'resources.json').read_text(encoding='utf-8'))
        sets = {}
        for label, r in index.items():
            if labels is not None and label not in labels:
                continue
            d = sets.setdefault(r['dataset'], {'uri': r['dataset'], 'name': r['dataset_name'], 'created_at': r['created_at'],
                                               'resources': []})
            d['resources'].append({'uri': r['resource'], 'name': r['name'], 'version': '1', 'updated_at': None})
            self.put('egov', r['resource'], (changed or {}).get(label) or (FIX / 'air' / f'{label}.json').read_bytes(), at=at)
        self.put('egov', 'iaos/catalog', json.dumps(list(sets.values()), ensure_ascii=False, sort_keys=True).encode(), at=at)
        self.state('egov', ok=at)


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
        pipeline.migrate(c, 'sreda', ROOT)
    # danni again, now that the datasets of this tool are registered: their right to be shown comes from the licence
    # list of danni, and the places are published into the serving layer
    subprocess.run([sys.executable, '-m', 'ingest.run', '--step', 'check'], cwd=DANNI, env=env, capture_output=True)
    with pipeline.connect(dsn) as c:
        assert c.execute("SELECT count(*) FROM core.dataset WHERE tool = 'sreda' AND is_displayable").fetchone()[0] == 4
        assert c.execute('SELECT count(*) FROM pub.municipality').fetchone()[0] == 265


@pytest.fixture(scope='session')
def dsn(tmp_path_factory):
    dsn = os.environ.get('SREDA_TEST_DSN')
    if not dsn:
        pytest.skip('SREDA_TEST_DSN required')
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
        c.execute("DELETE FROM pub.publication WHERE tool = 'sreda'")
        c.execute("UPDATE ops.check_rule SET is_active = true WHERE tool = 'sreda'")
        for table in ('check_result', 'change_log', 'hold', 'fetch', 'load', 'run'):
            c.execute(f"DELETE FROM ops.{table} WHERE tool = 'sreda'")
        yield c
