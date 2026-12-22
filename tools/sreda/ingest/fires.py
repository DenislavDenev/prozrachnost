"""The forest fires of the Executive Forest Agency (ИАГ): the HTML fragment the page https://www.iag.bg/fires/
answers for a range of dates. One month is one resource.

A month with fires has one table of all 28 oblasts (the ones without fires with zeros), sorted by the number of fires,
with a total row, and four breakdowns: the burnt vegetation, the kind of fire and the ownership in decares, and the
causes in numbers of fires. A month without fires is one sentence. Every total is checked against its rows; any other
page stops the import. The total of the source may be a little above the sum of the oblasts (see parse())."""
import calendar
import datetime as dt
import re
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser

from .pipeline import ShapeError

NONE_FOUND = 'Няма установени пожари за указания период.'

OBLASTS = {'Благоевград': 'BLG', 'Бургас': 'BGS', 'Варна': 'VAR', 'Велико Търново': 'VTR', 'Видин': 'VID', 'Враца': 'VRC',
           'Габрово': 'GAB', 'Добрич': 'DOB', 'Кърджали': 'KRZ', 'Кюстендил': 'KNL', 'Ловеч': 'LOV', 'Монтана': 'MON',
           'Пазарджик': 'PAZ', 'Перник': 'PER', 'Плевен': 'PVN', 'Пловдив': 'PDV', 'Разград': 'RAZ', 'Русе': 'RSE',
           'Силистра': 'SLS', 'Сливен': 'SLV', 'Смолян': 'SML', 'София област': 'SFO', 'София град': 'SOF',
           'Стара Загора': 'SZR', 'Търговище': 'TGV', 'Хасково': 'HKV', 'Шумен': 'SHU', 'Ямбол': 'JAM'}
ROUNDING = 2          # the values are whole decares: a sum of rounded values may differ from the rounded sum
UNASSIGNED = Decimal('0.10')   # the largest part of a total that may belong to no oblast
OBLAST_HEADER = ['No', 'ОБЛАСТ', 'Брой', 'Площ (дка)', 'Обща площ (%)', 'Вв т.ч. върхов (дка)']
# the heading of each breakdown -> (section, the names it may have, what its values add up to)
SECTIONS = {
    'ОПОЖАРЕНА РАСТИТЕЛНОСТ (дка)': ('vegetation', {'Широколистна', 'Иглолистна', 'Смесена',
                                                    'Треви, незалесени площи и мъртва горска постилка'}, 'area'),
    'ВИД НА ПОЖАРА (дка)': ('kind', {'Низов', 'Върхов'}, 'area'),
    'СОБСТВЕНОСТ (дка)': ('ownership', {'Държавна собственост', 'Общинска собственост', 'Частна собственост',
                                        'Собственост на юридически лица', 'Църковна собственост'}, 'area'),
    'ПРИЧИНИ (брой)': ('cause', {'Небрежност', 'Неизвестни', 'Естествени', 'Умишлени'}, 'fires'),
}


class _Tables(HTMLParser):
    """Every table as rows of (cell texts, is the total row); a header cell of a section table is its title."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self.cell, self.row, self.total = [], None, None, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'table':
            if 'fires-table' not in (a.get('class') or ''):
                raise ShapeError('Непозната таблица на ИАГ')
            self.tables.append({'head': [], 'rows': []})
        elif tag == 'tr':
            self.row, self.total = [], 'fires-total' in (a.get('class') or '')
        elif tag in ('td', 'th'):
            self.cell = []

    def handle_endtag(self, tag):
        if tag in ('td', 'th') and self.cell is not None:
            self.row.append(' '.join(''.join(self.cell).split()))
            self.cell = None
        elif tag == 'tr' and self.row is not None:
            if not self.tables:
                raise ShapeError('Ред извън таблица')
            self.tables[-1]['rows'].append((self.row, self.total))
            self.row = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)


def number(text):
    try:
        v = Decimal(text)
    except InvalidOperation:
        raise ShapeError(f'Не е число: {text!r}') from None
    if not v.is_finite() or v < 0:
        raise ShapeError(f'Отрицателно или невалидно число: {text!r}')
    return v


def months(start, end):
    """The first days of the months from `start` to `end`, both included."""
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield dt.date(y, m, 1)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def period(month):
    """The form of the request for one month."""
    last = calendar.monthrange(month.year, month.month)[1]
    return {'ajax': '1', 'FromDate': month.isoformat(), 'ToDate': month.replace(day=last).isoformat()}


def parse(raw):
    """{'fires', 'area', 'crown': totals; 'oblasts': [(code, fires, area, crown)]; 'breakdown': {section: {name: value}}}.
    A month without fires has zeros and no rows."""
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ShapeError('Отговорът не е UTF-8') from None
    if '<table' not in text:
        if NONE_FOUND in text and len(text) < 1000:
            return {'fires': 0, 'area': Decimal(0), 'crown': Decimal(0), 'oblasts': [], 'breakdown': {}}
        raise ShapeError('Отговорът не е таблица за пожарите')
    if '<html' in text.lower():
        raise ShapeError('Върната е цяла страница, не таблицата')
    p = _Tables()
    p.feed(text)
    p.close()
    if len(p.tables) != 1 + len(SECTIONS):
        raise ShapeError(f'Очаквани {1 + len(SECTIONS)} таблици, получени {len(p.tables)}')

    head, *rows = p.tables[0]['rows']
    if head[0] != OBLAST_HEADER:
        raise ShapeError(f'Непознати колони: {head[0]}')
    if not rows or not rows[-1][1]:
        raise ShapeError('Няма ред „Всичко“: отговорът е отрязан')
    total = rows.pop()[0]
    if len(total) != 6 or total[1] != 'Всичко':
        raise ShapeError('Редът „Всичко“ не е както очакваме')
    out = {'fires': int(number(total[2])), 'area': number(total[3]), 'crown': number(total[5]), 'oblasts': [], 'breakdown': {}}
    seen = set()
    for cells, is_total in rows:
        if is_total or len(cells) != 6:
            raise ShapeError(f'Неочакван ред за област: {cells}')
        code = OBLASTS.get(cells[1])
        if not code or code in seen:
            raise ShapeError(f'Непозната или повторена област: {cells[1]!r}')
        seen.add(code)
        out['oblasts'].append((code, int(number(cells[2])), number(cells[3]), number(cells[5])))
    if len(seen) != len(OBLASTS):
        raise ShapeError(f'Очаквани {len(OBLASTS)} области, получени {len(seen)}')
    # the source's own total can be a few fires or decares above the oblasts: fires with no oblast (2.08% of the
    # fires of 2012, 5% of the area of 08.2021). The difference is kept and shown, never spread over the oblasts
    gaps = {key: out[key] - sum(o[i] for o in out['oblasts']) for i, key in ((1, 'fires'), (2, 'area'), (3, 'crown'))}
    # the crown fires are a part of the area, so their gap is judged against the area the oblasts lack
    limits = {'fires': out['fires'] * UNASSIGNED, 'area': out['area'] * UNASSIGNED, 'crown': gaps['area']}
    for key, gap in gaps.items():
        if gap < -ROUNDING or gap > limits[key] + ROUNDING:
            raise ShapeError(f'Сборът по области не съвпада с „Всичко“ ({key}: {gap})')

    for table in p.tables[1:]:
        head, *rows = table['rows']
        title = head[0][0] if len(head[0]) == 1 else None
        if title not in SECTIONS:
            raise ShapeError(f'Непозната разбивка: {head[0]}')
        section, names, measure = SECTIONS[title]
        if section in out['breakdown'] or not rows or not rows[-1][1]:
            raise ShapeError(f'Повторена или отрязана разбивка: {title}')
        total = rows.pop()[0]
        values = {}
        for cells, is_total in rows:
            if is_total or len(cells) != 4 or cells[1] not in names or cells[1] in values:
                raise ShapeError(f'Неочакван ред в „{title}“: {cells}')
            values[cells[1]] = number(cells[2])
        if (len(total) != 4 or total[1] != 'Всичко' or abs(sum(values.values()) - number(total[2])) > ROUNDING
                or abs(number(total[2]) - out[measure]) > (ROUNDING if measure == 'area' else 0)):
            raise ShapeError(f'Сборът в „{title}“ не съвпада с общия')
        out['breakdown'][section] = values
    return out


def rows(data):
    """The parsed month as keyed rows: the total, each oblast and each line of each breakdown."""
    out = {'total': {'fires': data['fires'], 'area': data['area'], 'crown': data['crown']}}
    for code, fires, area, crown in data['oblasts']:
        out[f'oblast:{code}'] = {'fires': fires, 'area': area, 'crown': crown}
    for section, values in data['breakdown'].items():
        for name, value in values.items():
            out[f'{section}:{name}'] = {'value': value}
    return out


def hold_when(old, new):
    """A month is read again every day while it is recent and fires are added to it; a few rows may go with a
    correction. Held only when the month lost more than a fifth of what it had."""
    missing = len(old.keys() - new.keys())
    lost = old.get('total', {}).get('fires', 0) - new.get('total', {}).get('fires', 0)
    if missing > 0.2 * len(old) or lost > max(2, 0.2 * old.get('total', {}).get('fires', 0)):
        return max(missing, lost)
    return 0
