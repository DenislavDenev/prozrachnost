"""The daily gamma background of the Nuclear Regulatory Agency (АЯР), https://bnra.bg/bg/byuletin-za-gama-fona/.

The page holds three tables of stations with the dose rate in µSv/h averaged over the last 24 hours: the country, the
30 km zone of АЕЦ Козлодуй and the territory of Sofia (the last two from the system „Катрин“). Each ends with a row
with the hour and date. There is no history at the source, so the history is what this tool has read. A station with a
word instead of a number („сервиз“, „#N/A“) is kept with no value and the word as a note, never as zero."""
import datetime as dt
import re
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

from .pipeline import ShapeError

SOFIA = ZoneInfo('Europe/Sofia')
HEADER = ['СТАНЦИЯ', 'µSv/h']
# the words of the heading above a table -> the network
NETWORKS = (('в страната', 'national'), ('30 km зона', 'kozloduy'), ('на територията на София', 'sofia'))
NOTE = re.compile(r'[а-я ]{1,30}|#N/A')   # "сервиз" and the like; "#N/A" is how their spreadsheet says no value
STAMP = re.compile(r'Актуални към: (\d{1,2}):(\d{2})ч\.(?: на)?')
DATE = re.compile(r'(\d{2})\.(\d{2})\.(\d{4})г\.')


class _Sheets(HTMLParser):
    """Every table of the class bnra-sheet, with the text of the heading before it."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self.heading, self.in_heading, self.inside, self.row, self.cell = [], '', None, False, None, None

    def handle_starttag(self, tag, attrs):
        if re.fullmatch(r'h[1-6]', tag):
            self.in_heading = []
        elif tag == 'table' and 'bnra-sheet' in (dict(attrs).get('class') or '').split():
            self.inside = True
            self.tables.append({'heading': self.heading, 'rows': []})
        elif self.inside and tag == 'tr':
            self.row = []
        elif self.inside and tag in ('td', 'th'):
            self.cell = []

    def handle_endtag(self, tag):
        if re.fullmatch(r'h[1-6]', tag) and self.in_heading is not None:
            self.heading = ' '.join(''.join(self.in_heading).split())
            self.in_heading = None
        elif not self.inside:
            return
        elif tag in ('td', 'th') and self.cell is not None:
            self.row.append(' '.join(''.join(self.cell).split()))
            self.cell = None
        elif tag == 'tr' and self.row is not None:
            self.tables[-1]['rows'].append(self.row)
            self.row = None
        elif tag == 'table':
            self.inside = False

    def handle_data(self, data):
        if self.in_heading is not None:
            self.in_heading.append(data)
        if self.cell is not None:
            self.cell.append(data)


def _reading(table, now):
    """(time, [(station, value or None, note or None)]) of one table."""
    rows = table['rows']
    if len(rows) < 3 or rows[0] != HEADER:
        raise ShapeError(f'Непознати колони: {rows[:1]}')
    *stations, last = rows[1:]
    stamp, date = (STAMP.fullmatch(last[0]), DATE.fullmatch(last[1])) if len(last) == 2 else (None, None)
    if not stamp or not date:
        raise ShapeError(f'Последният ред не е датата на бюлетина: {last}')
    try:
        at = dt.datetime(int(date[3]), int(date[2]), int(date[1]), int(stamp[1]), int(stamp[2]), tzinfo=SOFIA)
    except ValueError:
        raise ShapeError(f'Невалидна дата: {last}') from None
    if at > now + dt.timedelta(days=1):
        raise ShapeError(f'Датата на бюлетина е в бъдещето: {at:%d.%m.%Y}')
    out, seen = [], set()
    for row in stations:
        if len(row) != 2 or not row[0] or row[0] in seen:
            raise ShapeError(f'Неочакван или повторен ред за станция: {row}')
        seen.add(row[0])
        name, text = row
        try:
            value = Decimal(text)
        except InvalidOperation:
            if not NOTE.fullmatch(text):
                raise ShapeError(f'{name}: не е нито число, нито бележка: {text!r}') from None
            out.append((name, None, text))
            continue
        # a high value is exactly what must be shown, so only nonsense is refused
        if not value.is_finite() or value <= 0 or value >= 1000:
            raise ShapeError(f'{name}: невалидна мощност на дозата {text!r}')
        out.append((name, value, None))
    return at, out


def parse(raw, now=None):
    """[{'network', 'measured_at', 'stations': [(name, value or None, note or None)]}] in the order of the page."""
    now = now or dt.datetime.now(dt.timezone.utc)
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ShapeError('Отговорът не е UTF-8') from None
    p = _Sheets()
    p.feed(text)
    p.close()
    if len(p.tables) != len(NETWORKS) or p.inside:
        raise ShapeError(f'Очаквани {len(NETWORKS)} таблици на бюлетина, получени {len(p.tables)}')
    out = []
    for table in p.tables:
        found = [key for words, key in NETWORKS if words in table['heading']]
        if len(found) != 1 or found[0] in [o['network'] for o in out]:
            raise ShapeError(f'Непозната или повторена таблица: {table["heading"]!r}')
        at, stations = _reading(table, now)
        out.append({'network': found[0], 'measured_at': at, 'stations': stations})
    if all(v is None for o in out for _, v, _ in o['stations']):
        raise ShapeError('Нито една станция няма стойност')
    return out


def rows(data):
    return {f"{o['network']}:{name}": {'network': o['network'], 'n': i, 'station': name, 'value': value, 'note': note,
                                        'measured_at': o['measured_at'].isoformat()}
            for o in data for i, (name, value, note) in enumerate(o['stations'], 1)}
