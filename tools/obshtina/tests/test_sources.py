"""The queries of the contract against the real serving tables of the other tools, and the rules that guard what was
read: history, hold, a tool that fails, the licence of the dataset."""
import datetime as dt
from decimal import Decimal

import psycopg
import pytest

from ingest import pipeline, store
from ingest.config import ROOT
from ingest.contract import BY_CODE, COLUMNS, INDICATORS, SALE_ACTS

from . import seed


def refresh(conn, now=None):
    with pipeline.run(conn, 'obshtina', 'refresh') as r:
        problems = store.refresh(conn, r, INDICATORS)
        failed = pipeline.run_checks(conn, r)
        published = None
        if not failed:
            published = pipeline.publish(conn, r, ROOT)
            problems += published.problems
    return problems + failed


def value(conn, indicator, code=seed.VARNA, bucket=None):
    rows = conn.execute('''SELECT value FROM pub_obshtina.point WHERE indicator = %s AND municipality_code = %s
        AND (%s::text IS NULL OR bucket = %s) ORDER BY period_end DESC, bucket DESC''',
                        (indicator, code, bucket, bucket)).fetchall()
    return rows[0][0] if rows else None


@pytest.mark.parametrize('ind', INDICATORS, ids=[i['code'] for i in INDICATORS])
def test_every_query_fits_the_serving_tables_of_its_tool(conn, ind):
    """A renamed or retyped column in another tool fails here."""
    seed.everything(conn)
    found = conn.execute(ind['sql']).fetchall()
    assert found, ind['code']
    assert len(found[0]) == len(COLUMNS)
    assert 'pub' in ind['sql'].lower()
    rows = store.read(conn, ind)
    assert rows['_count'] == {'rows': len(found)}


def test_values_from_the_sources(conn):
    seed.everything(conn)
    assert refresh(conn) == []
    assert value(conn, 'pop_current') == 310000
    assert value(conn, 'pop_current', bucket='2024-12-15') == 300000
    assert value(conn, 'debt') == Decimal('250000')                          # already in euro
    assert value(conn, 'debt', bucket='2025-12-31') == Decimal('100000.00')  # from leva, at the fixed rate
    assert value(conn, 'debt', seed.BURGAS) is None                          # no figure is no row, never 0
    assert value(conn, 'overdue') == 0                                       # a zero of the source is a zero
    assert value(conn, 'tender_contracts') == 4                              # with the unit, without others
    assert value(conn, 'tender_amount') == 1500                              # without the framework and the valueless one
    assert value(conn, 'tender_single_bid') == Decimal('33.3')               # 1 of the 3 with a known number of offers
    assert value(conn, 'subsidii_amount') == Decimal('600.00')               # the newest good read, at 0.5 euro a unit
    assert value(conn, 'subsidii_recipients') == 5
    assert value(conn, 'evro_projects') == 2
    assert value(conn, 'evro_projects', seed.BYALA_VARNA) == 1
    assert value(conn, 'evro_total') == 300                                  # only the project wholly in Варна
    assert value(conn, 'evro_total', seed.BYALA_VARNA) is None
    assert value(conn, 'nvo7_bel') == Decimal('70.00')                       # weighted by the pupils
    assert value(conn, 'nvo7_bel', bucket='2017/2018') is None               # another scale
    assert value(conn, 'turnout') == Decimal('40.00')
    assert value(conn, 'turnout', bucket='mi23') is None                     # only the parliamentary ones
    assert conn.execute("SELECT count(*) FROM pub_obshtina.point WHERE indicator = 'parties'").fetchone()[0] == 5
    assert value(conn, 'sales') == 7                                         # sales only, not the mortgages
    assert value(conn, 'sales', seed.BURGAS) == 0                            # a month read with no act is a real zero
    assert value(conn, 'forced_sales') == 1                                  # not expired, not gone
    assert value(conn, 'stores') == 40                                       # the newest day only
    assert value(conn, 'staff') == 500
    assert value(conn, 'foi_total') == 15
    assert value(conn, 'consultations', bucket='2025') == 2
    assert value(conn, 'inspections') == 3
    assert conn.execute("SELECT label FROM pub_obshtina.point WHERE indicator = 'audits'").fetchall() == [
        ('Одит на община Варна',)]
    assert value(conn, 'unemployment') == Decimal('3.25')
    assert value(conn, 'crime') == Decimal('812.4')
    assert conn.execute("SELECT count(*) FROM pub_obshtina.point WHERE municipality_code = %s", (seed.BYALA_RUSE,)).fetchone()[0] \
        == conn.execute("SELECT count(*) FROM pub_obshtina.point WHERE municipality_code = %s AND indicator IN "
                        "('sales', 'forced_sales')", (seed.BYALA_RUSE,)).fetchone()[0]


def test_sale_acts_are_those_of_imoti():
    text = (ROOT.parent / 'imoti' / 'app' / 'labels.py').read_text(encoding='utf-8')
    block = text.split("'prodazhbi':", 1)[1].split("'ipoteki'", 1)[0]
    assert all(act in block for act in SALE_ACTS) and block.count("'1000") == len(SALE_ACTS)


def test_the_same_content_writes_nothing(conn):
    seed.everything(conn)
    refresh(conn)
    before = conn.execute('SELECT count(*), max(observation_id) FROM obshtina.observation').fetchone()
    written = 'SELECT max(xmin::text::bigint), count(*) FROM pub_obshtina.point'
    served = conn.execute(written).fetchone()
    refresh(conn)
    assert conn.execute('SELECT count(*), max(observation_id) FROM obshtina.observation').fetchone() == before
    assert conn.execute(written).fetchone() == served, 'no point of the serving layer was rewritten'


def test_a_changed_value_keeps_the_old_one(conn):
    seed.everything(conn)
    refresh(conn)
    conn.execute("UPDATE pub_naselenie.population SET current = 311111 WHERE as_of = '2025-12-15' AND municipality_code = %s",
                 (seed.VARNA,))
    refresh(conn)
    assert value(conn, 'pop_current') == 311111
    old = conn.execute('''SELECT value FROM obshtina.observation WHERE indicator = 'pop_current' AND municipality_code = %s
        AND bucket = '2025-12-15' AND superseded_at IS NOT NULL''', (seed.VARNA,)).fetchone()
    assert old == (Decimal('310000'),)


def test_a_tool_that_lost_rows_is_held_and_the_old_numbers_stay(conn):
    seed.everything(conn)
    refresh(conn)
    conn.execute("DELETE FROM pub_byudzhet.municipal_value WHERE measure = 'debt'")
    refresh(conn)
    assert value(conn, 'debt') == Decimal('250000')
    state = conn.execute("SELECT status, rows FROM pub_obshtina.source_state WHERE indicator = 'debt'").fetchone()
    assert state == ('held', 2)
    assert value(conn, 'overdue') == 0, 'the other indicators go on'


def test_a_tool_that_fails_is_recorded_and_the_others_go_on(conn):
    seed.everything(conn)
    refresh(conn)
    broken = dict(BY_CODE['debt'], sql='SELECT * FROM pub_byudzhet.no_such_table')
    with pipeline.run(conn, 'obshtina', 'refresh') as r:
        problems = store.refresh(conn, r, [broken, BY_CODE['overdue']])
        pipeline.publish(conn, r, ROOT)
    assert len(problems) == 1 and problems[0].startswith('debt: ')
    assert value(conn, 'debt') == Decimal('250000')
    assert conn.execute("SELECT status FROM pub_obshtina.source_state WHERE indicator = 'debt'").fetchone() == ('invalid',)


def test_a_role_without_the_right_to_read_a_tool_keeps_what_it_has(conn):
    seed.everything(conn)
    refresh(conn)
    conn.execute('DROP ROLE IF EXISTS obshtina_test_reader')
    conn.execute('CREATE ROLE obshtina_test_reader')
    try:
        conn.execute('GRANT USAGE ON SCHEMA core, pub TO obshtina_test_reader')
        conn.execute('GRANT SELECT ON ALL TABLES IN SCHEMA core, pub TO obshtina_test_reader')
        conn.execute('SET ROLE obshtina_test_reader')
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            store.read(conn, BY_CODE['debt'])
    finally:
        conn.execute('RESET ROLE')
        conn.execute('DROP OWNED BY obshtina_test_reader')
        conn.execute('DROP ROLE obshtina_test_reader')


def test_an_indicator_with_nothing_yet_is_a_successful_read(conn):
    seed.naselenie(conn)
    assert refresh(conn) == []
    assert conn.execute("SELECT status, rows FROM pub_obshtina.source_state WHERE indicator = 'debt'").fetchone() == ('ok', 0)


def test_a_dataset_without_the_right_to_be_shown_is_neither_read_nor_published(conn):
    seed.everything(conn)
    refresh(conn)
    conn.execute("UPDATE core.dataset SET is_distributable = false, is_displayable = false WHERE dataset = 'byudzhet.mf'")
    debt = next(i for i in INDICATORS if i['code'] == 'debt')
    with pytest.raises(store.NotShown):
        store.read(conn, debt)
    selected = (ROOT / 'db' / 'publish' / '01_pub_obshtina.point.sql').read_text(encoding='utf-8')
    shown = conn.execute(f"SELECT count(*) FILTER (WHERE dataset = 'byudzhet.mf'), count(*) FROM ({selected}) s").fetchone()
    assert shown[0] == 0 and shown[1] > 0
    assert conn.execute("SELECT count(*) FROM obshtina.observation WHERE dataset = 'byudzhet.mf' AND superseded_at IS NULL"
                        ).fetchone()[0] > 0, 'kept, not shown'


def test_the_serving_layer_has_no_violation(conn):
    seed.everything(conn)
    refresh(conn)
    assert conn.execute("SELECT * FROM core.serving_violation WHERE relation LIKE 'pub_obshtina.%'").fetchall() == []
    assert conn.execute("SELECT * FROM core.person_column_undecided WHERE schema_name LIKE '%%obshtina%%'").fetchall() == []
    assert not conn.execute("SELECT has_table_privilege('pz_web', 'obshtina.observation', 'SELECT') "
                            "WHERE EXISTS (SELECT FROM pg_roles WHERE rolname = 'pz_web')").fetchone() == (True,)


def test_freshness_reports_an_unread_indicator(conn):
    assert pipeline.freshness(conn, 'obshtina'), 'never read is stale'
    seed.everything(conn)
    refresh(conn)
    assert pipeline.freshness(conn, 'obshtina') == []
    conn.execute("UPDATE ops.load SET loaded_at = now() - interval '3 days' WHERE tool = 'obshtina' AND source = 'debt'")
    assert any('дълг' in p for p in pipeline.freshness(conn, 'obshtina'))
