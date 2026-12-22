"""The parser against rows of the real exports of ЦИК (trimmed). The expected values are read by hand from the
lines of the files: results.cik.bg/pe202604/opendata, ns2023, ns2022, pvr202610/tur1/opendata, read on 22.12.2026."""
import pytest

from ingest import cik
from ingest.pipeline import ShapeError

from .exports import export

SECTION = '010100001'
FOLDER = 'Актуализирана база данни'


def parsed(election, **kw):
    return cik.parse(cik.read_zip(export(election, **kw), FOLDER))


def test_protocol_columns_come_from_the_readme():
    data = parsed('pe202604')
    assert len(data['sections']) == len(data['protocols']) == len(data['votes']) == 4
    p = data['protocols'][SECTION]
    # 26;010100001;1;|...;;;500;629;19;406;322;1;177;4;2;171;229;3;226
    assert (p['voters_list'], p['added'], p['voted']) == (629, 19, 406)
    assert (p['invalid_paper'], p['none_paper'], p['valid_paper']) == (4, 2, 171)
    assert (p['none_machine'], p['valid_machine']) == (3, 226)
    assert data['votes'][SECTION]['21'] == [201, 78, 123]
    assert data['sections'][SECTION]['ekatte'] == '02676'
    assert data['sections'][SECTION]['place'] == 'гр.Банско'
    assert data['sections'][SECTION]['machines'] == 1


def test_abroad_sections_have_no_place_code():
    s = parsed('pe202604')['sections']['321360492']
    assert s['abroad'] and s['ekatte'] is None and s['place'] == 'Япония, Токио'
    assert not parsed('pe202604')['sections'][SECTION]['abroad']


def test_a_semicolon_in_an_address_does_not_shift_the_columns():
    s = parsed('pe202604')['sections']['234602094']
    assert s['address'].endswith('№ 79') and s['ekatte'] == '68134' and s['mobile'] is False


def test_the_folder_of_the_export_is_read_as_cyrillic():
    assert cik.read_zip(export('pe202604'), FOLDER)
    # the same name bytes read as another code page would not be found
    with pytest.raises(ShapeError):
        cik.read_zip(export('pe202604', encoding='cp1251'), FOLDER)


def test_parties_candidates_and_preferences():
    data = parsed('pe202604')
    assert cik.party_name(data, '1', '21') == 'ПРОГРЕСИВНА БЪЛГАРИЯ'
    assert data['candidates']['1', '1', '101'] == 'Драгомир Стефанов Петров'
    assert ('1', '1', '101') in data['preferences'] and not any(c == 'Без' for _, _, c in data['preferences'])


def test_the_older_layout_splits_paper_and_machine_by_the_form():
    data = parsed('ns2022')
    # votes.txt: 32;010100001;1;1;2;2;0;...;9;72;...  and the machine-only protocol of form 25
    assert data['votes'][SECTION]['9'] == [72, 0, 72]
    p = data['protocols'][SECTION]
    assert (p['voters_list'], p['voted'], p['none_machine'], p['valid_machine']) == (610, 305, 20, 285)
    assert sum(v[0] for v in data['votes'][SECTION].values()) == p['valid_machine']


def test_presidential_votes_with_a_column_per_machine():
    data = parsed('pvr202610_1')
    assert data['votes'][SECTION]['4'] == [78, 0, 78]
    assert data['votes']['010100018']['11'] == [1, 1, 0]
    assert cik.party_name(data, '1', '25').startswith('ИК за Илияна Йотова')


def test_a_row_that_does_not_add_up_is_kept_and_marked():
    data = parsed('ns2023')
    assert data['mismatched'] == {'010300100'}
    assert data['votes']['010300100']['12'] == [37, 10, 25]


def test_many_rows_that_do_not_add_up_stop_the_parse():
    def shifted(raw):   # every party's paper column one too many
        return raw.replace(b';2;0;0;0;3;', b';2;1;0;0;3;')
    with pytest.raises(ShapeError):
        parsed('pe202604', change={'votes': lambda raw: shifted(raw) * 1})


def test_totals_add_up_the_protocols_and_name_the_parties():
    data = parsed('pe202604')
    t = cik.totals(data)
    assert t['sections'] == 4
    assert t['voted'] == sum(p['voted'] for p in data['protocols'].values())
    assert t['none'] == sum((p['none_paper'] or 0) + (p['none_machine'] or 0) for p in data['protocols'].values())
    assert t['valid'] == sum(v[0] for row in data['votes'].values() for v in row.values()) == sum(t['parties'].values())


def test_an_unknown_point_of_a_protocol_stops():
    change = {'readme': lambda raw: raw.replace('2. Брой на гласувалите избиратели'.encode(), '2. Брой на нещо ново'.encode())}
    with pytest.raises(ShapeError, match='непозната точка'):
        parsed('pe202604', change=change)


def test_an_unknown_column_of_the_sections_stops():
    change = {'readme': lambda raw: raw.replace('Флаг мобилна секция'.encode(), 'Нова колона'.encode())}
    with pytest.raises(ShapeError):
        parsed('pe202604', change=change)


@pytest.mark.parametrize('kind', ['protocols', 'votes'])
def test_a_section_without_its_row_stops(kind):
    def without_first(raw):
        return b'\n'.join(line for line in raw.split(b'\n') if b';010100001;' not in line)
    with pytest.raises(ShapeError, match='секции без ред'):
        parsed('pe202604', change={kind: without_first})


def test_a_second_protocol_for_a_section_stops():
    def twice(raw):
        first = raw.split(b'\n')[0]
        return raw + first + b'\n'
    with pytest.raises(ShapeError, match='втори протокол'):
        parsed('pe202604', change={'protocols': twice})


def test_a_party_that_is_not_in_the_list_stops():
    with pytest.raises(ShapeError, match='не е в списъка'):
        parsed('pe202604', change={'cik_parties': lambda raw: raw.split(b'\n')[0] + b'\n',
                                   'local_parties': lambda raw: None})


@pytest.mark.parametrize('answer', [b'', b'<html>error</html>', b'PK\x03\x04cut'])
def test_not_an_export_stops(answer):
    with pytest.raises(ShapeError):
        cik.read_zip(answer, FOLDER)


def test_a_missing_file_stops():
    with pytest.raises(ShapeError, match='липсват'):
        cik.read_zip(export('pe202604', change={'votes': lambda raw: None}), FOLDER)
