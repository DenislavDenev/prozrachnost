"""Loading into the database: what a second read, a correction, a lost row and a broken file do."""
import csv
import io
import json
import re

import pytest

from ingest import courts, pipeline, prb, run, store

from tests.conftest import FIX

KNOWN = courts.registry()
FILLER = 'Друга таблица;;\r\n' + 'а;б;в\r\n' * 5


def vss(name):
    return (FIX / 'vss' / f'{name}.csv').read_bytes()


def fixture_files():
    """{(year, file number): bytes} of the real files kept."""
    return {tuple(int(x) for x in p.stem.split('_')): p.read_bytes() for p in (FIX / 'vss').glob('*.csv')}


def read(conn, year, n, data, step='vss'):
    """One file of the council, answered with `data`."""
    with pipeline.run(conn, 'pravosadie', step) as r:
        store.upsert_courts(conn, KNOWN)
        return run.read_file(conn, r, year, n, f'https://vss.justice.bg/{year}/{n}.csv', KNOWN, get=lambda url: data)[0]


def publish(conn):
    with pipeline.run(conn, 'pravosadie', 'check') as r:
        published = pipeline.publish(conn, r, run.ROOT)
    assert published.problems == []
    return published


def edit(data, court, column, value):
    """The same file with one cell of one court changed, or with its row removed (column None)."""
    out, found = [], 0
    for line in data.decode('cp1251').split('\r\n'):
        cells = line.split(';')
        if any(c.strip() == court for c in cells[:2]):
            found += 1
            if column is None:
                continue
            cells[column] = value
        out.append(';'.join(cells))
    assert found, court
    return '\r\n'.join(out).encode('cp1251')


def one(conn, sql, *params):
    return conn.execute(sql, params).fetchone()


def test_a_second_read_of_the_same_file_writes_nothing(conn):
    for name, year, n in (('2025_01', 2025, 1), ('2025_03', 2025, 3), ('2025_10', 2025, 10)):
        assert read(conn, year, n, vss(name)) is None
    before = one(conn, '''SELECT (SELECT count(*) FROM pravosadie.summary), (SELECT count(*) FROM pravosadie.court_load),
        (SELECT count(*) FROM pravosadie.movement), (SELECT count(*) FROM ops.change_log WHERE tool = 'pravosadie')''')
    assert before[:3] == (336, 178, 12)
    for name, year, n in (('2025_01', 2025, 1), ('2025_03', 2025, 3), ('2025_10', 2025, 10)):
        assert read(conn, year, n, vss(name)) is None
    assert one(conn, '''SELECT (SELECT count(*) FROM pravosadie.summary), (SELECT count(*) FROM pravosadie.court_load),
        (SELECT count(*) FROM pravosadie.movement), (SELECT count(*) FROM ops.change_log WHERE tool = 'pravosadie')''') == before
    assert one(conn, "SELECT count(*) FROM ops.load WHERE tool = 'pravosadie' AND status = 'unchanged'") == (3,)


def test_the_published_figures_are_the_ones_of_the_file(conn):
    assert read(conn, 2025, 3, vss('2025_03')) is None
    assert read(conn, 2025, 10, vss('2025_10')) is None
    publish(conn)
    assert one(conn, 'SELECT count(*), sum(finished) FROM pub_pravosadie.court_year') == (178, 544035)
    # an appellate court of the movement file carries its time and pending cases beside its workload
    assert one(conn, '''SELECT count(*) FROM pub_pravosadie.court_year y JOIN pub_pravosadie.court c USING (court_code)
        WHERE c.kind IN ('as', 'vas') AND y.within_3m IS NOT NULL AND y.pending_end IS NOT NULL''') == (6,)
    # no movement read for a district court: no figure, not zero
    assert one(conn, '''SELECT count(*) FROM pub_pravosadie.court_year y JOIN pub_pravosadie.court c USING (court_code)
        WHERE c.kind = 'rs' AND y.within_3m IS NOT NULL''') == (0,)


def test_a_corrected_figure_supersedes_the_old_one_and_is_logged(conn):
    data = vss('2025_01')
    assert read(conn, 2025, 1, data) is None
    fixed = data.replace('544 035'.encode('cp1251'), '544 036'.encode('cp1251'), 1)
    assert fixed != data
    assert read(conn, 2025, 1, fixed) is None
    assert one(conn, '''SELECT count(*), count(*) FILTER (WHERE superseded_at IS NULL) FROM pravosadie.summary
        WHERE grp = 'all' AND indicator = 'finished' AND year = 2025''') == (2, 1)
    assert one(conn, '''SELECT value FROM pravosadie.summary WHERE grp = 'all' AND indicator = 'finished' AND year = 2025
        AND superseded_at IS NULL''') == (544036,)
    assert one(conn, "SELECT old, new, cause FROM ops.change_log WHERE tool = 'pravosadie' AND field LIKE 'all|finished|2025/value'") \
        == ('544035', '544036', 'rewritten')


def test_a_later_publication_revises_the_year_instead_of_adding_it(conn):
    data = vss('2025_01')
    assert read(conn, 2025, 1, data) is None
    assert read(conn, 2026, 1, data.replace('23 284,90'.encode('cp1251'), '23 200,00'.encode('cp1251'), 1)) is None
    publish(conn)
    assert one(conn, '''SELECT count(*), min(value), min(year_file), bool_and(revised) FROM pub_pravosadie.national
        WHERE grp = 'all' AND indicator = 'man_months' AND year = 2024''') == (1, 23200, 2026, True)
    assert one(conn, '''SELECT revised FROM pub_pravosadie.national
        WHERE grp = 'all' AND indicator = 'finished' AND year = 2025''') == (False,)


def test_a_total_that_is_not_the_sum_gives_way_to_one_that_is(conn):
    data = vss('2025_01')
    assert read(conn, 2025, 1, data) is None
    assert read(conn, 2026, 1, data.replace('551 304'.encode('cp1251'), '999 999'.encode('cp1251'), 1)) is None
    publish(conn)
    assert one(conn, '''SELECT value, year_file, sum_ok, revised FROM pub_pravosadie.national
        WHERE grp = 'all' AND indicator = 'finished' AND year = 2024''') == (551304, 2025, True, True)


def test_a_file_that_lost_a_court_is_held_and_the_old_figures_stay(conn):
    data = vss('2025_10')
    assert read(conn, 2025, 10, data) is None
    assert read(conn, 2025, 10, edit(data, 'АС - Варна', None, None)) is None
    assert one(conn, "SELECT status FROM ops.load WHERE tool = 'pravosadie' ORDER BY load_id DESC LIMIT 1") == ('held',)
    assert one(conn, 'SELECT count(*) FROM pravosadie.movement WHERE superseded_at IS NULL') == (12,)


def test_a_broken_file_is_listed_and_the_figures_stay(conn):
    data = vss('2025_03')
    assert read(conn, 2025, 3, data) is None
    assert 'отрязан' in read(conn, 2025, 3, data[:len(data) // 2])
    assert one(conn, 'SELECT kind, title IS NOT NULL, error IS NOT NULL FROM pravosadie.file') == ('error', True, True)
    assert one(conn, 'SELECT count(*) FROM pravosadie.court_load WHERE superseded_at IS NULL') == (178,)
    publish(conn)
    assert one(conn, 'SELECT ref, status FROM pub_pravosadie.source_problem') == ('2025/03', 'invalid')


def test_a_workload_total_that_is_not_the_sum_stops_the_publication(conn):
    assert read(conn, 2025, 3, vss('2025_03')) is None
    conn.execute('UPDATE pravosadie.load_total SET finished = finished + 1')
    with pipeline.run(conn, 'pravosadie', 'check') as r:
        failed = pipeline.run_checks(conn, r)
    assert any('натовареността' in p for p in failed), failed


def vss_get(files):
    """A council that lists what the real page lists; the files not kept are answered with a small other table."""
    index = (FIX / 'vss' / 'index.html').read_bytes()
    listed = {u: (year, n) for year, urls in run.vss.index(index).items() for n, u in enumerate(urls, 1)}

    def get(url):
        if url == run.VSS_INDEX:
            return index
        return files.get(listed[url], FILLER.encode('cp1251'))
    return get, len(listed)


def test_a_whole_read_of_the_council_passes_its_checks_and_is_published(conn):
    get, listed = vss_get(fixture_files())
    with pipeline.run(conn, 'pravosadie', 'vss') as r:
        problems = run.read_vss(conn, r, get=get)
        assert pipeline.run_checks(conn, r) == []
        assert pipeline.publish(conn, r, run.ROOT).problems == []
    assert [p.split(':')[0] for p in problems] == ['ВСС 2011/14']   # the file cut off at the source
    assert one(conn, 'SELECT count(*), count(*) FILTER (WHERE error IS NOT NULL) FROM pub_pravosadie.file') == (listed, 1)


def test_three_requests_without_an_answer_end_the_read(conn):
    get, _ = vss_get({})
    asked = []

    def down(url):
        if url == run.VSS_INDEX:
            return get(url)
        asked.append(url)
        raise RuntimeError('няма отговор')
    with pipeline.run(conn, 'pravosadie', 'vss') as r:
        problems = run.read_vss(conn, r, get=down)
    assert len(asked) == 3 and 'три поредни' in problems[-1]


# ---------------------------------------------------------------- the prosecution

def prb_get(replaced=None):
    catalogue = json.loads((FIX / 'prb' / 'byToYear.json').read_text(encoding='utf-8'))
    catalogue = [y for y in catalogue if y['name'] == '2024']
    by_id = {}
    for d in catalogue[0]['data']:
        by_id[str(d['id'])] = next((FIX / 'prb').glob(f'2024_{d["id"]}.xlsx')).read_bytes()
    by_id.update(replaced or {})

    def get(url):
        if url.endswith('byToYear'):
            return json.dumps(catalogue, ensure_ascii=False).encode()
        return by_id[url.rsplit('/', 1)[1]]
    return get


def test_the_reports_of_the_prosecution_are_loaded_once_and_published(conn):
    for _ in range(2):
        with pipeline.run(conn, 'pravosadie', 'prb') as r:
            assert run.read_prb(conn, r, get=prb_get()) == []
            assert pipeline.publish(conn, r, run.ROOT).problems == []
    assert one(conn, 'SELECT count(DISTINCT report), count(*) - count(DISTINCT (report, indicator, year)) '
                     'FROM pub_pravosadie.prosecution') == (6, 0)
    assert one(conn, '''SELECT value FROM pub_pravosadie.prosecution WHERE report = 3 AND year = 2024
        AND indicator = %s''', prb.ACTS) == (27750,)
    assert one(conn, "SELECT count(*) FROM ops.load WHERE tool = 'pravosadie' AND status = 'unchanged'") == (7,)


def test_a_report_that_does_not_add_up_is_refused(conn):
    with pipeline.run(conn, 'pravosadie', 'prb') as r:
        assert run.read_prb(conn, r, get=prb_get()) == []
        problems = run.read_prb(conn, r, get=prb_get({'225': b'<html>503</html>'}))
    assert len(problems) == 1 and problems[0].startswith('ПРБ 2024/3')
    assert one(conn, 'SELECT count(*) FROM pravosadie.prosecution WHERE report = 3 AND superseded_at IS NULL')[0] > 0
