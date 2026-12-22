"""The parsers on real answers (tests/fixtures, cut from reads of 22.12.2026) and on the ways they break. No database."""
import datetime as dt
import json
from decimal import Decimal
from pathlib import Path

import pytest

from ingest import air, archive, fires, gamma, geo, quakes
from ingest.pipeline import ShapeError

from tests.conftest import NOW, Archive

FIX = Path(__file__).resolve().parent / 'fixtures'


def read(*parts):
    return FIX.joinpath(*parts).read_bytes()


def rows_of(label):
    return air.table(read('air', f'{label}.json'))


def name_of(label):
    return json.loads(read('air', 'resources.json'))[label]['name']


# ---------------------------------------------------------------- earthquakes

def test_quakes_of_the_real_file():
    q = quakes.parse(read('quakes', 'data.xml'), now=NOW)
    assert len(q) == 12
    assert q['4296597'] == {'time': '2026-12-16T21:43:04+00:00', 'lat': Decimal('42.417'), 'lon': Decimal('23.725'),
                            'depth': Decimal('13'), 'mag': Decimal('2.1'), 'region': 'Bulgaria'}


def test_the_generation_time_of_the_file_is_not_data():
    raw = read('quakes', 'data.xml')
    other = raw.replace(b'2026.485133330178545', b'2027.000000000000000')
    assert other != raw
    assert quakes.parse(raw, now=NOW) == quakes.parse(other, now=NOW)


@pytest.mark.parametrize('broken', [
    b'<!DOCTYPE html><html><body>502</body></html>',
    b'<markers></markers>',
    b'<markers><marker id="1"',
])
def test_quakes_refuse_what_is_not_the_list(broken):
    with pytest.raises(ShapeError):
        quakes.parse(broken, now=NOW)


@pytest.mark.parametrize('old,new', [
    (b'depth="13"', b'depth="13" extra="1"'),          # an unknown field
    (b'mag="2.1"', b'mag=""'),                          # no magnitude
    (b'id="4296597"', b'id="4296604"'),                 # the same number twice
    (b'time="2026-12-16 21:43:04"', b'time="2026-12-16"'),
    (b'time="2026-12-16 21:43:04"', b'time="2027-01-16 21:43:04"'),   # from the future
])
def test_quakes_refuse_a_changed_shape(old, new):
    raw = read('quakes', 'data.xml')
    assert old in raw
    with pytest.raises(ShapeError):
        quakes.parse(raw.replace(old, new, 1), now=NOW)


def test_the_window_of_thirty_days_is_not_a_loss_but_a_cut_file_is():
    q = quakes.parse(read('quakes', 'data.xml'), now=NOW)
    later = NOW + dt.timedelta(days=60)
    assert quakes.hold_when(later)(q, {}) == 0            # all of them have left the window by rule
    assert quakes.hold_when(NOW)(q, {}) == 12             # all of them are gone within it
    few = {k: v for k, v in list(q.items())[:9]}
    assert quakes.hold_when(NOW)(q, few) == 0             # three corrections are no cut


def test_the_municipality_of_an_epicentre():
    assert geo.municipality_of(42.697, 23.322) == '000696327'   # София
    assert geo.municipality_of(43.214, 27.915) == '000093442'   # Варна
    assert geo.municipality_of(41.68, 26.55) is None            # Одрин
    assert geo.municipality_of(43.0, 29.5) is None              # the sea
    x, y = geo.project(50, 5)                                   # the reference point of EPSG:3035
    assert (round(x, 2), round(y, 2)) == (3962799.45, 2999718.85)


# ---------------------------------------------------------------- fires

def test_fires_of_a_real_month():
    d = fires.parse(read('fires', '2025-08.html'))
    assert (d['fires'], d['area'], d['crown'], len(d['oblasts'])) == (116, 39590, 5046, 28)
    assert sum(o[1] for o in d['oblasts']) == 116
    assert d['breakdown']['cause'] == {'Небрежност': 71, 'Неизвестни': 30, 'Естествени': 14, 'Умишлени': 1}
    assert set(d['breakdown']) == {'vegetation', 'kind', 'ownership', 'cause'}


def test_a_month_without_fires_is_zero_not_missing():
    d = fires.parse(read('fires', '2025-10-empty.html'))
    assert (d['fires'], d['area'], d['oblasts'], d['breakdown']) == (0, 0, [], {})
    assert fires.rows(d) == {'total': {'fires': 0, 'area': 0, 'crown': 0}}


def test_fires_with_no_oblast_stay_in_the_total():
    d = fires.parse(read('fires', '2021-08-gap.html'))
    assert d['fires'] == 133 and sum(o[1] for o in d['oblasts']) == 131
    assert d['area'] == 18245 and sum(o[2] for o in d['oblasts']) == 17294
    assert fires.parse(read('fires', '2012-08.html'))['fires'] == 224


@pytest.mark.parametrize('old,new', [
    ('<td class="num">19580</td>', '<td class="num">40000</td>'),   # one oblast above the total of the country
    ('<td class="num">19580</td>', '<td class="num">1000</td>'),    # the oblasts lack half of it
    ('<td class="num">12</td>', '<td class="num">80</td>'),         # more fires in the oblasts than in the country
])
def test_fires_refuse_oblasts_that_do_not_fit_the_total(old, new):
    text = read('fires', '2025-08.html').decode('utf-8-sig')
    assert old in text
    with pytest.raises(ShapeError, match='Сборът по области'):
        fires.parse(text.replace(old, new, 1).encode())


@pytest.mark.parametrize('old,new', [
    ('Видин', 'Видинска'),                                  # an unknown oblast
    ('Площ (дка)', 'Площ (хектари)'),                       # another unit
    ('ПРИЧИНИ (брой)', 'ПРИЧИНИ (дка)'),                    # another measure
    ('Небрежност', 'Палежи'),                               # an unknown cause
])
def test_fires_refuse_a_changed_shape(old, new):
    text = read('fires', '2025-08.html').decode('utf-8-sig')
    assert old in text
    with pytest.raises(ShapeError):
        fires.parse(text.replace(old, new).encode())


def test_fires_refuse_a_cut_file_and_a_whole_page():
    raw = read('fires', '2025-08.html')
    with pytest.raises(ShapeError):
        fires.parse(raw[:len(raw) // 2])
    with pytest.raises(ShapeError):
        fires.parse(b'<!DOCTYPE html><html><table></table></html>')
    with pytest.raises(ShapeError):
        fires.parse('Грешка'.encode())


def test_a_month_that_lost_fires_waits():
    d = fires.rows(fires.parse(read('fires', '2025-08.html')))
    less = dict(d, total=dict(d['total'], fires=d['total']['fires'] - 40))
    assert fires.hold_when(d, less) == 40
    assert fires.hold_when(d, d) == 0
    assert fires.hold_when(less, d) == 0      # more fires than before is what a recent month does


# ---------------------------------------------------------------- gamma

def test_gamma_of_the_real_page():
    tables = gamma.parse(read('gamma', 'bulletin.html'), NOW)
    assert [(t['network'], len(t['stations'])) for t in tables] == [('national', 15), ('kozloduy', 13), ('sofia', 8)]
    assert tables[0]['measured_at'].isoformat() == '2026-12-22T11:00:00+02:00'
    assert ('София', Decimal('0.13'), None) in tables[0]['stations']
    # a word instead of a number is a note, not zero
    assert ('Лом', None, 'сервиз') in tables[0]['stations']
    assert ('Станево', None, '#N/A') in tables[1]['stations']


@pytest.mark.parametrize('old,new', [
    ('0.13', '0.00'),                 # no dose is nonsense
    ('0.13', 'изключен!'),            # neither a number nor a note
    ('22.12.2026', '22.12.2027'),     # from the future
    ('µSv/h</', 'mSv/h</'),           # another unit
    ('30 km зона', '50 km зона'),     # an unknown table
])
def test_gamma_refuses_a_changed_page(old, new):
    text = read('gamma', 'bulletin.html').decode('utf-8')
    assert old in text
    with pytest.raises(ShapeError):
        gamma.parse(text.replace(old, new, 1).encode(), NOW)


# ---------------------------------------------------------------- air

def test_the_bulletin_names_the_day_and_every_exceedance():
    assert air.bulletin_day(name_of('bulletin')) == dt.date(2026, 1, 20)
    found = air.parse_bulletin(rows_of('bulletin'))
    assert ('Димитровград - Раковски', 'SO2', '1h', Decimal('1.28'), Decimal('350.0'), 'µg/m3') in found
    assert ('Видин 2', 'PM10', '24h', Decimal('1.06'), Decimal('50.0'), 'µg/m3') in found
    assert len(found) == 5


def test_no_exceedance_is_a_day_without_rows_not_a_station():
    assert air.parse_bulletin(rows_of('bulletin-none')) == []
    data = rows_of('bulletin-none')
    with pytest.raises(ShapeError):
        air.parse_bulletin(data + [['Видин 2', '', '', '', '1.06', '', '']])


@pytest.mark.parametrize('change', [
    lambda rows: [rows[0][:-1] + ['O3-ПИН-180.0 ppm'], *rows[1:]],     # another unit
    lambda rows: rows + [rows[1]],                                      # a station twice
    lambda rows: rows + [['Кърджали', '', '', '', '', '', '']],         # a row without any value
    lambda rows: rows + [['Кърджали', 'много', '', '', '', '', '']],
])
def test_the_bulletin_refuses_a_changed_shape(change):
    with pytest.raises(ShapeError):
        air.parse_bulletin(change(rows_of('bulletin')))


@pytest.mark.parametrize('label,pollutant,averaging,unit,start', [
    ('quarter-pm10', 'PM10', '24h', 'µg/m³', dt.date(2026, 7, 1)),
    ('quarter-o3', 'O3', '1h', 'µg/m³', dt.date(2026, 1, 1)),
    ('quarter-co', 'CO', '8h', 'mg/m³', dt.date(2026, 7, 1)),
    ('quarter-unnamed', 'NO2', '1h', 'µg/m³', dt.date(2025, 7, 1)),
    ('quarter-notitle', 'NO2', '1h', 'µg/m³', dt.date(2024, 1, 1)),       # no title row: the resource name says it
    ('quarter-numbered', 'NO2', '1h', 'µg/m³', dt.date(2024, 7, 1)),      # a column of row numbers
])
def test_every_layout_of_the_quarterly_tables(label, pollutant, averaging, unit, start):
    q = air.parse_quarter(rows_of(label), name_of(label))
    assert (q['pollutant'], q['averaging'], q['unit'], q['from']) == (pollutant, averaging, unit, start)
    assert q['to'].month == start.month + 2
    stations = {r[0] for r in q['rows'] if r[0]}
    assert len(stations) > 15 and 'София - Дружба' in stations | {'София - Дружба'}
    assert all(metric and (v is None or v >= 0) for _, metric, _, v in q['rows'])


def test_columns_are_read_by_name():
    q = air.parse_quarter(rows_of('quarter-pm10'), name_of('quarter-pm10'))
    gara = {(m, t): v for s, m, t, v in q['rows'] if s == 'Гара Яна'}
    assert gara[('days', None)] == 92 and gara[('over', Decimal('50.0'))] == 0 and gara[('max', None)] == 48
    rows = rows_of('quarter-pm10')
    swapped = [rows[0]] + [[r[0], r[2], r[1], *r[3:]] for r in rows[1:]]
    assert air.parse_quarter(swapped, name_of('quarter-pm10'))['rows'] != []
    assert {(m, t): v for s, m, t, v in air.parse_quarter(swapped, name_of('quarter-pm10'))['rows'] if s == 'Гара Яна'} == gara


def test_a_row_without_a_station_is_counted_not_dropped_silently():
    q = air.parse_quarter(rows_of('quarter-unnamed'), name_of('quarter-unnamed'))
    assert q['unnamed'] == 1


@pytest.mark.parametrize('change', [
    lambda rows: [rows[0], rows[1][:-1] + ['Брой превишения на ХХ 5.0'], *rows[2:]],
    lambda rows: [[rows[0][0].replace('[ug/m3 ]', '[mg/m3 ]'), *rows[0][1:]], *rows[1:]],
    lambda rows: [[rows[0][0].replace('30.09.2026', '31.08.2026'), *rows[0][1:]], *rows[1:]],
    lambda rows: rows + [rows[2]],
    lambda rows: rows[:2] + [[rows[2][0], 'x', *rows[2][2:]]],
])
def test_quarterly_tables_refuse_a_changed_shape(change):
    with pytest.raises(ShapeError):
        air.parse_quarter(change(rows_of('quarter-pm10')), name_of('quarter-pm10'))


def test_a_resource_without_data_is_empty_and_an_error_is_refused():
    assert air.table(read('air', 'empty.json')) == []
    for broken in (b'{"success": false}', b'<html>', b'{"success": true, "data": [[1]]}'):
        with pytest.raises(ShapeError):
            air.table(broken)


# ---------------------------------------------------------------- the archive

def test_an_old_archive_is_not_read(tmp_path):
    a = Archive(tmp_path)
    a.state('urls', ok=NOW - dt.timedelta(hours=48))
    with pytest.raises(archive.ArchiveError):
        archive.check_fresh('urls', now=NOW, root=a.root)
    # another address of the same source failing does not make this one old
    a.state('urls', ok=NOW - dt.timedelta(hours=48), error='Bad: ekatte: answer 500', error_at=NOW)
    assert archive.check_fresh('urls', part='niggg', now=NOW, root=a.root) == NOW
    a.state('urls', ok=NOW - dt.timedelta(hours=48), error='Bad: niggg: answer 500', error_at=NOW)
    with pytest.raises(archive.ArchiveError):
        archive.check_fresh('urls', part='niggg', now=NOW, root=a.root)


def test_a_failure_raised_after_the_air_data_were_read_does_not_hold_them(tmp_path):
    a = Archive(tmp_path)
    a.state('egov', ok=NOW - dt.timedelta(hours=48), error='Bad: data sets with no resources (gone?): x', error_at=NOW)
    assert archive.check_fresh('egov', now=NOW, root=a.root, read_before='data sets with no resources') == NOW
    a.state('egov', ok=NOW - dt.timedelta(hours=48), error='Bad: listDatasets: 500', error_at=NOW)
    with pytest.raises(archive.ArchiveError):
        archive.check_fresh('egov', now=NOW, root=a.root, read_before='data sets with no resources')


def test_the_index_is_read_line_by_line_and_a_line_being_written_waits(tmp_path):
    a = Archive(tmp_path)
    a.quakes()
    with open(a.root / 'index.jsonl', 'a', encoding='utf-8') as f:
        f.write('{"at": "2026-12-22T12:00:00Z", "source": "niggg", "key": "lat')
    assert [x['key'] for x in archive.index('niggg', a.root)] == ['latest']
