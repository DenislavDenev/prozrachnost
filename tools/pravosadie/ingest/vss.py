"""The statistical tables of the Supreme Judicial Council (vss.justice.bg): 34 CSV files a year, cp1251, «;».

Every file has its own shape. Three shapes are read into figures; the rest are kept as files and linked:
  summary   the comparative table: group of courts x indicator x the last three years
  load      the workload table: one row for each court, with judges, cases and cases per judge a month
  movement  blocks of «court x pending, received, finished, within 3 months» for all, civil, criminal,
            first instance and cassation cases
A table that does not fit its shape is a ShapeError for that file only."""
import csv
import hashlib
import html
import io
import re
from decimal import Decimal

from . import courts
from .config import VSS_FIRST_YEAR, VSS_TABLES
from .pipeline import ShapeError


def clean(text):
    return re.sub(r'\s+', ' ', text).strip()


# ---------------------------------------------------------------- the index page

def index(raw):
    """{year: [url of table 1, ..., url of table 34]} from the page that lists the files. The years come from the
    labels on the page: the address of a file does not always carry its year."""
    page = raw.decode('utf-8', 'strict')
    start = page.find('ОБОБЩЕНИ&nbsp;СТАТИСТИЧЕСКИ')
    if start < 0:
        start = page.find('ОБОБЩЕНИ СТАТИСТИЧЕСКИ')
    if start < 0:
        raise ShapeError('страницата на ВСС няма списъка с обобщените таблици')
    segment = page[start:page.find('</div>', start)]
    out, parts = {}, re.split(r'((?:19|20)\d\d)(?:&nbsp;|\s)+година', segment)
    for year, block in zip(parts[1::2], parts[2::2]):
        links = re.findall(r'<a href="([^"]+\.csv)"[^>]*>(\d+)</a>', block)
        if [int(n) for _, n in links] != list(range(1, VSS_TABLES + 1)) or int(year) in out:
            raise ShapeError(f'{year} г.: очакват се {VSS_TABLES} файла, номерирани по ред, а са {len(links)}')
        out[int(year)] = [html.unescape(u) for u, _ in links]
    if not out or sorted(out) != list(range(VSS_FIRST_YEAR, max(out) + 1)):
        raise ShapeError(f'годините на страницата не са поредни от {VSS_FIRST_YEAR}: {sorted(out)}')
    return out


# ---------------------------------------------------------------- a file

def rows(raw):
    """The rows of one file, cells trimmed. cp1251 only: another encoding or an error page stops here."""
    if raw.lstrip()[:1] == b'<':
        raise ShapeError('вместо CSV е върната HTML страница')
    if b'\x00' in raw:
        raise ShapeError('файлът не е текст')
    if not raw.endswith((b'\n', b'\r')):
        raise ShapeError(f'отрязан файл: последният ред не е довършен ({len(raw)} байта)')
    try:
        raw.decode('utf-8')
        if any(b > 0x7f for b in raw):
            raise ShapeError('файлът е в UTF-8, а таблиците на ВСС са в cp1251')
    except UnicodeDecodeError:
        pass
    try:
        text = raw.decode('cp1251')
    except UnicodeDecodeError as e:
        raise ShapeError(f'файлът не е cp1251: {e}') from e
    if text.count('"') % 2:
        raise ShapeError('отрязан файл: незатворени кавички')
    out = [[clean(c) for c in r] for r in csv.reader(io.StringIO(text, newline=''), delimiter=';', strict=True)]
    out = [r for r in out if any(r)]
    if len(out) < 5 or max(len(r) for r in out) < 3:
        raise ShapeError('файлът е твърде кратък за таблица на ВСС')
    return out


def title(table):
    """The words above the first header of a table, without the appendix number."""
    words = []
    for r in table[:8]:
        filled = [c for c in r if c]
        if len(filled) > 3:
            break
        text = ' '.join(filled)
        if not text.startswith('Приложение'):
            words.append(text)
    return clean(' '.join(words))[:300]


def number(cell):
    """None for an empty cell (missing is not zero). Thousands may be spaced, the decimals use a comma."""
    text = cell.replace('\xa0', '').replace(' ', '')
    if text in ('', '-', 'х', 'x', 'X', 'Х') or text.startswith('#'):
        return None
    if not re.fullmatch(r'-?\d+(,\d+)?%?', text):
        raise ShapeError(f'не е число: {cell!r}')
    value = Decimal(text.rstrip('%').replace(',', '.'))
    return value / 100 if text.endswith('%') else value


# ---------------------------------------------------------------- the comparative table

_GROUPS = {'ОБЩО': 'all', 'ОБЩО СЪДИЛИЩА': 'all', 'Апелативни съдилища, вкл, Военно-апелативен съд': 'appellate',
           'Апелативни съдилища': 'appellate', 'Военни съдилища': 'military', 'Окръжни съдилища': 'regional',
           'Районни съдилища в областните центрове': 'district_center', 'Районни съдилища': 'district_other',
           'Районни съдилища извън областни центрове': 'district_other', 'Административни съдилища': 'admin',
           'Администра-тивни съдилища': 'admin'}
_INDICATORS = {
    'Брой постъпили дела': 'received', 'Постъпили дела': 'received', 'Общ брой дела за разглеждане': 'for_review',
    'Свършени дела': 'finished', 'Свършени в срок до 3 месеца': 'finished_3m', 'В срок до 3 месеца': 'finished_3m',
    'Със съдебен акт по същество': 'decided', 'Решени по същество': 'decided', 'Прекратени': 'discontinued',
    'Прекратени дела': 'discontinued', 'Висящи дела в края на периода': 'pending_end',
    'Обжалвани и протестирани': 'appealed', 'Обжалвани и протестирани дела': 'appealed', 'Брой съдии по щат': 'judges',
    'Отработени човекомесеци': 'man_months', 'Натовареност по щат към постъпили дела': 'load_received',
    'Натовареност по щат към дела за разглеждане': 'load_review', 'Натовареност по щат към свършени дела': 'load_finished',
    'Действителна натовар. към постъпили дела': 'actual_received',
    'Действителна натовар. към дела за разглеждане': 'actual_review',
    'Действителна натовар, към дела за разглеждане': 'actual_review',
    'Действителна натовар. към свършени дела': 'actual_finished',
    'Действителна натовар, към свършени дела': 'actual_finished'}
_NOTES = ('Административните съдилища действат', 'Данните на административните съдилища')
# the counts that the groups add up to (the workloads per judge are ratios)
ADDITIVE = ('received', 'for_review', 'finished', 'finished_3m', 'decided', 'discontinued', 'pending_end', 'appealed', 'judges')


def summary(table):
    """{'group|indicator|year': {grp, indicator, year, value, n}} of the comparative table."""
    start = next((i for i, r in enumerate(table) if len(r) > 4 and r[1].upper().startswith('ПОКАЗАТЕЛИ')), None)
    if start is None:
        raise ShapeError('сравнителният отчет няма колона «Показатели»')
    years = [re.fullmatch(r'(\d{4}) ?г[.,]', c) for c in table[start][2:5]]
    if not all(years) or [int(m[1]) for m in years] != list(range(int(years[0][1]), int(years[0][1]) + 3)):
        raise ShapeError(f'сравнителният отчет не е за три поредни години: {table[start][2:5]}')
    years = [int(m[1]) for m in years]
    out, group, n = {}, None, 0
    for r in table[start + 1:]:
        r = r + [''] * 5
        head, label = r[0], r[1]
        if label.startswith(_NOTES) or head.startswith(('Забележка', 'Изготвил')) or label == '2':
            continue
        if head == 'ПО СЪДИЛИЩА' and not any(r[1:5]):
            group = None
            continue
        if head:
            if head not in _GROUPS:
                raise ShapeError(f'непозната група съдилища: {head!r}')
            group = _GROUPS[head]
        if not label:
            if any(r[2:5]):
                raise ShapeError(f'ред без показател: {r[:5]}')
            continue
        if label not in _INDICATORS or group is None:
            raise ShapeError(f'непознат показател: {label!r}')
        n += 1
        for year, cell in zip(years, r[2:5]):
            key = f'{group}|{_INDICATORS[label]}|{year}'
            if key in out:
                raise ShapeError(f'повторен ред: {key}')
            out[key] = {'grp': group, 'indicator': _INDICATORS[label], 'year': year, 'value': number(cell), 'n': n}
    if not any(k.startswith('all|finished|') for k in out):
        raise ShapeError('сравнителният отчет няма общия ред за свършените дела')
    for row in out.values():
        row['sum_ok'] = True
    for indicator, year, _, _ in summary_differences(out):
        out[f'all|{indicator}|{year}']['sum_ok'] = False
    return out


def summary_differences(out):
    """[(indicator, year, total row, sum of the groups)] where the total is not the sum of its parts."""
    sums, totals = {}, {}
    for row in out.values():
        key = (row['indicator'], row['year'])
        if row['indicator'] in ADDITIVE and row['value'] is not None:
            if row['grp'] == 'all':
                totals[key] = row['value']
            else:
                sums[key] = sums.get(key, 0) + row['value']
    return [(i, y, t, sums[i, y]) for (i, y), t in sorted(totals.items()) if (i, y) in sums and sums[i, y] != t]


# ---------------------------------------------------------------- the workload table

_LOAD = {'Брой постъпили дела': 'received', 'Брой дела за разглеждане': 'for_review', 'Брой свършени дела': 'finished',
         'Брой дела - свършени': 'finished', 'Отработени човеко-месеци': 'man_months'}
_PER_MONTH = {'Брой постъпили дела месечно на 1 съдия': 'received', 'Брой дела за разглеждане месечно на 1 съдия': 'review',
              'На база брой дела за разглеждане': 'review', 'Брой свършени дела месечно на 1 съдия': 'finished',
              'Брой свършени дела месечно от 1 съдия': 'finished', 'На база брой свършени дела': 'finished'}
LOAD_FIELDS = ('judges', 'received', 'for_review', 'finished', 'man_months', 'load_received', 'load_review',
               'load_finished', 'actual_received', 'actual_review', 'actual_finished')


def _load_header(table):
    for i, r in enumerate(table[:8]):
        if any(c.upper() == 'СЪДИЛИЩА' for c in r[:3]) and any(c.startswith('Брой съдии по щат') for c in r):
            return i
    raise ShapeError('таблицата за натовареността няма познатата глава')


# Court names misprinted in the original, by the sha256 of the exact file: (row number, printed name): the court.
MISPRINTS = {
    # 2008, table 3: row 170 stands among the administrative courts and repeats «ОС Пловдив» (row 27); the movement
    # table of the administrative courts gives the same cases for АдмС Пловдив
    '7f23f4d3c5bf7898bc31550d4ea1e972b569ad5b96b85d338ba82041045ba1ce': {('170', 'ОС Пловдив'): ('adms', 'Пловдив')},
}


def load(table, known, misprints=None):
    """({'kind|place': {...}}, totals row) of the workload table of one year."""
    start = _load_header(table)
    head, sub = table[start], table[start + 1]
    judges = next(k for k, c in enumerate(head) if c.startswith('Брой съдии по щат'))
    columns, actual = {'judges': judges}, False
    end = next((k for k, c in enumerate(head) if k > judges and c.startswith(('Брой съдии по щат', 'Съотношения'))), len(sub))
    for k in range(judges + 1, min(end, len(sub))):
        label = sub[k]
        if not label:
            continue
        if label in _LOAD:
            field = _LOAD[label]
        elif label in _PER_MONTH:
            field = ('actual_' if actual else 'load_') + _PER_MONTH[label]
        else:
            raise ShapeError(f'непозната колона в таблицата за натовареността: {label!r}')
        actual = actual or field == 'man_months'
        if field in columns:
            raise ShapeError(f'повторена колона: {label!r}')
        columns[field] = k
    if not {'for_review', 'finished', 'load_review', 'load_finished'} <= set(columns):
        raise ShapeError(f'липсват колони в таблицата за натовареността: {sorted(columns)}')
    out, total = {}, None
    for r in table[start + 2:]:
        r = r + [''] * (max(columns.values()) + 1 - len(r))
        court = courts.resolve(r[1], known) if r[1] else None
        court = (misprints or {}).get((r[0], r[1]), court)
        label = f'{r[0]} {r[1]}'.upper()
        if court:
            key = '|'.join(court)
            if key in out:
                raise ShapeError(f'съдът е два пъти: {r[1]!r}')
            out[key] = {'kind': court[0], 'place': court[1], 'name': r[1], 'n': len(out) + 1,
                        **{f: number(r[columns[f]]) if f in columns else None for f in LOAD_FIELDS}}
        elif 'ВСИЧКО' in label or 'СЪДИЛИЩА - ОБЩО' in label:
            total = {f: number(r[columns[f]]) if f in columns else None for f in LOAD_FIELDS}
        elif r[0].isdigit() and r[1] and not r[1].isdigit():
            raise ShapeError(f'непознат съд: {r[1]!r}')
    if not out or total is None:
        raise ShapeError('таблицата за натовареността няма съдилища или общ ред')
    return out, total


def load_differences(out, total):
    """[(field, total row, sum of the courts)] for the counts of the workload table."""
    bad = []
    for field in ('judges', 'received', 'for_review', 'finished'):
        if total[field] is not None:
            s = sum(row[field] or 0 for row in out.values())
            if abs(s - total[field]) > (Decimal('0.01') if field == 'judges' else 0):
                bad.append((field, total[field], s))
    return bad


# ---------------------------------------------------------------- movement of the cases, court by court

CATEGORIES = (('Всичко дела', 'all'), ('Общо граждански дела', 'civil'), ('Общо наказателни дела', 'criminal'),
              ('Общо първоинстанционни дела', 'admin_first'), ('Общо касационни дела', 'cassation'))
MOVE_FIELDS = ('pending_start', 'received', 'total', 'finished', 'within_3m', 'pending_end')


def _courts_of(text):
    low = text.lower()
    if 'районн' in low:
        return 'district_other' if 'извън' in low else 'district_center' if 'областните центрове' in low else 'district'
    for stem, group in (('административн', 'admin'), ('апелативн', 'appellate'), ('окръжн', 'regional'),
                        ('военн', 'military')):
        if stem in low:
            return group
    return None


_KIND_OF = {'admin': 'adms', 'appellate': 'as', 'regional': 'os', 'military': 'vs', 'district': 'rs',
            'district_center': 'rs', 'district_other': 'rs'}


def _is_header(r):
    return 'съдилища' in r[0].lower() and any(c.startswith('Висящи') for c in r)


def _columns(table, i):
    """The column of each figure, found by the words of the header of the block that starts at row `i`."""
    head = table[i]
    at = {k: c for k, c in enumerate(head) if c}
    pending = [k for k, c in at.items() if c.startswith('Висящи')]
    combined = next((k for k, c in at.items() if c.startswith('Общо постъпили')), None)
    received = combined if combined is not None else next(
        (k for k, c in at.items() if c.startswith(('Постъпили', 'Образувани'))), None)
    if received is None and i + 1 < len(table):     # in some years the word stands one row below
        received = next((k for k, c in enumerate(table[i + 1]) if c.startswith('Постъпили')), None)
    total = next((k for k, c in at.items() if c.startswith('Всичко') and 'разглеждане' in c), None)
    admin = next((k for k, c in at.items() if c.startswith('Общо свършени дела')), None)
    finished = admin if admin is not None else next((k for k, c in at.items() if c.startswith('Свършени дела')), None)
    if len(pending) != 2 or None in (received, total, finished):
        raise ShapeError(f'непозната глава на таблица по съдилища: {[c for c in head if c]} '
                         f'(висящи {pending}, постъпили {received}, общо {total}, свършени {finished})')
    below = table[i + 1:i + 4]
    if admin is not None:
        group = next((k for k, c in at.items() if c.startswith('Свършени в срок дела')), None)
        cells = next((r for r in below if group is not None and len(r) > group + 1 and r[group].startswith('до 1 м')), None)
        if cells is None or not cells[group + 1].startswith('от 1 до 3'):
            raise ShapeError('таблицата на административните съдилища няма колоните за срока')
        within = (group, group + 1)
    else:
        if not any(len(r) > finished + 1 and r[finished + 1].startswith('В срок до 3') for r in below):
            raise ShapeError('таблицата по съдилища няма колона «В срок до 3 месеца»')
        within = (finished + 1,)
    return {'pending_start': (pending[0],), 'received': (received,), 'total': (total,), 'finished': (finished,),
            'within_3m': within, 'pending_end': (pending[1],)}


def _value(r, columns):
    values = [number(r[k]) if k < len(r) else None for k in columns]
    return None if all(v is None for v in values) else sum(v or 0 for v in values)


def adds_up(row):
    """Whether pending + received = for review, and finished + pending at the end = for review. An empty cell counts
    as nothing here; a row with no total cannot be judged."""
    if row['total'] is None:
        return True
    return ((row['pending_start'] or 0) + (row['received'] or 0) == row['total']
            and (row['finished'] or 0) + (row['pending_end'] or 0) == row['total']
            and (row['within_3m'] or 0) <= (row['finished'] or 0))


def movement(table, known):
    """{'category|kind|place': {...}} of every block with a category of CATEGORIES. {} when the file has none."""
    out = {}
    for i, r in enumerate(table):
        if not _is_header(r):
            continue
        words, j = [], i - 1
        while j >= 0 and len(words) < 3 and sum(1 for c in table[j] if c) <= 2:
            text = clean(' '.join(c for c in table[j] if c))
            if not text.startswith('Приложение'):
                words.insert(0, text)
                if len(words[0]) > 25:
                    break
            j -= 1
        heading = ' '.join(words)
        category = next((code for prefix, code in CATEGORIES if heading.startswith(prefix)), None)
        if category is None:
            continue
        group = _courts_of(heading)
        if group is None:
            raise ShapeError(f'не се разбира кои са съдилищата в «{heading[:100]}»')
        columns, block, started = _columns(table, i), [], False
        kind = _KIND_OF[group]
        for row in table[i + 1:]:
            if _is_header(row):
                break
            court = courts.resolve(row[0], known, kind) if row[0] else None
            if court is None:
                # a total or the next heading may stand here; a row of figures under another name may not: it would
                # be lost without a word
                if row[0] and not row[0].lower().startswith(('общо', 'всичко')) and sum(1 for c in row[1:] if c) > 3 \
                        and not row[0].isdigit():
                    raise ShapeError(f'«{heading[:80]}»: непознат съд: {row[0]!r}')
                if started:
                    break
                continue
            started = True
            values = {f: _value(row, columns[f]) for f in MOVE_FIELDS}
            key = f'{category}|{court[0]}|{court[1]}'
            if key in out:
                raise ShapeError(f'«{heading[:80]}»: съдът е два пъти: {row[0]!r}')
            out[key] = {'category': category, 'grp': group, 'kind': court[0], 'place': court[1], 'n': len(block) + 1,
                        **values, 'consistent': adds_up(values)}
            block.append(values)
        if not block:
            raise ShapeError(f'«{heading[:100]}»: няма редове по съдилища')
        wrong = sum(1 for v in block if not adds_up(v))
        if wrong > max(2, len(block) // 10):
            raise ShapeError(f'«{heading[:100]}»: при {wrong} от {len(block)} съдилища сборът не излиза')
    return out


# ---------------------------------------------------------------- which shape a file has

def parse(raw, known):
    """(kind, title, parsed). kind is 'summary', 'load', 'movement' or 'other'."""
    table = rows(raw)
    name = title(table)
    if any(len(r) > 1 and r[1].upper().startswith('ПОКАЗАТЕЛИ') for r in table[:8]):
        return 'summary', name, summary(table)
    if re.search(r'натовареността (по щат )?на магистра', name.lower()):
        return 'load', name, load(table, known, MISPRINTS.get(hashlib.sha256(raw).hexdigest()))
    moves = movement(table, known)
    return ('movement', name, moves) if moves else ('other', name, None)
