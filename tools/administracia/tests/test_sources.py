"""The parsers against shortened real answers (read 22.12.2026). In the fixtures of the platform every request and
answer text is replaced by the marker ТЕКСТ-КОЙТО-НЕ-СЕ-ПАЗИ, so a test can see that nothing of it survives."""
import datetime as dt
import json
from pathlib import Path

import pytest

from ingest import iisda, ombudsman, pitay
from ingest.pipeline import ShapeError

FIX = Path(__file__).parent / 'fixtures'
MARK = 'ТЕКСТ-КОЙТО-НЕ-СЕ-ПАЗИ'


def read(name):
    return (FIX / name).read_bytes()


def app(name):
    x = pitay.extract_application(read(f'pitay/app_{name}.html'))
    return x, pitay.parse_application(x)


# ---------------------------------------------------------------- one application

def test_a_refused_application_gives_its_metadata():
    _, row = app('refused')   # checked by eye at https://pitay.government.bg/application/20023/view
    assert row == {'reg_no': '1781090046-10.06.2026', 'institution': 'Комисия за отнемане на незаконно придобитото имущество',
                   'eik': None, 'kind': 'person', 'status': 'refused', 'submitted': '2026-06-10', 'deadline': '2026-06-24',
                   'decided': '2026-06-24', 'reason': 'secret', 'extended': False, 'documents': 1}


@pytest.mark.parametrize('name', ['approved', 'extended', 'forwarded', 'no_decision', 'not_considered', 'partial',
                                  'received_legal', 'refused'])
def test_nothing_of_the_request_or_answer_text_survives(name):
    assert MARK.encode() in read(f'pitay/app_{name}.html')
    x, row = app(name)
    assert MARK not in pitay.raw(x).decode() and MARK not in json.dumps(row, ensure_ascii=False)


def test_an_extended_deadline_is_the_one_the_platform_gives():
    x, row = app('extended')
    assert row['extended'] is True and row['decided'] is None
    assert row['submitted'] == '2026-12-19' and row['deadline'] == '2027-01-14'   # not filed day + 14


def test_an_application_without_a_deadline_has_none():
    _, row = app('approved')
    assert row['deadline'] is None and row['decided'] == '2026-12-22' and row['status'] == 'approved'


def test_the_first_final_decision_counts():
    _, row = app('not_considered')   # partly approved on 02.12 and left without consideration minutes later
    assert row['status'] == 'not_considered' and row['decided'] == '2026-12-02'


def test_the_institution_and_its_eik():
    _, row = app('received_legal')
    assert row['institution'] == '"ДЕНТАЛЕН ЦЕНТЪР II - СОФИЯ" ЕООД' and row['eik'] == '000693113'
    assert row['kind'] == 'legal' and row['status'] == 'received'


@pytest.mark.parametrize('old,new', [
    ('| Неодобрено |', '| Отхвърлено |'),                      # a status the platform did not have
    ('Физическо лице</a>', 'Иван Петров Иванов</a>'),          # the applicant named: refused, and not quoted
    ('<strong>Срок:</strong>', '<strong>Краен срок:</strong>'),
    ('<strong>Дата на подаване:</strong> 10.06.2026', '<strong>Дата на подаване:</strong> 10/06/2026'),
    ('Крайно решение (Неодобрено', 'Крайно решение (Отказано'),
    ('id="history"', 'id="timeline"'),
])
def test_an_unknown_shape_stops_the_page(old, new):
    page = read('pitay/app_refused.html').decode()
    assert old in page
    with pytest.raises(ShapeError) as e:
        pitay.extract_application(page.replace(old, new).encode())
    assert MARK not in str(e.value) and 'Иван' not in str(e.value)


@pytest.mark.parametrize('data', [b'', b'<html><body>502 Bad Gateway</body></html>', None])
def test_not_an_application_page(data):
    data = read('pitay/app_refused.html')[:600] if data is None else data
    with pytest.raises(ShapeError):
        pitay.extract_application(data)


# ---------------------------------------------------------------- list, counters, statistics, feed

def test_the_list_gives_the_total_and_rows_without_text():
    x = pitay.extract_list(read('pitay/list.html'))
    assert x['total'] == 22905 and sum(x['legend'].values()) == 22905 and x['legend']['8'] == 4510
    rows = pitay.parse_list(x)
    assert len(rows) == 3 and MARK not in pitay.raw(x).decode()
    assert rows[23770] == {'institution': 'Министерство на финансите', 'eik': None, 'kind': 'person', 'status': 'awaiting',
                           'submitted': '2026-12-22'}


def test_a_row_of_the_list_that_changed_shape_stops():
    page = read('pitay/list.html').decode().replace('fa-building', 'fa-home')
    with pytest.raises(ShapeError):
        pitay.extract_list(page.encode())


def test_the_counters():
    assert pitay.parse_home(read('pitay/home.html')) == {'filed': 22905, 'users': 10132, 'subjects': 594, 'overdue': 4510}
    with pytest.raises(ShapeError):
        pitay.parse_home(read('pitay/home.html').replace('Задължени субекти'.encode(), 'Органи'.encode()))


def stats(name, by_kind):
    return pitay.parse_stats(pitay.extract_stats(read(f'pitay/stats_{name}.html')), by_kind)


def test_the_two_statistics_agree():
    by_kind, by_institution = stats('kind', True), stats('institution', False)
    pitay.check_stats(by_kind, by_institution)
    assert sum(by_kind.values()) == sum(by_institution.values()) == 2003
    key = next(k for k, v in by_kind.items() if v)
    by_kind[key] += 1
    with pytest.raises(ShapeError):
        pitay.check_stats(by_kind, by_institution)


def test_a_status_missing_from_the_statistics_stops():
    x = pitay.extract_stats(read('pitay/stats_kind.html'))
    x['datasets'] = x['datasets'][1:]
    with pytest.raises(ShapeError):
        pitay.parse_stats(x, True)


def test_the_feed_gives_ids_only():
    x = pitay.extract_feed(read('pitay/feed.xml'))
    assert x == {'ids': [6633, 12267, 12336, 23003]} and MARK.encode() in read('pitay/feed.xml')
    with pytest.raises(ShapeError):
        pitay.extract_feed(b'<html></html>')


# ---------------------------------------------------------------- the administrative register

def test_a_category_counts_its_structures():
    total, items = iisda.parse_category(read('iisda/category_district.html'))
    assert total == len(items) == 28 and items[0][0] == 'Областна администрация - Благоевград'
    total, items = iisda.parse_category(read('iisda/category_executive.html'))
    assert (total, len(items)) == (32, 30)
    assert len(iisda.parse_page(read('iisda/page2_executive.xml'))) == 2
    total, items = iisda.parse_category(read('iisda/category_councils.html'))
    assert total == 68 and any(path is None for _, path in items)   # listed without a chart


def test_the_staff_of_a_structure_without_addresses():
    info = iisda.parse_info(read('iisda/info_municipality.xml'))   # Банско, checked in the register
    assert info == {'name': 'Общинска администрация - Банско', 'eik': '000024663', 'district': 'Благоевград',
                    'municipality': 'Банско', 'staff_total': '123.00', 'staff_civil': '20.00', 'staff_labour': '103.00',
                    'vacant_total': '6.00', 'vacant_civil': '1.00', 'vacant_labour': '5.00'}
    assert iisda.parse_info(read('iisda/info_agency.xml'))['vacant_total'] == '62.50'
    assert iisda.parse_info(read('iisda/info_ministry.xml'))['staff_total'] == '1368.00'
    assert iisda.chart_root(read('iisda/chart_cm.html'))[0] == 1


def test_a_missing_staff_section_is_no_data_not_zero():
    text = read('iisda/info_municipality.xml').decode()
    info = iisda.parse_info((text[:text.index('<h2 class="show-additional-info')] + ']]></cmd></xjx>').encode())
    assert info['staff_total'] is None and info['vacant_total'] is None


@pytest.mark.parametrize('old,new', [('Общо: 123.00', 'Всичко: 123.00'), ('Общо: 123.00', 'Общо: много'),
                                     ('</xjx>', '')])
def test_a_changed_info_box_stops(old, new):
    text = read('iisda/info_municipality.xml').decode()
    assert old in text
    with pytest.raises(ShapeError):
        iisda.parse_info(text.replace(old, new, 1).encode())


# ---------------------------------------------------------------- the Ombudsman

def register(name, start=dt.date(2005, 1, 1), end=dt.date(2026, 12, 31)):
    return ombudsman.parse(read(f'ombudsman/{name}.html'), start, end)[0]


def test_the_register_of_complaints():
    rows = register('latest')
    assert len(rows) == 12
    assert rows[0] == [17943, '2026-12-22', 'person', 'Липсва нарушител', 'не е посочен',
                       'Социални права - социално осигуряване и обезщетения', 'Пенсии', 'проверка']
    assert len(register('weekend')) == 17 and len(register('full')) == ombudsman.CAP


def test_a_search_that_was_not_applied_is_refused():
    with pytest.raises(ShapeError):
        register('latest', dt.date(2026, 1, 1), dt.date(2026, 1, 31))


@pytest.mark.parametrize('old,new', [('<td>физическо лице</td>', '<td>Петър Петров</td>'),
                                     ('<td>Пенсии</td>', '<td>свободен текст</td>'),
                                     ('<th>Засегнати права</th>', '<th>Права</th>')])
def test_a_value_the_form_does_not_offer_stops(old, new):
    page = read('ombudsman/latest.html').decode()
    assert old in page
    with pytest.raises(ShapeError):
        ombudsman.parse(page.replace(old, new, 1).encode(), dt.date(2005, 1, 1), dt.date(2026, 12, 31))


def test_a_full_answer_is_split_until_it_is_not():
    """The register shows at most 150 rows: a window that fills it must be halved, or rows would be lost."""
    full = read('ombudsman/full.html')
    asked = []

    def get(url):
        asked.append(url)
        # the whole month is full; each half answers with the two days it has
        if 'docDateOt=01.12.2026' in url and 'docDateDo=31.12.2026' in url:
            return full
        return read('ombudsman/latest.html') if 'docDateDo=31.12.2026' in url else empty
    page = read('ombudsman/latest.html').decode()
    empty = (page[:page.index('<tbody>')] + '<tbody>\n</tbody></table>\n</body>\n</html>\n').encode()
    problems = []
    found = ombudsman.search(get, dt.date(2026, 12, 1), dt.date(2026, 12, 31), problems)
    assert len(asked) == 3 and len(found) == 12 and problems == []


def test_the_same_number_on_two_days_stays_two_rows():
    rows = ombudsman.month_rows([[1, '2026-01-02', 'person', None, None, None, None, None],
                                 [1, '2026-01-03', 'person', None, None, None, None, None],
                                 [1, '2026-01-03', 'person', None, None, None, None, None]])
    assert sorted(rows) == ['2026-01-02/1', '2026-01-03/1']
