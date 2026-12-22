"""The load and the load forecast of ЕСО, from load_plus_forecast.json.php as the archive of Наблюдател keeps it: one
series per day named DD.MM.YYYY, about ten days of measured load and about nine of forecast. The page of ЕСО says the
current day is not shown, so a day before the read is measured and a day after it is forecast."""
import datetime as dt
import json
import math

from . import hours
from .pipeline import ShapeError

KEYS = {'name', 'lineWidth', 'marker', 'color', 'data'}
REACH = dt.timedelta(days=20)   # a series further from the read than this is not what we know
# ЕСО publishes operational values and some are impossible (255923 MW on 06.10.2026). They are kept as they are and
# marked; a marked hour counts in no sum. The measured load of the country stays well inside these bounds.
LOWEST, HIGHEST = 1500, 9000


def suspect(mw):
    return not LOWEST <= mw <= HIGHEST


def parse(raw, read_at):
    """{'actual': {day: [MW]}, 'forecast': {day: [MW]}, 'incomplete': [day]}.

    A day is taken only with exactly as many values as it has hours: with a value missing the source does not say which
    hour it is, so the whole day waits for a later read."""
    try:
        series = json.loads(raw.decode('utf-8-sig'))
    except (UnicodeDecodeError, ValueError) as e:
        raise ShapeError(f'отговорът на ЕСО не е JSON: {e}') from None
    if not isinstance(series, list) or not series:
        raise ShapeError('отговорът на ЕСО не е списък от дни')
    today = read_at.astimezone(hours.SOFIA).date()
    out = {'actual': {}, 'forecast': {}, 'incomplete': []}
    seen = set()
    for item in series:
        if not isinstance(item, dict) or set(item) != KEYS:
            raise ShapeError(f'непознат вид серия: {sorted(item) if isinstance(item, dict) else type(item).__name__}')
        try:
            day = dt.datetime.strptime(item['name'], '%d.%m.%Y').date()
        except (TypeError, ValueError):
            raise ShapeError(f'серия с име {item["name"]!r} вместо дата') from None
        if day in seen or abs(day - today) > REACH:
            raise ShapeError(f'повторен или далечен ден: {item["name"]}')
        seen.add(day)
        values = item['data']
        if not isinstance(values, list) or not all(type(v) in (int, float) and math.isfinite(v) for v in values):
            raise ShapeError(f'{item["name"]}: стойности, които не са числа')
        if day == today:   # the source says it does not show today; an unfinished day is not measured load
            continue
        if len(values) != len(hours.of_day(day)):
            out['incomplete'].append(day)
            continue
        out['actual' if day < today else 'forecast'][day] = values
    if not any(d < today for d in seen):
        raise ShapeError('няма нито един изминал ден')
    return out


def rows(values):
    """{hour number from 1: {'mw': text}} for one day; text, so that reading it back from the database compares equal."""
    return {str(n): {'mw': str(v)} for n, v in enumerate(values, 1)}
