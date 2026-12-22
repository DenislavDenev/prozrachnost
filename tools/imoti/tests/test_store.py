"""Loading, holding, idempotency and publication against a real Postgres. Skipped without IMOTI_TEST_DSN."""
import datetime as dt
import json

from ingest import bcpea, pipeline, run

from .conftest import AUGUST, FIX, NOW

JULY = 'e27f8042-0298-4208-b869-7e4ec6a2e7d3'
EXTRACT = (FIX / 'register' / '2026-08.json').read_bytes()
PAGE = (FIX / 'bcpea' / 'page1.html').read_bytes()
LAST = (FIX / 'bcpea' / 'last.html').read_bytes()


def step(conn, name, **kw):
    with pipeline.run(conn, 'imoti', name) as r:
        fn = run.read_register if name == 'register' else run.read_sales
        problems = fn(conn, r, **kw)
        problems += pipeline.run_checks(conn, r) or pipeline.publish(conn, r, run.ROOT).problems
        return r, problems


def one(conn, sql):
    return conn.execute(sql).fetchone()


def cut(keep):
    docs = json.loads(EXTRACT)['data']['documents']
    return json.dumps({'success': True, 'data': {'documents': docs[:keep]}}, separators=(',', ':')).encode()


def test_a_month_is_counted_and_published(conn, archive):
    archive.register()
    _, problems = step(conn, 'register', root=archive.root, now=NOW)
    assert problems == []
    assert one(conn, 'SELECT month, documents, in_month, other_month, no_date, has_data FROM pub_imoti.month') == (
        dt.date(2026, 8, 1), 177, 162, 12, 3, True)
    assert one(conn, 'SELECT sum(n) FROM pub_imoti.act_count') == (162,)
    assert one(conn, 'SELECT sum(n) FROM pub_imoti.place_count') == (166,)
    assert one(conn, "SELECT sum(n) FROM pub_imoti.place_count WHERE municipality_code IN ('VAR05', 'RSE04')") == (4,)


def test_a_second_run_changes_nothing(conn, archive):
    archive.register()
    step(conn, 'register', root=archive.root, now=NOW)
    before = one(conn, 'SELECT count(*), max(loaded_at) FROM imoti.month'), one(conn, "SELECT count(*) FROM ops.change_log WHERE tool = 'imoti'")
    r, problems = step(conn, 'register', root=archive.root, now=NOW)
    assert problems == [] and r.stats['read'] == 0
    assert before == (one(conn, 'SELECT count(*), max(loaded_at) FROM imoti.month'), one(conn, "SELECT count(*) FROM ops.change_log WHERE tool = 'imoti'"))


def test_a_much_smaller_extract_is_held_until_a_second_read(conn, archive):
    archive.register()
    step(conn, 'register', root=archive.root, now=NOW)
    archive.register([(AUGUST, '2026-08', cut(90))])
    r, _ = step(conn, 'register', root=archive.root, now=NOW)
    assert r.stats['held'] == 1
    assert one(conn, 'SELECT in_month FROM pub_imoti.month') == (162,)
    later = NOW + dt.timedelta(days=2)
    archive.state(later)
    r, _ = step(conn, 'register', root=archive.root, now=later)
    assert r.stats['confirmed'] == 1
    assert one(conn, 'SELECT documents FROM pub_imoti.month') == (90,)
    assert one(conn, 'SELECT count(*) FROM imoti.month') == (2,)          # the old row is kept, superseded


def test_a_month_without_documents_is_missing_not_zero(conn, archive):
    archive.register([(AUGUST, '2026-08', EXTRACT), (JULY, '2026-07', b'{"success":true}')])
    r, problems = step(conn, 'register', root=archive.root, now=NOW)
    assert problems == [] and r.stats['no_data_at_source'] == ['2026-07']
    assert one(conn, "SELECT has_data, in_month FROM pub_imoti.month WHERE month = '2026-07-01'") == (False, None)


def test_a_refused_extract_publishes_nothing_of_it(conn, archive):
    archive.register([(AUGUST, '2026-08', EXTRACT[:5000])])
    r, problems = step(conn, 'register', root=archive.root, now=NOW)
    assert r.stats['rejected'] == 1 and 'регистър 2026-08' in problems[0]
    assert one(conn, 'SELECT count(*) FROM pub_imoti.month') == (0,)
    assert one(conn, 'SELECT status FROM pub_imoti.source_problem') == ('invalid',)


def pages(second):
    return lambda url: LAST if url.endswith('p=29') else second


def test_sales_are_stored_and_a_gone_one_is_kept(conn):
    _, problems = step(conn, 'sales', get=pages(PAGE), now=NOW)
    assert problems == []
    assert one(conn, 'SELECT count(*), count(gone_at) FROM pub_imoti.forced_sale') == (63, 0)
    assert one(conn, 'SELECT count(*) FROM pub_imoti.forced_sale WHERE municipality_code IS NOT NULL')[0] > 30
    ident = bcpea.parse_page(PAGE)[0][0]['id']
    blocks = PAGE.split(b'<div class="item__group">')
    blocks[1] = blocks[2]                                   # the first listing is gone, its page still full
    later = NOW + dt.timedelta(days=1)
    _, problems = step(conn, 'sales', get=pages(b'<div class="item__group">'.join(blocks)), now=later)
    assert problems == []
    assert one(conn, f'SELECT gone_at FROM pub_imoti.forced_sale WHERE id = {ident}') == (later,)
    assert one(conn, 'SELECT count(*), count(gone_at) FROM pub_imoti.forced_sale') == (63, 1)


def test_a_read_with_most_sales_missing_is_held(conn):
    step(conn, 'sales', get=pages(PAGE), now=NOW)
    r, _ = step(conn, 'sales', get=lambda url: b'<div class="item__container"><div class="item__group">'
                + LAST.split(b'<div class="item__group">')[1], now=NOW)
    assert r.stats['held'] == 1
    assert one(conn, 'SELECT count(*), count(gone_at) FROM pub_imoti.forced_sale') == (63, 0)
