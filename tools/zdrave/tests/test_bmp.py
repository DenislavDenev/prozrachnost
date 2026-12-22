"""The parser on real files of НЗОК (whole files: a trimmed one would not add up). Values checked by hand against the
pages of the PDFs, downloaded on 22.12.2026."""
import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from ingest import bmp
from ingest.pipeline import ShapeError

FIX = Path(__file__).resolve().parent / 'fixtures' / 'bmp'


@pytest.fixture(scope='module')
def parsed():
    cache = {}

    def get(name):
        if name not in cache:
            cache[name] = bmp.parse((FIX / f'{name}.pdf').read_bytes())
        return cache[name]
    return get


def test_hospital_care_in_euro(parsed):
    r = parsed('care_2026-08')
    assert (r['category'], r['form'], r['as_of'], r['currency']) == ('care', 'ytd', dt.date(2026, 8, 31), 'EUR')
    assert r['total'] == {'total': 1517851312, 'month': 191799890, 'count': 382}
    assert len(r['hospitals']) == 382 and len(r['oblasts']) == 28
    assert r['oblasts']['Благоевград'] == {'total': 38686348, 'month': 4791314, 'count': 13}
    h = r['hospitals']['0103211001']
    assert (h['name'], h['oblast'], h['rzok_code'], h['total'], h['month']) == (
        'МБАЛ Благоевград АД', 'Благоевград', '01', 7467607, 922342)
    assert r['hospitals']['2826212007']['total'] == 2625945
    assert r['notes'] == []


def test_yearly_file_in_leva_has_every_month(parsed):
    r = parsed('devices_2016')
    assert (r['category'], r['form'], r['month'], r['currency']) == ('devices', 'months', 12, 'BGN')
    h = r['hospitals']['0103211001']
    assert (h['total'], h['m1'], h['m12']) == (449300, 43260, 0)   # a zero is a zero, not missing
    assert r['total']['m1'] == 7257637


def test_counts_of_the_source_that_differ_are_noted_not_refused(parsed):
    notes = parsed('devices_2016')['notes']
    assert any('Монтана' in n and '4' in n for n in notes)


def test_missing_oblast_rows_are_noted_and_the_total_is_still_checked(parsed):
    r = parsed('drugs_2023-03')
    assert r['category'] == 'drugs' and len(r['oblasts']) == 9 and len(r['hospitals']) == 41
    assert r['total']['total'] == 241994182
    assert any('Бургас' in n for n in r['notes'])


def test_a_number_written_together_with_a_long_name(parsed):
    h = parsed('devices_2020-03')['hospitals']['2431211029']
    assert (h['name'], h['total'], h['month']) == ('МБАЛ- МК Св.Ив.Рилски ЕООД клон гр.Стара Загора', 45285, 16572)


def test_oncology_in_euro(parsed):
    r = parsed('drugs_2026-08')
    assert (r['category'], r['currency'], r['total']['total'], len(r['hospitals'])) == ('drugs', 'EUR', 586456995, 48)


def test_not_a_pdf_and_a_cut_file():
    with pytest.raises(ShapeError):
        bmp.parse(b'<html><body>Error</body></html>')
    with pytest.raises(ShapeError):
        bmp.parse(b'')
    with pytest.raises(ShapeError):
        bmp.parse((FIX / 'drugs_2026-08.pdf').read_bytes()[:30000])


@pytest.mark.parametrize('title,expected', [
    ('Заплатени средства по чл. 5 от ЗБНЗОК за 2021 г. за болнична медицинска помощ (в лева)', None),
    ('Заплатени средства по реда на т. 7а за болнична медицинска помощ (в лева)', None),
    ('Нещо друго', None),
    ('Плащания за медицински изделия, прилагани в болничната медицинска помощ', 'devices'),
    ('Плащания за болнична медицинска помощ по лечебни заведения', 'care'),
])
def test_only_the_three_kinds_of_payments_are_taken(title, expected):
    if expected is None:
        with pytest.raises(ShapeError):
            bmp.category(title)
    else:
        assert bmp.category(title) == expected


def test_the_currency_comes_from_the_title_only():
    assert bmp.currency('към 31.08.2026 година (в евро)') == 'EUR'
    assert bmp.currency('за 2015 година (в лева)') == 'BGN'
    for title in ('към 31.08.2026 година', 'в лева и в евро'):
        with pytest.raises(ShapeError):
            bmp.currency(title)


def test_the_period_and_its_end_of_month():
    assert bmp.period('към 29.02.2020 година') == ('ytd', 2020, 2)
    assert bmp.period('по месеци за 2015 година') == ('months', 2015, None)
    with pytest.raises(ShapeError):
        bmp.period('към 14.02.2020 година')


def result(parsed_file):
    """A copy that a test may break."""
    r = dict(parsed_file)
    for key in ('total', 'oblasts', 'hospitals'):
        r[key] = {k: (dict(v) if isinstance(v, dict) else v) for k, v in r[key].items()}
    return r


def test_amounts_that_do_not_add_up_are_refused(parsed):
    values = ['total', 'month']
    ok = result(parsed('care_2026-08'))
    bmp.verify(ok, values)
    for break_it in (lambda r: r['hospitals']['0103211001'].update(total=Decimal(7467607 + 100)),
                     lambda r: r['oblasts']['Благоевград'].update(month=Decimal(1)),
                     lambda r: r['total'].update(total=Decimal(1517851312 + 1000)),
                     lambda r: r['hospitals'].pop('0103211001')):
        bad = result(parsed('care_2026-08'))
        break_it(bad)
        with pytest.raises(ShapeError):
            bmp.verify(bad, values)


def test_a_row_of_the_region_counted_as_a_hospital_is_refused(parsed):
    bad = result(parsed('care_2026-08'))
    bad['hospitals']['x'] = dict(bad['hospitals']['0103211001'], reg_no='x', total=Decimal(38686348),
                                 month=Decimal(4791314))
    with pytest.raises(ShapeError):
        bmp.verify(bad, ['total', 'month'])


def test_a_yearly_row_is_the_sum_of_its_months(parsed):
    r = result(parsed('devices_2016'))
    r['hospitals']['0103211001']['m1'] += 100
    values = ['total'] + [f'm{n}' for n in range(1, 13)]
    with pytest.raises(ShapeError):
        bmp.verify(r, values)


def test_every_number_in_the_text_must_be_a_row(monkeypatch):
    real = bmp.table_rows

    def lose_a_row(page):
        rows = real(page)
        return [r for r in rows if '0103212016' not in r]
    monkeypatch.setattr(bmp, 'table_rows', lose_a_row)
    with pytest.raises(ShapeError, match='не са прочетени'):
        bmp.parse((FIX / 'drugs_2026-08.pdf').read_bytes())
