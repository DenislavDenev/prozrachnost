"""ИИСДА, the administrative register: the structures by category and, for each one with an organisation chart, its
EIK, district, municipality and staff positions.

The info box of a structure also gives addresses, phones and e-mails; none of them is taken. Names of officials are not
read at all. A position count the register does not state is None, never 0."""
import html
import re
from decimal import Decimal, InvalidOperation

from .pipeline import ShapeError

# the categories of /ras/adm_structures, with the names the register gives them
CATEGORIES = {
    'adm_structures_parliament': 'Отчитащи се пред Народното събрание',
    'administration_council_of_ministers': 'Администрация на Министерския съвет',
    'ministries': 'Министерства',
    'state_agencies': 'Държавни агенции',
    'state_commissions': 'Администрации на държавни комисии',
    'executive_agencies': 'Изпълнителни агенции',
    'adm_stuctures_with_law': 'Структури, създадени със закон',
    'adm_structures_with_decree': 'Структури, създадени с постановление на МС',
    'state_public_commissions': 'Държавно-обществени консултативни комисии',
    'councils': 'Съвети',
    'special_terr_administrations': 'Специализирани териториални администрации',
    'district_administrations': 'Областни администрации',
    'municipality_administrations': 'Общински администрации',
    'area_administrations': 'Районни администрации',
}
SINGLE = 'administration_council_of_ministers'   # this category page is itself the structure's chart
NO_STAFF = ('councils', 'state_public_commissions')   # not administrations: the register keeps no positions for them
PAGE = 30
STAFF = {'Общо': 'total', 'По служебно правоотношение': 'civil', 'По трудово правоотношение': 'labour'}


def _text(fragment):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', fragment))).strip()


def _decode(raw):
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        raise ShapeError('ИИСДА: отговорът не е в UTF-8') from None


def parse_items(text):
    """The structures of one page of a category: [name, path or None]."""
    out = []
    for item in re.findall(r'(?s)<li class="list-item">(.*?)</li>', text):
        link = re.fullmatch(r'\s*<a href="(/ras/adm_structures/[a-z_]+/(\d+))">(.*?)</a>\s*', item, re.S)
        plain = re.fullmatch(r'\s*<span>(.*?)</span>\s*', item, re.S)
        if not (link or plain):
            raise ShapeError('ИИСДА: непознат ред в списъка')
        out.append([_text(link.group(3) if link else plain.group(1)), link.group(1) if link else None])
    return out


def parse_category(raw):
    """The first page of a category: how many structures the register counts and those on the page."""
    text = _decode(raw)
    total = re.search(r'<span id="totalCount">(\d+)</span>', text)
    if not total:
        raise ShapeError('ИИСДА: категорията няма брой')
    return int(total.group(1)), parse_items(text)


def page_path(category, page, total):
    return f'/ras/adm_structures/{category}/?xjxfun=getItemList&xjxargs%5B%5D=N{page}&xjxargs%5B%5D=N{total}&xjxr=1'


def parse_page(raw):
    text = _decode(raw)
    if '<xjx>' not in text:
        raise ShapeError('ИИСДА: страницата на списъка е в непознат вид')
    items = parse_items(text)
    if not items:
        raise ShapeError('ИИСДА: празна страница на списък')
    return items


def chart_root(raw):
    """The id and name of the structure whose chart page this is."""
    m = re.search(r'init\(\{"id":"batchInfo-(\d+)","name":"((?:[^"\\]|\\.)*)"', _decode(raw))
    if not m:
        raise ShapeError('ИИСДА: органиграмата няма корен')
    name = m.group(2).encode().decode('unicode_escape') if '\\u' in m.group(2) else m.group(2)
    return int(m.group(1)), name


def info_path(path, iisda_id):
    return f'{path}?xjxfun=getAjaxInfo&xjxargs%5B%5D=SbatchInfo-{iisda_id}&xjxr=1'


def _number(text):
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise ShapeError('ИИСДА: численост, която не е число') from None
    if not 0 <= value < 200000:
        raise ShapeError('ИИСДА: невъзможна численост')
    return str(value.quantize(Decimal('0.01')))


def parse_info(raw):
    text = _decode(raw)
    if 'organigram-section' not in text or '</xjx>' not in text:
        raise ShapeError('ИИСДА: отговорът за структурата е непълен')
    sections = {}
    for block in re.split(r'<div class="organigram-section">', text)[1:]:
        h2 = re.search(r'(?s)<h2[^>]*>(.*?)</h2>', block)
        if h2:
            sections.setdefault(_text(h2.group(1)), block[h2.end():])
    out = {'name': next(iter(sections), None), 'eik': None, 'district': None, 'municipality': None}
    for key in ('total', 'civil', 'labour'):
        out[f'staff_{key}'] = out[f'vacant_{key}'] = None
    if not out['name']:
        raise ShapeError('ИИСДА: структура без име')
    eik = sections.get('ЕИК/БУЛСТАТ', '')
    m = re.search(r'<li>\s*(\d{9}|\d{13})\s*</li>', eik)
    out['eik'] = m.group(1) if m else None
    seat = sections.get('Седалище и адрес', '')
    for label, key in (('Област', 'district'), ('Община', 'municipality')):
        m = re.search(rf'<li>\s*{label}:\s*([^<]*?)\s*</li>', seat)
        out[key] = m.group(1) if m and m.group(1) else None
    staff = sections.get('Численост', '')
    if staff:
        for heading, prefix in (('Щатна численост', 'staff'), ('Незаети места', 'vacant')):
            m = re.search(rf'(?s)<strong>{heading}</strong>.*?<ul>(.*?)</ul>', staff)
            if not m:
                continue
            for li in re.findall(r'(?s)<li>(.*?)</li>', m.group(1)):
                label, _, value = _text(li).partition(':')
                if label not in STAFF:
                    raise ShapeError('ИИСДА: непознат ред в числеността')
                out[f'{prefix}_{STAFF[label]}'] = _number(value.strip())
        if out['staff_total'] is None and 'Щатна численост' in staff:
            raise ShapeError('ИИСДА: щатната численост не е прочетена')
    return out
