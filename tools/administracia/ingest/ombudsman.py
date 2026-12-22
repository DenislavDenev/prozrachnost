"""The public register of complaints of the Ombudsman: date, number, kind of complainant, the body complained of, the
right and the kind of complaint, the state. The register names nobody.

It shows at most CAP rows for a search, newest first, and gives no total; a window of dates that fills the cap is
split until it does not. Every value must be one the search form of the same page offers."""
import datetime as dt
import html
import re
import urllib.parse

from .config import OMBUDSMAN
from .pipeline import ShapeError

CAP = 150
FROM = dt.date(2005, 1, 1)   # the register answers with nothing before 2006
APPLICANTS = {'физическо лице': 'person', 'юридическо лице': 'legal'}
SELECTS = ('katNar', 'vidNar', 'zasPrava', 'vidOpl', 'sast')
COLUMNS = ('№/ Дата', 'Категория на подателя на жалбата/сигнала',
           'Категория на орган/лице, срещу което е образувана преписката',
           'Вид на орган/лице, срещу което е образувана преписката', 'Засегнати права', 'Вид оплакване',
           'Състояние на жалбата')


def url(start, end, state=None):
    q = {'go': 'page', 'pageId': '46', 'docDateOt': f'{start:%d.%m.%Y}', 'docDateDo': f'{end:%d.%m.%Y}'}
    if state is not None:
        q['sast'] = state
    return OMBUDSMAN + '?' + urllib.parse.urlencode(q)


def _text(fragment):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', fragment))).strip()


def options(page):
    """{select name: {label: value}} of the search form."""
    out = {}
    for name, body in re.findall(r'(?s)<select[^>]*name="(\w+)"[^>]*>(.*?)</select>', page):
        if name in SELECTS:
            out[name] = {_text(label): value for value, label in
                         re.findall(r'(?s)<option value="([^"]*)"[^>]*>(.*?)</option>', body)}
    if set(out) != set(SELECTS):
        raise ShapeError('Омбудсман: формата за търсене е променена')
    return out


def parse(raw, start, end):
    """The rows of one search: [[number, date, applicant, body category, body, right, complaint, state]]. A search that
    was not applied (a row outside the window) is refused."""
    try:
        page = raw.decode('utf-8')
    except UnicodeDecodeError:
        raise ShapeError('Омбудсман: отговорът не е в UTF-8') from None
    form = options(page)
    at = page.find('t22_2_table')
    end_at = page.find('</table>', at)
    if at < 0 or end_at < 0 or '</html>' not in page:
        raise ShapeError('Омбудсман: страницата няма цялата таблица')
    table = page[at:end_at]
    if tuple(_text(h) for h in re.findall(r'(?s)<th>(.*?)</th>', table)) != COLUMNS:
        raise ShapeError('Омбудсман: колоните на регистъра са променени')
    rows = []
    for tr in re.findall(r'(?s)<tr>(.*?)</tr>', table):
        cells = re.findall(r'(?s)<td[^>]*>(.*?)</td>', tr)
        if not cells:
            continue
        if len(cells) != 7:
            raise ShapeError('Омбудсман: ред с неочакван брой клетки')
        first = re.fullmatch(r'(\d+) (\d\d\.\d\d\.\d{4})', _text(cells[0]))
        if not first:
            raise ShapeError('Омбудсман: ред без номер и дата')
        day = dt.datetime.strptime(first.group(2), '%d.%m.%Y').date()
        if not start <= day <= end:
            raise ShapeError('Омбудсман: ред извън търсения период')
        applicant, body_category, body, right, complaint, state = (_text(c) for c in cells[1:])
        if applicant not in APPLICANTS:
            raise ShapeError('Омбудсман: непознат вид подател')
        for value, name in ((body_category, 'katNar'), (body, 'vidNar'), (right, 'zasPrava'), (complaint, 'vidOpl'),
                            (state, 'sast')):
            if value and value not in form[name]:
                raise ShapeError(f'Омбудсман: стойност извън списъка {name}')
        rows.append([int(first.group(1)), day.isoformat(), APPLICANTS[applicant], body_category or None, body or None,
                     right or None, complaint or None, state or None])
    return rows, form['sast']


def search(get, start, end, problems):
    """Every row between the two dates, splitting the window while the answer is full. `get(url)` returns bytes."""
    rows, states = parse(get(url(start, end)), start, end)
    if len(rows) < CAP:
        return rows
    if start < end:
        middle = start + (end - start) // 2
        return search(get, start, middle, problems) + search(get, middle + dt.timedelta(days=1), end, problems)
    found = []
    for label, value in states.items():   # one day with a full answer: by state
        if label == 'Избери от списък':
            continue
        part, _ = parse(get(url(start, end, value)), start, end)
        if len(part) >= CAP:
            problems.append(f'Омбудсман {start:%d.%m.%Y} „{label}“: над {CAP} реда, регистърът не показва останалите')
        found += part
    return found


def month_rows(found):
    """{key: row}, one per number and day; the same row twice is one."""
    names = ('number', 'filed', 'applicant', 'body_category', 'body', 'right', 'complaint', 'state')
    out = {}
    for values in found:
        row = dict(zip(names, values))
        key, n = f'{row["filed"]}/{row["number"]}', 1
        while key in out and out[key] != row:
            n += 1
            key = f'{row["filed"]}/{row["number"]}/{n}'
        out[key] = row
    return out


def months(start, end):
    m = start.replace(day=1)
    while m <= end:
        yield m
        m = (m.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
