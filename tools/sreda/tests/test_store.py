"""The steps of the tool against the test database: from the archive and from the answers of the sources to the
serving layer. Nothing is deleted, a suspicious read waits, and the pages change only with a publication."""
import datetime as dt
import json
from decimal import Decimal

import pytest

from ingest import archive as archive_module
from ingest import pipeline, run
from ingest.config import ROOT

from tests.conftest import FIX, NOW

EMPTY_MONTH = (FIX / 'fires' / '2025-10-empty.html').read_bytes()


def step(conn, name, function, **kw):
    """One step as `python -m ingest.run` runs it: the reads, the rules and the publication."""
    with pipeline.run(conn, 'sreda', name) as r:
        problems = function(conn, r, **kw)
        failed = pipeline.run_checks(conn, r)
        published = None if failed else pipeline.publish(conn, r, ROOT)
        problems += failed or published.problems
    return problems, r.stats


def one(conn, sql, *params):
    return conn.execute(sql, params).fetchone()[0]


def version(conn):
    return one(conn, "SELECT COALESCE(max(publication_id), 0) FROM pub.publication WHERE tool = 'sreda'")


def quake_step(conn, archive, now=NOW):
    return step(conn, 'quakes', run.read_quakes, root=archive.root, now=now)


def fire_get(months):
    """The portal of ИАГ: the fixture for the months named, no fires for the others. Counts the requests."""
    calls = []

    def get(url, data=None):
        calls.append(data['FromDate'][:7])
        return months.get(data['FromDate'][:7], EMPTY_MONTH)
    return get, calls


def fire_step(conn, months, day=dt.date(2012, 10, 15), **kw):
    get, calls = fire_get(months)
    problems, stats = step(conn, 'fires', run.read_fires, get=get, day=day, **kw)
    return problems, stats, calls


def august():
    return {'2012-08': (FIX / 'fires' / '2012-08.html').read_bytes()}


def gamma_step(conn, page=None, now=NOW):
    page = page or (FIX / 'gamma' / 'bulletin.html').read_bytes()
    return step(conn, 'gamma', run.read_gamma, get=lambda url: page, now=now)


def air_step(conn, archive, now=NOW):
    return step(conn, 'air', run.read_air, root=archive.root, now=now)


# ---------------------------------------------------------------- earthquakes

def test_quakes_reach_the_serving_layer(conn, archive):
    archive.quakes()
    problems, _ = quake_step(conn, archive)
    assert problems == []
    assert one(conn, 'SELECT count(*) FROM sreda.quake') == 12
    assert one(conn, 'SELECT count(*) FROM pub_sreda.quake') == 12
    assert one(conn, "SELECT municipality_code IS NOT NULL FROM pub_sreda.quake WHERE event_id = 4296597") is True
    assert one(conn, "SELECT municipality_code FROM pub_sreda.quake WHERE event_id = 4296718") is None    # Greece
    assert version(conn) > 0


def test_the_same_file_again_changes_nothing(conn, archive):
    archive.quakes()
    quake_step(conn, archive)
    before = version(conn)
    problems, stats = quake_step(conn, archive)
    assert problems == [] and stats.get('unchanged') == 1
    assert one(conn, 'SELECT count(*) FROM sreda.quake') == 12


def test_a_correction_keeps_the_earlier_value_and_a_missing_event_is_not_deleted(conn, archive):
    raw = (FIX / 'quakes' / 'data.xml').read_bytes()
    archive.quakes()
    quake_step(conn, archive)
    lines = [l for l in raw.split(b'\n') if b'id="4296545"' not in l]                  # one event is taken back
    changed = b'\n'.join(lines).replace(b'mag="2.1"', b'mag="2.4"')
    later = NOW + dt.timedelta(hours=20)
    archive.quakes(changed, at=later)
    problems, _ = quake_step(conn, archive, now=later)
    assert problems == []
    assert one(conn, 'SELECT count(*) FROM sreda.quake') == 13                          # the old magnitude is kept
    assert one(conn, 'SELECT mag FROM sreda.quake WHERE event_id = 4296597 AND superseded_at IS NOT NULL') == Decimal('2.1')
    assert one(conn, 'SELECT mag FROM pub_sreda.quake WHERE event_id = 4296597') == Decimal('2.4')
    assert one(conn, 'SELECT gone_at IS NOT NULL FROM sreda.quake WHERE event_id = 4296545') is True
    assert one(conn, 'SELECT count(*) FROM pub_sreda.quake') == 12


def test_an_event_older_than_the_window_stays(conn, archive):
    raw = (FIX / 'quakes' / 'data.xml').read_bytes()
    archive.quakes()
    quake_step(conn, archive)
    later = NOW + dt.timedelta(days=45)
    keep = [l for l in raw.split(b'\n') if not l.startswith(b'<marker ') or b'id="4296718"' in l]
    newer = b'\n'.join(keep).replace(b'4296718', b'4297000').replace(b'2026-12-19 12:48:53', b'2027-02-04 12:00:00')
    archive.quakes(newer, at=later)
    problems, _ = quake_step(conn, archive, now=later)
    assert problems == []
    assert one(conn, 'SELECT count(*) FROM pub_sreda.quake WHERE gone_at IS NULL') == 13


def test_a_refused_file_replaces_nothing(conn, archive):
    archive.quakes()
    quake_step(conn, archive)
    later = NOW + dt.timedelta(hours=20)
    archive.quakes(b'<html>502 Bad Gateway</html>', at=later)
    problems, stats = quake_step(conn, archive, now=later)
    assert problems and stats['rejected'] == 1
    assert one(conn, 'SELECT count(*) FROM pub_sreda.quake') == 12
    assert one(conn, "SELECT status FROM pub_sreda.source_state WHERE source = 'quakes'") == 'invalid'


def test_nothing_is_built_from_a_stale_archive(conn, archive):
    archive.quakes()
    with pytest.raises(archive_module.ArchiveError):
        quake_step(conn, archive, now=NOW + dt.timedelta(days=3))
    assert one(conn, 'SELECT count(*) FROM sreda.quake') == 0


# ---------------------------------------------------------------- fires

def test_fires_are_read_from_2010_and_then_only_the_last_three_months(conn):
    problems, _, calls = fire_step(conn, august())
    assert problems == [] and calls[0] == '2010-01' and calls[-1] == '2012-10' and len(calls) == 34
    assert one(conn, "SELECT fires FROM pub_sreda.fire_month WHERE month = '2012-08-01'") == 224
    assert one(conn, "SELECT count(*) FROM pub_sreda.fire_oblast WHERE month = '2012-08-01'") == 28
    assert one(conn, "SELECT sum(fires) FROM pub_sreda.fire_oblast WHERE month = '2012-08-01'") == 223     # one has no oblast
    assert one(conn, "SELECT value FROM pub_sreda.fire_breakdown WHERE month = '2012-08-01' AND category = 'Небрежност'") == 147
    _, _, calls = fire_step(conn, august())
    assert calls == ['2012-08', '2012-09', '2012-10']
    _, _, calls = fire_step(conn, august(), backfill=True)
    assert len(calls) == 34


def test_a_month_that_lost_its_fires_waits_for_a_second_read(conn):
    fire_step(conn, august())
    problems, stats, _ = fire_step(conn, {})                                  # August answers „no fires“
    assert stats.get('held') == 1
    assert one(conn, "SELECT fires FROM pub_sreda.fire_month WHERE month = '2012-08-01'") == 224
    assert one(conn, "SELECT status FROM pub_sreda.source_problem WHERE ref = '2012-08'") == 'held'
    conn.execute("UPDATE ops.hold SET first_at = first_at - interval '2 days'")
    problems, stats, _ = fire_step(conn, {})
    assert stats.get('confirmed') == 1
    assert one(conn, "SELECT fires FROM pub_sreda.fire_month WHERE month = '2012-08-01'") == 0
    assert one(conn, "SELECT fires FROM sreda.fire_month WHERE month = '2012-08-01' AND superseded_at IS NOT NULL") == 224


def test_three_errors_in_a_row_stop_the_reading(conn):
    calls = []

    def down(url, data=None):
        calls.append(data['FromDate'])
        raise OSError('connection refused')
    problems, stats = step(conn, 'fires', run.read_fires, get=down, day=dt.date(2010, 8, 1))
    assert len(calls) == 3 and stats['rejected'] == 3 and any('три поредни' in p for p in problems)
    assert one(conn, 'SELECT count(*) FROM pub_sreda.fire_month') == 0


# ---------------------------------------------------------------- gamma

def test_gamma_grows_by_the_day_and_keeps_words_as_words(conn):
    problems, _ = gamma_step(conn)
    assert problems == []
    assert one(conn, 'SELECT count(*) FROM pub_sreda.gamma') == 36
    assert conn.execute("SELECT value_usvh, note FROM pub_sreda.gamma WHERE station = 'Лом'").fetchone() == (None, 'сервиз')
    problems, stats = gamma_step(conn)
    assert stats.get('unchanged') == 3
    later = (FIX / 'gamma' / 'bulletin.html').read_text(encoding='utf-8').replace('22.12.2026', '23.12.2026').encode()
    problems, _ = gamma_step(conn, later, now=NOW + dt.timedelta(days=1))
    assert problems == [] and one(conn, 'SELECT count(*) FROM pub_sreda.gamma') == 72


def test_a_bulletin_that_stands_still_is_a_problem(conn):
    problems, _ = gamma_step(conn, now=NOW + dt.timedelta(days=5))
    assert len(problems) == 3 and all('не е обновяван' in p for p in problems)


# ---------------------------------------------------------------- air

def test_air_days_exceedances_and_quarters(conn, archive):
    archive.air()
    problems, stats = air_step(conn, archive)
    assert problems == [] and stats.get('empty') == 1 and stats.get('unnamed_rows') == 1
    assert conn.execute('SELECT day, exceedances FROM pub_sreda.air_day ORDER BY day').fetchall() == [
        (dt.date(2026, 1, 20), 5), (dt.date(2026, 10, 5), 0)]
    assert one(conn, 'SELECT count(*) FROM pub_sreda.air_exceedance') == 5
    assert one(conn, 'SELECT count(DISTINCT (period_from, pollutant, averaging)) FROM pub_sreda.air_stat') == 6
    assert one(conn, "SELECT count(*) FROM pub_sreda.air_stat WHERE station = ''") == 0
    assert one(conn, "SELECT count(*) FROM sreda_src.air_stat_row WHERE station = ''") > 0
    before = one(conn, 'SELECT count(*) FROM ops.load WHERE tool = %s', 'sreda')
    air_step(conn, archive)                                             # the files are taken: nothing is read again
    assert one(conn, 'SELECT count(*) FROM ops.load WHERE tool = %s', 'sreda') == before


def test_a_corrected_bulletin_keeps_the_earlier_rows(conn, archive):
    archive.air(['bulletin'])
    air_step(conn, archive)
    changed = (FIX / 'air' / 'bulletin.json').read_bytes().replace(b'"1.4"', b'"1.5"')
    assert changed != (FIX / 'air' / 'bulletin.json').read_bytes()
    archive.air(['bulletin'], changed={'bulletin': changed})
    problems, _ = air_step(conn, archive)
    assert problems == []
    assert one(conn, "SELECT ratio FROM pub_sreda.air_exceedance WHERE station = 'Перник - Център'") == Decimal('1.5')
    assert one(conn, "SELECT ratio FROM sreda.air_exceedance WHERE station = 'Перник - Център' AND superseded_at IS NOT NULL") == Decimal('1.4')


def test_an_unknown_column_stops_that_table_only(conn, archive):
    table = json.loads((FIX / 'air' / 'quarter-pm10.json').read_bytes())
    head = table['data'][1]
    head[head.index('Средна за периода')] = 'Медиана за периода'
    archive.air(changed={'quarter-pm10': json.dumps(table).encode()})
    problems, stats = air_step(conn, archive)
    assert len(problems) == 1 and stats['rejected'] == 1
    assert one(conn, "SELECT count(*) FROM pub_sreda.air_stat WHERE pollutant = 'PM10'") == 0
    assert one(conn, 'SELECT count(*) FROM pub_sreda.air_exceedance') == 5
    assert one(conn, "SELECT count(*) FROM pub_sreda.source_problem WHERE source = 'air-quarter'") == 1


def test_a_cut_bulletin_waits(conn, archive):
    archive.air(['bulletin'])
    air_step(conn, archive)
    cut = (FIX / 'air' / 'bulletin-none.json').read_bytes()
    archive.air(['bulletin'], changed={'bulletin': cut})
    problems, stats = air_step(conn, archive)
    assert stats.get('held') == 1
    assert one(conn, 'SELECT count(*) FROM pub_sreda.air_exceedance') == 5


# ---------------------------------------------------------------- publication

def test_a_broken_rule_keeps_the_old_publication(conn, archive):
    archive.air(['bulletin'])
    air_step(conn, archive)
    before = version(conn)
    conn.execute('UPDATE sreda.air_day SET exceedances = 7 WHERE superseded_at IS NULL')
    problems, _ = step(conn, 'check', lambda c, r: [])
    assert problems and version(conn) == before
    assert one(conn, 'SELECT exceedances FROM pub_sreda.air_day') == 5


def test_every_clean_row_that_is_shown_comes_from_a_load(conn, archive):
    archive.quakes()
    quake_step(conn, archive)
    assert one(conn, 'SELECT count(*) FROM sreda.quake q LEFT JOIN ops.load l USING (load_id) WHERE l.load_id IS NULL') == 0
