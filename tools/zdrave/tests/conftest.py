"""The test database: the foundation of tools/danni migrated and its places loaded from the real EKATTE archive by
danni's own step, then the tables of Здравни пари. Built once for the session; every test starts with them empty.

No test reaches the network: `source` answers the addresses of НЗОК with the fixtures."""
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

import psycopg
import pytest

from ingest import config, pipeline

ROOT = Path(__file__).resolve().parent.parent
DANNI = ROOT.parent / 'danni'   # the foundation is not copied into the tool: the tests need the sibling folder
FIX = ROOT / 'tests' / 'fixtures'
SCHEMAS = ('api_v1', 'pub_zdrave', 'pub', 'zdrave', 'zdrave_src', 'danni_src', 'core', 'ops', 'live', 'old_ops')
TABLES = '''zdrave.report, zdrave.report_row, zdrave.report_month, zdrave.sebra, zdrave.pls_file, zdrave.pls_product,
    zdrave_src.bmp_file, zdrave_src.bmp_row, zdrave_src.bmp_month, zdrave_src.sebra_row, zdrave_src.pls_row,
    pub_zdrave.report, pub_zdrave.year_total, pub_zdrave.month, pub_zdrave.hospital, pub_zdrave.correction,
    pub_zdrave.sebra, pub_zdrave.pls_file, pub_zdrave.pls_change, pub_zdrave.source_state,
    pub_zdrave.source_problem'''
DAY = dt.date(2026, 12, 22)   # the day the fixtures were read


class Source:
    """The pages of НЗОК and the files they link to. `bmp`, `sebra` and `pls` are [(upload, name, bytes)]."""

    def __init__(self):
        self.files = {'bmp': [], 'sebra': [], 'pls': []}
        self.asked = []

    def add(self, source, upload, name, data):
        self.files[source].append((upload, name, data))

    def bmp_file(self, fixture, upload, category='болнична медицинска помощ', data=None):
        self.add('bmp', upload, f'{category} {fixture}.pdf', data or (FIX / 'bmp' / f'{fixture}.pdf').read_bytes())

    @staticmethod
    def url(upload, name):
        return f'{config.SITE}/upload/{upload}/{quote(name)}'

    def __call__(self, url, *a, **kw):
        self.asked.append(url)
        for source, files in self.files.items():
            for upload, name, data in files:
                if url == self.url(upload, name):
                    return data
        page = {config.SEBRA_URL: 'sebra'}
        for year in (DAY.year - 1, DAY.year):   # a daily run looks at the pages of two years
            page.update({config.BMP_URL.format(year=year): 'bmp', config.PLS_URL.format(year=year): 'pls'})
        if source := page.get(url):
            return ''.join(f'<a href="/upload/{u}/{quote(n)}">x</a>' for u, n, _ in self.files[source]).encode()
        from ingest.http import Refused
        raise Refused(f'404 {url}')


@pytest.fixture
def source(monkeypatch):
    from ingest import http, run
    s = Source()
    monkeypatch.setattr(http, 'fetch', s)
    monkeypatch.setattr(run, 'today', lambda: DAY)
    return s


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
        pipeline.migrate(c, 'zdrave', ROOT)
    # danni again, now that the datasets of this tool are registered: their right to be shown comes from the licence
    # list of danni, and the places are published into the serving layer
    subprocess.run([sys.executable, '-m', 'ingest.run', '--step', 'check'], cwd=DANNI, env=env, capture_output=True)
    with pipeline.connect(dsn) as c:
        assert c.execute("SELECT count(*) FROM core.dataset WHERE tool = 'zdrave' AND is_displayable").fetchone()[0] == 3
        assert c.execute('SELECT count(*) FROM pub.oblast').fetchone()[0] == 28


@pytest.fixture(scope='session')
def dsn(tmp_path_factory):
    dsn = os.environ.get('ZDRAVE_TEST_DSN')
    if not dsn:
        pytest.skip('ZDRAVE_TEST_DSN required')
    assert 'test' in psycopg.conninfo.conninfo_to_dict(dsn).get('dbname', '')
    rebuild(dsn, tmp_path_factory.mktemp('foundation'))
    return dsn


@pytest.fixture
def conn(dsn, tmp_path, monkeypatch):
    from ingest import run
    monkeypatch.setattr(run, 'RAW', tmp_path / 'raw')
    monkeypatch.setattr(run, 'DSN', dsn)
    with pipeline.connect(dsn) as c:
        pipeline.require_test_db(c)
        c.execute(f'TRUNCATE {TABLES} RESTART IDENTITY')
        c.execute("DELETE FROM pub.publication WHERE tool = 'zdrave'")
        c.execute("UPDATE ops.check_rule SET is_active = true WHERE tool = 'zdrave'")
        for table in ('check_result', 'change_log', 'hold', 'fetch', 'load', 'run'):
            c.execute(f"DELETE FROM ops.{table} WHERE tool = 'zdrave'")
        yield c


@pytest.fixture
def step(conn, capsys):
    """Run a step as the timer does and return its report."""
    from ingest import run

    def go(name, *args):
        capsys.readouterr()
        run.main(['--step', name, *args])
        return json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    return go
