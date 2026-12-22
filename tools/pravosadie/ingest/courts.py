"""The names of the courts. The tables write the same court in a few ways over the years; `canonical` brings them to one
(kind, place). A court that db/ref/courts.csv does not know stops the table: courts are never matched by likeness."""
import csv
import re

from .config import ROOT
from .pipeline import ShapeError

KINDS = {'as': 'Апелативен съд', 'vas': 'Военно-апелативен съд', 'vs': 'Военен съд', 'os': 'Окръжен съд',
         'sgs': 'Софийски градски съд', 'rs': 'Районен съд', 'adms': 'Административен съд',
         'sns': 'Специализиран наказателен съд', 'asns': 'Апелативен специализиран наказателен съд'}
# the kinds as groups, the way the comparative table splits them
GROUP = {'as': 'appellate', 'vas': 'appellate', 'vs': 'military', 'os': 'regional', 'sgs': 'regional',
         'rs': 'district', 'adms': 'admin', 'sns': 'specialised', 'asns': 'specialised'}
_FIXED = {'СГС': ('sgs', 'София'), 'Соф,градски съд': ('sgs', 'София'), 'СРС': ('rs', 'София'),
          'Соф,районен съд': ('rs', 'София'), 'Софийски окръжен съд': ('os', 'София-област'),
          'Военно-апелативен съд': ('vas', ''), 'Военно-апелативен': ('vas', ''), 'Спец, нак, съд': ('sns', ''),
          'Апелативен спец, наказателен съд': ('asns', ''), 'Апелативен спец, нак, съд': ('asns', ''), 'СНС': ('sns', ''), 'СпНС': ('sns', ''), 'АСНС': ('asns', ''),
          'АпСпНС': ('asns', '')}
_PREFIX = {'АС': 'as', 'ВС': 'vs', 'ОС': 'os', 'РС': 'rs', 'АдмС': 'adms', 'АдС': 'adms'}
_PLACE = {'Ген,Тошево': 'Генерал Тошево', 'В,Търново': 'Велико Търново', 'В, Търново': 'Велико Търново', 'В.Търново': 'Велико Търново', 'Козлудуй': 'Козлодуй',
          'София - град': 'София-град', 'София - област': 'София-област', 'София-окръг': 'София-област'}


def _bare(text):
    return re.sub(r'[.,\s-]', '', text).casefold()


_SPELLED = {_bare(k): v for k, v in _FIXED.items()}


def canonical(name):
    """(kind, place) of a court name as a table writes it; KeyError for a text that is no court name."""
    name = re.sub(r'\s+', ' ', name).strip()
    if _bare(name) in _SPELLED:     # «Спец. нак. съд», «Спец,нак, съд»
        return _SPELLED[_bare(name)]
    m = re.fullmatch(r'(АдмС|АдС|АС|ВС|ОС|РС)\s*(?:-\s*)?(\S.*)', name)
    if not m:
        raise KeyError(name)
    kind, place = _PREFIX[m.group(1)], _PLACE.get(m.group(2), m.group(2))
    if kind == 'os' and place == 'София':
        place = 'София-област'     # the court of the province; the city has СГС
    return kind, place


def registry(path=None):
    """{(kind, place): oblast_code} of db/ref/courts.csv."""
    with open(path or ROOT / 'db' / 'ref' / 'courts.csv', encoding='utf-8', newline='') as f:
        return {(r['kind'], r['place']): r['oblast_code'] for r in csv.DictReader(f)}


_LATIN = dict(zip('абвгдежзийклмнопрстуфхцчшщъьюя', ['a', 'b', 'v', 'g', 'd', 'e', 'zh', 'z', 'i', 'y', 'k', 'l', 'm',
                  'n', 'o', 'p', 'r', 's', 't', 'u', 'f', 'h', 'ts', 'ch', 'sh', 'sht', 'a', 'y', 'yu', 'ya']))


def code(kind, place):
    """The code in addresses and CSV: the kind and the town in Latin letters, for example rs-ihtiman."""
    town = ''.join(_LATIN.get(c, c) for c in place.lower())
    town = re.sub(r'[^a-z0-9]+', '-', town).strip('-')
    return f'{kind}-{town}' if town else kind


def title(kind, place):
    if kind in ('vas', 'sns', 'asns', 'sgs'):
        return KINDS[kind]
    if (kind, place) == ('rs', 'София'):
        return 'Софийски районен съд'
    return f'{KINDS[kind]} {place}'


def resolve(name, known, kind=None):
    """The (kind, place) of `name`, or None when the text is not a court name at all (a total, a note). Until 2015 the
    tables of one kind of court list the courts by their town only; `kind` is then the kind of the table."""
    try:
        court = canonical(name)
    except KeyError:
        if kind is None:
            return None
        text = re.sub(r'\s+', ' ', name).strip()
        place = _PLACE.get(text, text)
        if kind == 'adms' and place == 'София':        # «София» and «София-област» among the administrative courts
            court = ('adms', 'София-град')
        elif kind == 'os' and place in ('СГС', 'София-град'):
            court = ('sgs', 'София')
        elif kind == 'rs' and place in ('СРС', 'Софийски районен съд'):
            court = ('rs', 'София')
        else:
            court = (kind, 'София-област' if kind == 'os' and place == 'София' else place)
            court = next((k for k in known if k[0] == kind and k[1].casefold() == court[1].casefold()), court)
        return court if court in known else None
    if court not in known:
        court = next((k for k in known if k[0] == court[0] and k[1].casefold() == court[1].casefold()), court)
    if court not in known:
        raise ShapeError(f'непознат съд: {name!r}')
    return court
