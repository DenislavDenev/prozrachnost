"""The regulated price of natural gas by month: the table of „Булгаргаз“ with the decision of КЕВР for every month."""
import html
import re
from decimal import Decimal

from .pipeline import ShapeError

MONTHS = ('Януари', 'Февруари', 'Март', 'Април', 'Май', 'Юни', 'Юли', 'Август', 'Септември', 'Октомври', 'Ноември', 'Декември')
HEADER = ['Период', 'цена/MWh (без акциз и ДДС)', 'Основание за цената на природния газ']
PRICE = re.compile(r'(\d+\.\d{2}) €(?: / (\d+\.\d{2}) лв\.)?')


def cells(row):
    return [' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', c)).split())
            for c in re.findall(r'<t[hd]\b[^>]*>(.*?)</t[hd]>', row, re.S)]


def parse(raw):
    """{'2026-11': {'eur': '58.43', 'bgn': None, 'decision': 'Решение на КЕВР …'}}"""
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError as e:
        raise ShapeError(f'страницата на Булгаргаз не е UTF-8: {e}') from None
    tables = re.findall(r'<table\b.*?</table>', text, re.S)
    if len(tables) != 1:
        raise ShapeError(f'очаквана е една таблица, има {len(tables)}')
    found = [cells(r) for r in re.findall(r'<tr\b[^>]*>(.*?)</tr>', tables[0], re.S)]
    if len(found) < 3 or len(found[0]) != 1 or 'Цени на природния газ' not in found[0][0] or found[1] != HEADER:
        raise ShapeError('таблицата с цените е с друг вид')
    out, year, last = {}, None, None
    for row in found[2:]:
        if len(row) == 1 and re.fullmatch(r'20\d\d', row[0]):
            year = int(row[0])
            continue
        if len(row) != 3:
            raise ShapeError(f'непознат ред: {row}')
        name, _, y = row[0].partition(' ')
        price = PRICE.fullmatch(row[1])
        if name not in MONTHS or y != str(year) or not price or not row[2].startswith('Решение на КЕВР'):
            raise ShapeError(f'непознат ред: {row}')
        month = f'{year}-{MONTHS.index(name) + 1:02d}'
        if last is not None and month >= last:
            raise ShapeError(f'месеците не са по ред: {month} след {last}')
        last = month
        out[month] = {'eur': str(Decimal(price[1])), 'bgn': str(Decimal(price[2])) if price[2] else None,
                      'decision': row[2]}
    if not out:
        raise ShapeError('таблицата с цените е празна')
    return out
