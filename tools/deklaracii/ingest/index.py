"""<year>/list.xml: MainCategory > Category > Institution > Person > Name, Position > Name, Declaration.

One row per Declaration element (the list's own unit), and one for a position listed without any. The list gives no identifier of a person: the Person elements
are only counted, never joined across institutions or years."""
import collections
import re
import xml.etree.ElementTree as ET

from .pipeline import ShapeError

CHILDREN = {
    'root': {'MainCategory'}, 'MainCategory': {'Category'}, 'Category': {'Institution'}, 'Institution': {'Person'},
    'Person': {'Name', 'Position'}, 'Position': {'Name', 'Declaration'}, 'Declaration': {'Sent', 'xmlFile', 'Title'},
    'Name': set(), 'Sent': set(), 'xmlFile': set(), 'Title': set(),
}
ATTRIBUTES = {'MainCategory': {'Name'}, 'Category': {'Name'}, 'Institution': {'Name', 'Show'}}
FILE_NAME = r'[0-9A-Fa-f-]{36}\d{0,10}\.xml'


def text(element, tag, required=False):
    found = element.findall(tag)
    if len(found) > 1 or (required and not found):
        raise ShapeError(f'{element.tag}: {len(found)} елемента {tag}')
    value = ((found[0].text or '') if found else '').strip()
    if required and not value:
        raise ShapeError(f'{element.tag}: празен {tag}')
    return value


def xml(raw):
    """The bytes as XML. An HTML page, a cut file or a document type definition is not an answer."""
    if b'<!DOCTYPE' in raw[:2000]:
        raise ShapeError('отговорът не е XML на регистъра')
    try:
        return ET.fromstring(raw)
    except ET.ParseError as e:
        raise ShapeError(f'невалиден XML: {e}') from e


def parse(raw):
    """{key: row} of every Declaration element of the list and of every position without one."""
    root = xml(raw)
    if root.tag != 'root':
        raise ShapeError(f'неочакван корен {root.tag}')
    for element in root.iter():
        if element.tag not in CHILDREN:
            raise ShapeError(f'непознат елемент {element.tag}')
        if {c.tag for c in element} - CHILDREN[element.tag]:
            raise ShapeError(f'{element.tag}: непознат вложен елемент')
        if set(element.attrib) - ATTRIBUTES.get(element.tag, set()):
            raise ShapeError(f'{element.tag}: непознат атрибут')
    rows, seen = {}, collections.Counter()
    for main in root.findall('MainCategory'):
        for category in main.findall('Category'):
            for institution in category.findall('Institution'):
                for person in institution.findall('Person'):
                    name = text(person, 'Name', True)
                    positions = person.findall('Position')
                    if not positions:
                        raise ShapeError('лице без длъжност')
                    first = True
                    for position in positions:
                        held = text(position, 'Name')
                        # a position may be listed with no declaration under it: it is a row too
                        for declaration in position.findall('Declaration') or [None]:
                            file = sent = title = None
                            if declaration is not None:
                                file = text(declaration, 'xmlFile') or None
                                if file and not re.fullmatch(FILE_NAME, file):
                                    raise ShapeError(f'неочаквано име на файл {file!r}')
                                sent = text(declaration, 'Sent', True)
                                if sent not in ('True', 'False'):
                                    raise ShapeError(f'Sent = {sent!r}')
                                sent, title = sent == 'True', text(declaration, 'Title') or None
                            row = dict(main_category=main.get('Name'), category=category.get('Name') or '',
                                       institution=institution.get('Name') or '', person_first=first, declarant=name,
                                       position=held, xml_file=file, sent=sent, title=title,
                                       listed=declaration is not None)
                            first = False
                            if not row['category'] or not row['institution']:
                                raise ShapeError('категория или институция без име')
                            key = '|'.join((row['category'], row['institution'], name, held, file or ''))
                            seen[key] += 1
                            row['seq'] = seen[key]
                            rows[f'{key}|{seen[key]}'] = row
    if (sum(r['listed'] for r in rows.values()) != len(root.findall('.//Declaration'))
            or sum(r['person_first'] for r in rows.values()) != len(root.findall('.//Person'))):
        raise ShapeError('броят на прочетените редове не е броят в списъка')
    if not rows:
        raise ShapeError('списъкът е празен')
    return rows
