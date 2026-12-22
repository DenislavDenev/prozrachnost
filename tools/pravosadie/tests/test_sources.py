"""The parsers on real files (tests/fixtures, byte for byte as the sources serve them). The expected numbers were read
from the same files by eye and, for the totals, checked against the comparative table of the same year."""
from decimal import Decimal
from pathlib import Path

import pytest

from ingest import courts, prb, vss
from ingest.pipeline import ShapeError

VSS = Path(__file__).parent / 'fixtures' / 'vss'
PRB = Path(__file__).parent / 'fixtures' / 'prb'
KNOWN = courts.registry()


def read(name):
    return (VSS / name).read_bytes()


def table(name):
    return vss.parse(read(name), KNOWN)


def test_the_index_takes_the_year_from_the_label_not_from_the_address():
    years = vss.index(read('index.html'))
    assert sorted(years) == list(range(2008, 2026))
    assert all(len(urls) == 34 for urls in years.values())
    assert years[2025][0] == 'https://vss.justice.bg/root/f/upload/50/01.csv'
    assert years[2024][33] == 'https://vss.justice.bg/root/iframes/stat/2024/34.csv'


def test_an_index_that_lost_a_file_is_refused():
    page = read('index.html').replace(b'<a href="https://vss.justice.bg/root/iframes/stat/2012/07.csv">7</a>', b'')
    with pytest.raises(ShapeError, match='2012'):
        vss.index(page)


def test_the_comparative_table():
    kind, name, rows = table('2025_01.csv')
    assert kind == 'summary' and name.startswith('СРАВНИТЕЛЕН')
    assert rows['all|received|2025']['value'] == 544541
    assert rows['all|finished|2023']['value'] == 527613
    assert rows['all|judges|2025']['value'] == 2260
    assert rows['admin|received|2025']['value'] == 43585
    assert rows['all|man_months|2025']['value'] == Decimal('23573.81')
    assert all(r['sum_ok'] for r in rows.values())
    assert vss.summary_differences(rows) == []


def test_a_total_row_that_is_not_the_sum_of_its_groups_is_marked():
    # in the file for 2021 the total row of 2019 still carries the figure of 2018
    rows = table('2021_01.csv')[2]
    assert rows['all|finished|2019']['value'] == 590267 and not rows['all|finished|2019']['sum_ok']
    assert rows['all|finished|2021']['sum_ok']
    assert ('finished', 2019, 590267, 588132) in vss.summary_differences(rows)


def test_the_workload_table():
    kind, _, (rows, total) = table('2025_03.csv')
    assert kind == 'load' and len(rows) == 178
    assert rows['rs|Ихтиман']['received'] == 2209 and rows['rs|Ихтиман']['finished'] == 2189
    assert rows['as|София']['judges'] == 85 and rows['as|София']['load_finished'] == Decimal('5.94')
    assert total['received'] == 544541 and total['finished'] == 544035     # as in the comparative table
    assert vss.load_differences(rows, total) == []


def test_a_workload_total_that_does_not_match_the_courts_is_seen():
    rows, total = table('2025_03.csv')[2]
    rows.pop('rs|Ихтиман')
    assert ('received', 544541, 542332) in vss.load_differences(rows, total)


def test_a_known_misprint_is_corrected_only_in_that_exact_file():
    rows, _ = table('2008_03.csv')[2]
    assert rows['adms|Пловдив']['finished'] == 1989 and rows['os|Пловдив']['finished'] == 7198
    with pytest.raises(ShapeError, match='два пъти'):
        vss.parse(read('2008_03.csv') + b';\r\n', KNOWN)


def test_movement_of_every_court():
    rows = table('2025_10.csv')[2]
    a = rows['all|as|София']
    assert (a['pending_start'], a['received'], a['total'], a['finished'], a['within_3m'], a['pending_end']) == (
        2005, 6164, 8169, 6059, 4001, 2110)
    assert a['consistent'] and a['grp'] == 'appellate'
    assert rows['criminal|as|Варна']['grp'] == 'appellate'


def test_movement_of_the_administrative_courts_adds_the_two_columns_within_three_months():
    rows = table('2025_05.csv')[2]
    a = rows['all|adms|София-град']
    assert a['finished'] == 14219 and a['total'] == 18806 and a['consistent']
    assert a['within_3m'] < a['finished']


def test_old_tables_name_the_court_by_its_town():
    rows = table('2015_04.csv')[2]
    assert rows['admin_first|adms|Велико Търново']['finished'] > 0    # written «В, Търново»
    assert rows['admin_first|adms|София-град']['finished'] == 9324    # written «София-град»


def test_a_truncated_file_is_refused():
    with pytest.raises(ShapeError, match='отрязан'):
        table('2011_14.csv')


@pytest.mark.parametrize('raw, message', [
    (b'<!DOCTYPE html><html>error</html>\n', 'HTML'),
    (b'', 'отрязан'),
    (b'\n', 'твърде кратък'),
    ('Съдилища;ПОКАЗАТЕЛИ;2023 г.\n'.encode('utf-8') * 6, 'UTF-8'),
    (b'a;b;c\n' * 6 + b'"d\n', 'отрязан'),
])
def test_not_a_table(raw, message):
    with pytest.raises(ShapeError, match=message):
        vss.rows(raw)


def test_numbers():
    assert vss.number('507 572') == 507572 and vss.number('22\xa0404,24') == Decimal('22404.24')
    assert vss.number('9,88%') == Decimal('0.0988')
    assert vss.number('') is None and vss.number('0') == 0       # missing is not zero
    with pytest.raises(ShapeError):
        vss.number('5.075')


def test_the_quoted_line_break_stays_one_cell():
    assert any(r[0] == 'ОБЩО СЪДИЛИЩА' for r in vss.rows(read('2025_01.csv')))


def test_an_unknown_indicator_or_court_stops_the_file():
    text = read('2025_01.csv').decode('cp1251')
    with pytest.raises(ShapeError, match='непознат показател'):
        vss.parse(text.replace('Свършени дела;', 'Приключени дела;', 1).encode('cp1251'), KNOWN)
    text = read('2025_03.csv').decode('cp1251')
    with pytest.raises(ShapeError, match='непознат съд'):
        vss.parse(text.replace('РС - Ихтиман', 'РС - Измислен').encode('cp1251'), KNOWN)
    text = read('2025_10.csv').decode('cp1251')
    with pytest.raises(ShapeError, match='непознат съд'):
        vss.parse(text.replace('АС - Бургас', 'АС - Измислен').encode('cp1251'), KNOWN)


def test_a_shifted_column_is_refused():
    text = read('2025_10.csv').decode('cp1251')
    shifted = '\n'.join(line if not line.startswith('АС - ') else line.replace(';', ';0;', 1) for line in text.split('\n'))
    with pytest.raises(ShapeError, match='сборът не излиза|не е число'):
        vss.parse(shifted.encode('cp1251'), KNOWN)


def test_the_court_names():
    assert courts.canonical('Софийски окръжен съд') == courts.canonical('ОС - София') == ('os', 'София-област')
    assert courts.canonical('СРС') == ('rs', 'София')
    assert courts.canonical('Спец, нак, съд') == courts.canonical('Спец. нак. съд') == ('sns', '')
    assert all(code for code in KNOWN.values())


# ---------------------------------------------------------------- the prosecution

def workbook(name):
    return (PRB / f'{name}.xlsx').read_bytes()


def test_the_catalogue():
    reports = prb.catalogue((PRB / 'byToYear.json').read_bytes())
    assert len(reports) == 48 and {r['year'] for r in reports} == set(range(2017, 2025))
    assert {'id': 225, 'report': 3, 'year': 2024} in reports


def test_a_catalogue_that_misses_a_report_is_refused():
    import json
    years = json.loads((PRB / 'byToYear.json').read_bytes())
    years[0]['data'].pop()
    with pytest.raises(ShapeError, match='шестте'):
        prb.catalogue(json.dumps(years).encode())
    with pytest.raises(ShapeError):
        prb.catalogue(b'<html>500</html>')


def test_the_pre_trial_report():
    rows = prb.parse(workbook('2024_225'), 3, 2024)
    assert rows['2024|Прокурорски актове, внесени в съда']['value'] == 27750
    assert rows['2022|Наблюдавани ДП']['value'] == 220243
    starred = rows['2024|предложения за споразумение']       # «11 804 *»
    assert starred['value'] == 11804 and starred['footnote']


def test_the_acts_must_add_up():
    import io

    import openpyxl
    book = openpyxl.load_workbook(io.BytesIO(workbook('2024_225')))
    book.worksheets[0]['D9'] = 1
    out = io.BytesIO()
    book.save(out)
    with pytest.raises(ShapeError, match='видовете актове'):
        prb.parse(out.getvalue(), 3, 2024)


def test_the_chapters_of_the_code():
    rows = prb.parse(workbook('2024_226'), 4, 2024)
    theft = rows['2024|Новообразувани досъдебни производства: Глава пета. Престъпления против собствеността']
    assert theft['value'] == 29114
    assert rows['2024|Прокурорски актове, внесени в съда: Общо']['value'] == 27750   # as in report 3
    assert not any(r['mismatch'] for r in rows.values())


def test_chapters_that_do_not_add_up_stop_the_report():
    import io

    import openpyxl
    book = openpyxl.load_workbook(io.BytesIO(workbook('2024_226')))
    book.worksheets[0]['B6'] = 11
    out = io.BytesIO()
    book.save(out)
    with pytest.raises(ShapeError, match='сборът на главите'):
        prb.parse(out.getvalue(), 4, 2024)


def test_percentages_beside_counts():
    rows = prb.parse(workbook('2017_157'), 6, 2017)
    prison = rows['2015|от тях с наказание: „лишаване от свобода“']
    assert prison['value'] == 6860 and prison['share'] == Decimal('0.327')


def test_a_file_that_is_not_excel_or_is_another_report():
    with pytest.raises(ShapeError, match='не е Excel'):
        prb.parse(b'<html>', 1, 2024)
    with pytest.raises(ShapeError, match='заглавие'):
        prb.parse(workbook('2024_224'), 1, 2024)
    with pytest.raises(ShapeError, match='колони'):
        prb.parse(workbook('2024_223'), 1, 2023)


def test_a_mismatch_of_the_original_is_kept_and_marked_only_for_that_file():
    rows = prb.parse(workbook('2023_219'), 4, 2023)          # persons: chapters 30 369, total row 30 360
    total = rows['2023|Лица по внесените в съда прокурорски актове: Общо']
    assert total['value'] == 30360 and total['mismatch']
    prb.KNOWN_MISMATCH, kept = {}, prb.KNOWN_MISMATCH
    try:
        with pytest.raises(ShapeError, match='сборът на главите'):
            prb.parse(workbook('2023_219'), 4, 2023)
    finally:
        prb.KNOWN_MISMATCH = kept
