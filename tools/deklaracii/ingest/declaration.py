"""One declaration (XML of the register), in the three forms the register publishes.

Nothing about a person other than the declarant leaves this module: the names of a spouse, a partner and children, of
sellers, lenders and related persons, addresses, seats, ЕГН, passport and telephone fields are never read into the
result. An owner cell becomes "declarant" or "family"; a cell of third persons becomes a count.

The column of a cell is known from the header text on the first row of its table. A header, a table or a field that is
not known stops the file (ShapeError)."""
import datetime as dt
import re

from . import terms
from .index import xml
from .pipeline import ShapeError

FORMS = {'PublicPerson': 'C1', 'PublicPersonDekl2': 'A1', 'PublicPersonDekl3': 'A1'}

# table number -> the section of the pages, per form
SECTIONS = {
    'PublicPerson': {'1': 'property', '1.1': 'property', '1.2': 'property', '2': 'property_transfer', '3': 'vehicle',
                     '3.1': 'vehicle', '3.2': 'vehicle', '3.3': 'vehicle', '3.4': 'vehicle', '3.5': 'vehicle_transfer',
                     '4': 'cash', '5': 'account', '6': 'receivable', '7': 'debt', '8': 'investment', '9': 'security',
                     '10': 'share', '11': 'share_transfer', '12': 'income', '13': 'collateral', '14': 'expense'},
    'PublicPersonDekl2': {'15': 'company', '16': 'manager', '17': 'sole_trader', '18': 'company', '19': 'manager',
                          '20': 'sole_trader', '21': 'contract', '22': 'related'},
    'PublicPersonDekl3': {'1': 'company', '2': 'manager', '3': 'sole_trader', '4': 'company', '5': 'manager',
                          '6': 'sole_trader', '7': 'contract', '8': 'related', '9': 'debt'},
}
KIND_WORDS = {'property': terms.PROPERTY, 'property_transfer': terms.PROPERTY, 'vehicle': terms.VEHICLE,
              'vehicle_transfer': terms.VEHICLE, 'receivable': terms.RECEIVABLE, 'debt': terms.DEBT,
              'security': terms.SECURITY, 'share': terms.SECURITY, 'share_transfer': terms.SECURITY,
              'collateral': terms.COVER, 'expense': terms.EXPENSE}

# header text (lower case, single spaces) -> what the column is. The first match decides.
HEADERS = [
    (r'^ном\. по ред', 'number'), (r'^егн$', 'egn'), (r'^местонахождение', 'location'), (r'^седалище', 'seat'),
    (r'^община', 'municipality'), (r'^име: собствено', 'owner'), (r'^трите имена', 'third_party'),
    (r'^вид на валутата', 'currency'), (r'^вид на', 'kind'), (r'^вид ', 'kind'), (r'^видове доход', 'income_label'),
    (r'^площ', 'area'), (r'^разгъната', 'built'), (r'^година на', 'year'), (r'^идеална част|^размер на дяловото', 'share'),
    (r'^цена', 'price'), (r'^стойност на дяловото', 'stake_value'), (r'^правно основание', 'basis'),
    (r'^произход на средствата', 'origin'), (r'^равностойност', 'equivalent'), (r'^марка', 'make'),
    (r'^размер на (средствата|вложенията|задължението|вземането|обезпечението|разхода)', 'amount'),
    (r'^наименование на дружеството|^дружество|^наименование на ет|^емитент', 'company'), (r'^брой на', 'holdings'),
    (r'^ценни книжа', 'nominal'), (r'^и/или пари', 'cash'), (r'^в страната', 'in_bg'), (r'^в чужбина', 'abroad'),
    (r'^към банки', 'bank'), (r'^към физически', 'creditor'), (r'^от местни лица', 'local'),
    (r'^от чуждестранни лица', 'foreign'), (r'^на декларатора', 'declarant_amount'), (r'^на съпруга', 'family_amount'),
    (r'^от декларатора', 'by_declarant'), (r'^в полза на декларатора', 'for_declarant'), (r'^от съпруг', 'by_family'),
    (r'^в полза на съпруг', 'for_family'), (r'^за чия сметка', 'payer'),
    (r'^предмет на дейност|^предмет на договора|^област на дейност', 'subject'), (r'^участие', 'role'),
]
# never read, whatever they hold
NEVER = {'number', 'egn', 'location', 'seat', 'payer', 'subject'}

ITEM = ('group_label', 'kind', 'make', 'municipality_code', 'municipality_name', 'area', 'area_unit', 'built_m2',
        'year_acquired', 'belongs_to', 'share', 'amount', 'currency', 'equivalent', 'equivalent_currency',
        'family_amount', 'basis', 'origin', 'interest_pct', 'in_bg', 'abroad', 'company_name', 'declared_eik', 'role',
        'holdings', 'party', 'party_name', 'by_declarant', 'for_declarant', 'by_family', 'for_family', 'third_parties',
        'unreadable')


def field_of(header):
    value = terms.squash(header).casefold()
    for pattern, field in HEADERS:
        if re.match(pattern, value):
            return field
    raise ShapeError(f'непозната колона {value!r}')


def unit_currency(header):
    value = header.casefold()
    return 'EUR' if 'евро' in value else 'BGN' if re.search(r'лв|лева', value) else None


def name_key(name):
    return terms.squash(name).casefold()


def municipality_key(name):
    value = terms.squash(name).casefold()
    if 'столичн' in value:
        return 'столична'
    value = re.sub(r'^(община|общ\.|гр\.)\s*', '', value)
    return {'добричка': 'добрич-селска'}.get(value, value)


def only(element, attributes=(), children=None):
    if set(element.attrib) - set(attributes):
        raise ShapeError(f'{element.tag}: непознат атрибут')
    if children is not None and {c.tag for c in element} - set(children):
        raise ShapeError(f'{element.tag}: непознат елемент {sorted({c.tag for c in element} - set(children))}')


def one(element, tag, required=True):
    found = element.findall(tag)
    if len(found) > 1 or (required and not found):
        raise ShapeError(f'{element.tag}: {len(found)} елемента {tag}')
    return found[0] if found else None


def value_of(element, tag, required=False):
    found = one(element, tag, required)
    return '' if found is None else (found.text or '').strip()


def date(text):
    """dd.MM.yyyy, with the "г." some write after it; anything else is no date."""
    match = re.fullmatch(r'(\d\d)\.(\d\d)\.(\d{4})\s*(г\.?)?', text.strip())
    try:
        return dt.date(int(match[3]), int(match[2]), int(match[1])).isoformat() if match else None
    except ValueError:
        return None


def item(section, cells, declarant, municipalities):
    """The typed row of one table row. `cells` is {field: (text, header)}."""
    out = dict.fromkeys(ITEM)
    out['unreadable'] = 0

    def number(field, into):
        value, bad = terms.number(cells.get(field, ('', ''))[0])
        out['unreadable'] += bad
        if value is not None:
            out[into] = value
        return value

    def text(field):
        return cells.get(field, ('', ''))[0]

    if 'kind' in cells:
        out['kind'] = terms.category(text('kind'), KIND_WORDS.get(section, []))
    if 'income_label' in cells:
        out['kind'] = terms.income_label(text('income_label'))
    if 'make' in cells:
        out['make'] = terms.make_of(text('make'))
    if text('municipality'):
        found = municipalities.get(municipality_key(text('municipality')))
        if found:
            out['municipality_code'], out['municipality_name'] = found
    if text('owner'):
        out['belongs_to'] = 'declarant' if name_key(text('owner')) == name_key(declarant) else 'family'
    if text('third_party'):
        out['third_parties'] = 1
    if number('area', 'area') is not None:
        header = cells['area'][1].casefold()
        # "Площ кв.м. /декара/" names both units: the unit of such a number is not known
        out['area_unit'] = None if 'кв.м' in header and 'декар' in header else 'дка' if 'декар' in header else 'кв.м'
    number('built', 'built_m2')
    out['year_acquired'] = terms.year(text('year'))
    out['share'] = terms.share(text('share'))
    for field in ('price', 'declarant_amount', 'stake_value', 'nominal'):
        if number(field, 'amount') is not None:
            out['currency'] = unit_currency(cells[field][1])
    if number('amount', 'amount') is not None:
        out['currency'] = terms.currency(text('currency'))
    if number('cash', 'equivalent') is not None:
        out['equivalent_currency'] = None
    if number('equivalent', 'equivalent') is not None:
        out['equivalent_currency'] = unit_currency(cells['equivalent'][1])
    number('family_amount', 'family_amount')
    if out['family_amount'] is not None and out['currency'] is None:
        out['currency'] = unit_currency(cells['family_amount'][1])
    number('holdings', 'holdings')
    if text('basis'):
        out['basis'] = terms.category(text('basis'), terms.BASIS)
        rate = re.search(r'(?<!\d)(\d{1,2}(?:[.,]\d{1,2})?)\s*%', text('basis'))
        if section == 'debt' and rate:
            out['interest_pct'] = terms.number(rate[1])[0]
    out['origin'] = terms.category(text('origin'), terms.ORIGIN)
    out['in_bg'], out['abroad'] = terms.yes(text('in_bg')), terms.yes(text('abroad'))
    if text('company'):
        out['company_name'] = terms.company(text('company'))
        out['declared_eik'] = terms.eik_in(text('company'))
        if out['company_name'] is None:
            out['party'] = 'unnamed'
    out['role'] = terms.category(text('role'), terms.ROLE)
    # a lender or a debtor is named only when it is written as a legal entity
    for field, other in (('bank', 'bank'), ('creditor', 'other')):
        written = text(field)
        if written and terms.squash(written).casefold() not in ('не', '0', '-', 'няма'):
            out['party_name'] = out['party_name'] or terms.company(written)
            out['party'] = out['party'] or ('company' if terms.company(written) else other)
    if section == 'receivable' and (text('local') or text('foreign')):
        out['party'] = out['party'] or 'other'
    for field in ('by_declarant', 'for_declarant', 'by_family', 'for_family'):
        if field in cells:
            out[field] = bool(text(field)) and terms.yes(text(field)) is not False
    return out


def parse(raw, municipalities):
    """{'head': {...}, 't:<table>': {...}, 'r:<table>:<n>': {...}}.

    municipalities  {name_key of a municipality: (code, name)} of core.municipality"""
    root = xml(raw)
    form = root.tag
    if form not in FORMS:
        raise ShapeError(f'непознат формуляр {form}')
    extra = ('Spouse', 'Children') if form == 'PublicPerson' else ()
    only(root, children=('ExportVersion', 'RegionalSettings', 'Personal', 'DeclarationData', 'Tables', *extra))
    version = value_of(root, 'ExportVersion', True)
    if version != FORMS[form]:
        raise ShapeError(f'непозната версия {version} на {form}')
    regional = one(root, 'RegionalSettings')
    if value_of(regional, 'DecimalSeparator') not in ('.', ',') or value_of(regional, 'DateFormat') != 'dd.MM.yyyy':
        raise ShapeError('непознати регионални настройки')
    person, data = one(root, 'Personal'), one(root, 'DeclarationData')
    only(person, children=('Name', 'Work', 'Position', 'WorkCode', 'EGN', 'PassportNumber', 'PassportData', 'Address', 'Phone'))
    only(data, children=('EntryNumber', 'EntryDate', 'ReversalDeclaration', 'DeclarationType', 'Year', 'DeclarationDate',
                         'NAOConclusion', 'ControlHash', 'ActNumber', 'ActData', 'AgreementDate'))
    declarant = terms.squash(value_of(person, 'Name', True))
    reversal = value_of(data, 'ReversalDeclaration', True)
    if reversal not in ('True', 'False'):
        raise ShapeError(f'ReversalDeclaration = {reversal!r}')
    kind, year = value_of(data, 'DeclarationType'), value_of(data, 'Year')
    if kind not in ('', 'Annualy', 'Entry', 'Vacate') or (year and not re.fullmatch(r'(19|20)\d\d', year)):
        raise ShapeError(f'DeclarationType = {kind!r}, Year = {year!r}')
    rows = {'head': dict(form=form, export_version=version, declarant=declarant,
                         work=value_of(person, 'Work') or None, position=value_of(person, 'Position') or None,
                         entry_number=value_of(data, 'EntryNumber') or None, entry_date=date(value_of(data, 'EntryDate')),
                         decl_type={'Annualy': 'annual', 'Entry': 'entry', 'Vacate': 'vacate', '': None}[kind],
                         decl_year=int(year) if year else None, decl_date=date(value_of(data, 'DeclarationDate')),
                         reversal=reversal == 'True', control_hash=value_of(data, 'ControlHash') or None)}
    tables = one(root, 'Tables')
    only(tables, children=('Table',))
    for table in tables:
        only(table, ('Num', 'Description', 'Declared', 'Disabled'), ('Row',))
        num, declared = table.get('Num'), table.get('Declared')
        section = SECTIONS[form].get(num)
        if section is None:
            raise ShapeError(f'{form}: непозната таблица {num}')
        if f't:{num}' in rows or declared not in ('True', 'False'):
            raise ShapeError(f'таблица {num}: повторена или Declared = {declared!r}')
        disabled = table.get('Disabled') == 'True'
        rows[f't:{num}'] = dict(table_num=num, section=section, description=terms.squash(table.get('Description')),
                                declared=declared == 'True', disabled=disabled)
        columns, n = {}, 0
        for index, row in enumerate(table):
            only(row, ('Num', 'Parent'), ('Cell',))
            cells = {}
            for cell in row:
                only(cell, ('Num', 'Description', 'Parent', 'Disabled'), ())
                key, header = cell.get('Num'), cell.get('Description')
                if header is not None:
                    field = field_of(header)
                    if columns.setdefault(key, (field, terms.squash(header)))[0] != field:
                        raise ShapeError(f'таблица {num}: колона {key} сменя смисъла си')
                if key not in columns:
                    raise ShapeError(f'таблица {num}, ред {index}: колона {key} без заглавие')
                field, header = columns[key]
                written = (cell.text or '').strip()
                if field in NEVER or cell.get('Disabled') == 'True' or not written:
                    continue
                cells[field] = (written, header)
            # A table declared empty reads "Нямам нищо за деклариране" at the source, whatever its cells hold, and a
            # disabled one is not shown there. A printed line of the form with no value in it is not a declared row.
            if disabled or declared == 'False' or not set(cells) - {'income_label'}:
                continue
            n += 1
            out = item(section, cells, declarant, municipalities)
            out['group_label'] = terms.group_label(row.get('Parent'))
            rows[f'r:{num}:{n:04d}'] = dict(out, table_num=num, row_no=n)
    return rows
