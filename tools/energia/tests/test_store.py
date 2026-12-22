"""The steps against a real database: what is stored, what a correction keeps, what waits, what reaches the pages."""
import datetime as dt
import re
from decimal import Decimal

import pytest

from ingest import gas, pipeline, run
from ingest.config import ROOT

from tests.conftest import FIX


def step(conn, name, read):
    """One step as run.main does it: read, check, publish. Returns the problems and the stats."""
    with pipeline.run(conn, 'energia', name, sha='test') as r:
        problems = read(r)
        problems += pipeline.run_checks(conn, r) or pipeline.publish(conn, r, ROOT).problems
    return problems, r.stats


def load_step(conn, archive, now):
    return step(conn, 'eso-load', lambda r: run.read_load(conn, r, root=archive.root, now=now))


def page(day):
    return (FIX / 'eso-gen' / f'{day:%d.%m.%Y}.html').read_bytes()


def gen_step(conn, pages, today):
    """pages = {day: bytes}; the days asked for that are not in it answer like a day without data."""
    def get(url):
        day = dt.datetime.strptime(url.rsplit('=', 1)[1], '%d.%m.%Y').date()
        if day in pages:
            return pages[day]
        empty = page(dt.date(2019, 1, 1))
        return empty.replace(b'01.01.2019', f'{day:%d.%m.%Y}'.encode())
    return step(conn, 'eso-gen', lambda r: run.read_gen(conn, r, get=get, day=today))


def gas_step(conn, raw=None):
    raw = raw or (FIX / 'gas' / 'regulated-prices.html').read_bytes()
    return step(conn, 'gas', lambda r: run.read_gas(conn, r, get=lambda url: raw))


def one(conn, sql, *params):
    return conn.execute(sql, params).fetchone()


def test_the_load_and_the_forecast_reach_the_pages(conn, archive):
    now = archive.load('2026-12-22', 'T17:15:00')
    problems, stats = load_step(conn, archive, now)
    assert problems == []
    assert one(conn, 'SELECT count(DISTINCT day), count(*) FROM energia.load_hour WHERE superseded_at IS NULL') == (10, 240)
    assert one(conn, 'SELECT count(DISTINCT day) FROM energia.forecast_hour') == (9,)
    assert one(conn, "SELECT mw, forecast_mw FROM pub_energia.load_hour WHERE day = '2026-12-21' AND hour = 24") == (4939, None)
    assert one(conn, "SELECT hours, expected, mwh FROM pub_energia.load_day WHERE day = '2026-12-12'")[:2] == (24, 24)
    # the same file again writes nothing
    before = one(conn, 'SELECT count(*) FROM ops.change_log')
    assert load_step(conn, archive, now)[0] == []
    assert one(conn, 'SELECT count(*) FROM ops.change_log') == before
    assert one(conn, 'SELECT count(*) FROM energia.load_hour') == (240,)


def test_a_corrected_value_keeps_the_earlier_one(conn, archive):
    load_step(conn, archive, archive.load('2026-12-21'))
    now = archive.load('2026-12-22', 'T17:15:00')
    assert load_step(conn, archive, now)[0] == []
    old = conn.execute("""SELECT mw, superseded_at IS NULL FROM energia.load_hour WHERE day = '2026-12-20' AND hour = 1
        ORDER BY load_hour_id""").fetchall()
    assert old == [(5152, False), (5206, True)]
    assert one(conn, "SELECT mw FROM pub_energia.load_hour WHERE day = '2026-12-20' AND hour = 1") == (5206,)


def test_an_impossible_value_is_stored_marked_and_counted_in_no_sum(conn, archive):
    assert load_step(conn, archive, archive.load('2026-10-07'))[0] == []
    assert one(conn, "SELECT mw, suspect FROM pub_energia.load_hour WHERE day = '2026-10-06' AND hour = 3") == (255923, True)
    hours, expected, mwh = one(conn, "SELECT hours, expected, mwh FROM pub_energia.load_day WHERE day = '2026-10-06'")
    assert (hours, expected) == (23, 24) and mwh < 24 * 9000


def test_a_day_that_was_not_read_is_reported_while_it_can_be_saved_and_once_lost(conn, archive):
    load_step(conn, archive, archive.load('2026-10-24'))        # measured up to 23.10
    problems, _ = load_step(conn, archive, archive.load('2026-11-07'))   # from 28.10 on
    assert any('27.10.2026' in p and 'изпуснат' in p for p in problems)
    assert run.gaps(conn, dt.date(2026, 10, 29)) and 'прозореца' in run.gaps(conn, dt.date(2026, 10, 29))[0]
    assert run.gaps(conn, dt.date(2026, 12, 30)) != [] and all('27.10' not in p for p in run.gaps(conn, dt.date(2026, 12, 30)))


def test_production_is_stored_by_the_hour_and_day(conn):
    day = dt.date(2026, 12, 20)
    problems, _ = gen_step(conn, {day: page(day)}, today=dt.date(2026, 12, 21))
    assert [p for p in problems if '20.12' in p] == []
    assert one(conn, 'SELECT count(*) FROM pub_energia.gen_hour') == (240,)
    assert one(conn, "SELECT mw FROM pub_energia.gen_hour WHERE fuel = 'solar' AND day = %s AND hour = 13", day)[0] == Decimal('2687.91')
    hours, mwh = one(conn, "SELECT hours, mwh FROM pub_energia.gen_day WHERE fuel = 'nuclear' AND day = %s", day)
    assert hours == 24 and 48000 < mwh < 50000      # MWh, the sum of 24 hours of about 2 038 MW


def test_the_day_of_25_hours_is_stored_whole(conn):
    day = dt.date(2026, 10, 25)
    gen_step(conn, {day: page(day)}, today=dt.date(2026, 10, 26))
    assert one(conn, "SELECT count(*), count(DISTINCT at) FROM pub_energia.gen_hour WHERE fuel = 'wind' AND day = %s", day) == (25, 25)
    assert one(conn, "SELECT expected FROM pub_energia.gen_day WHERE fuel = 'wind' AND day = %s", day) == (25,)


def test_a_missing_value_stays_missing_in_the_sum(conn):
    day = dt.date(2026, 12, 17)
    gen_step(conn, {day: page(day)}, today=dt.date(2026, 12, 18))
    assert one(conn, "SELECT mw FROM pub_energia.gen_hour WHERE fuel = 'solar' AND day = %s AND hour = 11", day) == (None,)
    assert one(conn, "SELECT hours FROM pub_energia.gen_day WHERE fuel = 'solar' AND day = %s", day) == (23,)


def test_a_read_that_lost_values_waits_and_nothing_is_replaced(conn):
    day = dt.date(2026, 12, 20)
    gen_step(conn, {day: page(day)}, today=dt.date(2026, 12, 21))
    broken = page(day).replace(b'[384.01,340.03,', b'[null,null,')
    gen_step(conn, {day: broken}, today=dt.date(2026, 12, 21))
    assert one(conn, "SELECT status FROM ops.load WHERE source = 'eso-gen' AND ref = '2026-12-20' ORDER BY load_id DESC LIMIT 1") == ('held',)
    assert one(conn, "SELECT count(mw) FROM pub_energia.gen_hour WHERE fuel = 'wind'") == (24,)


def test_a_day_without_data_is_said_and_writes_nothing(conn):
    problems, stats = gen_step(conn, {}, today=dt.date(2026, 12, 21))
    assert any('20.12.2026' in p for p in problems) and stats['no_data'] >= 3
    assert one(conn, 'SELECT count(*) FROM energia.gen_hour') == (0,)


def test_days_already_stored_are_not_asked_again_except_the_last_three(conn):
    today = dt.date(2026, 12, 30)
    assert run.days_to_read(conn, today)[0] == today - dt.timedelta(days=10)
    assert run.days_to_read(conn, today, backfill=True)[0] == dt.date(2021, 4, 6)
    day = dt.date(2026, 12, 20)
    gen_step(conn, {day: page(day)}, today=dt.date(2026, 12, 21))
    assert day not in run.days_to_read(conn, today)
    assert day in run.days_to_read(conn, dt.date(2026, 12, 21))


def test_gas_prices_are_stored_and_a_shorter_table_waits(conn):
    assert gas_step(conn)[0] == []
    assert one(conn, 'SELECT count(*), max(month) FROM pub_energia.gas_price') == (83, dt.date(2026, 11, 1))
    raw = (FIX / 'gas' / 'regulated-prices.html').read_bytes()
    row = rb'<tr>(?:(?!</tr>).)*?' + 'Ноември 2026'.encode() + rb'(?:(?!</tr>).)*</tr>'
    shorter, cut = re.subn(row, b'', raw, count=1, flags=re.S)
    assert cut == 1 and len(gas.parse(shorter)) == 82
    gas_step(conn, shorter)
    assert one(conn, 'SELECT count(*) FROM pub_energia.gas_price') == (83,)
    assert one(conn, "SELECT status FROM ops.load WHERE source = 'gas' ORDER BY load_id DESC LIMIT 1") == ('held',)
