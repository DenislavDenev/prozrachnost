"""Loading, holding, the crawl and the publication, on PostgreSQL."""
import datetime as dt

import pytest

from ingest import http, pipeline, run
from ingest.config import ROOT

from tests.conftest import NOW, Source, fixture

MARK = 'ТЕКСТ-КОЙТО-НЕ-СЕ-ПАЗИ'
DAY = dt.timedelta(days=1)


def step(conn, name, fn, **kw):
    with pipeline.run(conn, 'administracia', name) as r:
        problems = fn(conn, r, **kw)
        refused = pipeline.run_checks(conn, r) + pipeline.publish(conn, r, ROOT).problems
    return problems, refused, r


def one(conn, sql, *params):
    row = conn.execute(sql, params).fetchone()
    return row and row[0]


def read_app(conn, source, app_id, now=NOW):
    with pipeline.run(conn, 'administracia', 'foi-detail') as r:
        return run.read_app(conn, r, source, app_id, now=now)


# ---------------------------------------------------------------- applications

def test_an_application_is_stored_without_any_text(conn):
    source = Source().app(20023).app(20024, 'partial').app(20025, 'not_considered')
    for app_id in (20023, 20024, 20025):
        assert read_app(conn, source, app_id) == 'ok'
    assert one(conn, 'SELECT count(*) FROM administracia.application') == 3
    # nowhere in the database and nowhere on disk
    for schema, table, column in conn.execute('''SELECT table_schema, table_name, column_name FROM information_schema.columns
            WHERE data_type IN ('text', 'jsonb') AND table_schema IN ('administracia', 'administracia_src', 'ops')''').fetchall():
        assert one(conn, f'SELECT count(*) FROM {schema}.{table} WHERE "{column}"::text LIKE %s', f'%{MARK}%') == 0, (table, column)
    files = [p for p in run.RAW.rglob('*') if p.is_file()]
    assert len(files) == 3 and all(MARK.encode() not in p.read_bytes() for p in files)


def test_the_text_columns_of_the_serving_layer_hold_no_free_text(conn):
    names = {(t, c) for t, c in conn.execute('''SELECT table_name, column_name FROM information_schema.columns
        WHERE table_schema = 'pub_administracia' AND table_name = 'request' ''')}
    assert {c for _, c in names} == {'app_id', 'institution', 'kind', 'status', 'submitted', 'deadline', 'decided', 'outcome',
                                     'reason', 'extended', 'documents', 'detailed'}


def test_an_unknown_page_is_refused_and_not_kept(conn):
    source = Source().app(5, status='| Друг статус |')
    assert read_app(conn, source, 5) == 'invalid'
    assert one(conn, 'SELECT count(*) FROM administracia.application') == 0
    assert not [p for p in run.RAW.rglob('*') if p.is_file()]
    assert one(conn, "SELECT count(*) FROM ops.load WHERE status = 'rejected' AND tool = 'administracia'") == 1


def test_a_second_read_of_the_same_page_changes_nothing(conn):
    source = Source().app(20023)
    read_app(conn, source, 20023)
    read_app(conn, source, 20023, NOW + DAY)
    assert one(conn, 'SELECT count(*) FROM administracia.application') == 1
    assert one(conn, "SELECT count(*) FROM ops.change_log WHERE tool = 'administracia' AND cause = 'rewritten'") == 0


def test_a_changed_status_keeps_the_old_row(conn):
    source = Source().app(20023)
    read_app(conn, source, 20023)
    read_app(conn, source.app(20023, status='| Одобрено |'), 20023, NOW + DAY)
    assert conn.execute('SELECT status, superseded_at IS NULL FROM administracia.application ORDER BY id').fetchall() \
        == [('refused', False), ('approved', True)]
    assert one(conn, "SELECT count(*) FROM ops.change_log WHERE tool = 'administracia' AND field = '20023/status'") == 1


def test_a_missing_application_is_gone_only_after_two_reads_a_day_apart(conn):
    source = Source().app(20023)
    read_app(conn, source, 20023)
    gone = Source()
    assert read_app(conn, gone, 20023, NOW + DAY) == 'missing'
    assert one(conn, 'SELECT gone_at FROM administracia.application') is None
    assert read_app(conn, gone, 20023, NOW + DAY + dt.timedelta(hours=1)) == 'missing'
    assert one(conn, 'SELECT gone_at FROM administracia.application') is None
    read_app(conn, gone, 20023, NOW + 2 * DAY)
    assert one(conn, 'SELECT gone_at FROM administracia.application') is not None
    assert one(conn, 'SELECT count(*) FROM administracia.application') == 1   # nothing is deleted
    with pipeline.run(conn, 'administracia', 'check') as r:
        assert pipeline.publish(conn, r, ROOT).problems == []
    assert one(conn, 'SELECT count(*) FROM pub_administracia.request') == 0     # but a gone one is not shown
    read_app(conn, source, 20023, NOW + 3 * DAY)                                # and it may come back
    assert one(conn, 'SELECT gone_at FROM administracia.application') is None


def test_a_404_does_not_stop_the_run_and_a_timeout_is_not_a_404(conn):
    source = Source().app(3)
    source.pages['/application/2/view'] = http.Unreachable('timeout')
    with pipeline.run(conn, 'administracia', 'foi-detail') as r:
        assert run.read_many(conn, r, source, [1, 2, 3]) == []
    assert dict(conn.execute('SELECT app_id, outcome FROM administracia_src.crawl')) == {1: 'missing', 3: 'ok'}
    assert r.stats['unreachable'] == 1


def test_five_silent_requests_stop_the_run(conn):
    source = Source({f'/application/{i}/view': http.Unreachable('timeout') for i in range(1, 9)})
    with pipeline.run(conn, 'administracia', 'foi-detail') as r:
        problems = run.read_many(conn, r, source, range(1, 9))
    assert len(source.asked) == run.GIVE_UP and 'не отговаря' in problems[0]


def test_a_refusal_stops_at_once(conn):
    source = Source({'/application/1/view': http.Refused('403')})
    with pipeline.run(conn, 'administracia', 'foi-detail') as r:
        assert 'отказва' in run.read_many(conn, r, source, [1, 2])[0]
    assert len(source.asked) == 1


def test_the_crawl_goes_on_where_it_stopped(conn):
    listing = Source().listing([6, 7, 8])
    assert step(conn, 'foi-list', run.read_list, get=listing, now=NOW)[:2] == ([], [])
    assert run.candidates(conn, 100, NOW) == [8, 7, 6, 5, 4, 3, 2, 1]   # newest first, every id
    source = Source()
    for app_id in (6, 7, 8):
        source.app(app_id, 'approved')
    ticks = iter(range(0, 10_000, 40))   # the clock runs out after two pages of a one-minute budget
    with pipeline.run(conn, 'administracia', 'foi-detail') as r:
        run.read_many(conn, r, source, run.candidates(conn, 100, NOW), minutes=1, clock=lambda: next(ticks))
    done = {i for (i,) in conn.execute('SELECT app_id FROM administracia_src.crawl')}
    assert done == {8}
    assert run.candidates(conn, 100, NOW)[:2] == [7, 6]


def test_open_applications_are_read_again_after_a_week(conn):
    source = Source().app(1, 'extended')
    step(conn, 'foi-list', run.read_list, get=Source().listing([1]), now=NOW)
    read_app(conn, source, 1)
    assert run.candidates(conn, 10, NOW + 6 * DAY) == []
    assert run.candidates(conn, 10, NOW + 8 * DAY) == [1]


def test_the_deadline_of_the_platform_decides(conn):
    step(conn, 'foi-list', run.read_list, get=Source().listing([1, 2, 3, 4]), now=NOW)
    read_app(conn, Source().app(1, 'extended'), 1)                                      # filed 19.12, extended to 14.01
    read_app(conn, Source().app(2, 'partial'), 2)                                       # decided after the deadline
    read_app(conn, Source().app(3, 'no_decision'), 3)
    read_app(conn, Source().app(4, 'approved'), 4)                                      # no deadline: unknown
    with pipeline.run(conn, 'administracia', 'check') as r:
        assert pipeline.publish(conn, r, ROOT).problems == []
    assert dict(conn.execute('SELECT app_id, outcome FROM pub_administracia.request')) == {
        1: 'open', 2: 'late', 3: 'overdue', 4: None}


# ---------------------------------------------------------------- the list

def test_a_list_short_of_the_platforms_count_is_not_stored(conn):
    problems, _, _ = step(conn, 'foi-list', run.read_list, get=Source().listing(total=500), now=NOW)
    assert problems and '500' in problems[0]
    assert one(conn, 'SELECT count(*) FROM administracia.listed') == 0


def test_a_list_that_lost_applications_is_held_until_a_day_later(conn):
    step(conn, 'foi-list', run.read_list, get=Source().listing([1, 2, 3]), now=NOW)
    fewer = Source().listing([1, 2])
    problems, _, _ = step(conn, 'foi-list', run.read_list, get=fewer, now=NOW + DAY)
    assert problems and one(conn, 'SELECT count(*) FROM pub_administracia.request') == 3
    problems, _, _ = step(conn, 'foi-list', run.read_list, get=Source().listing([1, 2, 4]), now=NOW + 3 * DAY)
    assert problems                                                  # a different answer confirms nothing
    problems, refused, _ = step(conn, 'foi-list', run.read_list, get=Source().listing([1, 2, 4]), now=NOW + 5 * DAY)
    assert problems == [] and refused == []
    assert sorted(i for (i,) in conn.execute('SELECT app_id FROM pub_administracia.request')) == [1, 2, 4]
    assert one(conn, 'SELECT gone_at IS NOT NULL FROM administracia.listed WHERE app_id = 3')


# ---------------------------------------------------------------- statistics

def test_the_statistics_are_published_per_institution(conn):
    problems, refused, r = step(conn, 'foi-stats', run.read_stats, get=Source().statistics(), now=NOW)
    assert problems == [] and refused == []
    assert one(conn, 'SELECT sum(total) FROM pub_administracia.institution') == 2003
    assert one(conn, 'SELECT filed FROM pub_administracia.counter') == 22905
    total, person, legal = conn.execute('''SELECT total, person, legal FROM pub_administracia.institution
        WHERE institution = 'Министерство на вътрешните работи' ''').fetchone()
    assert total == person + legal > 0


def test_statistics_that_disagree_are_not_stored(conn):
    source = Source().statistics()
    key = '/statistic/2/view?from=01.01.2000&to=31.12.2030&search=1'
    source.pages[key] = source.pages[key].replace(b'"data": [', b'"data": [1' , 1)
    problems, _, _ = step(conn, 'foi-stats', run.read_stats, get=source, now=NOW)
    assert problems and one(conn, 'SELECT count(*) FROM administracia.stat') == 0


# ---------------------------------------------------------------- the register

def register_source(info='municipality'):
    source = Source({'/ras/adm_structures/district_administrations': fixture('iisda/category_district.html')})
    for i in range(1, 100):
        source.pages[f'SbatchInfo-{i}&xjxr=1'] = fixture(f'iisda/info_{info}.xml')
    return source


def test_a_category_is_loaded_with_its_staff(conn):
    problems, refused, _ = step(conn, 'iisda', run.read_iisda, get=register_source(), now=NOW,
                                categories=['district_administrations'])
    assert problems == [] and refused == []
    assert one(conn, 'SELECT count(*) FROM pub_administracia.structure') == 28
    assert one(conn, 'SELECT sum(staff_total) FROM pub_administracia.structure') == 28 * 123


def test_the_municipality_is_matched_by_eik(conn):
    """The info box of Банско carries the EIK of its municipality; only a municipal administration gets the code."""
    source = register_source()
    page = fixture('iisda/category_district.html').replace(b'>28<', b'>28<')
    source.pages['/ras/adm_structures/municipality_administrations'] = page
    step(conn, 'iisda', run.read_iisda, get=source, now=NOW,
         categories=['municipality_administrations', 'district_administrations'])
    codes = dict(conn.execute('SELECT category, max(municipality_code) FROM pub_administracia.structure GROUP BY category'))
    assert codes['district_administrations'] is None
    assert one(conn, 'SELECT name_bg FROM pub.municipality WHERE municipality_code = %s',
               codes['municipality_administrations']) == 'Банско'


def test_a_category_short_of_its_own_count_is_refused(conn):
    source = register_source()
    source.pages['/ras/adm_structures/district_administrations'] = fixture('iisda/category_district.html') \
        .replace(b'>28</span>', b'>29</span>')
    source.pages['xjxargs%5B%5D=N29&xjxr=1'] = fixture('iisda/page2_executive.xml')
    problems, _, _ = step(conn, 'iisda', run.read_iisda, get=source, now=NOW, categories=['district_administrations'])
    assert 'брои 29' in problems[0] and one(conn, 'SELECT count(*) FROM administracia.structure') == 0


# ---------------------------------------------------------------- the Ombudsman

def test_the_complaints_of_a_month_are_loaded_and_counted(conn):
    source = Source()
    source.pages['docDateOt=01.12.2026&docDateDo=22.12.2026'] = fixture('ombudsman/latest.html')
    problems, refused, _ = step(conn, 'ombudsman', run.read_ombudsman, get=source, limit=1, day=dt.date(2026, 12, 22))
    assert problems == [] and refused == []
    assert one(conn, 'SELECT sum(n) FROM pub_administracia.complaint') == 12
    assert one(conn, 'SELECT rows FROM administracia_src.ombudsman_month') == 12


def test_a_month_that_turns_empty_is_reported_and_kept(conn):
    source = Source({'docDateOt=01.12.2026&docDateDo=22.12.2026': fixture('ombudsman/latest.html')})
    step(conn, 'ombudsman', run.read_ombudsman, get=source, limit=1, day=dt.date(2026, 12, 22))
    page = fixture('ombudsman/latest.html').decode()
    empty = (page[:page.index('<tbody>')] + '<tbody></tbody></table></body></html>').encode()
    source.pages = {"docDateOt=01.12.2026&docDateDo=22.12.2026": empty}
    problems, _, _ = step(conn, 'ombudsman', run.read_ombudsman, get=source, limit=1, day=dt.date(2026, 12, 22))
    assert problems and one(conn, 'SELECT count(*) FROM administracia.complaint WHERE superseded_at IS NULL') == 12


def test_the_feed_reads_its_applications(conn):
    source = Source({'/applications.rss': fixture('pitay/feed.xml')}).app(6633)
    problems, refused, r = step(conn, 'foi-rss', run.read_feed, get=source)
    assert problems == [] and refused == []
    assert r.stats['pages_ok'] == 1 and r.stats['pages_missing'] == 3


def test_a_publication_is_numbered_only_when_it_changes(conn):
    step(conn, 'foi-stats', run.read_stats, get=Source().statistics(), now=NOW)
    before = one(conn, "SELECT max(publication_id) FROM pub.publication WHERE tool = 'administracia'")
    with pipeline.run(conn, 'administracia', 'check') as r:
        assert pipeline.publish(conn, r, ROOT).publication_id is None
    assert before
