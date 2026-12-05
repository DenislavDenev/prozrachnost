"""The public concession register introduced in December 2026. Historic reads use ingest.parse."""
import io
import re
from uuid import UUID

from bs4 import BeautifulSoup, SoupStrainer
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from . import parse
from .parse import ShapeError, text

ROOT = 'https://nkr.government.bg'
CATALOGUE = ROOT + '/concessions'
UUID_PATH = r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
FIELDS = ('Идентификационен № и дата', 'Свързана процедура', 'Европейски праг', 'Партида', 'Наименование',
          'Вид на концесия', 'Концедент', 'Предмет на концесия', 'Концесионер', 'Местонахождение')


def main_content(raw, title):
    # The HTML parser repairs a truncated tree. A missing tail must not turn a profile into one without notices.
    if b'</main>' not in raw:
        raise ShapeError('НКР: незавършена страница ' + title)
    page = BeautifulSoup(raw, 'html.parser', from_encoding='utf-8', parse_only=SoupStrainer('main'))
    if text(page.h1) != title or len(page.select('main')) != 1:
        raise ShapeError('НКР: липсва очакваната страница ' + title)
    return page.main


def source_id(link, section):
    href = link.get('href', '') if link else ''
    match = re.fullmatch('/' + section + '/(' + UUID_PATH + ')', href)
    if not match:
        raise ShapeError('НКР: невалидна връзка към ' + section)
    return match[1]


def listing(raw, offset):
    main = main_content(raw, 'Концесии')
    counters = main.find_all(string=re.compile(r'^\s*\d+-\d+ от \d+\s*$'))
    if len(counters) != 1:
        raise ShapeError('НКР: липсва единен брояч')
    first, last, total = map(int, re.findall(r'\d+', counters[0]))
    listing = main.select_one('li a[href^="/concessions/"]')
    if not listing or first != offset + 1 or not first <= last <= total:
        raise ShapeError('НКР: разминаване в началото на страницата')
    cards = listing.find_parent('ul').find_all('li', recursive=False)
    rows = [catalogue_row(card) for card in cards]
    if len(rows) != last - first + 1:
        raise ShapeError('НКР: разминаване в броя на редовете')
    return rows, total


def catalogue_row(card):
    cells = card.select(':scope > div > div')
    # The register uses two layouts. Older cards omit the final two fields together.
    if len(cells) not in (8, 10):
        raise ShapeError('НКР: непълна карта на партида')
    fields = {}
    for name, cell in zip(FIELDS, cells):
        pair = cell.find_all(recursive=False)
        if not pair and not text(cell) and name in ('Свързана процедура', 'Европейски праг'):
            fields[name] = cell
        elif len(pair) == 2 and text(pair[0]) == name:
            fields[name] = pair[1]
        else:
            raise ShapeError('НКР: промяна на поле ' + name)
    number = fields['Идентификационен № и дата']
    key = source_id(number.a, 'concessions')
    related = fields['Свързана процедура']
    if not related.a and text(related) not in ('—', ''):
        raise ShapeError('НКР: липсва връзката към посочена процедура')
    return dict(id=key, reg_number=text(number), status=text(fields['Партида']), procedure_status='',
                     name=text(fields['Наименование']), kind=text(fields['Вид на концесия']),
                     subject=text(fields['Предмет на концесия']), area_extent=text(fields['Европейски праг']),
                     conceder=text(fields['Концедент']), related_id=source_id(related.a, 'procedures') if related.a else None,
                     related_reg=text(related) if related.a else None, source_url=CATALOGUE + '/' + key,
                     municipalities=[], concessionaire_eik=None)


def catalogue(fetch, previous):
    rows, total = listing(fetch('ncr', CATALOGUE), 0)
    page = 1
    while len(rows) < total:
        page += 1
        more, count = listing(fetch('ncr', CATALOGUE + f'?page={page}'), len(rows))
        if count != total:
            raise ShapeError('НКР: броячът се промени по време на четенето')
        rows.extend(more)
    preserve_ids(rows, previous)
    if len({r['id'] for r in rows}) != total:
        raise ShapeError('НКР: повторена партида')
    return rows, dict(pages=page, source_count=total)


def preserve_ids(rows, previous):
    # The migration changed the version nibble of the UUID. Require the registered number AND all other bits.
    # D-000189 belongs to two distinct source records on the new site.
    identities = {}

    def identity(row):
        return row['reg_number'], UUID(row['source_url'].rsplit('/', 1)[1]).int & ~(0xf << 76)

    for row in previous:
        key = identity(row)
        if key in identities and identities[key] != row['id']:
            raise ShapeError('НКР: нееднозначен исторически идентификатор')
        identities[key] = row['id']
    for row in rows:
        row['id'] = identities.get(identity(row), row['id'])


def detail(fetch, row):
    url = row['source_url']
    main = main_content(fetch('ncr', url), 'Информация за партида на концесия')
    label = main.find('span', string='Партиден №')
    value = label.find_next_sibling('span') if label else None
    if not value or row['reg_number'] not in list(value.stripped_strings):
        raise ShapeError('НКР: несъответстваща партида в профила')
    sections = [text(heading) for heading in main.select('section > h2')]
    if not {'Партида', 'Основни данни'} <= set(sections):
        raise ShapeError('НКР: непълен профил')
    for heading in main.select('section > h2'):
        if text(heading) == 'Обявления':
            for record in heading.parent.select('tbody tr'):
                if len(record.select('a[href^="/concessions/publications/"]')) != 1:
                    raise ShapeError('НКР: обявление без еднозначна връзка')
    documents, notices = [], []
    for link in main.select('a[href]'):
        href = link['href']
        if text(link) != 'Свали' and not href.startswith(('/concessions/publications/', '/concessions/documents/')):
            continue
        if re.fullmatch(f'/concessions/documents/{UUID_PATH}/{UUID_PATH}', href):
            item = link.find_parent('li')
            filename = item.select_one('span.truncate') if item else None
            if not text(filename):
                raise ShapeError('НКР: файл без име')
            documents.append(dict(url=ROOT + href, title=text(filename)))
        elif re.fullmatch(f'/concessions/publications/{UUID_PATH}', href):
            record = link.find_parent('tr')
            if not record or not record.td:
                raise ShapeError('НКР: обявление без вид')
            title = text(record.td)
            if not title:
                raise ShapeError('НКР: празно наименование на обявление')
            documents.append(dict(url=ROOT + href, title=title))
            # Some forms report corrections/termination, rather than an award. Keep their PDF as a document.
            if title.casefold().startswith(('обявление за възложена концесия', 'актуална информация за концесията',
                                            'формуляр за откриване на партида на концесия за добив')):
                raw = fetch('ncr', ROOT + href)
                if not raw.startswith(b'%PDF-') or b'%%EOF' not in raw[-1024:]:
                    raise ShapeError('НКР: непълен PDF на обявлението')
                try:
                    reader = PdfReader(io.BytesIO(raw))
                    value = ' '.join(' '.join(p.extract_text() for p in reader.pages).split())
                except (PyPdfError, ValueError, UnicodeError) as e:
                    raise ShapeError('НКР: нечетим PDF на обявлението') from e
                notices.append(dict(source_url=ROOT + href, **parse.notice_text(value)))
        else:
            raise ShapeError('НКР: непознат адрес за сваляне')
    return dict(id=row['id'], source_url=url, documents=documents, notices=notices)
