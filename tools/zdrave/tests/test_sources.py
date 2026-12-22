"""The pages with the links, the SEBRA workbooks and the drug list, read from real answers of 22.12.2026. No database."""
import datetime as dt
import io
from collections import Counter
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from ingest import listing, pls, sebra
from ingest.pipeline import ShapeError

FIX = Path(__file__).resolve().parent / 'fixtures'


def read(*parts):
    return FIX.joinpath(*parts).read_bytes()


def edited(path, change):
    """A real workbook with one thing changed."""
    book = openpyxl.load_workbook(io.BytesIO(read(*path)))
    change(book)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_bmp_page_gives_the_payment_files_only():
    links = listing.bmp(read('pages', 'bmp_2026.html'))
    assert Counter(listing.bmp_category(name) for _, _, name in links) == {'care': 11, 'devices': 11, 'drugs': 11}
    assert [n for n, _, _ in links] == sorted(n for n, _, _ in links)
    assert all(url.startswith('https://www.nhif.bg/upload/') and url.isascii() for _, url, _ in links)
    assert len(listing.bmp(read('pages', 'bmp_2015.html'))) == 3


def test_an_unknown_file_or_an_empty_page_stops():
    with pytest.raises(ShapeError, match='непознат файл'):
        listing.bmp_category('Разходи за дентална помощ към 30.11.2026.pdf')
    with pytest.raises(ShapeError, match='нито един'):
        listing.bmp(b'<html>503</html>')
    assert listing.bmp_category('Плащания по чл. 5 ЗБНЗОК за БМП.pdf') is None
    assert listing.bmp_category('лекарствени продукти по т. 7а.pdf') is None


def test_other_pages():
    assert len(listing.sebra(read('pages', 'sebra.html'))) == 170
    assert len(listing.pls(read('pages', 'pls_2026.html'))) == 28
    for page in (listing.sebra, listing.pls):
        with pytest.raises(ShapeError):
            page(b'<html></html>')


def test_sebra_month():
    r = sebra.parse(read('sebra', '2026-08.xlsx'))
    assert (r['month'], r['days'], len(r['rows'])) == ('2026-08', 21, 77)
    assert sum(x['amount'] for x in r['rows'].values()) == Decimal('423111490.73')
    assert {x['currency'] for x in r['rows'].values()} == {'EUR'}
    assert r['notes'] == ['21.08.2026: блоковете по поделения в оригинала не дават сбора на НЗОК']


def test_sebra_with_the_total_above_the_rows_and_in_leva():
    r = sebra.parse(read('sebra', '2025-12.xlsx'))
    assert (r['month'], r['days'], len(r['rows'])) == ('2025-12', 19, 93)
    assert sum(x['amount'] for x in r['rows'].values()) == Decimal('641988913.11')
    assert {x['currency'] for x in r['rows'].values()} == {'BGN'}


def test_sebra_old_xls():
    r = sebra.parse(read('sebra', '2018-04.xls'))
    assert (r['month'], r['days'], len(r['rows'])) == ('2018-04', 19, 73)
    assert sum(x['amount'] for x in r['rows'].values()) == Decimal('361139011.88')


def test_sebra_row_that_does_not_add_up_stops():
    def change(book):
        sheet = book.worksheets[0]
        row = next(r for r in sheet.iter_rows() if str(r[0].value).endswith('xxxx'))
        row[2].value = int(row[2].value) + 1
    with pytest.raises(ShapeError, match='Общо'):
        sebra.parse(edited(('sebra', '2026-08.xlsx'), change))


def test_sebra_unknown_sheet_and_broken_file_stop():
    with pytest.raises(ShapeError, match='непознат лист'):
        sebra.parse(edited(('sebra', '2026-08.xlsx'), lambda b: b.create_sheet('Обобщение').append(['x'])))
    for data in (b'<html>403</html>', read('sebra', '2026-08.xlsx')[:4000]):
        with pytest.raises(ShapeError):
            sebra.parse(data)


def test_drug_list():
    r = pls.parse(read('pls', '2026-12-16.xlsx'))
    assert (r['effective'], len(r['products'])) == (dt.date(2026, 12, 16), 550)
    product = next(p for p in r['products'].values() if p['product'] == 'SALOFALK' and p['strength'] == '3000')
    assert (product['inn'], product['atc'], product['holder']) == ('Mesalazine', 'A07EC02', 'Dr. Falk Pharma GmbH, Германия')


def test_drug_list_with_another_heading_stops():
    def change(book):
        for row in book.worksheets[0].iter_rows(max_row=20):
            if str(row[0].value).strip().startswith('Анатомо'):
                row[1].value = 'Цена'
    with pytest.raises(ShapeError, match='заглавна част'):
        pls.parse(edited(('pls', '2026-12-16.xlsx'), change))


def test_a_cut_drug_list_stops():
    with pytest.raises(ShapeError, match='само'):
        pls.parse(edited(('pls', '2026-12-16.xlsx'), lambda b: b.worksheets[0].delete_rows(100, 1000)))
