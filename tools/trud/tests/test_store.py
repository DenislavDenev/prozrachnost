"""The steps against a test database: what is loaded, what is kept, what is published."""
import datetime as dt
import json

from ingest import config, pipeline, run

from tests.conftest import FIX, NOW, az_file

FILE = 'https://www.az.government.bg/web/files/StatsFile/500/2446/prilojenie-ei1.xlsx'


def step(conn, name, read):
    with pipeline.run(conn, 'trud', name, sha='test') as r:
        problems = read(r)
        failed = pipeline.run_checks(conn, r)
        problems += failed or pipeline.publish(conn, r, run.ROOT).problems
    return problems, r


def one(conn, sql, *params):
    return conn.execute(sql, params).fetchone()[0]


def month(conn, y, m, name, ext):
    return step(conn, 'az', lambda r: run.take_month(conn, r, y, m, ext, az_file(name), FILE))


def site(wanted):
    """The site of АЗ as far as the fixtures go: every month page links the October file."""
    calls = []

    def get(url):
        calls.append(url)
        if url == config.AZ_ROBOTS_URL:
            return (FIX / 'az' / 'robots.txt').read_bytes()
        if url == config.AZ_LIST_URL:
            return (FIX / 'az' / 'list.html').read_bytes()
        if '/web/files/' in url:
            return az_file(wanted)
        return (FIX / 'az' / 'month.html').read_bytes()
    return get, calls


def test_a_month_is_loaded_once_and_published(conn):
    assert month(conn, 2026, 10, '2026-10-ei1.xlsx', 'xlsx')[0] == []
    assert month(conn, 2026, 7, '2026-07-ei1.pdf', 'pdf')[0] == []
    assert one(conn, 'SELECT count(*) FROM pub_trud.unemployment') == 58
    assert one(conn, "SELECT registered FROM pub_trud.unemployment WHERE month = '2026-07-01' AND place = 'BG'") == 154051
    assert one(conn, "SELECT mismatch FROM pub_trud.unemployment WHERE month = '2026-07-01' AND place = 'BG'") == 'vacancies'
    assert one(conn, "SELECT count(*) FROM pub_trud.unemployment WHERE oblast_code IS NOT NULL") == 56
    changes = one(conn, "SELECT count(*) FROM ops.change_log WHERE tool = 'trud'")
    # xmin changes when a row is rewritten. A second read moves only the time of the last read, which the pages show.
    shown = conn.execute('SELECT month, place, xmin::text FROM pub_trud.unemployment ORDER BY 1, 2').fetchall()
    assert month(conn, 2026, 10, '2026-10-ei1.xlsx', 'xlsx')[0] == []
    assert one(conn, "SELECT count(*) FROM ops.change_log WHERE tool = 'trud'") == changes
    assert conn.execute('SELECT month, place, xmin::text FROM pub_trud.unemployment ORDER BY 1, 2').fetchall() == shown
    assert one(conn, 'SELECT count(*) FROM trud.unemployment') == 58


def test_a_refused_file_writes_nothing_and_is_named(conn):
    problems, _ = month(conn, 2026, 9, '2026-10-ei1.xlsx', 'xlsx')
    assert len(problems) == 1 and problems[0].startswith('АЗ 2026-09')
    assert one(conn, 'SELECT count(*) FROM trud.unemployment') == 0
    assert one(conn, "SELECT status FROM pub_trud.source_problem WHERE ref = '2026-09'") == 'invalid'


def test_a_revised_month_keeps_the_earlier_rows(conn):
    from tests.test_sources import edited, row_of

    def revise(ws):
        for name in ('Варна', 'За страната'):
            cell = row_of(ws, name)[1]
            cell.value += 10

    month(conn, 2026, 10, '2026-10-ei1.xlsx', 'xlsx')
    raw = edited('2026-10-ei1.xlsx', revise)
    assert step(conn, 'az', lambda r: run.take_month(conn, r, 2026, 10, 'xlsx', raw, FILE))[0] == []
    assert one(conn, 'SELECT count(*) FROM trud.unemployment WHERE superseded_at IS NOT NULL') == 2
    assert one(conn, "SELECT registered FROM pub_trud.unemployment WHERE place = 'BG'") == 158761
    assert one(conn, "SELECT count(*) FROM ops.change_log WHERE tool = 'trud' AND cause = 'rewritten'") >= 2


def test_the_files_are_not_fetched_while_robots_say_no(conn, tmp_path):
    get, calls = site('2026-10-ei1.xlsx')
    problems, r = step(conn, 'az', lambda r: run.read_az(conn, r, get=get, since=(2026, 10), inbox=tmp_path / 'none',
                                                         override=False))
    assert problems == [] and r.stats['blocked_by_robots'] == 1
    assert not [u for u in calls if '/web/' in u]
    assert one(conn, 'SELECT count(*) FROM trud.unemployment') == 0
    get, calls = site('2026-10-ei1.xlsx')
    assert step(conn, 'az', lambda r: run.read_az(conn, r, get=get, since=(2026, 10), inbox=tmp_path / 'none',
                                                  override=True))[0] == []
    assert one(conn, 'SELECT count(*) FROM trud.unemployment') == 29


def test_files_saved_by_hand_are_taken_once(conn, tmp_path):
    inbox = tmp_path / 'inbox'
    inbox.mkdir()
    (inbox / '2019-01-ei1.xlsx').write_bytes(az_file('2019-01-ei1.xlsx'))
    assert step(conn, 'az', lambda r: run.read_inbox(conn, r, inbox))[0] == []
    assert step(conn, 'az', lambda r: run.read_inbox(conn, r, inbox))[0] == []
    assert one(conn, "SELECT count(*) FROM ops.load WHERE tool = 'trud' AND source = 'az'") == 1
    (inbox / 'bulletin.pdf').write_bytes(b'x')
    assert 'непознато име' in step(conn, 'az', lambda r: run.read_inbox(conn, r, inbox))[0][0]


def test_noi_is_built_from_the_archive_and_a_rewritten_year_is_logged(conn, archive):
    archive.noi()
    assert step(conn, 'noi', lambda r: run.read_noi(conn, r, root=archive.root, now=NOW))[0] == []
    assert one(conn, "SELECT value FROM pub_trud.noi WHERE dataset = 'pensions' AND tp_no = 0 AND year = 2025") == 2068549
    assert one(conn, 'SELECT count(*) FROM pub_trud.noi') == 480 * 3 + 464 * 3
    assert one(conn, "SELECT count(*) FROM pub_trud.noi WHERE excludes_foreign") == 2
    answer = json.loads((FIX / 'noi' / 'pensions.json').read_text(encoding='utf-8'))
    for row in (answer['data'][1], answer['data'][2]):        # „Общо" and Благоевград, 2010
        row[1] = str(int(row[1]) + 1)
    later = NOW + dt.timedelta(hours=24)
    archive.noi({'pensions': json.dumps(answer, ensure_ascii=False).encode()}, at=later)
    assert step(conn, 'noi', lambda r: run.read_noi(conn, r, root=archive.root, now=later))[0] == []
    assert one(conn, "SELECT count(*) FROM trud.noi WHERE superseded_at IS NOT NULL") == 2
    assert one(conn, "SELECT count(*) FROM ops.change_log WHERE tool = 'trud' AND cause = 'rewritten'") == 2


def test_an_old_archive_is_not_read(conn, archive):
    import pytest
    from ingest.archive import ArchiveError
    archive.noi()
    with pytest.raises(ArchiveError):
        run.read_noi(conn, None, root=archive.root, now=NOW + dt.timedelta(days=3))


def test_wages_are_loaded_and_an_error_page_is_refused(conn):
    raw = (FIX / 'nsi' / 'Labour_2.2.2_EUR.xlsx').read_bytes()
    assert step(conn, 'wages', lambda r: run.read_wages(conn, r, get=lambda url: raw))[0] == []
    assert one(conn, 'SELECT count(*) FROM pub_trud.wage') == 204
    assert one(conn, "SELECT wage_eur FROM pub_trud.wage WHERE oblast_code IS NOT NULL ORDER BY wage_eur DESC LIMIT 1") == 22042
    problems, _ = step(conn, 'wages', lambda r: run.read_wages(conn, r, get=lambda url: b'<html>error</html>'))
    assert problems and one(conn, 'SELECT count(*) FROM pub_trud.wage') == 204


def test_data_that_stopped_coming_is_reported(conn):
    month(conn, 2026, 10, '2026-10-ei1.xlsx', 'xlsx')
    assert run.late_az(conn, today=dt.date(2026, 12, 22)) == []
    assert '10.2026' in run.late_az(conn, today=dt.date(2027, 2, 1))[0]
