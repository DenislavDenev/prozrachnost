"""The list of the drugs НЗОК pays for (Приложение № 1 на ПЛС): НЗОК publishes it whole with every change, on the 1st
and the 16th of a month. What entered and what left is the difference between two consecutive lists."""
import datetime as dt
import re

from .bmp import MONTHS
from .pipeline import ShapeError
from .sheets import sheets, text

# the columns of the heading row, by their first words; the two cells of the quantity are value and unit
HEADING = ('анатомо', 'международно', 'наименование на лекарствения', 'лекарствена форма', 'количество', '',
           'окончателна опаковка', 'окончателна опаковка', 'притежател')
IN_FORCE = re.compile(r'в сила от (\d{1,2}) (\w+) (\d{4})')


def parse(data):
    """{effective: date, products: {key: row}}."""
    found = [(name, rows) for name, rows in sheets(data) if name.startswith('Приложение № 1')]
    if len(found) != 1:
        raise ShapeError('няма лист „Приложение № 1 на ПЛС“')
    rows = found[0][1]
    effective, start = None, None
    for i, row in enumerate(rows[:20]):
        joined = ' '.join(text(c) for c in row)
        if m := IN_FORCE.search(joined.lower()):
            day, month, year = m.groups()
            if month not in MONTHS:
                raise ShapeError(f'непознат месец: {month}')
            effective = dt.date(int(year), MONTHS.index(month) + 1, int(day))
        if row and text(row[0]).lower().startswith('анатомо'):
            heads = [text(c).lower() for c in row[:len(HEADING)]]
            if any(not h.startswith(want) for h, want in zip(heads, HEADING)) or len(heads) < len(HEADING):
                raise ShapeError(f'непозната заглавна част: {heads}')
            start = i + 2
            break
    if effective is None or start is None:
        raise ShapeError('няма дата „в сила от“ или заглавен ред')
    products = {}
    for row in rows[start:]:
        cells = [text(c) for c in (*row, *[None] * 9)[:9]]
        atc, inn, product, form, strength, unit, pack, pack_text, holder = cells
        if not any(cells) or (atc and not form and not strength):   # an empty row or the heading of a group
            continue
        if not (inn and product):   # a few products have no form in the list
            raise ShapeError(f'непознат ред в списъка: {cells}')
        key = '|'.join(x.lower() for x in (inn, product, form, strength, unit, pack, pack_text))
        products[key] = {'atc': atc, 'inn': inn, 'product': product, 'form': form, 'strength': strength, 'unit': unit,
                         'pack': ' '.join(x for x in (pack, pack_text) if x), 'holder': holder}
    if len(products) < 500:
        raise ShapeError(f'списъкът има само {len(products)} продукта')
    return {'effective': effective, 'products': products}
