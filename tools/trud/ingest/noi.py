"""The six datasets of НОИ on data.egov.bg: a value per territorial office (ТП, one per oblast) and year. The answer of
getResourceData is a table: a header of years, „Общо", the offices, and in some sets rows that are not offices."""
import json
import re

from . import places
from .pipeline import ShapeError

DATASETS = {   # key: (dataset uri, what one value is)
    'pensions': ('e15dc0ff-ffdc-4fc0-9e78-61953436f9b5', 'брой пенсии, средномесечно'),
    'pensioners': ('3eab3ab2-80f2-4ef3-ab24-39658918c82f', 'брой пенсионери, средномесечно'),
    'unemployment': ('a032dac8-6d25-46bc-8c62-dfb8f5494eac', 'брой лица с обезщетение за безработица'),
    'maternity': ('046fc58c-21e6-4863-baa0-75e31999c663', 'брой лица с обезщетение за майчинство'),
    'sick_general': ('12aa3751-d73d-4e94-a9da-f55cb3df41d7', 'брой лица с обезщетение за болест (общо заболяване)'),
    'sick_work': ('e00fda78-7b74-4e2b-b5e0-b09c378362d7', 'брой лица с обезщетение за трудова злополука или болест'),
}
TOTAL, ABROAD, FOREIGN = 0, 29, 30   # tp_no of the rows that are not offices
FOREIGN_NAME = 'Граждани на други държави'
# In these years „Общо" of the unemployment set does not include the row of the citizens of other states, although in
# 2020-2022 and 2024 it does: the difference is exactly that row (resource ddef177b, version 11, read 22.12.2026).
# The numbers stay as published; the years are marked.
TOTAL_WITHOUT_FOREIGN = {('unemployment', 2023), ('unemployment', 2025)}


def parse(raw, dataset):
    """{'<tp_no>/<year>': {'tp_no', 'tp_name', 'oblast', 'year', 'value', 'excludes_foreign'}}."""
    try:
        answer = json.loads(raw)
        table = answer['data']
        head, body = table[0], table[1:]
        ok = answer['success'] is True
    except (ValueError, KeyError, IndexError, TypeError):
        raise ShapeError('отговорът не е таблица от data.egov.bg') from None
    if not ok or head[:1] != ['ТП на НОИ'] or not body:
        raise ShapeError(f'непозната заглавка: {head[:3]}')
    if not all(re.fullmatch(r'20\d\d', y) for y in head[1:]) or [int(y) for y in head[1:]] != list(range(2010, 2010 + len(head) - 1)):
        raise ShapeError(f'колоните не са поредни години от 2010: {head[1:]}')
    years = [int(y) for y in head[1:]]

    offices = {}
    for r in body:
        if len(r) != len(head):
            raise ShapeError(f'ред с {len(r)} колони вместо {len(head)}')
        name = ' '.join(r[0].split())
        m = re.fullmatch(r'(\d{1,2})\. ?(.+)', name)
        if name == 'Общо':
            number, label, oblast = TOTAL, 'Общо', None
        elif m and int(m[1]) == ABROAD and m[2] == 'Международни спогодби/договори':
            number, label, oblast = ABROAD, m[2], None
        elif name == FOREIGN_NAME and dataset == 'unemployment':
            number, label, oblast = FOREIGN, name, None
        elif m and 1 <= int(m[1]) <= 28:
            number, oblast = int(m[1]), places.oblast(m[2])
            label = oblast
        else:
            raise ShapeError(f'непознат ред: {name}')
        if number in offices:
            raise ShapeError(f'повторен ред: {name}')
        for v in r[1:]:
            if v != '' and not re.fullmatch(r'\d+', v):
                raise ShapeError(f'не е брой: {v!r} ({name})')
        offices[number] = (label, oblast, [int(v) if v != '' else None for v in r[1:]])

    if TOTAL not in offices:
        raise ShapeError('няма ред „Общо"')
    places.all_present([o for _, o, _ in offices.values() if o])
    marked = set()
    for i, year in enumerate(years):
        total = offices[TOTAL][2][i]
        parts = sum(v[2][i] or 0 for n, v in offices.items() if n != TOTAL)
        if total == parts:
            continue
        foreign = offices[FOREIGN][2][i] if FOREIGN in offices else None
        if (dataset, year) in TOTAL_WITHOUT_FOREIGN and foreign is not None and parts - foreign == total:
            marked.add(year)
            continue
        raise ShapeError(f'{dataset} {year}: „Общо" е {total}, а сборът на редовете е {parts}')

    return {f'{n}/{year}': {'tp_no': n, 'tp_name': label, 'oblast': oblast, 'year': year, 'value': values[i],
                            'excludes_foreign': n == TOTAL and year in marked}
            for n, (label, oblast, values) in offices.items() for i, year in enumerate(years)}
