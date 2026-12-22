"""The air data of ИАОС on data.egov.bg (organisation 76), from the answers of getResourceData that Наблюдател keeps.

Two kinds of resources. The daily bulletin: one row for each station with an exceedance, its value as how many times
the threshold in the column header ("ФПЧ10-ПС за СДН-50.0 µg/m3") was exceeded; a day without any says so in one
row. The quarterly table of one pollutant: a title row with the period and the unit, a header, one row per station
with counts of data and of exceedances, the highest and the mean value. The columns differ between quarters, so they
are read by name; a column or title that is not known stops the import of that resource."""
import datetime as dt
import html
import json
import re
from decimal import Decimal, InvalidOperation

from .pipeline import ShapeError

NO_EXCEEDANCE = 'Не са регистрирани превишения на нормите'
BULLETIN_DAY = re.compile(r'(\d{2})\.(\d{2})\.(\d{4}) г\. - Данни за периода от 00:00 часа до 24:00 часа')
# the names of the thresholds in the bulletin header -> the averaging they are about
THRESHOLDS = {'ПС за СЧН': '1h', 'ПС за СДН': '24h', '8ч норма': '8h', 'ПИН': '1h'}
BULLETIN_POLLUTANTS = {'SO2': 'SO2', 'NO2': 'NO2', 'ФПЧ10': 'PM10', 'CO': 'CO', 'O3': 'O3'}
BULLETIN_HEAD = re.compile(r'(SO2|NO2|ФПЧ10|CO|O3)-(ПС за СЧН|ПС за СДН|8ч норма|ПИН)-(\d+(?:\.\d+)?) (µg/m3|mg/m3)')

# the quarterly tables: the columns, by their names
STATION_COLUMNS = ('Име на български език', 'Пункт за мониторинг')
COUNT_COLUMNS = {'Брой СЧ': 'hours', 'Брой СЧ данни': 'hours', 'Брой СД': 'days', 'Брой 8ч данни': 'means_8h',
                 'Брой 8ч. данни': 'means_8h'}
# "Брой превишения на <threshold name> <value>" -> the metric
OVER = {'СЧН': 'over', 'СДН': 'over', 'ПС': 'over', 'ГОП': 'over_upper_assessment', 'АП': 'over_alert',
        'ППН': 'over_alert', 'ПИН': 'over_info', 'СДН+ДО': 'over_tolerance'}
PERIOD = re.compile(r'за периода (?:от )?(\d{2}\.\d{2})(?:\.(\d{4}))?\.? ?(?:до|-) ?(\d{2}\.\d{2})\.(\d{4})')


def number(text, what, integer=False):
    """None for an empty cell; anything else must be a number that is not negative."""
    text = text.strip()
    if not text:
        return None
    try:
        v = Decimal(text)
    except InvalidOperation:
        raise ShapeError(f'{what}: не е число: {text!r}') from None
    if not v.is_finite() or v < 0 or (integer and v != v.to_integral_value()):
        raise ShapeError(f'{what}: невалидно число {text!r}')
    return v


def table(raw):
    """The rows of one answer of getResourceData; [] for a resource the portal holds no data for."""
    try:
        answer = json.loads(raw)
    except ValueError:
        raise ShapeError('Отговорът не е JSON') from None
    if not isinstance(answer, dict) or answer.get('success') is not True:
        raise ShapeError('data.egov.bg не отговори с success')
    data = answer.get('data')
    if data in (None, []):
        return []
    if not isinstance(data, list) or not all(isinstance(r, list) and all(isinstance(c, str) for c in r) for r in data):
        raise ShapeError('Данните не са редове от текстове')
    return data


def station_name(text):
    """The name of a station as written, with the spaces and the dash between town and place made one way, so that
    the bulletins and the quarterly tables agree. Nothing else is guessed."""
    return re.sub(r'\s*-\s*', ' - ', ' '.join(text.split()))


def bulletin_day(resource_name):
    m = BULLETIN_DAY.fullmatch(' '.join(resource_name.split()))
    if not m:
        raise ShapeError(f'Непознато име на дневен бюлетин: {resource_name!r}')
    try:
        return dt.date(int(m[3]), int(m[2]), int(m[1]))
    except ValueError:
        raise ShapeError(f'Невалидна дата: {resource_name!r}') from None


def parse_bulletin(rows):
    """[(station, pollutant, averaging, ratio, threshold, unit)]; [] is a day without exceedances. SO2 has two
    columns, one for the hourly and one for the daily threshold."""
    if len(rows) < 2:
        raise ShapeError('Бюлетинът е без редове')
    head = [' '.join(c.split()) for c in rows[0]]
    if not head or head[0] != 'Населено място / Пункт':
        raise ShapeError(f'Непознати колони: {head}')
    columns = []
    for cell in head[1:]:
        m = BULLETIN_HEAD.fullmatch(cell)
        if not m:
            raise ShapeError(f'Непозната колона: {cell!r}')
        columns.append((BULLETIN_POLLUTANTS[m[1]], Decimal(m[3]), m[4], THRESHOLDS[m[2]]))
    if len({(c[0], c[3]) for c in columns}) != len(columns):
        raise ShapeError('Повторена колона за замърсител')
    body = rows[1:]
    if body[0][0].strip().rstrip('.') == NO_EXCEEDANCE:
        if len(body) != 1 or any(c.strip() for c in body[0][1:]):
            raise ShapeError('„Няма превишения“ заедно с редове с данни')
        return []
    out, seen = [], set()
    for row in body:
        if len(row) != len(head):
            raise ShapeError(f'Ред с друг брой клетки: {row}')
        station = station_name(row[0])
        if not station or station.startswith('Не са регистрирани') or station in seen:
            raise ShapeError(f'Неочакван или повторен ред: {row}')
        seen.add(station)
        values = 0
        for (pollutant, threshold, unit, averaging), cell in zip(columns, row[1:]):
            ratio = number(cell, f'{station}, {pollutant}')
            if ratio is None:
                continue
            if ratio <= 0:
                raise ShapeError(f'{station}: превишение от {ratio} пъти')
            out.append((station, pollutant, averaging, ratio, threshold, unit))
            values += 1
        if not values:
            raise ShapeError(f'{station}: ред без нито една стойност')
    return out


def pollutant_of(title):
    """(pollutant, averaging) from the title row of a quarterly table."""
    title = html.unescape(' '.join(title.split()))
    lower = title.lower()
    if 'азотен диоксид' in lower and lower.startswith('средночасови'):
        return 'NO2', '1h'
    if 'серен диоксид' in lower:
        if lower.startswith('средночасови'):
            return 'SO2', '1h'
        if lower.startswith('средноденонощни'):
            return 'SO2', '24h'
    if 'озон' in lower:
        if lower.startswith('средночасови'):
            return 'O3', '1h'
        if lower.startswith(('праг за здравна защита', 'краткосрочна целева норма', 'кратка целева норма')):
            return 'O3', '8h'
    if lower.startswith('въглероден оксид'):
        return 'CO', '8h'
    if lower.startswith('бензен'):
        return 'C6H6', '1h'
    if lower.startswith('фини прахови частици'):
        if re.search(r'(?<![\d.])2\.5', title):
            return 'PM2.5', '24h'
        if re.search(r'(?<![\d.])10(?![\d.])', title):
            return 'PM10', '24h'
    raise ShapeError(f'Непозната таблица: {title!r}')


def period_of(title):
    m = PERIOD.search(' '.join(title.split()))
    if not m:
        raise ShapeError(f'Без период в заглавието: {title!r}')
    try:
        end = dt.datetime.strptime(f'{m[3]}.{m[4]}', '%d.%m.%Y').date()
        start = dt.datetime.strptime(f'{m[1]}.{m[2] or end.year}', '%d.%m.%Y').date()
    except ValueError:
        raise ShapeError(f'Невалиден период: {title!r}') from None
    # a whole quarter of one year
    if start.day != 1 or start.month not in (1, 4, 7, 10) or end != _quarter_end(start):
        raise ShapeError(f'Периодът не е тримесечие: {title!r}')
    return start, end


def _quarter_end(start):
    month = start.month + 2
    return dt.date(start.year, month, 31 if month in (3, 12) else 30)


def column(name):
    """(metric, threshold) for a column of a quarterly table."""
    name = ' '.join(name.split())
    if name in COUNT_COLUMNS:
        return COUNT_COLUMNS[name], None
    if name in ('Макс. СЧ', 'Макс. СД', 'Макс. 8ч. концентрация', 'Макс. 8ч концентрация'):
        return 'max', None
    if name == 'Средна за периода':
        return 'mean', None
    if name == 'Брой дни с превишение':
        return 'days_over', None
    m = re.fullmatch(r'Брой превишения на ([А-Я+]+) (\d+(?:\.\d+)?)', name)
    if m and m[1] in OVER:
        return OVER[m[1]], Decimal(m[2])
    raise ShapeError(f'Непозната колона: {name!r}')


def parse_quarter(rows, name):
    """{'from', 'to', 'pollutant', 'averaging', 'unit', 'rows': [(station, metric, threshold, value)], 'unnamed': n}.
    The title row of the table says what it is; the tables of early 2024 have none and the resource name says it.
    A column of row numbers is left out. Unnamed rows are kept by the name '' so nothing is dropped silently."""
    if rows and rows[0] and rows[0][0] == '' and len(rows) > 1 and rows[1] and rows[1][0] == '':
        if any(r[0] and not r[0].strip().isdigit() for r in rows[2:]):
            raise ShapeError('Неочаквана първа колона без заглавие')
        rows = [r[1:] for r in rows]
    if len(rows) < 2:
        raise ShapeError('Таблицата е без редове')
    head_at = 0 if ' '.join(rows[0][0].split()) in STATION_COLUMNS else 1
    if len(rows) <= head_at + 1:
        raise ShapeError('Таблицата е без редове')
    title = name if head_at == 0 else ' '.join(c for c in rows[0] if c).strip()
    pollutant, averaging = pollutant_of(title)
    start, end = period_of(title)
    expected = 'mg/m3' if pollutant == 'CO' else 'ug/m3'
    found = re.search(r'\[(.+?)\]', title)
    if found and found[1].strip().replace('µ', 'u') != expected:
        raise ShapeError(f'Друга единица: {found[1]!r} за {pollutant}')
    head = [' '.join(c.split()) for c in rows[head_at]]
    if not head or head[0] not in STATION_COLUMNS or len(head) < 2:
        raise ShapeError(f'Непознати колони: {head}')
    columns = [column(c) for c in head[1:]]
    metrics = {m for m, _ in columns}
    if len(set(columns)) != len(columns) or not metrics & set(COUNT_COLUMNS.values()) or 'max' not in metrics:
        raise ShapeError(f'Повторени или липсващи колони: {head}')
    out, seen, unnamed = [], set(), 0
    for row in rows[head_at + 1:]:
        if len(row) != len(head):
            raise ShapeError(f'Ред с друг брой клетки: {row}')
        station = station_name(row[0])
        if not station:
            unnamed += 1
        elif station in seen:
            raise ShapeError(f'Повторена станция: {station}')
        seen.add(station)
        for (metric, threshold), cell in zip(columns, row[1:]):
            value = number(cell, f'{station}, {metric}', integer=metric not in ('max', 'mean'))
            out.append((station, metric, threshold, value))
    if not any(s for s, *_ in out):
        raise ShapeError('Няма нито една станция')
    return {'from': start, 'to': end, 'pollutant': pollutant, 'averaging': averaging,
            'unit': 'mg/m³' if pollutant == 'CO' else 'µg/m³', 'rows': out, 'unnamed': unnamed}
