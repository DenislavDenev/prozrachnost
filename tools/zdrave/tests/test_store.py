"""The steps against a real database: what is taken in, what is held, what reaches the serving layer."""
import copy
import datetime as dt
import functools
from decimal import Decimal

import pytest

from ingest import bmp

from .conftest import FIX
from .test_sources import edited

REAL = functools.lru_cache(maxsize=None)(bmp.parse)
MARK = b'\n%zdrave-test-variant '   # a PDF comment after the end of the file


@pytest.fixture
def reports(monkeypatch):
    """A PDF is parsed once for all tests. `change[bytes]` alters what a file says, as a corrected file would."""
    change = {}

    def parse(data):
        content = data.split(MARK)[0]
        parsed = copy.deepcopy(REAL(content))
        if data in change:
            change[data](parsed)
        return parsed
    monkeypatch.setattr(bmp, 'parse', parse)
    return change


def one(conn, sql, *args):
    row = conn.execute(sql, args).fetchone()
    return row[0] if len(row) == 1 else row


def variant(fixture, mark, reports, change):
    """The same file under other bytes, saying something else."""
    data = (FIX / 'bmp' / f'{fixture}.pdf').read_bytes() + MARK + mark
    reports[data] = change
    return data


def without(reg):
    def change(p):
        row = p['hospitals'].pop(reg)
        p['total']['total'] -= row['total']
        p['total']['month'] -= row['month']
        p['total']['count'] -= 1
    return change


def plus(reg, amount):
    def change(p):
        p['hospitals'][reg]['total'] += amount
        p['total']['total'] += amount
    return change


def test_reports_are_loaded_and_published(conn, step, source, reports):
    source.bmp_file('care_2026-07', 100)
    source.bmp_file('care_2026-08', 101)
    assert step('bmp')['problems'] == []
    assert one(conn, 'SELECT count(*) FROM pub_zdrave.report') == 2
    assert one(conn, 'SELECT count(*), sum(amount_original), max(currency) FROM pub_zdrave.year_total') == \
        (382, Decimal('1517851297'), 'EUR')   # the source rounds: its total row says 15 more
    assert conn.execute('SELECT month, sum(amount_eur) FROM pub_zdrave.month GROUP BY month ORDER BY month').fetchall() == \
        [(dt.date(2026, 7, 1), Decimal('192972262')), (dt.date(2026, 8, 1), Decimal('191799890'))]
    assert one(conn, "SELECT name, oblast_code, numbered FROM pub_zdrave.hospital WHERE reg_no = '0103211001'") == \
        ('МБАЛ Благоевград АД', 'BLG', True)
    assert one(conn, 'SELECT count(*) FROM pub_zdrave.correction') == 0
    version = one(conn, "SELECT count(*) FROM pub.publication WHERE tool = 'zdrave'")
    assert step('bmp')['problems'] == []
    assert one(conn, "SELECT count(*) FROM pub.publication WHERE tool = 'zdrave' AND changes ? 'pub_zdrave.year_total'") == 1
    assert version == 1


def test_a_hospital_that_is_gone_is_held_until_a_second_read(conn, step, source, reports):
    source.bmp_file('care_2026-08', 100)
    step('bmp')
    source.bmp_file('care_2026-08', 101, data=variant('care_2026-08', b'short', reports, without('0103211001')))
    step('bmp')
    assert one(conn, 'SELECT count(*) FROM pub_zdrave.year_total') == 382
    assert one(conn, "SELECT status FROM pub_zdrave.source_problem WHERE ref = 'care/2026-08-31'") == 'held'
    conn.execute("UPDATE ops.hold SET first_at = first_at - interval '2 days' WHERE tool = 'zdrave'")
    step('bmp')
    assert one(conn, 'SELECT count(*) FROM pub_zdrave.year_total') == 381
    # nothing is deleted: the old row is kept as superseded
    assert one(conn, "SELECT count(*) FROM zdrave.report_row WHERE reg_no = '0103211001' AND superseded_at IS NOT NULL") == 1


def test_a_corrected_amount_replaces_and_keeps_the_old(conn, step, source, reports):
    source.bmp_file('care_2026-08', 100)
    step('bmp')
    source.bmp_file('care_2026-08', 101, data=variant('care_2026-08', b'fixed', reports, plus('0103211001', 1000)))
    assert step('bmp')['problems'] == []
    assert one(conn, "SELECT amount_original FROM pub_zdrave.year_total WHERE reg_no = '0103211001'") == 7468607
    assert [r[0] for r in conn.execute("""SELECT total FROM zdrave.report_row WHERE reg_no = '0103211001'
                                          ORDER BY first_seen_at""")] == [7467607, 7468607]
    assert one(conn, """SELECT count(*) FROM ops.change_log WHERE tool = 'zdrave' AND ref = 'care/2026-08-31'
                        AND field = '0103211001/total' AND cause = 'rewritten'""") == 1


def test_an_earlier_upload_never_replaces_a_later_one(conn, step, source, reports):
    source.bmp_file('care_2026-08', 101, data=variant('care_2026-08', b'fixed', reports, plus('0103211001', 1000)))
    step('bmp')
    source.files['bmp'].clear()
    source.bmp_file('care_2026-08', 100)
    step('bmp')
    assert one(conn, "SELECT amount_original FROM pub_zdrave.year_total WHERE reg_no = '0103211001'") == 7468607


def test_a_correction_backwards_is_the_difference_of_the_totals(conn, step, source, reports):
    source.bmp_file('care_2026-07', 100)
    source.bmp_file('care_2026-08', 101, data=variant('care_2026-08', b'back', reports, plus('0103211001', -5000)))
    assert step('bmp')['problems'] == []
    assert conn.execute('SELECT category, month, reg_no, difference_eur FROM pub_zdrave.correction').fetchall() == \
        [('care', dt.date(2026, 8, 1), '0103211001', Decimal('-5000'))]


def test_a_file_that_cannot_be_read_is_refused_and_the_rest_is_published(conn, step, source, reports, monkeypatch):
    source.bmp_file('care_2026-07', 100)
    source.add('bmp', 101, 'болнична медицинска помощ broken.pdf', b'<html>503</html>')
    monkeypatch.setattr(bmp, 'parse', lambda data: REAL(data))
    report = step('bmp')
    assert len(report['problems']) == 1 and 'broken' in report['problems'][0]
    assert one(conn, 'SELECT count(*) FROM pub_zdrave.year_total') == 382
    assert one(conn, "SELECT status FROM pub_zdrave.source_problem WHERE source = 'bmp'") == 'invalid'


def test_rows_that_do_not_give_the_total_stop_the_publication(conn, step, source, reports):
    source.bmp_file('care_2026-08', 100)
    step('bmp')
    conn.execute("UPDATE zdrave.report_row SET total = total + 1000000 WHERE reg_no = '0103211001'")
    report = step('check')
    assert any('общата сума' in p for p in report['problems'])
    assert one(conn, "SELECT amount_original FROM pub_zdrave.year_total WHERE reg_no = '0103211001'") == 7467607


def test_in_january_the_page_of_the_new_year_may_be_missing(conn, step, source, reports, monkeypatch):
    from ingest import run
    source.bmp_file('care_2026-08', 100)
    monkeypatch.setattr(run, 'today', lambda: dt.date(2027, 1, 5))
    assert step('bmp')['problems'] == []
    assert one(conn, 'SELECT count(*) FROM pub_zdrave.year_total') == 382


def test_sebra_in_euro(conn, step, source):
    for upload, month in ((100, '2025-12'), (101, '2026-08')):
        source.add('sebra', upload, f'{month}.xlsx', (FIX / 'sebra' / f'{month}.xlsx').read_bytes())
    assert step('sebra')['problems'] == []
    total = {month: amount for month, amount in conn.execute("""SELECT to_char(day, 'YYYY-MM'), sum(amount_eur)
                                                              FROM pub_zdrave.sebra GROUP BY 1""")}
    assert total['2026-08'] == Decimal('423111490.73')
    assert abs(total['2025-12'] - Decimal('641988913.11') / Decimal('1.95583')) < 1


def newer_list(book):
    """The next list: in force from 1 January 2027, with one product gone and one new."""
    sheet = book.worksheets[0]
    for row in sheet.iter_rows(max_row=20):
        for cell in row:
            if 'в сила от' in str(cell.value):
                cell.value = str(cell.value).replace('16 декември 2026', '1 януари 2027')
    row = next(r for r in sheet.iter_rows() if str(r[2].value).strip() == 'SALOFALK' and str(r[4].value).strip() == '3000')
    row[2].value = 'SALOFALK NEW'


def test_what_entered_and_left_the_drug_list(conn, step, source):
    source.add('pls', 100, 'PLS 16 12 2026.xlsx', (FIX / 'pls' / '2026-12-16.xlsx').read_bytes())
    source.add('pls', 101, 'PLS 01 01 2027.xlsx', edited(('pls', '2026-12-16.xlsx'), newer_list))
    assert step('pls')['problems'] == []
    assert conn.execute('SELECT effective, previous, products FROM pub_zdrave.pls_file ORDER BY effective').fetchall() == \
        [(dt.date(2026, 12, 16), None, 550), (dt.date(2027, 1, 1), dt.date(2026, 12, 16), 550)]
    assert conn.execute('SELECT change, product FROM pub_zdrave.pls_change ORDER BY change').fetchall() == \
        [('added', 'SALOFALK NEW'), ('removed', 'SALOFALK')]
