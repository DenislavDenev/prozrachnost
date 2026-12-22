"""The answers of ИСУН as keyed rows. A field that is missing, unknown or of another type stops the read (ShapeError).

Three formats: the programmes (criteria, JSON), one programme of the Open Data API (JSON, read as a stream because the
largest are hundreds of MB) and the source's own totals by programme (XML export of the public module).

Privacy is decided here, before anything is stored: a name, an address or a number is kept only for an entity with a
valid EIK that does not read like the name of a person. Everything else keeps its identifier and kind and no more."""
import datetime as dt
import json
import re
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation

import ijson

from .pipeline import ShapeError

PROJECT = {'id', 'sourceofFunding', 'initialDate', 'endDate', 'dateofDecisionforFunding', 'projectBeneficiary',
           'placeOfExecution', 'name', 'totalValue', 'beneficiaryFunding', 'actuallyPaidAmounts', 'durationInMonths',
           'description', 'status', 'partners'}
CONTRACT = {'entityType', 'entityId', 'contractId', 'signatureDate', 'initialDate', 'endDate', 'description', 'amount',
            'subcontractEntities'}
ENTITY = {'entityId', 'entityUin', 'entityName', 'entityAddress', 'entityZipCode', 'entityCity', 'entityMunicipality',
          'entityDistrict'}
TOTALS = ('totalProjects', 'totalContracts', 'totalEntities')


def _keys(row, expected, what):
    if not isinstance(row, dict) or set(row) != expected:
        got = set(row) if isinstance(row, dict) else set()
        raise ShapeError(f'{what}: нови полета {sorted(got - expected)}, липсващи {sorted(expected - got)}')


def _text(value, what, optional=True):
    if value is None and optional:
        return None
    if not isinstance(value, str):
        raise ShapeError(f'{what}: не е текст ({type(value).__name__})')
    return value.replace('\x00', '').strip()


def money(value, what, optional=False):
    """An amount in euro, as the text of a number with two decimals. Never rounded: more decimals stop the read."""
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ShapeError(f'{what}: не е число ({type(value).__name__})')
    number = Decimal(str(value))
    if not number.is_finite() or number != number.quantize(Decimal('0.01')):
        raise ShapeError(f'{what}: неочаквана сума {value}')
    return str(number.quantize(Decimal('0.01')))


def date(value, what):
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?([+-]\d\d:\d\d|Z)?', value):
        raise ShapeError(f'{what}: неочаквана дата {value!r}')
    try:
        return dt.date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        raise ShapeError(f'{what}: неочаквана дата {value!r}') from None


def count(value, what):
    """A counter of the answer: the source writes it as a number or as text."""
    if isinstance(value, bool):
        raise ShapeError(f'{what}: не е брой')
    try:
        n = int(str(value))
    except ValueError:
        raise ShapeError(f'{what}: не е брой ({value!r})') from None
    if n < 0:
        raise ShapeError(f'{what}: отрицателен брой')
    return n


def _list(value, what):
    if value is None:
        return []
    if not isinstance(value, list):
        raise ShapeError(f'{what}: не е списък')
    return value


def _ids(value, what):
    out = []
    for item in _list(value, what):
        _keys(item, {'entityId'}, what)
        out.append(_text(item['entityId'], what, optional=False))
    return out


# ---------------------------------------------------------------- privacy

def eik_valid(e):
    """The check digits of an EIK/BULSTAT (the same rule as core.eik_valid)."""
    if not e or not re.fullmatch(r'\d{9}|\d{13}', e) or set(e) == {'0'}:
        return False
    d = [int(c) for c in e]

    def digit(part, first, second):
        s = sum(a * b for a, b in zip(part, first)) % 11
        if s == 10:
            s = sum(a * b for a, b in zip(part, second)) % 11 % 10
        return s

    if digit(d[:8], range(1, 9), range(3, 11)) != d[8]:
        return False
    return len(e) == 9 or digit(d[8:12], (2, 7, 3, 5), (4, 9, 5, 7)) == d[12]


FAMILY = re.compile(r'(ов|ова|ев|ева|ёв|ски|ска|шки|шка|чки|чка)$', re.I)
NOT_A_PERSON = re.compile(r'^(община|столична|област|районна?|район|министерство|агенция|дирекция|комисия|институт|център|'
                          r'фондация|сдружение|читалище|народно|основно|средно|обединено|професионална|гимназия|'
                          r'университет|болница|съюз|клуб|камара|асоциация|кооперация|държавна?|национална?|'
                          r'регионална?|областна?|детска|детски|св|свети|света)$', re.I)


def person_like(name):
    """Two to four words of letters only, the last ending like a Bulgarian family name, none of them the word of an
    organisation. A natural person can hold a nine digit BULSTAT, so the number alone does not decide.
    A company is never caught: its name carries its legal form (ООД, ЕООД, ЕТ) or a quoted title."""
    words = (name or '').split()
    return (2 <= len(words) <= 4
            and all(re.fullmatch(r'[А-Яа-яЁё]+(-[А-Яа-яЁё]+)?', w) for w in words)
            and not any(NOT_A_PERSON.match(w) for w in words)
            and FAMILY.search(words[-1]) is not None
            and FAMILY.search(words[-2 if len(words) > 2 else -1]) is not None)


def entity(row):
    """(entityId, what may be kept of it). kind: eik (an organisation), person (never named), other (a number that
    cannot be trusted: kept without name and number)."""
    _keys(row, ENTITY, 'субект')
    key = _text(row['entityId'], 'entityId', optional=False)
    uin = _text(row['entityUin'], 'entityUin')
    name = ' '.join(_text(row['entityName'], 'entityName', optional=False).split())
    for field in ('entityAddress', 'entityZipCode', 'entityCity', 'entityMunicipality', 'entityDistrict'):
        _text(row[field], field)
    if eik_valid(uin) and name and not person_like(name):
        return key, {'kind': 'eik', 'eik': uin, 'name': name, 'city': _text(row['entityCity'], 'entityCity'),
                     'municipality': _text(row['entityMunicipality'], 'entityMunicipality'),
                     'district': _text(row['entityDistrict'], 'entityDistrict')}
    kind = 'person' if person_like(name) or (uin is None and len(name.split()) <= 1) else 'other'
    return key, {'kind': kind, 'eik': None, 'name': None, 'city': None, 'municipality': None, 'district': None}


SECRETS = re.compile(r'[\w.+-]+@[\w-]+(\.[\w-]+)+'                          # e-mail
                     r'|(?<![\w.,/-])(\+359|0)[\s-]?8[789]\d([\s-]?\d){6}(?!\d)'   # mobile phone
                     r'|(?<![\w/-])(?<!\d[.,])\d{10}(?![\w/-]|[.,]\d)')                     # ten digits: may be an ЕГН


def scrub(text):
    """Free text of the source without what must never be shown."""
    return None if text is None else SECRETS.sub('[скрито]', text)


# ---------------------------------------------------------------- one programme

def project(row):
    _keys(row, PROJECT, 'проект')
    key = _text(row['id'], 'id', optional=False)
    beneficiary = row['projectBeneficiary']
    _keys(beneficiary, {'entityId'}, f'{key}/projectBeneficiary')
    paid = []
    for item in _list(row['actuallyPaidAmounts'], f'{key}/actuallyPaidAmounts'):
        _keys(item, {'value'}, f'{key}/actuallyPaidAmounts')
        paid.append(money(item['value'], f'{key}/paid'))
    places = []
    for item in _list(row['placeOfExecution'], f'{key}/placeOfExecution'):
        _keys(item, {'municipality'}, f'{key}/placeOfExecution')
        places.append(_text(item['municipality'], f'{key}/place', optional=False))
    months = row['durationInMonths']
    return key, {
        'beneficiary': _text(beneficiary['entityId'], 'entityId', optional=False),
        'fund': _text(row['sourceofFunding'], 'sourceofFunding'),
        'start': date(row['initialDate'], f'{key}/initialDate'), 'end': date(row['endDate'], f'{key}/endDate'),
        'decision': date(row['dateofDecisionforFunding'], f'{key}/dateofDecisionforFunding'),
        'total': money(row['totalValue'], f'{key}/totalValue'),
        'own': money(row['beneficiaryFunding'], f'{key}/beneficiaryFunding', optional=True),
        'paid': paid,
        'months': None if months is None else count(months, f'{key}/durationInMonths'),
        'name': scrub(_text(row['name'], f'{key}/name')),
        'description': scrub(_text(row['description'], f'{key}/description')),
        'status': _text(row['status'], f'{key}/status'), 'places': places,
        'partners': _ids(row['partners'], f'{key}/partners')}


def contract(row):
    _keys(row, CONTRACT, 'договор')
    key = _text(row['contractId'], 'contractId', optional=False)
    found = re.fullmatch(r'(.+?)\((.*)\)', key, re.S)
    if not found:
        raise ShapeError(f'contractId без номер на проекта: {key}')
    _text(row['entityType'], f'{key}/entityType')
    return key, {
        'project': found.group(1), 'entity': _text(row['entityId'], 'entityId', optional=False),
        'signed': date(row['signatureDate'], f'{key}/signatureDate'),
        'start': date(row['initialDate'], f'{key}/initialDate'), 'end': date(row['endDate'], f'{key}/endDate'),
        'amount': money(row['amount'], f'{key}/amount'),
        'description': scrub(_text(row['description'], f'{key}/description')),
        'subs': _ids(row['subcontractEntities'], f'{key}/subcontractEntities')}


def programme(stream):
    """The rows of one programme from a file-like object of its JSON: {key: row}.

    p:<project>, c:<contract>#<n> (the same number repeats for different contractors), e:<entityId> and '#' with the
    counts. The counts of the answer itself must match, and every entity referred to must be in the list."""
    scalars, contracts, rows = {}, {}, {}
    seen = {'projects': 0, 'contracts': 0, 'entities': 0}
    builder, group, opened = None, None, False
    try:
        for prefix, event, value in ijson.parse(stream):
            if builder is not None:
                builder.event(event, value)
                if prefix == f'{group}.item' and event == 'end_map':
                    item, builder = builder.value, None
                    seen[group] += 1
                    if group == 'contracts':
                        key, data = contract(item)
                        contracts.setdefault(key, []).append(data)
                    else:
                        key, data = project(item) if group == 'projects' else entity(item)
                        key = f'{group[0]}:{key}'
                        if key in rows:
                            raise ShapeError(f'повторен запис {key}')
                        rows[key] = data
            elif event == 'start_map' and prefix.endswith('.item') and prefix[:-5] in seen:
                group, builder = prefix[:-5], ijson.ObjectBuilder()
                builder.event(event, value)
            elif prefix == '' and event == 'map_key':
                if value not in {'generatedAt', *TOTALS, *seen}:
                    raise ShapeError(f'ново поле в отговора: {value}')
                scalars.setdefault(value, None)
                opened = True
            elif prefix in ('generatedAt', *TOTALS):
                scalars[prefix] = value
    except ijson.JSONError as e:
        raise ShapeError(f'отрязан или невалиден JSON: {e}') from e
    missing = {'generatedAt', *TOTALS, *seen} - set(scalars)
    if not opened or missing:
        raise ShapeError(f'липсват ключове в отговора: {sorted(missing)}')
    totals = {k: count(scalars[k], k) for k in TOTALS}
    for name, total in zip(seen, TOTALS):
        if seen[name] != totals[total]:
            raise ShapeError(f'{name}: {seen[name]} реда, а {total} = {totals[total]}')
    for key, versions in contracts.items():
        versions.sort(key=lambda v: json.dumps(v, sort_keys=True, ensure_ascii=False))
        for n, data in enumerate(versions, 1):
            rows[f'c:{key}#{n}'] = data
    # a contract may name no contractor at all (an empty entityId, seen in the rural development programme): it keeps
    # its amount and points at a participant with nothing known about it
    if any(k[0] == 'c' and v['entity'] == '' for k, v in rows.items()):
        rows.setdefault('e:', {'kind': 'other', **dict.fromkeys(('eik', 'name', 'city', 'municipality', 'district'))})
    unknown = set()
    for key, data in rows.items():
        if key[0] == 'p':
            refs = [data['beneficiary'], *data['partners']]
        elif key[0] == 'c':
            refs = [data['entity'], *data['subs']]
        else:
            continue
        unknown.update(r for r in refs if f'e:{r}' not in rows)
    if unknown:
        raise ShapeError(f'{len(unknown)} субекта се споменават, но ги няма в списъка, напр. {sorted(unknown)[0]}')
    rows['#'] = {'projects': seen['projects'], 'contracts': seen['contracts'],
                 'entities': sum(k.startswith('e:') for k in rows)}
    return rows


def sums(rows):
    """(projects, total value, actually paid) of the parsed rows of one programme."""
    projects = [v for k, v in rows.items() if k.startswith('p:')]
    return (len(projects), sum((Decimal(p['total']) for p in projects), Decimal(0)),
            sum((Decimal(a) for p in projects for a in p['paid']), Decimal(0)))


# ---------------------------------------------------------------- programmes

def criteria(body):
    """[{id, name, period_id, period_name}] of the programmes."""
    try:
        data = json.loads(body)
    except ValueError as e:
        raise ShapeError(f'criteria: невалиден JSON: {e}') from e
    _keys(data, {'programmes', 'programmePeriods', 'projectStatuses'}, 'criteria')
    periods = {}
    for p in _list(data['programmePeriods'], 'programmePeriods'):
        _keys(p, {'id', 'name'}, 'период')
        periods[p['id']] = _text(p['name'], 'период', optional=False)
    out = []
    for p in _list(data['programmes'], 'programmes'):
        _keys(p, {'id', 'name', 'programmePeriodId'}, 'програма')
        if p['programmePeriodId'] not in periods:
            raise ShapeError(f'непознат период {p["programmePeriodId"]}')
        out.append({'id': count(p['id'], 'програма'), 'name': _text(p['name'], 'име', optional=False),
                    'period_id': p['programmePeriodId'], 'period_name': periods[p['programmePeriodId']]})
    if not out or len({p['id'] for p in out}) != len(out):
        raise ShapeError('criteria: празен или повторен списък с програми')
    return out


HEADER = ['Програма', 'Бюджет на програмата', 'Проекти', 'Договорени средства **', 'Реално изплатени суми']


def totals(body):
    """{short name: (contracted projects, contracted total, actually paid)} from the XML export of
    OperationalPrograms/ExportToXml. All amounts there are in euro (the page says so)."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError as e:
        raise ShapeError(f'обобщение по програми: невалиден XML: {e}') from e
    table = [[(c.findtext('Value') or '').strip() for c in row.iter('Cell')] for row in root.iter('Row')]
    if len(table) < 3 or table[0] != HEADER or len(table[1]) != 12:
        raise ShapeError('обобщение по програми: непозната заглавна част')

    def number(text):
        try:
            return Decimal(text.replace('\xa0', '').replace(' ', ''))
        except InvalidOperation:
            raise ShapeError(f'обобщение по програми: не е число: {text!r}') from None

    out = {}
    for row in table[2:]:
        if len(row) != 13:
            raise ShapeError('обобщение по програми: ред с друг брой клетки')
        if row[0].startswith(('Общо', 'ОБЩО')):
            continue
        # a label that repeats (Министерство на туризма) is no key: it is left out
        if row[0] in out:
            out[row[0]] = None
            continue
        out[row[0]] = (int(number(row[5])), number(row[6]), number(row[10]))
    return {k: v for k, v in out.items() if v is not None}
