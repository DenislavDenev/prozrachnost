"""The open data portal of the Prosecutor's office (opendata.prb.bg): a catalogue (JSON) and six Excel reports a year.

Two layouts are known. Reports 1, 2, 3, 5 and 6 are «показател × три години»; report 4 is «глава от НК × три мерки»
for one year. Anything else is a ShapeError."""
import hashlib
import io
import json
import re
import zipfile
from decimal import Decimal

import openpyxl

from .pipeline import ShapeError

REPORTS = {1: 'Преписки по следствения надзор', 2: 'Преписки по надзора за законност', 3: 'Досъдебни производства',
           4: 'Досъдебни производства по глави от НК', 5: 'Осъдени и оправдани лица', 6: 'Съдебни актове за изпълнение'}
_HEADING = {1: 'преписките по следствения надзор', 2: 'преписките по надзора за законност',
            3: 'досъдебните производства', 4: 'глави от нк', 5: 'осъдени и оправдани', 6: 'съдебни актове, получени'}
CHAPTERS = ['първа', 'втора', 'трета', 'четвърта', 'пета', 'шеста', 'седма', 'осма', 'осма „а“', 'девета', 'девета „а“',
            'десета', 'единадесета', 'дванадесета', 'тринадесета', 'четиринадесета']
MEASURES = ('Новообразувани досъдебни производства', 'Прокурорски актове, внесени в съда',
            'Лица по внесените в съда прокурорски актове')
# the three kinds of acts add up to all acts brought to court (report 3)
ACTS = 'Прокурорски актове, внесени в съда'
ACT_PARTS = ('обвинителни актове', 'предложения за споразумение', 'предложения по чл.78а НК')
# Totals that do not add up in the original itself, by the sha256 of the exact file: (measure, total row, sum of the
# chapters). The numbers are kept as published and the page says so. Any other difference stops the import.
KNOWN_MISMATCH = {
    # report 4 for 2023, resource 219: the chapters give 30 369 persons, the total row and report 3 say 30 360
    'f35d3f626c030830ecc5820ec5d8823247f2d5bc8069b3ef3fb0b4d5cdd41712': {(MEASURES[2], 30360, 30369)},
}


def catalogue(raw):
    """[{id, report (1-6), year}], checked: every year lists each of the six reports once."""
    try:
        years = json.loads(raw.decode('utf-8'))
        out = []
        for y in years:
            year = int(y['name'])
            for d in y['data']:
                m = re.match(r'([1-6])\.', d['rtName'])
                if not m or d['fileType'] != 'Excel' or int(d['toYear']) != year or d['toMonth'] != '12' \
                        or d['fromMonth'] != '1':
                    raise ShapeError(f'непозната справка в каталога: {d["rtName"]!r} ({d["fileType"]}, {d["toYear"]})')
                out.append({'id': int(d['id']), 'report': int(m.group(1)), 'year': year})
    except ShapeError:
        raise
    except (ValueError, KeyError, TypeError) as e:
        raise ShapeError(f'каталогът на ПРБ не е в познатия вид: {e}') from e
    if not out or sorted((o['year'], o['report']) for o in out) != sorted(
            (y, r) for y in {o['year'] for o in out} for r in REPORTS):
        raise ShapeError('каталогът на ПРБ няма точно по една от шестте справки за всяка година')
    return out


def number(text):
    """(value, share, footnote): «11 115 *», «6 860 (32.7%)», «95.6%» (a share, 0.956) or a plain number."""
    if isinstance(text, bool) or text is None:
        raise ShapeError(f'не е число: {text!r}')
    if isinstance(text, (int, float)):
        return Decimal(str(text)), None, False
    m = re.fullmatch(r'\s*(\d{1,3}(?:[   ]?\d{3})*|\d+)(?:[.,](\d+))?\s*(%)?\s*(?:\(\s*([\d.,]+)\s*%\s*\))?\s*(\*)?\s*', text)
    if not m:
        raise ShapeError(f'не е число: {text!r}')
    whole, fraction, percent, share, star = m.groups()
    value = Decimal(re.sub(r'\D', '', whole) + ('.' + fraction if fraction else ''))
    if percent:
        value /= 100
    return value, (Decimal(share.replace(',', '.')) / 100 if share else None), bool(star)


def _rows(raw):
    try:
        book = openpyxl.load_workbook(io.BytesIO(raw), data_only=True, read_only=False)
    except (zipfile.BadZipFile, KeyError, OSError, ValueError) as e:
        raise ShapeError(f'файлът не е Excel: {e}') from e
    if len(book.worksheets) != 1:
        raise ShapeError(f'очаква се един лист, а са {len(book.worksheets)}')
    rows = []
    for row in book.worksheets[0].iter_rows(values_only=True):
        cells = [c.strip() if isinstance(c, str) else c for c in row]
        while cells and cells[-1] in (None, ''):
            cells.pop()
        if cells:
            rows.append(cells)
    return rows


def parse(raw, report, year):
    """{key: {'indicator', 'year', 'value', 'share', 'footnote', 'n'}} of one report."""
    rows = _rows(raw)
    if len(rows) < 3 or _HEADING[report] not in str(rows[0][0]).lower():
        raise ShapeError(f'справка {report}: непознато заглавие {rows[:1]}')
    header, body = rows[1], rows[2:]
    out = {}

    def put(indicator, when, cell, n):
        value, share, star = number(cell)
        key = f'{when}|{indicator}'
        if key in out:
            raise ShapeError(f'справка {report}: повторен показател {indicator!r}')
        out[key] = {'indicator': indicator, 'year': when, 'value': value, 'share': share, 'footnote': star, 'n': n,
                    'mismatch': False}

    if report == 4:
        if len(header) != 4 or header[0] != 'Глави от НК' or str(year) not in str(rows[0][0]):
            raise ShapeError(f'справка 4: непозната глава на таблицата {header}')
        total, i, n, chapters, sums = None, 0, 0, [], [Decimal(0)] * 3
        while i < len(body):
            row, n = body[i], n + 1
            if len(row) != 4:
                raise ShapeError(f'справка 4: непознат ред {row}')
            label = re.sub(r'\s+', ' ', str(row[0]))
            if label == 'Общо' and total is None and not chapters:
                total, name = [number(c)[0] for c in row[1:]], 'Общо'
                i += 1
            elif label.startswith('Глава ') and i + 1 < len(body) and len(body[i + 1]) == 1:
                chapters.append(label.removeprefix('Глава '))
                sums = [s + number(c)[0] for s, c in zip(sums, row[1:])]
                name = f'{label}. {re.sub(chr(92) + "s+", " ", str(body[i + 1][0]))}'
                i += 2
            else:
                raise ShapeError(f'справка 4: непознат ред {row}')
            for measure, cell in zip(MEASURES, row[1:]):
                put(f'{measure}: {name}', year, cell, n)
        if chapters != CHAPTERS:
            raise ShapeError(f'справка 4: очакват се {len(CHAPTERS)} глави от НК, а са {chapters}')
        if total is None:
            raise ShapeError('справка 4: няма ред «Общо»')
        wrong = {(m, int(t), int(x)) for m, t, x in zip(MEASURES, total, sums) if t != x}
        if wrong and wrong != KNOWN_MISMATCH.get(hashlib.sha256(raw).hexdigest()):
            raise ShapeError(f'справка 4: сборът на главите {sums} не е общият ред {total}')
        for measure, _, _ in wrong:
            out[f'{year}|{measure}: Общо']['mismatch'] = True
        return out

    years = [re.fullmatch(r'(\d{4})\sг\.', str(c)) for c in header[1:]]
    if len(header) != 4 or not str(header[0]).startswith('Показатели') or not all(years) \
            or [int(m.group(1)) for m in years] != [year - 2, year - 1, year]:
        raise ShapeError(f'справка {report}: непознати колони {header}')
    group, n = None, 0
    for row in body:
        label = re.sub(r'\s+', ' ', str(row[0]))
        if len(row) == 1:
            if label.startswith('*'):      # a footnote below the table
                continue
            if label.endswith(':'):
                group = label.rstrip(':')
                continue
            raise ShapeError(f'справка {report}: непознат ред {row}')
        if len(row) != 4:
            raise ShapeError(f'справка {report}: редът няма три стойности {row}')
        n += 1
        for when, cell in zip((year - 2, year - 1, year), row[1:]):
            put(f'{group}: {label}' if group else label, when, cell, n)
    if not out:
        raise ShapeError(f'справка {report}: няма редове')
    if report == 3:
        for when in (year - 2, year - 1, year):
            try:
                whole = out[f'{when}|{ACTS}']['value']
                parts = sum(out[f'{when}|{p}']['value'] for p in ACT_PARTS)
            except KeyError as e:
                raise ShapeError(f'справка 3: липсва показател {e}') from e
            if whole != parts:
                raise ShapeError(f'справка 3, {when}: видовете актове дават {parts}, а общо са {whole}')
    return out
