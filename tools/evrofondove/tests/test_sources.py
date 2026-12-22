"""The parsers against real answers of ИСУН, read on 22.12.2026 and cut to a few projects (tests/fixtures/isun).
The names, villages and numbers of everyone who is not an organisation with a valid EIK are made up in the fixtures:
no name of a person goes into the repository. totals.xml and criteria.json are whole.

The amounts of BG05SFOP001-5.001-0001 were checked by hand against the source: total 4 098 118,06, paid the same."""
import copy
import io
import json
from decimal import Decimal
from pathlib import Path

import pytest

from ingest import parse, run
from ingest.pipeline import ShapeError

FIX = Path(__file__).resolve().parent / 'fixtures' / 'isun'


def answer(name='programme-1'):
    return json.loads((FIX / f'{name}.json').read_text(encoding='utf-8'))


def read(data):
    body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
    return parse.programme(io.BytesIO(body))


def test_the_real_answer():
    rows = read((FIX / 'programme-1.json').read_bytes())
    assert rows['#'] == {'projects': 9, 'contracts': 43, 'entities': 49}
    first = rows['p:BG05SFOP001-5.001-0001']
    assert (first['total'], first['paid'], first['fund'], first['months']) == ('4098118.06', ['4098118.06'], 'ЕСФ', 44)
    assert (first['start'], first['end'], first['decision'], first['own']) == ('2015-06-01', '2019-01-31', None, None)
    contract = rows['c:BG05SFOP001-5.001-0001(Гд 016)#1']
    assert (contract['project'], contract['signed'], contract['amount']) == ('BG05SFOP001-5.001-0001', '2016-02-15', '3405.97')
    assert parse.sums(rows) == (9, Decimal('7678504.78'), Decimal('7678504.80'))


def test_one_contract_number_for_two_contractors_is_two_rows():
    rows = read(answer())
    same = [rows[k] for k in rows if k.startswith('c:BG05SFOP001-5.001-0001(МС-3)#')]
    assert len(same) == 2 and len({c['entity'] for c in same}) == 2


def test_a_project_without_payments_has_none_not_zero():
    rows = read(answer())
    assert rows['p:BG05SFOP001-2.006-0023']['paid'] == []


def test_people_are_never_named():
    rows = read(answer())
    people = [v for k, v in rows.items() if k.startswith('e:') and v['kind'] == 'person']
    assert people and all(v['name'] is None and v['eik'] is None and v['city'] is None for v in people)
    dumped = json.dumps(rows, ensure_ascii=False)
    assert 'Лице' not in dumped and 'Примерно' not in dumped


@pytest.mark.parametrize('uin,name,kind', [
    ('000695089', 'ОБЩИНА ПЕРНИК', 'eik'),
    ('000695089', 'СТОЛИЧНА ОБЩИНА', 'eik'),
    ('000695089', 'Министерски съвет', 'eik'),
    ('000695089', 'ЕТ Иван Петров', 'eik'),              # a sole trader is a firm under its registered name
    ('000695089', 'Иван Петров Георгиев', 'person'),     # a free professional holds a nine digit BULSTAT
    ('000695089', 'МАРИЯ ИВАНОВА', 'person'),
    ('000695080', 'Нещо ООД', 'other'),                  # wrong check digit
    ('1234567890', 'Нещо ООД', 'other'),                 # ten digits may be an ЕГН
    ('0006963270', 'Нещо ООД', 'other'),                 # ten digits, even when the first nine pass the check
    ('12345678', 'Нещо', 'other'),
    (None, 'Диана', 'person'),
    (None, 'Европейска фондация за обучение', 'other'),
])
def test_who_may_be_named(uin, name, kind):
    row = {'entityId': 'x', 'entityUin': uin, 'entityName': name, 'entityAddress': 'ул. Роза 1', 'entityZipCode': '1000',
           'entityCity': 'гр.София', 'entityMunicipality': 'Столична', 'entityDistrict': 'София-Град'}
    data = parse.entity(row)[1]
    assert data['kind'] == kind
    if kind != 'eik':
        assert data['name'] is None and data['eik'] is None and data['city'] is None
    assert 'Роза' not in json.dumps(data, ensure_ascii=False)


def test_free_text_loses_numbers_and_contacts():
    text = parse.scrub('ЕГН 8001014509, тел. 0888 123 456, +359888123456, ivan@abv.bg, проект BG05SFOP001-5.001-0001, 4098118.06 лв.')
    assert text == 'ЕГН [скрито], тел. [скрито], [скрито], [скрито], проект BG05SFOP001-5.001-0001, 4098118.06 лв.'


def test_a_refusal_of_the_site_is_not_an_empty_programme():
    """F5 answers HTTP 200 with this page."""
    with pytest.raises(ShapeError):
        read(b'<html><head><title>Request Rejected</title></head><body>The requested URL was rejected.</body></html>')
    for body in (b'{}', b'', b'[]'):
        with pytest.raises(ShapeError):
            read(body)


def test_a_cut_answer_and_a_counter_that_does_not_match_stop_the_read():
    body = (FIX / 'programme-1.json').read_bytes()
    for cut in (body[:len(body) // 2], body[:-1]):
        with pytest.raises(ShapeError):
            read(cut)
    for key in ('totalProjects', 'totalContracts', 'totalEntities'):
        data = answer()
        data[key] += 1
        with pytest.raises(ShapeError):
            read(data)
    data = answer()
    data['totalProjects'] = str(data['totalProjects'])          # the source writes counts as text too
    assert read(data)['#']['projects'] == 9


@pytest.mark.parametrize('change', [
    lambda d: d.update(totalPages=1),
    lambda d: d.pop('generatedAt'),
    lambda d: d['projects'][0].update(currency='BGN'),
    lambda d: d['projects'][0].pop('actuallyPaidAmounts'),
    lambda d: d['projects'][0].update(totalValue='4098118.06'),
    lambda d: d['projects'][0].update(totalValue=1.005),
    lambda d: d['contracts'][0].update(amount=None),
    lambda d: d['contracts'][0].update(signatureDate='15.02.2016'),
    lambda d: d['entities'].pop(),                              # a reference to an entity that is not listed
    lambda d: d['projects'].append(copy.deepcopy(d['projects'][0])) or d.update(totalProjects=10),
])
def test_an_unknown_shape_stops_the_read(change):
    data = answer()
    change(data)
    with pytest.raises(ShapeError):
        read(data)


def test_programmes_and_the_totals_of_the_source():
    programmes = parse.criteria((FIX / 'criteria.json').read_bytes())
    assert len(programmes) == 60 and next(p for p in programmes if p['id'] == 1)['name'] == 'Добро управление 2014-2020'
    totals = parse.totals((FIX / 'totals.xml').read_bytes())
    assert totals['ОПДУ'] == (706, Decimal('280102155.61'), Decimal('280149970.40'))
    assert totals['ПТП 2021-2027'] == (83, Decimal('98826597.10'), Decimal('43364994.19'))
    with pytest.raises(ShapeError):
        parse.totals(b'<Container/>')
    with pytest.raises(ShapeError):
        parse.totals(b'<html>Request Rejected')


def test_the_totals_of_the_source_must_agree_or_be_the_pinned_difference():
    rows = read(answer())
    n, total, paid = parse.sums(rows)
    assert run.difference(rows, (n, total, paid)) is None
    assert run.difference(rows, (n, total + 2, paid))
    assert run.difference(rows, (n - 1, total, paid))
    # ИСУН disagrees with itself by a known amount: accepted under exactly that difference, under no other
    known = (1, Decimal('500.00'), Decimal('20.00'))
    source = (n - 1, total - 500, paid - 20)
    assert run.difference(rows, source, known) is None and run.agreement(rows, source, known) == known
    assert run.difference(rows, (n - 1, total - 600, paid - 20), known)
    assert run.difference(rows, (n - 2, total - 500, paid - 20), known)
    # the source repaired itself: taken in with no difference
    assert run.agreement(rows, (n, total, paid), known) == run.SAME


def test_a_contract_without_a_contractor_is_kept_and_an_unknown_one_stops_the_read():
    d = answer()
    d['contracts'][0]['entityId'] = ''
    rows = read(d)
    assert rows['e:'] == {'kind': 'other', 'eik': None, 'name': None, 'city': None, 'municipality': None, 'district': None}
    assert rows['#']['entities'] == len(d['entities']) + 1
    d['contracts'][0]['entityId'] = 'nobody'
    with pytest.raises(ShapeError):
        read(d)
    d = answer()
    d['projects'][0]['projectBeneficiary']['entityId'] = ''
    with pytest.raises(ShapeError):
        read(d)


def test_a_programme_with_missing_projects_is_never_pinned():
    # a pinned difference may say that the API has more than the totals table, never that projects or money are missing
    for projects, total, paid in run.differences().values():
        assert projects >= 0 and total >= 0 and paid >= 0
