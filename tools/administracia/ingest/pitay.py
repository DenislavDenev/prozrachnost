"""pitay.government.bg, the platform for requests under ЗДОИ.

The pages of an application carry the whole text the applicant wrote and the text of the answer, with names of third
persons in them. Neither is ever stored. Every reader here therefore works in two steps:

    extract(page)  takes out of the page only the fields named below; anything else is left behind, and a field that
                   does not look like what it should be raises ShapeError with a message that quotes nothing
    parse(...)     turns the extract into typed rows

The extract, as JSON, is also what is kept as the raw answer (`raw()`), never the page itself."""
import datetime as dt
import html
import json
import re
import xml.etree.ElementTree as ET

from .pipeline import ShapeError

STATUSES = {
    'Прието на платформата': 'received',
    'Очаква регистрация при задължен субект': 'awaiting',
    'Регистрирано/в процес на обработка': 'processing',
    'Одобрено': 'approved',
    'Частично одобрено': 'partial',
    'Неодобрено': 'refused',
    'Информацията не съществува': 'no_info',
    'Непроизнесени в срок': 'no_decision',
    'Препратено по компетентност': 'forwarded',
    'Възобновено': 'reopened',
    'Оставено без разглеждане': 'not_considered',
}
KINDS = {'Физическо лице': 'person', 'Юридическо лице': 'legal'}
# the reasons the platform offers for a refusal; any other wording is kept only as 'other', never as text
REASONS = {
    'Информацията е класифицирана или друга защитена тайна': 'secret',
    'Информацията е класифициранаили друга защитена тайна': 'secret',
    'Достъпът засяга интересите на трето лице и няма негово съгласие': 'third_party',
    'Информацията е предоставена през предходните 6 месеца': 'given_before',
}
# the history of an application: the step is kept as a code, its wording is not
STEPS = (('Подаване на заявление', 'submitted'), ('Изпратено към деловодна система', 'sent'),
         ('Потвърждение от деловодна система', 'registered'), ('Регистрирано в процес на обработка', 'processing'),
         ('Удължаване на срока', 'extended'), ('Препращане', 'forwarded'), ('Крайно решение', 'decision'))

_DATE = re.compile(r'\d\d\.\d\d\.\d{4}')


def _text(fragment):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', fragment))).strip()


def _page(raw):
    try:
        page = raw.decode('utf-8')
    except UnicodeDecodeError:
        raise ShapeError('Страницата не е в UTF-8') from None
    if '</html>' not in page:
        raise ShapeError('Отрязана или непълна страница')
    return page


def _main(page):
    start, end = page.find('<main'), page.find('</main>')
    if start < 0 or end < 0:
        raise ShapeError('Страницата няма основна част')
    return page[start:end]


def day(text, what):
    try:
        return dt.datetime.strptime(text.strip(), '%d.%m.%Y').date()
    except (ValueError, AttributeError):
        raise ShapeError(f'{what}: не е дата') from None


def split_institution(name):
    """'"ХЪРСОВО - 2000" ЕООД(837003410)' is a name and its EIK."""
    name = name.strip()
    m = re.search(r'\((\d{9}|\d{13})\)$', name)
    if m:
        return name[:m.start()].strip(), m.group(1)
    return name, None


def _institution(text):
    if not 2 <= len(text) <= 250 or '<' in text:
        raise ShapeError('Институция: неочаквана дължина')
    return text


# ---------------------------------------------------------------- one application

def extract_application(raw):
    """The fields of an application page. Nothing of the request or of the answer text is taken."""
    main = _main(_page(raw))
    head = re.search(r'(?s)Рег\. №:</strong>(.*?)</p>', main)
    applicant = re.search(r'(?s)<i class="fas fa-user[^"]*"></i>(.*?)</a>', main)
    if not head or not applicant:
        raise ShapeError('Липсва заглавният ред на заявлението')
    parts = [p.strip() for p in _text(head.group(1)).split('|')]
    if parts and not parts[-1]:   # an application without a deadline ends on the separator
        parts.pop()
    if len(parts) not in (4, 5):
        raise ShapeError(f'Заглавният ред има {len(parts)} части')
    reg_no, institution, status = parts[:3]
    if not re.fullmatch(r'[^<>\s]{1,60}', reg_no):
        raise ShapeError('Рег. №: неочакван вид')
    if status not in STATUSES:
        raise ShapeError('Непознат статус на заявление')
    fields = {}
    for p in parts[3:]:
        m = re.fullmatch(r'(Дата на подаване|Срок):\s*(.*)', p)
        if not m or not (_DATE.fullmatch(m.group(2)) or (m.group(1) == 'Срок' and not m.group(2))):
            raise ShapeError('Непознато поле в заглавния ред')
        fields[m.group(1)] = m.group(2)
    if 'Дата на подаване' not in fields:
        raise ShapeError('Липсва датата на подаване')
    kind = _text(applicant.group(1))
    if kind not in KINDS:   # the page would name the applicant: nothing of it is kept or quoted
        raise ShapeError('Заявителят не е означен като физическо или юридическо лице')

    decision_date, documents = None, 0
    decision = re.search(r'(?s)<h4>\s*Решение\s*</h4>(.*?)(?=<i class="fas fa-eye)', main)
    if decision:
        m = re.search(r'<strong>Дата: </strong>\s*(\d\d\.\d\d\.\d{4})', decision.group(1))
        decision_date = m.group(1) if m else None
        documents = len(set(re.findall(r'/download/(\d+)', decision.group(1))))

    at = main.find('id="history"')
    if at < 0:
        raise ShapeError('Липсва историята на заявлението')
    history = []
    for when, what in re.findall(r'(?s)<tr>\s*<td class="text-nowrap">\s*([\d. :]+?)\s*</td>\s*<td>(.*?)</td>', main[at:]):
        label = _text(what)
        code = next((c for start, c in STEPS if label.startswith(start)), 'other')
        step = [when, code]
        if code == 'decision':
            m = re.fullmatch(r'Крайно решение \((.*)\)', label)
            if not m:
                raise ShapeError('Крайно решение без статус')
            outcome, _, reason = m.group(1).partition(' - ')
            if outcome not in STATUSES:
                raise ShapeError('Непознат статус в крайно решение')
            step += [STATUSES[outcome], REASONS.get(reason.strip(), 'other') if reason else None]
        history.append(step)
    if not history:
        raise ShapeError('Историята на заявлението е празна')
    return {'reg_no': reg_no, 'institution': _institution(institution), 'status': STATUSES[status], 'kind': KINDS[kind],
            'submitted': fields['Дата на подаване'], 'deadline': fields.get('Срок') or None, 'decision_date': decision_date,
            'documents': documents, 'history': history}


def parse_application(x):
    """One row of an application. `decided` is the day of the first final decision (a later "left without
    consideration" does not move it); the deadline is the source's own (it may have been extended), never computed."""
    name, eik = split_institution(x['institution'])
    final = [h for h in x['history'] if h[1] == 'decision']
    decided = day(final[0][0][:10], 'Крайно решение') if final else None
    if not decided and x['decision_date']:
        decided = day(x['decision_date'], 'Дата на решение')
    return {
        'reg_no': x['reg_no'], 'institution': name, 'eik': eik, 'kind': x['kind'], 'status': x['status'],
        'submitted': day(x['submitted'], 'Дата на подаване').isoformat(),
        'deadline': day(x['deadline'], 'Срок').isoformat() if x['deadline'] else None,
        'decided': decided.isoformat() if decided else None,
        'reason': next((h[3] for h in final if h[3]), None),
        'extended': any(h[1] == 'extended' for h in x['history']),
        'documents': x['documents'],
    }


# ---------------------------------------------------------------- the list of all applications

def extract_list(raw):
    """One page of /application: the total the platform counts and, per application, id, kind, institution, day filed
    and status. The snippet of the request shown under each is not taken."""
    main = _main(_page(raw))
    total = re.search(r'Заявления \((\d+)\)', main)
    if not total:
        raise ShapeError('Списъкът няма брой на заявленията')
    legend = {status: int(n) for n, status in re.findall(
        r'<span class="app-badge [a-z-]+">(\d+)</span>\s*<a href="[^"]*/application\?status=(\d+)">', main)}
    items = []
    for block in re.split(r'(?=<a class="a-fs" href=)', main)[1:]:
        m = re.match(r'<a class="a-fs" href="[^"]*/application/(\d+)/view">(.*?)</a>', block, re.S)
        place = re.search(r'(?s)<i class="fas fa-building[^"]*"></i>(.*?)</p>', block)
        tail = re.search(r'(?s)Дата на подаване:\s*(\d\d\.\d\d\.\d{4})\s*\|\s*Статус:\s*<span class="app-badge [a-z-]+ fs-12">'
                         r'([^<]*)</span>', block)
        if not (m and place and tail):
            raise ShapeError('Непознат ред в списъка на заявленията')
        title = re.match(r'Заявление от (Физическо лице|Юридическо лице) до ', _text(m.group(2)))
        if not title:
            raise ShapeError('Непознато заглавие в списъка')
        status = html.unescape(tail.group(2)).strip()
        if status not in STATUSES:
            raise ShapeError('Непознат статус в списъка')
        items.append([int(m.group(1)), KINDS[title.group(1)], _institution(_text(place.group(1))), tail.group(1),
                      STATUSES[status]])
    return {'total': int(total.group(1)), 'legend': legend, 'items': items}


def parse_list(x):
    rows = {}
    for app_id, kind, institution, submitted, status in x['items']:
        name, eik = split_institution(institution)
        rows[app_id] = {'institution': name, 'eik': eik, 'kind': kind, 'status': status,
                        'submitted': day(submitted, 'Дата на подаване').isoformat()}
    return rows


# ---------------------------------------------------------------- the counters and the statistics

COUNTERS = {'filed': 'Подадени заявления', 'users': 'Регистрирани потребители', 'subjects': 'Задължени субекти',
            'overdue': 'Заявления с просрочени отговори'}


def parse_home(raw):
    text = _text(_main(_page(raw)) if b'<main' in raw else _page(raw))
    found = {}
    for key, label in COUNTERS.items():
        m = re.search(r'(\d+)\s+' + label, text)
        if not m:
            raise ShapeError(f'Началната страница няма брояча „{label}“')
        found[key] = int(m.group(1))
    return found


def extract_stats(raw):
    """The data of the chart of a statistics page: names of institutions, statuses and counts."""
    m = re.search(r'let data = (\{.*?\});\s*\n', _page(raw))
    if not m:
        raise ShapeError('Статистиката няма данни за графиката')
    try:
        data = json.loads(m.group(1))
        return {'labels': data['labels'], 'datasets': [{'label': d['label'], 'data': d['data']} for d in data['datasets']]}
    except (ValueError, KeyError, TypeError):
        raise ShapeError('Данните на статистиката са в непознат вид') from None


def parse_stats(x, by_kind):
    """{(institution, kind or None, status): count}. With `by_kind` each label is "институция (вид заявител)"."""
    labels, sets = x['labels'], x['datasets']
    if not labels or {d['label'] for d in sets} != set(STATUSES):
        raise ShapeError('Статистиката има непознат или липсващ статус')
    out = {}
    for d in sets:
        if len(d['data']) != len(labels) or not all(isinstance(v, int) and v >= 0 for v in d['data']):
            raise ShapeError('Статистиката има неочаквани стойности')
        for label, value in zip(labels, d['data']):
            kind = None
            if by_kind:
                m = re.fullmatch(r'(.*) \((Физическо лице|Юридическо лице)\)', label, re.S)
                if not m:
                    raise ShapeError('Ред на статистиката без вид заявител')
                label, kind = m.group(1), KINDS[m.group(2)]
            key = (_institution(label.strip()), kind, STATUSES[d['label']])
            out[key] = out.get(key, 0) + value
    return out


def check_stats(by_kind, by_institution):
    """The two statistics must say the same per institution and status."""
    totals = {}
    for (institution, _, status), n in by_kind.items():
        totals[institution, status] = totals.get((institution, status), 0) + n
    other = {(institution, status): n for (institution, _, status), n in by_institution.items()}
    if {k: v for k, v in totals.items() if v} != {k: v for k, v in other.items() if v}:
        raise ShapeError('Двете статистики на платформата не съвпадат')


# ---------------------------------------------------------------- the feed

def extract_feed(raw):
    """The ids of the newest and changed applications. The summaries (the request texts) are not taken."""
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        raise ShapeError('RSS емисията не е валиден XML') from None
    ns = {'a': 'http://www.w3.org/2005/Atom'}
    if root.tag != '{http://www.w3.org/2005/Atom}feed':
        raise ShapeError('Отговорът не е Atom емисия')
    ids = []
    for entry in root.findall('a:entry', ns):
        m = re.fullmatch(r'https://pitay\.government\.bg/(\d+)', (entry.findtext('a:id', '', ns) or '').strip())
        if not m:
            raise ShapeError('Запис в емисията без номер')
        ids.append(int(m.group(1)))
    if not ids:
        raise ShapeError('Празна емисия')
    return {'ids': ids}


def raw(extracted):
    """What is kept of an answer: the extracted fields, deterministic."""
    return json.dumps(extracted, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
