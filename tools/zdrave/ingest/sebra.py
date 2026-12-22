"""The payments of НЗОК in СЕБРА: one workbook for a month, one sheet for a working day.

A sheet has first the block of НЗОК as a whole („НЗОК ( 056******* )“) and then a block for every unit. The block of
the whole fund is stored; its rows must add up to its own „Общо“ line. The blocks of the units are only compared with
it: a cut sheet of the source is noted, not repaired.

The currency is written after the amounts until the end of 2025 („лв.“). From 2026 the amounts carry none and are
euro; before that a workbook with no „лв.“ at all is refused."""
import datetime as dt
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from .pipeline import ShapeError
from .sheets import sheets, text

DAY = re.compile(r'(\d\d)\.(\d\d)\.(\d{4})')
CODE = re.compile(r'\d\d x{4}')
PERIOD = re.compile(r'Период: (\d\d\.\d\d\.\d{4}) - (\d\d\.\d\d\.\d{4})')
EURO_FROM = dt.date(2026, 1, 1)


def money(value, day, where, leva_book=False):
    """(amount, currency). `leva_book`: the workbook writes „лв.“ after its amounts, so one without it is in leva too."""
    s = text(value).replace('\xa0', ' ')
    leva = s.endswith('лв.')
    if leva:
        s = s[:-3]
    s = s.replace(' ', '').replace(',', '.')
    try:
        amount = Decimal(s)
    except InvalidOperation:
        raise ShapeError(f'{where}: „{value}“ не е сума') from None
    if not leva and day < EURO_FROM and not leva_book:
        raise ShapeError(f'{where}: сума без „лв.“ преди 2026 г.: {value}')
    return amount, 'BGN' if leva or day < EURO_FROM else 'EUR'


def blocks(rows, day, where, leva):
    """[{unit, rows: [(code, description, count, amount, currency)], total: (count, amount)}] of one sheet."""
    out, block = [], None
    for row in rows:
        row = [*row, None, None, None, None][:4]
        first = text(row[0])
        if block is not None and block.get('top') and (first == 'По бюджетни организации' or not any(map(text, row))):
            block = None
        if block is not None and not first and text(row[1]) == 'Общо':   # some sheets put the total above the rows
            if not text(row[2]) and not text(row[3]):   # an empty block of a unit
                block['top'] = True
                continue
            amount, currency = money(row[3], day, f'{where}, Общо', leva)
            block['total'], block['top'] = (int(text(row[2])), amount), True
            continue
        period = PERIOD.fullmatch(text(row[2]))
        if period:
            start, end = (dt.datetime.strptime(x, '%d.%m.%Y').date() for x in period.groups())
            # the sheet of the source can carry a unit block of another day; only the block of НЗОК must be the day
            if not out and (start, end) != (day, day):
                raise ShapeError(f'{where}: периодът {start} - {end} не е денят на листа')
            block = {'unit': first, 'rows': [], 'total': None, 'day': (start, end)}
            out.append(block)
        elif CODE.fullmatch(first):
            if block is None:
                if out:   # after the first block: a unit block without its heading, not part of the whole fund
                    continue
                raise ShapeError(f'{where}: ред {first} извън блок')
            if text(row[2]) == '' and text(row[3]) == '':   # a unit block cut off by the source
                block['cut'] = True
                continue
            count = row[2]
            if isinstance(count, str) and count.strip().isdigit():
                count = int(count)
            if not isinstance(count, (int, float)) or count != int(count):
                raise ShapeError(f'{where}, {first}: броят „{count}“ не е цяло число')
            amount, currency = money(row[3], day, f'{where}, {first}', leva)
            block['rows'].append((first, text(row[1]), int(count), amount, currency))
        elif first.startswith('Общо'):
            if block is None:
                if out:
                    continue
                raise ShapeError(f'{where}: ред „Общо“ извън блок')
            amount, currency = money(row[3], day, f'{where}, Общо', leva)
            block['total'] = (int(text(row[2]) or 0) if isinstance(row[2], str) else int(row[2]), amount)
            block = None
        elif block is not None and first not in ('', 'Код'):
            raise ShapeError(f'{where}: непознат ред „{first}“')
    return out


def parse(data):
    """{month, rows: {day|code|n: row}, notes, days}."""
    rows, notes, months, days = {}, [], set(), 0
    book = sheets(data)
    leva = any(text(c).endswith('лв.') for _, table in book for row in table for c in row)
    for name, table in book:
        match = DAY.fullmatch(name.strip())
        if not match:
            if any(any(c is not None for c in r) for r in table):
                raise ShapeError(f'непознат лист „{name}“')
            continue
        day = dt.date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
        found = blocks(table, day, name, leva)
        if not found:
            raise ShapeError(f'{name}: няма нито един блок')
        whole = found[0]
        if not whole['unit'].startswith('НЗОК') or whole['total'] is None or whole.get('cut'):
            raise ShapeError(f'{name}: първият блок не е пълният блок на НЗОК')
        count, amount = sum(r[2] for r in whole['rows']), sum((r[3] for r in whole['rows']), Decimal(0))
        if (count, amount) != whole['total']:
            raise ShapeError(f'{name}: редовете дават {count} / {amount}, „Общо“ казва {whole["total"]}')
        seen = defaultdict(int)
        for code, description, n, value, currency in whole['rows']:
            seen[code] += 1
            rows[f'{day.isoformat()}|{code}|{seen[code]}'] = {
                'day': day, 'code': code, 'seq': seen[code], 'description': description, 'count': n,
                'amount': value, 'currency': currency}
        sums = defaultdict(Decimal)
        for block in found[1:]:
            for code, _, _, value, _ in block['rows']:
                sums[code] += value
        own = defaultdict(Decimal)
        for code, _, _, value, _ in whole['rows']:
            own[code] += value
        if any(block['day'] != (day, day) for block in found[1:]):
            notes.append(f'{day:%d.%m.%Y}: в оригинала има блок на поделение за друг ден')
        if len(found) > 1 and dict(sums) != dict(own):
            notes.append(f'{day:%d.%m.%Y}: блоковете по поделения в оригинала не дават сбора на НЗОК')
        months.add(day.strftime('%Y-%m'))
        days += 1
    if len(months) != 1:
        raise ShapeError(f'листовете не са от един месец: {sorted(months)}')
    return {'month': months.pop(), 'rows': rows, 'notes': notes, 'days': days}
