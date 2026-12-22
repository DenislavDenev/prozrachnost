"""The parsers on real answers: ЕСО load from the archive of Наблюдател (read 07.10-22.12.2026), the production pages of
ЕСО and the price table of „Булгаргаз“ (read 22.12.2026). Values were compared by hand with the files."""
import datetime as dt
import re
from decimal import Decimal
from pathlib import Path

import pytest

from ingest import archive, eso_gen, eso_load, gas, hours, run
from ingest.pipeline import ShapeError

FIX = Path(__file__).resolve().parent / 'fixtures'


def at(text):
    return dt.datetime.fromisoformat(text + '+00:00')


def load_of(name, read='T02:10:00'):
    return eso_load.parse((FIX / 'eso-load' / f'{name}.json').read_bytes(), at(name + read))


def gen_of(day):
    return (FIX / 'eso-gen' / f'{day:%d.%m.%Y}.html').read_bytes()


def test_the_day_has_23_and_25_hours_when_the_clock_moves():
    assert len(hours.of_day(dt.date(2026, 12, 20))) == 24
    assert len(hours.of_day(dt.date(2026, 3, 29))) == 23
    assert len(hours.of_day(dt.date(2026, 10, 25))) == 25
    assert hours.of_day(dt.date(2026, 12, 20))[0] == at('2026-12-19T22:00:00')


def test_load_of_the_real_file():
    found = load_of('2026-12-22', 'T17:15:00')
    assert sorted(found['actual']) == [dt.date(2026, 12, d) for d in range(12, 22)]
    assert sorted(found['forecast']) == [dt.date(2026, 12, d) for d in range(23, 32)]
    assert found['actual'][dt.date(2026, 12, 12)][:3] == [5525, 5309, 5183]
    assert found['actual'][dt.date(2026, 12, 21)][-1] == 4939
    assert found['forecast'][dt.date(2026, 12, 31)][0] == 4585
    assert found['incomplete'] == []


def test_a_day_of_25_hours_needs_25_values():
    found = load_of('2026-10-24')
    assert len(found['forecast'][dt.date(2026, 10, 25)]) == 25
    # the same 25 values are not a day of 24, and 24 values are not the day of 25
    raw = (FIX / 'eso-load' / '2026-10-24.json').read_bytes().replace(b'25.10.2026', b'24.10.2026')
    again = eso_load.parse(raw, at('2026-10-23T02:10:00'))
    assert dt.date(2026, 10, 24) in again['incomplete'] and dt.date(2026, 10, 24) not in again['forecast']


def test_a_day_with_a_value_missing_waits():
    found = load_of('2026-11-15')
    assert found['incomplete'] == [dt.date(2026, 11, 8)]   # 23 values on a day of 24 hours
    assert dt.date(2026, 11, 8) not in found['actual']


def test_the_midnight_read_is_judged_by_the_date_in_bulgaria():
    # read at 22:01 UTC on 09.11, already 10.11 in Sofia: 09.11 is a passed day there (with 19 values yet, so it
    # waits), while at noon it would be today and not looked at
    raw = (FIX / 'eso-load' / '2026-11-09-2201.json').read_bytes()
    assert eso_load.parse(raw, at('2026-11-09T22:01:00'))['incomplete'] == [dt.date(2026, 11, 9)]
    assert eso_load.parse(raw, at('2026-11-09T12:00:00'))['incomplete'] == []


def test_an_impossible_value_is_marked_and_kept():
    found = load_of('2026-10-07')
    bad = found['actual'][dt.date(2026, 10, 6)]
    assert bad[2] == 255923 and eso_load.suspect(bad[2]) and not eso_load.suspect(bad[0])


@pytest.mark.parametrize('raw', [b'', b'<!DOCTYPE html><title>internal</title>', b'[]', b'{}', b'[{"name": "1"}]',
                                 b'[{"name": "20.12.2026", "lineWidth": 2, "marker": {}, "color": "#fff", "data": ["5"]}]'])
def test_load_of_another_shape_is_refused(raw):
    with pytest.raises(ShapeError):
        eso_load.parse(raw, at('2026-12-22T02:10:00'))


def test_a_new_field_or_a_cut_file_is_refused():
    raw = (FIX / 'eso-load' / '2026-12-22.json').read_bytes()
    with pytest.raises(ShapeError):
        eso_load.parse(raw[:len(raw) // 2], at('2026-12-22T17:15:00'))
    with pytest.raises(ShapeError):
        eso_load.parse(raw.replace(b'"lineWidth": 2', b'"lineWidth": 2, "unit": "GW"', 1), at('2026-12-22T17:15:00'))


def test_production_of_the_real_page():
    found = eso_gen.parse(gen_of(dt.date(2026, 12, 20)), dt.date(2026, 12, 20))
    assert set(found) == set(eso_gen.FUELS.values()) and {len(v) for v in found.values()} == {24}
    assert found['nuclear'][0] == Decimal('2038.33')
    assert found['solar'][12] == Decimal('2687.91')
    assert found['battery'][18] == Decimal('2255.83')


def test_production_on_the_days_the_clock_moves():
    for day, n in ((dt.date(2026, 3, 29), 23), (dt.date(2026, 10, 25), 25)):
        found = eso_gen.parse(gen_of(day), day)
        assert {len(v) for v in found.values()} == {n}


def test_24_values_are_not_a_day_of_25_hours():
    # the real page of 25.10 with the last value of every series cut off; its axis stays whole
    raw, cut = re.subn(rb',[-0-9.]+\], color', b'], color', gen_of(dt.date(2026, 10, 25)))
    assert cut == 10
    with pytest.raises(ShapeError):
        eso_gen.parse(raw, dt.date(2026, 10, 25))


def test_a_value_the_source_broke_is_missing_not_zero():
    found = eso_gen.parse(gen_of(dt.date(2026, 12, 17)), dt.date(2026, 12, 17))
    assert found['solar'][10] is None          # NaN on the page
    assert found['solar'][0] == 0
    battery = eso_gen.parse(gen_of(dt.date(2026, 3, 29)), dt.date(2026, 3, 29))['battery']
    assert battery == [None] * 23


def test_a_negative_value_is_kept():
    raw = gen_of(dt.date(2026, 12, 20)).replace(b'[384.01,', b'[-0.15,')
    assert eso_gen.parse(raw, dt.date(2026, 12, 20))['wind'][0] == Decimal('-0.15')


def test_a_day_without_data_is_not_an_error_of_shape():
    assert eso_gen.parse(gen_of(dt.date(2019, 1, 1)), dt.date(2019, 1, 1)) is None


@pytest.mark.parametrize('old, new', [(b"name: '\xd0\x90\xd0\x95\xd0\xa6'", b"name: '\xd0\x90\xd0\x95\xd0\xa62'"),
                                      (b'[384.01,', b'[alert(1),'), (b'var series', b'var other'),
                                      (b"color: '#45c8ff'}", b"color: '#45c8ff', z: 1}"),
                                      (b'1797717600000,', b'1797714000000,')])
def test_production_of_another_shape_is_refused(old, new):
    raw = gen_of(dt.date(2026, 12, 20))
    assert old in raw
    with pytest.raises(ShapeError):
        eso_gen.parse(raw.replace(old, new), dt.date(2026, 12, 20))


def test_the_page_of_another_day_is_refused():
    with pytest.raises(ShapeError):
        eso_gen.parse(gen_of(dt.date(2026, 12, 20)), dt.date(2026, 12, 21))


def test_a_read_that_lost_numbers_waits():
    old = {'wind|1': {'mw': '5'}, 'wind|2': {'mw': None}}
    assert eso_gen.hold_when(old, {'wind|1': {'mw': '7'}, 'wind|2': {'mw': '1'}}) == 0
    assert eso_gen.hold_when(old, {'wind|1': {'mw': None}, 'wind|2': {'mw': None}}) == 1


def test_gas_prices_of_the_real_page():
    found = gas.parse((FIX / 'gas' / 'regulated-prices.html').read_bytes())
    assert found['2026-11']['eur'] == '58.43' and found['2026-11']['bgn'] is None
    assert found['2026-08']['bgn'] == '77.11'
    assert found['2020-01']['eur'] == '22.52' and found['2020-01']['bgn'] == '44.04'
    assert found['2026-11']['decision'].startswith('Решение на КЕВР №Ц-')
    assert len(found) == 83 and min(found) == '2020-01' and max(found) == '2026-11'


@pytest.mark.parametrize('old, new', [(b'58.43 &#8364;', b'58,43 &#8364;'), (b'<table>', b'<table></table><table>'),
                                      ('Октомври 2026'.encode(), 'Октомври 2025'.encode())])
def test_gas_of_another_shape_is_refused(old, new):
    raw = (FIX / 'gas' / 'regulated-prices.html').read_bytes()
    assert old in raw
    with pytest.raises(ShapeError):
        gas.parse(raw.replace(old, new))


def test_an_old_archive_is_not_read(tmp_path):
    (tmp_path / 'state').mkdir()
    (tmp_path / 'state' / 'urls.json').write_text('{"last_ok": "2026-12-20T02:10:00Z"}', encoding='utf-8')
    with pytest.raises(archive.ArchiveError):
        archive.check_fresh('urls', part='eso_load', now=at('2026-12-22T02:10:00'), root=tmp_path)


def test_without_a_key_entsoe_is_skipped_and_says_why():
    assert 'няма ключ' in run.entsoe_note({})
    assert 'не е написано' in run.entsoe_note({'ENTSOE_TOKEN': 'x'})
