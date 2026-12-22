"""Приложение №1 of the monthly bulletin of Агенция по заетостта: registered unemployment by oblast. It comes as XLSX,
XLS or PDF with the same table; each is read into a grid of cells, and one parser takes the grid.

The columns are found by the words of their headers, never by position: 2019 has one column more than 2026. An unknown
header, a missing one, an oblast too few or a sum that does not give „За страната" refuses the whole file, except a
difference that is in the original itself and is written here by the sha256 of its file."""
import hashlib
import io
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from . import places
from .pipeline import ShapeError

MONTHS = ['януари', 'февруари', 'март', 'април', 'май', 'юни', 'юли', 'август', 'септември', 'октомври', 'ноември', 'декември']
COUNTS = ('registered', 'delta', 'hired', 'youth', 'long_term', 'vacancies')
FIELDS = (*COUNTS, 'rate', 'rate_delta')
COUNTRY = 'За страната'
# differences inside the original: {sha256 of the file: {column: (sum over the oblasts, „За страната")}}. The numbers
# stay as published and the country row names the column.
KNOWN = {
    # July 2026, prilojenie-ei1.pdf: the 28 rows of vacancies give 197 more than „За страната"
    'a66a8af6307eacd1b8dbbfe625dad268452c02e10f96e47f2389ae12283953a9': {'vacancies': (8956, 8759)},
}


def grid(raw, ext):
    """The first table of the file as a list of rows of cells."""
    try:
        if ext == 'xlsx':
            import openpyxl
            ws = openpyxl.load_workbook(io.BytesIO(raw), data_only=True).worksheets[0]
            return [list(row) for row in ws.iter_rows(values_only=True)]
        if ext == 'xls':
            import xlrd
            ws = xlrd.open_workbook(file_contents=raw).sheet_by_index(0)
            return [ws.row_values(i) for i in range(ws.nrows)]
        if ext == 'pdf':
            import pdfplumber
            with pdfplumber.open(io.BytesIO(raw)) as pdf:
                table = [row for page in pdf.pages for row in (page.extract_table() or [])]
            if not table:
                raise ShapeError('в PDF файла няма таблица (сканиран?)')
            return table
    except ShapeError:
        raise
    except Exception as e:   # a damaged file, or an HTML page instead of one
        raise ShapeError(f'файлът не се чете като {ext}: {e}') from None
    raise ShapeError(f'непознат формат: {ext}')


def text(v):
    return '' if v is None else ' '.join(str(v).split())


def number(v, integral):
    """A cell as a number. A minus separated by a space („- 52") is a sign; an empty cell is an error, not zero."""
    s = text(v).replace(' ', '').replace('−', '-').replace(',', '.')
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ShapeError(f'не е число: {v!r}') from None
    if not d.is_finite() or (integral and d != d.to_integral_value()):
        raise ShapeError(f'неочаквано число: {v!r}')
    return int(d) if integral else d.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def field_of(top, sub):
    if 'регистрирани' in top:
        return 'delta' if 'прираст' in sub else 'registered'
    if 'постъпили' in top:
        return 'hired'
    if 'до 29' in top:
        return 'youth'
    if 'над 1 г' in top:
        return 'long_term'
    if 'свободни' in top:
        return None if 'за едно работно място' in sub else 'vacancies'   # unemployed per vacancy is derived
    if 'равнище' in top:
        return 'rate_delta' if 'прираст' in sub else 'rate'
    raise ShapeError(f'непозната колона: {top!r} / {sub!r}')


def columns(cells, head, first):
    """{field: column} from the header rows cells[head:first]. A column without any data is not a column."""
    width = max(len(r) for r in cells)
    found, top = {}, ''
    for c in range(1, width):
        above = text(cells[head][c]) if c < len(cells[head]) else ''
        top = above.lower() or top
        if not any(c < len(r) and text(r[c]) for r in cells[first:first + 29]):
            continue
        sub = ' '.join(text(r[c]) for r in cells[head + 1:first] if c < len(r) and text(r[c])).lower()
        field = field_of(top, sub)
        if field is None:
            continue
        if field in found:
            raise ShapeError(f'две колони за {field}')
        found[field] = (c, sub)
    missing = set(FIELDS) - set(found)
    if missing:
        raise ShapeError(f'липсват колони: {", ".join(sorted(missing))}')
    return found


def parse(raw, ext, year, month):
    """{key: row} for the country and the 28 oblasts of the month (year, month). The month the header states must be
    the month asked for."""
    cells = grid(raw, ext)
    head = next((i for i, r in enumerate(cells) if r and text(r[0]) == 'Област'), None)
    first = next((i for i, r in enumerate(cells) if r and text(r[0]) == COUNTRY), None)
    if head is None or first is None or first <= head:
        raise ShapeError('няма заглавен ред „Област" или ред „За страната"')
    cols = columns(cells, head, first)
    stated = cols['registered'][1]
    if not re.search(rf'{MONTHS[month - 1]}\s*{year}', stated):
        raise ShapeError(f'файлът е за „{stated}", а не за {MONTHS[month - 1]} {year}')
    previous = MONTHS[month - 2]
    if previous not in cols['delta'][1] or str(year if month > 1 else year - 1) not in cols['delta'][1]:
        raise ShapeError(f'прирастът не е спрямо предишния месец: „{cols["delta"][1]}"')

    rows, oblasts = {}, []
    for r in cells[first:]:
        name = text(r[0]) if r else ''
        if not name or name.startswith(('Източник', '*')):
            break
        key = 'country' if name == COUNTRY else places.oblast(name)
        if key != 'country':
            oblasts.append(key)
        if key in rows:
            raise ShapeError(f'повторен ред: {name}')
        row = {f: number(r[cols[f][0]], f in COUNTS) for f in FIELDS}
        if not 0 <= row['rate'] <= 100 or min(row[f] for f in COUNTS if f != 'delta') < 0:
            raise ShapeError(f'невъзможна стойност в реда {name}')
        rows[key] = dict(row, mismatch='')
    places.all_present(oblasts)
    known = KNOWN.get(hashlib.sha256(raw).hexdigest(), {})
    for f in COUNTS:
        total = sum(rows[o][f] for o in places.OBLASTS)
        if total != rows['country'][f]:
            if known.get(f) == (total, rows['country'][f]):
                rows['country']['mismatch'] = ' '.join([*rows['country']['mismatch'].split(), f])
                continue
            raise ShapeError(f'{f}: сборът по области е {total}, а „За страната" е {rows["country"][f]}')
    return rows
