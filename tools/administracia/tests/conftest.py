"""The test database: the foundation of tools/danni migrated and its places loaded from the real EKATTE archive by
danni's own step, then the tables of Администрация и ЗДОИ. Built once for the session; every test starts with them empty.

`Source` answers the three sources from the fixtures."""
import datetime as dt
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest

from ingest import http, pipeline

ROOT = Path(__file__).resolve().parent.parent
DANNI = ROOT.parent / 'danni'   # the foundation is not copied into the tool: the tests need the sibling folder
FIX = ROOT / 'tests' / 'fixtures'
SCHEMAS = ('api_v1', 'pub_administracia', 'pub', 'administracia', 'administracia_src', 'danni_src', 'core', 'ops', 'live',
           'old_ops')
NOW = dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.timezone.utc)   # the day the fixtures were read
ADDRESS = 'https://pitay.government.bg'


def fixture(name):
    return (FIX / name).read_bytes()


class Source:
    """get(url): the fixtures. `pages` maps an address (or its end) to bytes or to an exception to raise."""

    def __init__(self, pages=None):
        self.pages = dict(pages or {})
        self.asked = []

    def __call__(self, url):
        self.asked.append(url)
        for end, answer in self.pages.items():
            if url.endswith(end):
                if isinstance(answer, BaseException):
                    raise answer
                return answer
        raise http.Missing(f'404 {url}')

    def app(self, app_id, name='refused', **changes):
        page = fixture(f'pitay/app_{name}.html').decode()
        for old, new in changes.items():
            old = {'status': '| Неодобрено |', 'deadline': '24.06.2026<br>'}.get(old, old)
            page = page.replace(old, new)
        self.pages[f'/application/{app_id}/view'] = page.encode()
        return self

    def listing(self, ids=None, total=None):
        """One page of the list with the three rows of the fixture, or those of `ids`."""
        page = fixture('pitay/list.html').decode()
        blocks = re.split(r'(?=<div class="col-12 mb-4 mb-3">)', page[:page.index('</main>')])
        head, rows = blocks[0], blocks[1:]
        if ids is not None:
            rows = [re.sub(r'/application/\d+/view', f'/application/{i}/view', rows[1]) for i in ids]
        head = re.sub(r'Заявления \(\d+\)', f'Заявления ({len(rows) if total is None else total})', head)
        self.pages['&page=1'] = (head + ''.join(rows) + '</main>\n</body>\n</html>\n').encode()
        return self

    def statistics(self):
        self.pages['pitay.government.bg/'] = fixture('pitay/home.html')
        for n, name in (('1', 'kind'), ('2', 'institution')):
            self.pages[f'/statistic/{n}/view?from=01.01.2000&to=31.12.2030&search=1'] = fixture(f'pitay/stats_{name}.html')
        return self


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
        pipeline.migrate(c, 'administracia', ROOT)
    # danni again, now that the datasets of this tool are registered: their right to be shown comes from the licence
    # list of danni, and the places are published into the serving layer
    subprocess.run([sys.executable, '-m', 'ingest.run', '--step', 'check'], cwd=DANNI, env=env, capture_output=True)
    with pipeline.connect(dsn) as c:
        assert c.execute("SELECT count(*) FROM core.dataset WHERE tool = 'administracia' AND is_displayable").fetchone()[0] == 3
        assert c.execute('SELECT count(*) FROM pub.municipality').fetchone()[0] == 265


@pytest.fixture(scope='session')
def dsn(tmp_path_factory):
    dsn = os.environ.get('ADMINISTRACIA_TEST_DSN')
    if not dsn:
        pytest.skip('ADMINISTRACIA_TEST_DSN required')
    assert 'test' in psycopg.conninfo.conninfo_to_dict(dsn).get('dbname', '')
    rebuild(dsn, tmp_path_factory.mktemp('foundation'))
    return dsn


@pytest.fixture
def conn(dsn, tmp_path, monkeypatch):
    from ingest import run
    monkeypatch.setattr(run, 'RAW', tmp_path / 'raw')
    with pipeline.connect(dsn) as c:
        pipeline.require_test_db(c)
        tables = [f'{s}.{t}' for s, t in c.execute('''SELECT schemaname, tablename FROM pg_tables
            WHERE schemaname IN ('administracia', 'administracia_src', 'pub_administracia')''')]
        c.execute(f'TRUNCATE {", ".join(tables)} RESTART IDENTITY')
        c.execute("DELETE FROM pub.publication WHERE tool = 'administracia'")
        for table in ('check_result', 'change_log', 'hold', 'fetch', 'load', 'run'):
            c.execute(f"DELETE FROM ops.{table} WHERE tool = 'administracia'")
        yield c
