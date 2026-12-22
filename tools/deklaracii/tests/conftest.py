"""The test database: the foundation of tools/danni migrated and its places loaded from the real EKATTE archive by
danni's own step, then the tables of Декларации. Built once for the session; every test starts with them empty.

The source is a small register built from the fixtures: list.xml of each year and one XML per file name in it."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest

from ingest import http, pipeline

ROOT = Path(__file__).resolve().parent.parent
DANNI = ROOT.parent / 'danni'   # the foundation is not copied into the tool: the tests need the sibling folder
FIX = ROOT / 'tests' / 'fixtures' / 'register'
SCHEMAS = ('api_v1', 'pub_deklaracii', 'pub', 'deklaracii', 'deklaracii_src', 'danni_src', 'core', 'ops', 'live', 'old_ops')
TABLES = '''deklaracii.item, deklaracii.decl_table, deklaracii.declaration, deklaracii.entry, deklaracii_src.item,
    deklaracii_src.decl_table, deklaracii_src.declaration, deklaracii_src.list_entry, pub_deklaracii.item,
    pub_deklaracii.tbl, pub_deklaracii.declaration, pub_deklaracii.entry, pub_deklaracii.year_stat,
    pub_deklaracii.category_stat, pub_deklaracii.source_state, pub_deklaracii.source_problem'''
BASE = 'https://register.cacbg.bg/'
# which real declaration stands behind each file of the trimmed list, in the order the list names them
BEHIND = ('full-2026', 'shares-2026', 'entry-2026', 'comma-2026')


def files_of(raw):
    out = []
    for part in raw.decode('utf-8').split('<xmlFile>')[1:]:
        name = part.split('</xmlFile>')[0]
        if name not in out:
            out.append(name)
    return out


class Register:
    """get(url) as the register answers: the list of 2026 and the declarations; a year or file it lacks is 404."""

    def __init__(self):
        self.lists = {2026: (FIX / 'list.xml').read_bytes()}
        self.files = {f'2026/{name}': (FIX / f'{BEHIND[i % len(BEHIND)]}.xml').read_bytes()
                      for i, name in enumerate(files_of(self.lists[2026]))}
        self.asked = []

    def get(self, url):
        ref = url[len(BASE):]
        self.asked.append(ref)
        year, name = ref.split('/')
        if name == 'list.xml':
            if int(year) in self.lists:
                return self.lists[int(year)]
        elif ref in self.files:
            return self.files[ref]
        raise http.Refused(f'404 {url}')


@pytest.fixture
def register():
    return Register()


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
        pipeline.migrate(c, 'deklaracii', ROOT)
    # danni again, now that the dataset of this tool is registered: its right to be shown and the decisions on the
    # columns with names come from the lists of danni
    for step in ('migrate', 'check'):
        subprocess.run([sys.executable, '-m', 'ingest.run', '--step', step], cwd=DANNI, env=env, capture_output=True)
    with pipeline.connect(dsn) as c:
        assert c.execute("SELECT count(*) FROM core.dataset WHERE tool = 'deklaracii' AND is_displayable").fetchone()[0] == 1
        assert c.execute('SELECT count(*) FROM core.municipality').fetchone()[0] == 265


@pytest.fixture(scope='session')
def dsn(tmp_path_factory):
    dsn = os.environ.get('DEKLARACII_TEST_DSN')
    if not dsn:
        pytest.skip('DEKLARACII_TEST_DSN required')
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
        c.execute("DELETE FROM pub.publication WHERE tool = 'deklaracii'")
        for table in ('check_result', 'change_log', 'hold', 'fetch', 'load', 'run'):
            c.execute(f"DELETE FROM ops.{table} WHERE tool = 'deklaracii'")
        yield c
