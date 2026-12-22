"""The parsers on real answers: an extract of the property register (177 documents of 08.2026, chosen to hold the odd
ones) and two pages of the bailiff sales (addresses and names replaced). No database."""
import datetime as dt
import io
import json

import pytest

from ingest import bcpea, register
from ingest.pipeline import ShapeError

from .conftest import FIX, ROOT

AUGUST = dt.date(2026, 8, 1)
EXTRACT = (FIX / 'register' / '2026-08.json').read_text(encoding='utf-8')
SALE = '10000800000000015553'


def references():
    base = FIX / 'register'
    rows = (ROOT.parent / 'danni' / 'db' / 'ref' / 'municipality.csv').read_text(encoding='utf-8').splitlines()[1:]
    cells = [r.split(',') for r in rows]
    return (register.offices((base / 'offices.json').read_bytes()), register.act_types((base / 'act_types.json').read_bytes()),
            register.Municipalities([(c[0], c[0][:3], c[2]) for c in cells]))


def parse(tmp_path, text=EXTRACT, month=AUGUST):
    path = tmp_path / 'x.json'
    path.write_text(text, encoding='utf-8')
    return register.parse(path, month, *references())


def changed(edit):
    data = json.loads(EXTRACT)
    edit(data['data']['documents'])
    return json.dumps(data, separators=(',', ':'))


def total(rows, prefix):
    return sum(row['n'] for k, row in rows.items() if k.startswith(prefix))


def test_every_document_goes_to_exactly_one_output(tmp_path):
    rows = parse(tmp_path)
    s = rows['stat']
    assert (s['documents'], s['in_month'], s['other_month'], s['no_date']) == (177, 162, 12, 3)
    assert total(rows, 'a|') == 162 == s['in_month']
    assert (s['multi_municipality'], s['unmatched_municipality'], s['identical']) == (4, 0, 2)
    assert total(rows, f'a|{SALE}|') == 43


def test_an_act_is_counted_once_for_the_country_and_once_per_municipality(tmp_path):
    rows = parse(tmp_path)
    # four acts touch two municipalities: the municipalities add up to four more than the country
    assert total(rows, 'm|') == 166
    assert total(rows, 'a|') == 162


def test_places_are_the_municipalities_of_core(tmp_path):
    rows = parse(tmp_path)
    codes = {k.split('|')[1] for k in rows if k.startswith('m|')}
    assert {'DOB28', 'VAR05', 'RSE04', 'SOF46'} <= codes          # Добрич-град, both Бяла, the capital
    assert 'DOB15' not in codes or 'DOB28' in codes
    assert total(rows, 'm|VAR05|') == 2 and total(rows, 'm|RSE04|') == 2


def test_a_property_repeated_inside_an_act_does_not_multiply_it(tmp_path):
    def one(docs):
        docs[:] = [next(d for d in docs if (d['registerDate'] or '').endswith('08.2026') and len(d['properties']) > 2)]
    rows = parse(tmp_path, changed(one))
    assert total(rows, 'a|') == 1 and total(rows, 'm|') == 1


def test_an_act_of_another_month_is_not_counted(tmp_path):
    def shift(docs):
        next(d for d in docs if (d['registerDate'] or '').endswith('08.2026'))['registerDate'] = '31.07.2026'
    s = parse(tmp_path, changed(shift))['stat']
    assert (s['in_month'], s['other_month']) == (161, 13)


@pytest.mark.parametrize('edit', [
    lambda d: d[0].update(extra=1),                                     # a new field
    lambda d: d[0].pop('actType'),                                      # a missing field
    lambda d: d[0].update(worthValue='12'),                             # another type
    lambda d: d[0].update(siteCode='999'),                              # an office not in the nomenclature
    lambda d: d[0].update(actTypeID='1'),                               # an act not in the nomenclature
    lambda d: d[0].update(registerDate='2026-08-01'),                   # another date format
    lambda d: d[0]['properties'][0].update(propertyTypeID='1'),         # a fourth kind of property
    lambda d: d[0]['properties'][0].update(ekatte='1'),
])
def test_an_unknown_shape_stops(tmp_path, edit):
    with pytest.raises(ShapeError):
        parse(tmp_path, changed(edit))


@pytest.mark.parametrize('text', [
    EXTRACT[:len(EXTRACT) // 2],            # cut short
    EXTRACT[:-3],                           # the end is missing
    EXTRACT + 'x',
    '{"success":true}',                     # a ZIP resource: the portal gives no documents
    '<html>502</html>',
    '{"success":true,"data":{"documents":[]}}',
], ids=['cut', 'no-end', 'tail', 'no-data', 'html', 'empty'])
def test_a_broken_or_empty_file_stops(tmp_path, text):
    with pytest.raises(ShapeError):
        parse(tmp_path, text)


def test_a_file_of_another_month_stops(tmp_path):
    with pytest.raises(ShapeError):
        parse(tmp_path, month=dt.date(2026, 7, 1))


def test_reading_in_small_pieces_gives_the_same(monkeypatch):
    whole = list(register.documents(io.StringIO(EXTRACT)))
    monkeypatch.setattr(register, 'CHUNK', 97)
    assert list(register.documents(io.StringIO(EXTRACT))) == whole and len(whole) == 177


def test_months_of_the_resource_names():
    assert register.month_of('Месечен екстракт за 20260201-20260228') == dt.date(2026, 2, 1)
    assert register.month_of('Номенклатура на видовете имоти') is None
    with pytest.raises(ShapeError):
        register.month_of('Месечен екстракт за 20260101-20260331')


def test_held_when_an_extract_loses_most_of_its_documents():
    old = {'stat': {'documents': 100}}
    assert register.hold_when(old, {'stat': {'documents': 59}}) and not register.hold_when(old, {'stat': {'documents': 60}})


# ---------------------------------------------------------------- the sales of the bailiffs

PAGE = (FIX / 'bcpea' / 'page1.html').read_bytes()
LAST = (FIX / 'bcpea' / 'last.html').read_bytes()


def test_a_sales_page():
    items, last = bcpea.parse_page(PAGE)
    assert (len(items), last, len(bcpea.parse_page(LAST)[0])) == (36, 29, 27)
    first = items[0]
    assert (first['kind'], first['area_m2'], first['price'], first['currency']) == ('Други', '1075.00', '140834.25', 'EUR')
    assert (first['settlement'], first['court']) == ('с. Баня', 'Пазарджик')
    assert (first['term_from'], first['term_to']) == ('2026-12-28', '2027-01-28')
    assert first['announce_at'] == '2027-01-29T13:00:00+02:00'
    assert first['published_at'] == '2026-12-22T16:52:00+02:00'


def test_neither_an_address_nor_a_name_is_kept():
    items, _ = bcpea.parse_page(PAGE)
    kept = json.dumps(items, ensure_ascii=False)
    assert 'заличен адрес' not in kept and 'Заличено име' not in kept and 'ул.' not in kept


def test_every_page_is_read_and_counted():
    rows = bcpea.read_all(lambda n: LAST if n == 29 else PAGE)
    assert len(rows) == 63


@pytest.mark.parametrize('page', [
    b'<html>error</html>',
    PAGE.replace('ОКРЪЖЕН СЪД'.encode(), 'РАЙОНЕН СЪД'.encode(), 1),       # the court under another name
    PAGE.replace('Адрес</div>'.encode(), 'Длъжник</div>'.encode(), 1),       # an unknown field, nothing else changed
    PAGE.replace(b'EUR', b'USD', 1),
    PAGE.replace('Начална цена'.encode(), 'Крайна цена'.encode(), 1),
    PAGE.replace('декември'.encode(), 'дек.'.encode()),
], ids=['not-the-list', 'no-court', 'unknown-field', 'currency', 'price-kind', 'month'])
def test_a_changed_sales_page_stops(page):
    with pytest.raises(ShapeError):
        bcpea.parse_page(page)


def test_a_short_page_in_the_middle_stops():
    with pytest.raises(ShapeError):
        bcpea.read_all(lambda n: LAST if n == 5 else PAGE)
    with pytest.raises(ShapeError):
        bcpea.read_all(lambda n: PAGE if n == 1 else b'<div class="item__container"></div>')
