"""The parsers against real files of the sources. The expected numbers were read by eye from the same files."""
import io
import json
import ssl
from decimal import Decimal

import openpyxl
import pytest

from ingest import az, azsite, http, noi, places, wages
from ingest.pipeline import ShapeError

from tests.conftest import FIX, az_file


def edited(name, change):
    """The real workbook with one thing changed."""
    wb = openpyxl.load_workbook(io.BytesIO(az_file(name)))
    change(wb.worksheets[0])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def row_of(ws, name):
    return next(r for r in ws.iter_rows() if str(r[0].value or '').strip() == name)


# ---------------------------------------------------------------- АЗ

def test_the_pdf_of_july_2026():
    rows = az.parse(az_file('2026-07-ei1.pdf'), 'pdf', 2026, 7)
    assert len(rows) == 29 and set(rows) == {'country', *places.OBLASTS}
    country = rows['country']
    assert [country[f] for f in az.FIELDS] == [154051, 6387, 9517, 19993, 37945, 8759, Decimal('5.43'), Decimal('0.22')]
    assert rows['Благоевград']['registered'] == 11864 and rows['Благоевград']['rate'] == Decimal('9.62')
    # „- 52" in the file: the minus is a sign, not a dash
    assert rows['Добрич']['delta'] == -52 and rows['Добрич']['rate_delta'] == Decimal('-0.08')
    assert rows['Велико Търново']['registered'] == 5006 and rows['София (столица)']['vacancies'] == 1525


def test_the_original_of_july_2026_does_not_add_up_in_one_column_and_says_so(monkeypatch):
    raw = az_file('2026-07-ei1.pdf')
    rows = az.parse(raw, 'pdf', 2026, 7)
    assert rows['country']['mismatch'] == 'vacancies' and rows['Варна']['mismatch'] == ''
    assert sum(rows[o]['vacancies'] for o in places.OBLASTS) == 8956 != rows['country']['vacancies']
    monkeypatch.setattr(az, 'KNOWN', {})   # without the record of that file the difference refuses it
    with pytest.raises(ShapeError, match='vacancies'):
        az.parse(raw, 'pdf', 2026, 7)


@pytest.mark.parametrize('name, year, month, registered, rate, dobrich', [
    ('2026-10-ei1.xlsx', 2026, 10, 158751, '5.60', 3181),
    ('2019-01-ei1.xlsx', 2019, 1, 209308, '6.38', 5536),   # one column more: unemployed per vacancy
])
def test_the_workbooks(name, year, month, registered, rate, dobrich):
    rows = az.parse(az_file(name), 'xlsx', year, month)
    assert len(rows) == 29 and rows['country']['mismatch'] == ''
    assert rows['country']['registered'] == registered and rows['country']['rate'] == Decimal(rate)
    assert rows['Добрич']['registered'] == dobrich
    assert rows['country']['vacancies'] == sum(rows[o]['vacancies'] for o in places.OBLASTS)


def test_the_columns_of_2019_are_found_by_their_headers():
    rows = az.parse(az_file('2019-01-ei1.xlsx'), 'xlsx', 2019, 1)
    assert rows['country']['vacancies'] == 17061 and rows['country']['rate_delta'] == Decimal('0.28')


def test_the_month_of_the_file_must_be_the_month_asked_for():
    with pytest.raises(ShapeError, match='октомври'):
        az.parse(az_file('2026-10-ei1.xlsx'), 'xlsx', 2026, 9)


@pytest.mark.parametrize('change, message', [
    (lambda ws: setattr(ws['D5'], 'value', 'Нещо ново'), 'непозната колона'),
    (lambda ws: setattr(row_of(ws, 'Добрич')[2], 'value', 469 * -1), 'delta'),     # a lost sign shows in the sum
    (lambda ws: setattr(row_of(ws, 'Добрич')[1], 'value', None), 'не е число'),    # empty is not zero
    (lambda ws: setattr(row_of(ws, 'Ямбол')[0], 'value', 'Марс'), 'непозната област'),
    (lambda ws: ws.delete_rows(row_of(ws, 'Ямбол')[0].row), 'не са 28'),
    (lambda ws: setattr(row_of(ws, 'Варна')[1], 'value', 7514), 'сборът по области'),
])
def test_a_changed_file_is_refused(change, message):
    with pytest.raises(ShapeError, match=message):
        az.parse(edited('2026-10-ei1.xlsx', change), 'xlsx', 2026, 10)


@pytest.mark.parametrize('raw, ext', [(b'', 'xlsx'), (b'<html>403</html>', 'xlsx'), (b'<html></html>', 'pdf'),
                                      (az_file('2026-10-ei1.xlsx')[:4000], 'xlsx'), (b'x', 'docx')])
def test_what_is_not_the_table_is_refused(raw, ext):
    with pytest.raises(ShapeError):
        az.parse(raw, ext, 2026, 10)


def test_the_pages_that_lead_to_the_files():
    months = azsite.months((FIX / 'az' / 'list.html').read_bytes())
    assert len(months) == 226 and min(months) == (2008, 1) and max(months) == (2026, 10)
    url, ext = azsite.appendix((FIX / 'az' / 'month.html').read_bytes(), months[2026, 10])
    assert ext == 'xlsx' and url == 'https://www.az.government.bg/web/files/StatsFile/500/2446/prilojenie-ei1.xlsx'
    with pytest.raises(ShapeError):
        azsite.appendix(b'<html></html>', months[2026, 10])
    with pytest.raises(ShapeError):
        azsite.months(b'<html></html>')


def test_robots_of_the_agency_disallow_the_files_but_not_the_pages():
    robots = (FIX / 'az' / 'robots.txt').read_bytes()
    file = 'https://www.az.government.bg/web/files/StatsFile/500/2446/prilojenie-ei1.xlsx'
    assert not http.allowed(robots, file, override=False)
    assert http.allowed(robots, file, override=True)
    assert http.allowed(robots, 'https://www.az.government.bg/bg/stats/view/2/500/', override=False)


def test_the_weak_key_is_accepted_without_giving_up_the_certificate():
    for host in (*http.WEAK_DH_HOSTS, 'www.nsi.bg'):
        context = http.tls(host)
        assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname


# ---------------------------------------------------------------- НОИ

def noi_rows(key, change=None):
    raw = (FIX / 'noi' / f'{key}.json').read_bytes()
    if change:
        answer = json.loads(raw)
        change(answer['data'])
        raw = json.dumps(answer, ensure_ascii=False).encode()
    return noi.parse(raw, key)


def test_pensions_of_the_real_answer():
    rows = noi_rows('pensions')
    assert len(rows) == 30 * 16
    assert rows['0/2025']['value'] == 2068549 and rows['1/2010']['value'] == 91438
    assert rows['28/2025']['oblast'] == 'Ямбол' and rows['21/2025']['oblast'] == 'София (столица)'
    assert rows['29/2025']['value'] == 27724 and rows['29/2025']['oblast'] is None


def test_every_set_adds_up_and_only_two_known_years_leave_the_foreigners_out():
    for key in noi.DATASETS:
        rows = noi_rows(key)
        marked = [r['year'] for r in rows.values() if r['excludes_foreign']]
        assert marked == ([2023, 2025] if key == 'unemployment' else []), key
    rows = noi_rows('unemployment')
    assert rows['0/2025']['value'] == 61366 and rows['30/2025']['value'] == 284
    assert rows['30/2010']['value'] is None   # an empty cell is no data, not zero


@pytest.mark.parametrize('key, change, message', [
    ('pensions', lambda t: t[2].__setitem__(1, '1'), 'сборът'),
    ('pensions', lambda t: t.pop(5), 'не са 28'),
    ('pensions', lambda t: t[0].__setitem__(1, '2009'), 'години'),
    ('pensions', lambda t: t[2].__setitem__(3, '91 438'), 'не е брой'),
    ('pensions', lambda t: t.append(['Други'] + ['0'] * 16), 'непознат ред'),
    ('unemployment', lambda t: t[1].__setitem__(1, '1'), 'сборът'),     # another year gets no excuse
])
def test_a_changed_answer_of_noi_is_refused(key, change, message):
    with pytest.raises(ShapeError, match=message):
        noi_rows(key, change)


# ---------------------------------------------------------------- НСИ

def test_wages_of_the_real_workbook():
    rows = wages.parse((FIX / 'nsi' / 'Labour_2.2.2_EUR.xlsx').read_bytes())
    assert len(rows) == 34 * 6
    assert rows['oblast/Видин/2020']['wage'] == 5754 and rows['oblast/София (столица)/2025']['wage'] == 22042
    assert rows['oblast/София област/2025']['wage'] == 14511
    assert rows['region/Югозападен район/2025'] == {'level': 'region', 'name': 'Югозападен район', 'nuts': 'BG41',
                                                    'oblast': None, 'year': 2025, 'wage': 20012}
    assert rows['oblast/Благоевград/2025']['nuts'] == 'BG41'


def test_a_wage_table_in_leva_or_with_a_row_missing_is_refused():
    raw = (FIX / 'nsi' / 'Labour_2.2.2_EUR.xlsx').read_bytes()
    for change in (lambda ws: [setattr(c, 'value', '(левове)') for r in ws.iter_rows() for c in r
                               if str(c.value or '').strip() == '(евро)'],
                   lambda ws: ws.delete_rows(row_of(ws, '-Видин').__getitem__(0).row)):
        wb = openpyxl.load_workbook(io.BytesIO(raw))
        change(wb.worksheets[0])
        out = io.BytesIO()
        wb.save(out)
        with pytest.raises(ShapeError):
            wages.parse(out.getvalue())
