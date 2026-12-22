"""The production of ЕСО by hour and kind of power plant: /doc/?generation_per_day&date=DD.MM.YYYY, an HTML page with the
series written as a JavaScript literal. It is read with a strict pattern, never evaluated; anything the pattern does not
cover stops the day."""
import datetime as dt
import re
from decimal import Decimal

from . import hours
from .pipeline import ShapeError

# the names of ЕСО and our codes; a new or a missing name stops the import
FUELS = {'АЕЦ': 'nuclear', 'Кондензационни ТЕЦ': 'tec_cond', 'Топлофикационни ТЕЦ': 'tec_heat',
         'Заводски ТЕЦ': 'tec_factory', 'ВЕЦ': 'hydro', 'Малки ВЕЦ': 'hydro_small', 'ВяЕЦ': 'wind', 'ФЕЦ': 'solar',
         'Био ЕЦ': 'bio', 'ССЕБ - разреждане': 'battery'}
FIRST_DAY = dt.date(2021, 4, 6)   # the first whole day the source gives (probed 22.12.2026)

X = re.compile(r'var xValues = \[([0-9,\s]*)\];')
SERIES = re.compile(r'var series = \[(.*?)\]\.reverse\(\)', re.S)
ITEM = re.compile(r"\{name: '([^'\\]*)', y: \[([^\]]*)\], color: '#[0-9a-fA-F]{6}'\}")
NUMBER = re.compile(r'-?\d+(\.\d+)?')


def value(token):
    """A number, or None for what the source itself leaves empty (null) or broken (NaN). Never 0."""
    token = token.strip()
    if token in ('null', 'NaN'):
        return None
    if not NUMBER.fullmatch(token):
        raise ShapeError(f'непозната стойност {token[:40]!r}')
    return Decimal(token)


def parse(raw, day):
    """{code: [MW or None]} for one finished day, or None when the source has no data for it."""
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError as e:
        raise ShapeError(f'страницата на ЕСО не е UTF-8: {e}') from None
    title = f'Генерация на ЕЕС за дата: {day:%d.%m.%Y}'
    x, series = X.search(text), SERIES.search(text)
    if title not in text or not x or not series:
        raise ShapeError(f'страницата не е производството за {day:%d.%m.%Y}')
    found = {}
    for name, values in ITEM.findall(series[1]):
        if name not in FUELS or FUELS[name] in found:
            raise ShapeError(f'непознат или повторен вид централа {name!r}')
        found[FUELS[name]] = [value(v) for v in values.split(',')] if values.strip() else []
    if ITEM.sub('', series[1]).strip(' \t\r\n,'):
        raise ShapeError('в сериите има нещо, което не се разпознава')
    if set(found) != set(FUELS.values()):
        raise ShapeError(f'липсва вид централа: {sorted(set(FUELS.values()) - set(found))}')
    if all(v is None for values in found.values() for v in values):
        return None
    expected = hours.of_day(day)
    wrong = {code: len(v) for code, v in found.items() if len(v) != len(expected)}
    if wrong:
        raise ShapeError(f'{day:%d.%m.%Y} има {len(expected)} часа, а сериите {sorted(set(wrong.values()))}')
    # the source writes local times; on the day the clock goes back it repeats one moment, so the wall clock is compared
    clock = [dt.datetime.fromtimestamp(int(v) / 1000, hours.SOFIA).replace(tzinfo=None, fold=0)
             for v in x[1].split(',') if v.strip()]
    if clock != [h.astimezone(hours.SOFIA).replace(tzinfo=None, fold=0) for h in expected]:
        raise ShapeError(f'{day:%d.%m.%Y}: часовете на оста не са часовете на деня')
    return found


def rows(found):
    return {f'{code}|{n}': {'mw': None if v is None else str(v)}
            for code, values in found.items() for n, v in enumerate(values, 1)}


def hold_when(old, new):
    """Values are corrected every day; a read is suspicious only when it has lost numbers it had."""
    return sum(1 for k, v in old.items() if v['mw'] is not None and (new.get(k) or {}).get('mw') is None)
