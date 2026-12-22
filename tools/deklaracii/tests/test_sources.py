"""The parsers on real answers of register.cacbg.bg, read on 22.12.2026, with every name of a person, every address and
every seat replaced by an invented one (the structure and the numbers are as published). No database is needed here."""
import ssl
from decimal import Decimal
from pathlib import Path

import pytest

from ingest import config, declaration, http, index, terms
from ingest.pipeline import ShapeError

FIX = Path(__file__).resolve().parent / 'fixtures' / 'register'
PLACES = {declaration.municipality_key(name): (code, name) for code, name in
          [('PDV22', 'Пловдив'), ('PDV13', 'Карлово'), ('SOF46', 'Столична'), ('BGS15', 'Несебър'), ('JAM26', 'Ямбол'),
           ('PDV26', 'Родопи'), ('SFO39', 'Пирдоп')]}
# the invented names of the fixtures: none of them may come out of the parser except the declarant's
INVENTED = 'Примерен'


def read(name):
    return declaration.parse((FIX / f'{name}.xml').read_bytes(), PLACES)


def items(rows, table=None):
    return [r for k, r in rows.items() if k.startswith('r:') and (table is None or r['table_num'] == table)]


# ---------------------------------------------------------------- the list

def test_the_list_gives_one_row_per_declaration_and_per_position_without_one():
    rows = index.parse((FIX / 'list.xml').read_bytes())
    # trimmed to two categories of 2026/list.xml: 11 persons, 17 Declaration elements, one position without any
    assert (len(rows), sum(r['listed'] for r in rows.values()), sum(r['person_first'] for r in rows.values())) == (18, 17, 11)
    bare = [r for r in rows.values() if not r['listed']]
    assert len(bare) == 1 and bare[0]['xml_file'] is None and bare[0]['sent'] is None
    assert {r['category'] for r in rows.values()} == {'Президент и вицепрезидент', 'Народни представители'}


@pytest.mark.parametrize('raw', [b'<!DOCTYPE html><html></html>', b'', b'<root><MainCategory><Category Name="a">',
                                 b'<html><body>405 Not Allowed</body></html>'])
def test_an_error_page_or_a_cut_file_is_not_a_list(raw):
    with pytest.raises(ShapeError):
        index.parse(raw)


def test_an_unknown_element_of_the_list_stops_it():
    raw = (FIX / 'list.xml').read_bytes().replace(b'<Sent>True</Sent>', b'<Sent>True</Sent><Note>x</Note>', 1)
    with pytest.raises(ShapeError):
        index.parse(raw)


def test_a_file_name_that_is_a_path_is_refused():
    text = (FIX / 'list.xml').read_text(encoding='utf-8')
    name = text.split('<xmlFile>')[1].split('</xmlFile>')[0]
    with pytest.raises(ShapeError):
        index.parse(text.replace(name, '../../etc.xml', 1).encode())


# ---------------------------------------------------------------- declarations

def test_the_property_of_a_real_declaration():
    rows = read('full-2026')
    head = rows['head']
    assert (head['form'], head['decl_type'], head['decl_year'], head['decl_date']) == ('PublicPerson', 'annual', 2025, '2026-05-12')
    flat = items(rows, '1')[0]
    assert (flat['kind'], flat['municipality_code'], flat['area'], flat['area_unit'], flat['year_acquired'], flat['share'],
            flat['amount'], flat['currency'], flat['basis'], flat['belongs_to']) == (
        'апартамент', 'PDV22', Decimal('76'), 'кв.м', 1984, '1/2', Decimal('168158'), 'BGN', 'покупко-продажба', 'declarant')
    assert items(rows, '1')[1]['belongs_to'] == 'family'
    field = items(rows, '1.1')[0]
    assert (field['kind'], field['area_unit'], field['basis']) == ('земеделска земя', 'дка', 'наследство')


def test_the_euro_of_the_row_and_the_lev_equivalent_are_kept_apart():
    cash = items(read('full-2026'), '4')[0]
    assert (cash['amount'], cash['currency'], cash['equivalent'], cash['equivalent_currency']) == (
        Decimal('65000'), 'EUR', Decimal('127129'), 'BGN')


def test_the_names_of_a_spouse_and_of_third_persons_and_the_address_never_leave_the_parser():
    for name in ('full-2026', 'shares-2026', 'old-2022', 'agreement-2022', 'comma-2026', 'entry-2026', 'interests-2026',
                 'interests-entry-2026'):
        rows = read(name)
        head = rows.pop('head')
        assert INVENTED in head['declarant']
        written = repr(rows)
        assert INVENTED not in written and 'Примерна' not in written and 'Примерно' not in written, name


def test_a_filled_personal_number_is_not_stored():
    raw = (FIX / 'full-2026.xml').read_text(encoding='utf-8-sig')
    for tag, value in (('EGN', '8001014509'), ('Address', 'ул. Тайна 7'), ('Phone', '0888123456')):
        start = raw.index(f'<{tag}>')
        raw = raw[:start] + f'<{tag}>{value}</{tag}>' + raw[raw.index(f'</{tag}>') + len(tag) + 3:]
    rows = declaration.parse(raw.encode(), PLACES)
    assert not any(v in repr(rows) for v in ('8001014509', 'Тайна', '0888123456'))


def test_a_lender_is_named_only_as_a_legal_entity():
    loan = items(read('shares-2026'), '7')[0]
    assert (loan['party'], loan['party_name'], loan['interest_pct']) == ('company', 'Юробанк България АД', Decimal('4.59'))
    raw = (FIX / 'shares-2026.xml').read_text(encoding='utf-8-sig').replace('Юробанк България АД', 'Иван Петров Иванов')
    loan = items(declaration.parse(raw.encode(), PLACES), '7')[0]
    assert loan['party_name'] is None and 'Иван Петров' not in repr(loan)


def test_shares_in_a_company_and_a_company_without_a_legal_form():
    shares = items(read('shares-2026'), '10')
    assert [(s['company_name'], s['share'], s['belongs_to']) for s in shares] == [
        ('АЛВА СЪРВИСИС ООД', '50%', 'declarant'), ('АЛВА СЪРВИСИС ООД', '50%', 'family')]
    unnamed = items(read('interests-entry-2026'), '15')[0]
    assert unnamed['company_name'] is None and unnamed['party'] == 'unnamed'


def test_declared_false_is_nothing_to_declare_and_stays_apart_from_no_data():
    rows = read('full-2026')
    assert rows['t:2']['declared'] is False and not items(rows, '2')
    assert rows['t:1']['declared'] is True and len(items(rows, '1')) == 9


def test_the_rows_of_a_table_declared_empty_are_not_read():
    raw = (FIX / 'full-2026.xml').read_text(encoding='utf-8-sig')
    raw = raw.replace('Description="Право на собственост и ограничени вещни права" Declared="True"',
                      'Description="Право на собственост и ограничени вещни права" Declared="False"')
    rows = declaration.parse(raw.encode(), PLACES)
    assert rows['t:1']['declared'] is False and not items(rows, '1')


def test_tables_not_filled_for_an_entry_declaration_are_marked():
    rows = read('entry-2026')
    assert rows['t:12']['disabled'] is True and not items(rows, '12')
    assert rows['head']['decl_type'] == 'entry'


def test_an_empty_cell_is_not_zero():
    inherited = items(read('full-2026'), '1')[6]
    assert inherited['amount'] is None and inherited['currency'] is None


@pytest.mark.parametrize('old, new', [
    ('<ExportVersion>C1', '<ExportVersion>C2'),
    ('<ReversalDeclaration>', '<NewField>1</NewField><ReversalDeclaration>'),
    ('Description="Община"', 'Description="Квартал"'),
    ('<Table Num="1" ', '<Table Num="99" '),
])
def test_a_new_shape_stops_the_file(old, new):
    raw = (FIX / 'full-2026.xml').read_text(encoding='utf-8-sig')
    assert old in raw
    with pytest.raises(ShapeError):
        declaration.parse(raw.replace(old, new, 1).encode(), PLACES)


def test_terms_never_guess():
    assert terms.number('160 000.00') == (Decimal('160000.00'), False)
    assert terms.number('158,5') == (Decimal('158.5'), False)
    assert terms.number('около 500') == (None, True)
    assert terms.number('') == (None, False)
    assert terms.category('дарение от Иван Петров', terms.BASIS) == 'дарение'
    assert terms.company('Иван Петров') is None
    assert terms.company('ЕТ "Иван Петров"') == 'ЕТ "Иван Петров"'
    assert terms.company('от 15.02 2022 не съм член на съвета на Централ Газ АД') is None
    assert terms.company('Алфа ООД, управител Иван Петров') is None
    assert terms.eik_in('ЕИК 831641791') == '831641791'   # the ЕИК of the Ministry of Finance
    assert terms.eik_in('ЕИК 831641792') is None and terms.eik_in('8001014509') is None


# ---------------------------------------------------------------- the connection

def test_the_certificate_is_checked_up_to_a_root():
    ctx = http.context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
    # the pinned intermediate only completes the path: it is not a trust anchor of its own
    assert not ctx.verify_flags & getattr(ssl, 'VERIFY_X509_PARTIAL_CHAIN', 0)


def test_another_certificate_in_the_place_of_the_pinned_one_is_refused(tmp_path, monkeypatch):
    text = config.INTERMEDIATE.read_text(encoding='ascii')
    der = bytearray(ssl.PEM_cert_to_DER_cert(text))
    der[-1] ^= 1
    other = tmp_path / 'other.pem'
    other.write_text(ssl.DER_cert_to_PEM_cert(bytes(der)), encoding='ascii')
    monkeypatch.setattr(http, 'INTERMEDIATE', other)
    with pytest.raises(RuntimeError):
        http.context()


class Scripted(http.Client):
    def __init__(self, answers):
        self.answers, self.slept = list(answers), []
        super().__init__(delays=(1, 1, 1), sleep=self.slept.append)

    def _request(self, url):
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_a_405_is_an_error_and_not_an_empty_answer():
    client = Scripted([(405, None, b'')])
    with pytest.raises(http.Refused):
        client.get('https://register.cacbg.bg/2026/list.xml')
    assert client.answers == []   # not asked again


def test_429_waits_as_long_as_it_is_told_and_the_server_errors_are_retried():
    client = Scripted([(429, '90', b''), (503, None, b''), (200, None, b'ok')])
    assert client.get('https://register.cacbg.bg/x') == b'ok'
    assert 90 in client.slept


def test_a_source_that_keeps_failing_stops_the_step():
    client = Scripted([ConnectionResetError()] * 4)
    with pytest.raises(http.Unreachable):
        client.get('https://register.cacbg.bg/x')


def test_never_more_than_one_request_per_second():
    assert config.PAUSE >= 1
