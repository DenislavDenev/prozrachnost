"""The public sales of immovable property of the private bailiffs, https://sales.bcpea.org/properties.

A listing carries the address of the property and the name of the bailiff. Neither is kept: the parser reads their
labels only so that a changed page is noticed. The debtor is not on the list page."""
import datetime as dt
import html
import re
from zoneinfo import ZoneInfo

from .config import SALES_PAGE_SIZE, SALES_URL
from .pipeline import ShapeError

SOFIA = ZoneInfo('Europe/Sofia')
MONTHS = ['януари', 'февруари', 'март', 'април', 'май', 'юни', 'юли', 'август', 'септември', 'октомври', 'ноември', 'декември']
KEPT = {'НАСЕЛЕНО МЯСТО': 'settlement', 'ОКРЪЖЕН СЪД': 'court', 'СРОК': 'term', 'ОБЯВЯВАНЕ НА': 'announce'}
DROPPED = {'Адрес', 'ЧАСТЕН СЪДЕБЕН ИЗПЪЛНИТЕЛ', 'ДЪРЖАВЕН СЪДЕБЕН ИЗПЪЛНИТЕЛ'}
CURRENCIES = {'EUR', 'BGN'}


def page_url(page):
    return f'{SALES_URL}?perpage={SALES_PAGE_SIZE}&p={page}'


def _text(s):
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', s)).replace('\xa0', ' ').split())


def _one(pattern, block, what):
    found = re.findall(pattern, block, re.S)
    if len(found) != 1:
        raise ShapeError(f'обява: {what} се среща {len(found)} пъти')
    return _text(found[0])


def _day(text):
    return dt.datetime.strptime(text, '%d.%m.%Y').date()


def _published(text):
    m = re.fullmatch(r'Публикувано на (\d{1,2}) (\S+) (\d{4}) г\. в (\d{1,2}):(\d\d) часа', text)
    if not m or m[2] not in MONTHS:
        raise ShapeError(f'обява: дата на публикуване с друг вид: {text!r}')
    return dt.datetime(int(m[3]), MONTHS.index(m[2]) + 1, int(m[1]), int(m[4]), int(m[5]), tzinfo=SOFIA)


def listing(block):
    ident = set(re.findall(r'href="/properties/(\d+)"', block))
    if len(ident) != 1:
        raise ShapeError('обява без един номер')
    labels = {}
    for label, value in re.findall(r'<div class="label">(.*?)</div>\s*<div class="info">(.*?)</div>', block, re.S):
        label = _text(label)
        if label in KEPT:
            if label in labels:
                raise ShapeError(f'обява: два пъти {label}')
            labels[label] = _text(value)
        elif label not in DROPPED:
            raise ShapeError(f'обява с непознато поле: {label!r}')
    price = _one(r'<div class="price">(.*?)</div>', block, 'цената')
    m = re.fullmatch(r'([\d ]+\.\d\d) ([A-Z]{3})', price)
    if not m or m[2] not in CURRENCIES:
        raise ShapeError(f'обява: цена с друг вид: {price!r}')
    if _one(r'<div class="note">(.*?)</div>', block, 'видът на цената') != 'Начална цена':
        raise ShapeError('обява: цената не е начална')
    category = _one(r'<div class="category">(.*?)</div>', block, 'площта')
    area = re.fullmatch(r'([\d ]+\.\d\d) кв\.м', category)
    if category and not area:
        raise ShapeError(f'обява: площ с друг вид: {category!r}')
    term = re.fullmatch(r'от (\d\d\.\d\d\.\d{4}) до (\d\d\.\d\d\.\d{4})', labels.get('СРОК', ''))
    announce = labels.get('ОБЯВЯВАНЕ НА')
    if not term or not labels.get('ОКРЪЖЕН СЪД'):
        raise ShapeError('обява без срок или съд')
    return {
        'id': int(ident.pop()),
        'kind': _one(r'<div class="title">(.*?)</div>', block, 'видът'),
        'area_m2': area[1].replace(' ', '') if area else None,
        'price': m[1].replace(' ', ''),
        'currency': m[2],
        'settlement': labels.get('НАСЕЛЕНО МЯСТО') or None,
        'court': labels['ОКРЪЖЕН СЪД'],
        'term_from': _day(term[1]).isoformat(),
        'term_to': _day(term[2]).isoformat(),
        'announce_at': dt.datetime.strptime(announce, '%d.%m.%Y %H:%M').replace(tzinfo=SOFIA).isoformat() if announce else None,
        'published_at': _published(_one(r'<div class="date">(.*?)</div>', block, 'датата')).isoformat(),
    }


def parse_page(raw):
    """(the listings of one page, the number of the last page)."""
    text = raw.decode('utf-8')
    if 'class="item__container"' not in text:
        raise ShapeError('страницата на ЧСИ няма списък')
    last = re.findall(r'p=(\d+)"[^>]*>\s*Последна', text)
    blocks = text.split('<div class="item__group">')[1:]
    if blocks:
        blocks[-1] = blocks[-1].split('class="pagination"')[0]
    return [listing(b) for b in blocks], int(last[0]) if last else None


def read_all(get):
    """Every page, in order. get(page) returns the bytes. {id: listing}; a page of the wrong size stops the read."""
    rows, pages, page = {}, None, 1
    while pages is None or page <= pages:
        items, last = parse_page(get(page))
        if page == 1:
            pages = last or 1
        if not items or len(items) > SALES_PAGE_SIZE or (page < pages and len(items) != SALES_PAGE_SIZE):
            raise ShapeError(f'ЧСИ: страница {page} от {pages} има {len(items)} обяви')
        for item in items:
            rows[str(item['id'])] = item   # a new listing pushes one onto the next page: it is kept once
        page += 1
    return rows
