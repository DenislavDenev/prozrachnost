"""The workbook of НСИ with the average annual gross wage of the employees, in euro, by statistical region and oblast
(Labour_2.2.2_EUR.xlsx). A region row is followed by its oblasts, written with a leading dash."""
import io

from . import places
from .pipeline import ShapeError

TITLE = 'СРЕДНА ГОДИШНА ЗАПЛАТА НА НАЕТИТЕ ЛИЦА'
REGIONS = {'Северозападен район': 'BG31', 'Северен централен район': 'BG32', 'Североизточен район': 'BG33',
           'Югоизточен район': 'BG34', 'Югозападен район': 'BG41', 'Южен централен район': 'BG42'}


def parse(raw):
    """{'<level>/<name>/<year>': {'level', 'name', 'nuts', 'oblast', 'year', 'wage'}}."""
    try:
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
        cells = [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]
    except Exception as e:
        raise ShapeError(f'файлът не се чете като xlsx: {e}') from None

    def first(r):
        return ' '.join(str(r[0]).split()) if r and r[0] is not None else ''

    flat = [' '.join(first(r).split()) for r in cells]
    if not any(' '.join(t.split()).startswith(TITLE) for t in flat) or '(евро)' not in flat:
        raise ShapeError('не е таблицата на годишните заплати в евро')
    head = next((i for i, t in enumerate(flat) if t == 'Статистически райони / Области'), None)
    if head is None or head + 1 >= len(cells):
        raise ShapeError('няма заглавен ред')
    years = [y for y in cells[head + 1][1:] if y is not None]
    if not years or any(not isinstance(y, int) for y in years) or years != list(range(years[0], years[0] + len(years))):
        raise ShapeError(f'колоните не са поредни години: {years}')

    out, oblasts, regions, region = {}, [], [], None
    for r, name in zip(cells[head + 2:], flat[head + 2:]):
        if not name:
            continue
        if name.startswith('-'):
            if region is None:
                raise ShapeError(f'област преди район: {name}')
            label = places.oblast(name.lstrip('- '))
            level, nuts, ob = 'oblast', REGIONS[region], label
            oblasts.append(label)
        elif name in REGIONS:
            region, label, level, nuts, ob = name, name, 'region', REGIONS[name], None
            regions.append(name)
        else:
            raise ShapeError(f'непознат ред: {name}')
        values = r[1:1 + len(years)]
        if any(v is not None for v in r[1 + len(years):]):
            raise ShapeError(f'стойности извън годините в реда {name}')
        for year, v in zip(years, values):
            if v is not None and (not isinstance(v, (int, float)) or v != int(v) or v <= 0):
                raise ShapeError(f'не е заплата: {v!r} ({name})')
            out[f'{level}/{label}/{year}'] = {'level': level, 'name': label, 'nuts': nuts, 'oblast': ob, 'year': year,
                                              'wage': None if v is None else int(v)}
    places.all_present(oblasts)
    if sorted(regions) != sorted(REGIONS):
        raise ShapeError(f'районите не са шест различни: {regions}')
    return out
