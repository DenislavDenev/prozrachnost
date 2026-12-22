"""The PDFs of НЗОК with the payments to every hospital: hospital care, medical devices and the drugs paid apart
from the price of the care.

Two forms are published:

- "към <дата>" (2020 on): for every hospital the sum since 1 January and, in a column of its own, the month;
- "по месеци за <година>" (2015-2019, and January 2020): the year so far and one column for every month.

Text is read by the runs in which the PDF writes it, not by the place of each letter: in the yearly files a long name
runs into the next cell, and reading cell by cell mixes the letters of the name into the number. A run belongs to the
column where it starts.

The file proves itself: every oblast row is the sum of its hospitals, the total row is the sum of the hospitals,
every registration number in the text of the document is a row, and in the yearly form the total of a row is the sum
of its months.
The amounts are printed rounded, so a sum may differ by the rounding and no more. Anything else is a ShapeError and
nothing is written.
"""
import datetime as dt
import io
import re
from decimal import Decimal

import pdfplumber

from .pipeline import ShapeError

CARE, DEVICES, DRUGS = 'care', 'devices', 'drugs'
CATEGORIES = (CARE, DEVICES, DRUGS)
MONTHS = ('януари', 'февруари', 'март', 'април', 'май', 'юни', 'юли', 'август', 'септември', 'октомври', 'ноември',
          'декември')
REG_NO = re.compile(r'\d{10}')
REG_IN_TEXT = re.compile(r'(?<![\d])\d{10}(?![\d])')
NUMBER = re.compile(r'-?\d+(,\d{1,2})?')
# the number at the end of a piece: digits, the thousands set apart by a space
TAIL = re.compile(r'-?\d{1,3}( \d{3})*\s*')
TOTAL_ROW = re.compile(r'общо( за)?( рзок)?')


def squash(text):
    return ' '.join((text or '').split())


def category(title):
    t = title.lower()
    # the payments for extra salaries, for т. 7а and for НУР are not payments for treatment: another file, not read
    if 'чл. 5' in t or 'т. 7а' in t or 'т 7а' in t:
        raise ShapeError(f'друг вид плащане, не се чете: {title[:120]}')
    if 'медицински изделия' in t:
        return DEVICES
    if 'лекарствени продукти' in t:
        return DRUGS
    if 'болнична медицинска помощ' in t:
        return CARE
    raise ShapeError(f'непознато заглавие: {title[:120]}')


def period(title):
    """(form, year, as_of month or None). The month of a yearly form comes from its columns."""
    t = title.lower()
    if m := re.search(r'по месеци(?: за (\d{4}) година| към (\d\d)\.(\d\d)\.(\d{4}))', t):
        return 'months', int(m.group(1) or m.group(4)), None
    if m := re.search(r'към (\d\d)\.(\d\d)\.(\d{4})', t):
        day, month, year = (int(x) for x in m.groups())
        as_of = dt.date(year, month, day)
        if (as_of + dt.timedelta(days=1)).day != 1:
            raise ShapeError(f'датата „към“ не е край на месец: {as_of}')
        return 'ytd', year, month
    raise ShapeError(f'в заглавието няма период: {title[:120]}')


def currency(title):
    t = title.lower()
    euro, leva = 'в евро' in t, 'в лева' in t
    if euro == leva:
        raise ShapeError(f'валутата не се разбира от заглавието: {title[:160]}')
    return 'EUR' if euro else 'BGN'


def runs(chars):
    """The pieces of text in the order the PDF writes them: a new one at a change of font or line, at a jump back or
    over a gap."""
    out, last = [], None
    for c in chars:
        if (last is None or c['fontname'] != last['fontname'] or abs(c['top'] - last['top']) > 2
                or c['x0'] < last['x1'] - 1.0 or c['x0'] - last['x1'] > 1.5):
            out.append([c])
        else:
            out[-1].append(c)
        last = c
    return out


def pieces(chars, lefts):
    """runs(), with a number that was written in one piece with the name before it set apart: a long name runs over
    the edge of its column and the number starts after that edge."""
    for run in runs(chars):
        cut = None
        for left in lefts:
            if not run[0]['x0'] < left - 1 < run[-1]['x1']:
                continue
            cut = next((i for i, c in enumerate(run) if c['x0'] >= left - 0.5 and c['text'].strip()
                        and TAIL.fullmatch(''.join(x['text'] for x in run[i:]))), None)
            if cut:
                break
        if cut:
            yield run[:cut]
            yield run[cut:]
        else:
            yield run


def table_rows(page):
    """The rows of the one table of a page as lists of cell texts."""
    tables = page.find_tables()
    if not tables:
        return []
    if len(tables) > 1:
        raise ShapeError(f'страница {page.page_number}: {len(tables)} таблици')
    table = tables[0]
    edges = sorted({(c[0], c[2]) for c in table.cells})
    lefts = sorted({left for left, _ in edges})
    out = []
    for row in table.rows:
        top, bottom = row.bbox[1], row.bbox[3]
        inside = [c for c in page.chars if top <= (c['top'] + c['bottom']) / 2 < bottom
                  and table.bbox[0] - 1 <= c['x0'] < table.bbox[2]]
        cells = [[] for _ in lefts]
        for run in pieces(inside, lefts):
            text = ''.join(c['text'] for c in run)
            if not text.strip():
                continue
            start = next(c['x0'] for c in run if c['text'].strip())
            column = max((i for i, left in enumerate(lefts) if left <= start + 0.3), default=0)
            cells[column].append(text)
        if any(cells):
            out.append([squash(''.join(parts)) for parts in cells])
    return out


def header_roles(header):
    """The role of every column from the words of its heading, whatever their order and line breaks."""
    roles = []
    for i, text in enumerate(header):
        t = text.lower().replace(' ', '')
        month = next((n for n, name in enumerate(MONTHS, 1) if name in t), None)
        if 'рег' in t:
            roles.append('reg')
        elif 'лзза' in t:
            roles.append('name')
        elif 'в т.ч' in text.lower() or 'вт.ч' in t:
            roles.append('month')
        elif t.startswith('общо') or t.startswith('към'):
            roles.append('total')
        elif month:
            roles.append(f'm{month}')
        elif 'поред' in t:
            roles.append('seq')
        elif t.startswith('№') and 'рзок' in t:
            roles.append('oblast_no')
        elif t == 'рзок':
            roles.append('oblast')
        else:
            raise ShapeError(f'непозната колона {i + 1}: „{text}“')
    if len(set(roles)) != len(roles) or not {'reg', 'name', 'total', 'seq', 'oblast_no', 'oblast'} <= set(roles):
        raise ShapeError(f'колоните не са познати: {roles}')
    return roles


def amount(text, where):
    value = text.replace(' ', '').replace('−', '-')
    if not value:
        return None
    if not NUMBER.fullmatch(value):
        raise ShapeError(f'{where}: „{text}“ не е число')
    return Decimal(value.replace(',', '.'))


def is_data_row(cells):
    """A hospital, an oblast subtotal or the total: the heading above them has none of these. A heading column may be
    called just „Общо“, so a total row is one that also has a number."""
    if any(REG_NO.fullmatch(c.replace(' ', '')) or c.startswith('РЗОК ') for c in cells):
        return True
    return (any(TOTAL_ROW.fullmatch(c.lower()) for c in cells)
            and any(NUMBER.fullmatch(c.replace(' ', '')) for c in cells))


def read_pages(pdf):
    """(title of the first page, roles, the data rows of every page, the registration numbers in the text)."""
    title, roles, data, numbers = None, None, [], set()
    for page in pdf.pages:
        numbers |= set(REG_IN_TEXT.findall(page.extract_text() or ''))
        rows = table_rows(page)
        if not rows:
            if squash(page.extract_text()):
                raise ShapeError(f'страница {page.page_number} е с текст без таблица')
            raise ShapeError(f'страница {page.page_number} няма текстов слой')
        first = next((i for i, cells in enumerate(rows) if is_data_row(cells)), None)
        if first is None:
            raise ShapeError(f'страница {page.page_number}: таблица без редове с болници')
        if title is None:
            top = page.find_tables()[0].bbox[1]
            title = squash(page.crop((0, 0, page.width, top)).extract_text())
        if first:   # a page may repeat the heading or go on without it
            # a heading cell that spans two lines is read in both
            got = header_roles([squash(' '.join(dict.fromkeys(col))) for col in zip(*rows[:first])])
            if roles is not None and got != roles:
                raise ShapeError(f'страница {page.page_number}: различни колони')
            roles = got
        if roles is None:
            raise ShapeError('таблицата няма заглавен ред')
        data += [(page.page_number, cells) for cells in rows[first:]]
    return title, roles, data, numbers


def parse(data):
    """{category, form, year, month, as_of, currency, title, total, oblasts, hospitals}."""
    if not data.startswith(b'%PDF'):
        raise ShapeError('не е PDF')
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            title, roles, rows, in_text = read_pages(pdf)
    except ShapeError:
        raise
    except Exception as e:   # a cut or broken file
        raise ShapeError(f'PDF файлът не се чете: {type(e).__name__}: {e}') from e
    if not title or not rows:
        raise ShapeError('празен PDF')
    form, year, month = period(title)
    money = currency(title)
    values = [r for r in roles if r in ('total', 'month') or re.fullmatch(r'm\d+', r)]
    if form == 'ytd':
        if values not in (['total', 'month'], ['total']):   # the file of February 2020 has no column for the month
            raise ShapeError(f'очаквани са колони за общо и за месеца, има {values}')
    else:
        given = [int(r[1:]) for r in values[1:]]
        if values[0] != 'total' or not given or given != list(range(1, given[-1] + 1)):
            raise ShapeError(f'колоните по месеци не са поредни: {values}')
        month = given[-1]
    as_of = (dt.date(year + (month == 12), month % 12 + 1, 1) - dt.timedelta(days=1))

    total, oblasts, hospitals, oblast_no = None, {}, {}, None
    for page, cells in rows:
        row = dict(zip(roles, cells))
        where = f'страница {page}, „{row["name"] or " ".join(cells)[:60]}“'
        sums = {key: amount(row[key], where) for key in values}
        count = amount(row['seq'], where)
        reg = row['reg'].replace(' ', '')
        if not reg and TOTAL_ROW.fullmatch(row['name'].lower()):
            entry = dict(sums, count=count)
            if total is not None and total != entry:
                raise ShapeError(f'{where}: общият ред се различава между страниците')
            total = entry
        elif not reg and row['name'].startswith('РЗОК '):
            name = row['name'][5:].strip()
            entry = dict(sums, count=count)
            if oblasts.get(name, entry) != entry:
                raise ShapeError(f'{where}: редът на РЗОК се различава между страниците')
            oblasts[name] = entry
        elif REG_NO.fullmatch(reg) or (not reg and count is not None and row['name']):
            name = row['name']
            oblast = re.sub(r'^РЗОК\s+', '', row['oblast'])
            oblast_no = row['oblast_no']
            # in the yearly files the number of the РЗОК and its name are sometimes written in one piece
            if not oblast and (joined := re.fullmatch(r'(\d\d?)\s*РЗОК\s+(.+)', oblast_no)):
                oblast_no, oblast = joined.groups()
            if not name or not oblast or not re.fullmatch(r'\d\d?', oblast_no):
                raise ShapeError(f'{where}: липсва име, РЗОК или номер на РЗОК')
            # a hospital the source lists without a number is kept under its РЗОК and name, and marked as such
            key = reg or f'noreg:{oblast_no.zfill(2)}:{name}'
            if key in hospitals:
                raise ShapeError(f'{where}: рег. № {key} е два пъти')
            if sums['total'] is None:
                raise ShapeError(f'{where}: няма обща сума')
            hospitals[key] = dict(sums, reg_no=key, name=name, oblast=oblast, rzok_code=oblast_no.zfill(2),
                                  seq=None if count is None else int(count))
        else:
            raise ShapeError(f'{where}: непознат ред {cells}')
    # every registration number written in the document is a row we have read
    if lost := in_text - set(hospitals):
        raise ShapeError(f'рег. № от текста не са прочетени като редове: {sorted(lost)[:5]}')
    if total is None or not oblasts or not hospitals:
        raise ShapeError('липсва общият ред, редовете на РЗОК или болниците')
    result = dict(category=category(title), form=form, year=year, month=month, as_of=as_of, currency=money, title=title,
                  total=total, oblasts=oblasts, hospitals=hospitals)
    result['notes'] = verify(result, values)
    return result


def close(a, b, parts):
    """Printed sums are rounded: the sum of `parts` rounded numbers is within half a unit of each."""
    return abs(a - b) <= Decimal(parts + 1) / 2


def verify(result, values):
    """The notes about the file; a ShapeError when the amounts do not add up.

    The amounts are what is checked. A count in a heading that differs from the rows (the source hides rows without
    payments and still counts them) and a missing subtotal of a РЗОК are written down as they are: that every row
    of the document is read is proven by parse()."""
    hospitals, oblasts, total = list(result['hospitals'].values()), result['oblasts'], result['total']
    notes = []
    without = sorted({h['oblast'] for h in hospitals} - set(oblasts))
    if without:
        notes.append(f'в оригинала няма общ ред за РЗОК {", ".join(without)}')
    for name, row in oblasts.items():
        mine = [h for h in hospitals if h['oblast'] == name]
        numbered = sum(h['seq'] is not None for h in mine)
        if row['count'] is not None and row['count'] not in (len(mine), numbered):
            notes.append(f'РЗОК {name}: оригиналът брои {row["count"]} лечебни заведения, изброени са {len(mine)}')
        for key in values:
            got = sum((h[key] or 0) for h in mine)
            # an empty cell of a subtotal agrees with hospitals that add up to nothing; it stays empty
            if not close(row[key] or 0, got, len(mine)):
                raise ShapeError(f'РЗОК {name}, {key}: болниците дават {got}, редът казва {row[key]}')
    numbered = sum(h['seq'] is not None for h in hospitals)
    if total['count'] is not None and total['count'] not in (len(hospitals), numbered):
        notes.append(f'общият ред брои {total["count"]} лечебни заведения, изброени са {len(hospitals)}')
    for key in values:
        got = sum((h[key] or 0) for h in hospitals)
        if total[key] is None or not close(total[key], got, len(hospitals)):
            raise ShapeError(f'общият ред, {key}: болниците дават {got}, редът казва {total[key]}')
        if not without:
            got = sum((r[key] or 0) for r in oblasts.values())
            if not close(total[key], got, len(oblasts)):
                raise ShapeError(f'общият ред, {key}: РЗОК дават {got}, редът казва {total[key]}')
    if result['form'] == 'months':
        months = [v for v in values if v != 'total']
        for row in [total, *oblasts.values(), *hospitals]:
            got = sum((row[m] or 0) for m in months)
            if not close(row['total'], got, len(months)):
                raise ShapeError(f'{row.get("name", "обобщен ред")}: месеците дават {got}, общото е {row["total"]}')
    return notes
