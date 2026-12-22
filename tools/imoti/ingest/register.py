"""The monthly extracts of the property register (Агенция по вписванията, data.egov.bg). One extract is 100-200 MB of
JSON: it is read document by document and only counts leave this module.

What the data holds and what it does not:
  * a document is one registered act: type, registry office, date, a declared amount and its properties;
  * a property repeats inside an act (the source gives one entry per party), and there is no property id, so
    properties are never counted, only acts;
  * the amount has no currency, so it is checked for its type and then dropped;
  * an extract also carries acts dated in other months, some of them already given in the extract of their month.
    Only the acts dated in the month of the extract are counted, so no act is counted twice.
"""
import collections
import datetime as dt
import hashlib
import json
import re

from .pipeline import ShapeError

# the three kinds of property of the nomenclature, as bits
KINDS = {'10000500000000000086': 1, '10000500000000000087': 2, '10000500000000000088': 4}   # land, building, unit
DOC_KEYS = {'properties', 'siteCode', 'registerDate', 'worthValue', 'actTypeID', 'actType'}
PLACE_KEYS = {'propertyTypeID', 'propertyType', 'city', 'district', 'housingEstate', 'countrySide', 'municipality'}
HEAD = '{"success":true,"data":{"documents":['
NO_DATA = '{"success":true}'
MONTH_NAME = re.compile(r'Месечен екстракт за (\d{8})-(\d{8})')
DATE = re.compile(r'(\d\d)\.(\d\d)\.(\d{4})')
CHUNK = 1 << 20
BLANK = re.compile(r'[ \t\r\n]*')

# the two municipalities called Бяла are told apart by the office that registered the act
BYALA = {'Служба по вписванията - Варна': 'VAR', 'Служба по вписванията - Бяла': 'RSE'}
# names the register writes unlike EKATTE
ALIASES = {'ДОБРИЧ-ГРАД': 'ДОБРИЧ'}


def month_of(name):
    """The month of a resource by its name, or None for a resource that is not a monthly extract."""
    m = MONTH_NAME.fullmatch(name.strip())
    if not m:
        return None
    first, last = (dt.datetime.strptime(x, '%Y%m%d').date() for x in m.groups())
    if first.day != 1 or (first.year, first.month) != (last.year, last.month) or (last + dt.timedelta(1)).day != 1:
        raise ShapeError(f'периодът не е един месец: {name}')
    return first


def table(raw, header):
    """A nomenclature: {code: the other columns}. The same code may repeat only with the same last column."""
    data = json.loads(raw)
    if not data.get('success') or not isinstance(data.get('data'), list) or data['data'][:1] != [header]:
        raise ShapeError(f'номенклатурата няма колоните {header}')
    out = {}
    for row in data['data'][1:]:
        if len(row) != len(header) or not all(isinstance(v, str) and v for v in row):
            raise ShapeError(f'ред на номенклатура с друга форма: {row!r}'[:200])
        if row[0] in out and out[row[0]][-1] != row[-1]:
            raise ShapeError(f'кодът {row[0]} има две имена')
        out.setdefault(row[0], row[1:])
    return out


def offices(raw):
    return {code: v[0] for code, v in table(raw, ['Код', 'Служба по вписванията']).items()}


def act_types(raw):
    return table(raw, ['ActId', 'Книга', 'Акт'])


def property_types(raw):
    found = table(raw, ['PropertyTypeID', 'Вид имот'])
    if set(found) != set(KINDS):
        raise ShapeError(f'видовете имоти са други: {sorted(found)}')
    return found


def has_data(path):
    with open(path, encoding='utf-8') as f:
        return f.read(len(NO_DATA) + 1).strip() != NO_DATA


def documents(f):
    """The documents of one extract, one at a time. Anything but the exact envelope, or a file cut short, stops."""
    decode = json.JSONDecoder().raw_decode
    buf = f.read(CHUNK)
    if not buf.startswith(HEAD):
        raise ShapeError(f'не е месечен екстракт: {buf[:80]!r}')
    pos = len(HEAD)
    first = True

    def skip(buf, pos):   # to the next character that is not white space, reading on as needed
        while True:
            pos = BLANK.match(buf, pos).end()
            if pos < len(buf):
                return buf, pos
            buf, pos = f.read(CHUNK), 0
            if not buf:
                raise ShapeError('отрязан файл')

    while True:
        buf, pos = skip(buf, pos)
        if buf[pos] == ']':
            if (buf[pos:] + f.read()).strip() != ']}}':
                raise ShapeError('непознат край на файла')
            return
        if not first:
            if buf[pos] != ',':
                raise ShapeError('липсва запетая между два документа')
            buf, pos = skip(buf, pos + 1)
        while True:
            try:
                doc, pos = decode(buf, pos)
                break
            except ValueError:
                more = f.read(CHUNK)
                if not more:
                    raise ShapeError('отрязан файл') from None
                buf, pos = buf[pos:] + more, 0
        first = False
        yield doc


def _date(text):
    if text is None:
        return None
    m = DATE.fullmatch(text) if isinstance(text, str) else None
    if not m:
        raise ShapeError(f'дата с друг вид: {text!r}')
    try:
        return dt.date(int(m[3]), int(m[2]), int(m[1]))
    except ValueError:
        raise ShapeError(f'невалидна дата: {text!r}') from None


class Municipalities:
    """code by НСИ by the name the register writes, from core.municipality."""

    def __init__(self, rows):
        self.by_name = collections.defaultdict(list)
        for code, oblast, name in rows:
            self.by_name[name.upper()].append((code, oblast))

    def code(self, name, office):
        if name is None:
            return None
        found = self.by_name.get(ALIASES.get(name, name), [])
        if len(found) > 1:
            found = [f for f in found if f[1] == BYALA.get(office)]
        return found[0][0] if len(found) == 1 else None


def parse(path, month, offices_, acts, municipalities):
    """{key: row} of one extract, ready for pipeline.load():
      stat                         how every document was used
      a|<act>|<kinds>              acts of the month, each once
      m|<code>|<act>|<kinds>       acts of the month with a property in the municipality, once per municipality;
                                   <kinds> are the kinds of the properties there; code '-' is "not known"
    """
    stat = collections.Counter({k: 0 for k in ('documents', 'in_month', 'other_month', 'no_date', 'multi_municipality',
                                               'no_municipality', 'unmatched_municipality', 'identical')})
    national, places = collections.Counter(), collections.Counter()
    seen = set()
    with open(path, encoding='utf-8') as f:
        for doc in documents(f):
            if not isinstance(doc, dict) or set(doc) != DOC_KEYS:
                raise ShapeError(f'документ с други полета: {sorted(doc) if isinstance(doc, dict) else doc!r}'[:200])
            office = offices_.get(doc['siteCode'])
            act = doc['actTypeID']
            worth = doc['worthValue']
            if office is None:
                raise ShapeError(f'непозната служба: {doc["siteCode"]!r}')
            if act not in acts:
                raise ShapeError(f'непознат вид акт: {act!r}')
            if not (worth is None or type(worth) in (int, float)) or not isinstance(doc['properties'], list):
                raise ShapeError('друг тип на поле в документ')
            stat['documents'] += 1
            digest = hashlib.sha1(json.dumps(doc, sort_keys=True, ensure_ascii=False).encode()).digest()
            stat['identical'] += digest in seen
            seen.add(digest)
            mask, by_place = 0, {}
            for p in doc['properties']:
                if not isinstance(p, dict) or set(p) != PLACE_KEYS:
                    raise ShapeError('имот с други полета')
                if any(not (v is None or isinstance(v, str)) for v in p.values()):
                    raise ShapeError('друг тип на поле в имот')
                kind = KINDS.get(p['propertyTypeID'])
                if kind is None:
                    raise ShapeError(f'непознат вид имот: {p["propertyTypeID"]!r}')
                mask |= kind
                name = p['municipality']
                code = municipalities.code(name, office)
                if name is not None and code is None:
                    stat['unmatched_municipality'] += 1
                by_place[code] = by_place.get(code, 0) | kind
            date = _date(doc['registerDate'])
            if date is None:
                stat['no_date'] += 1
                continue
            if (date.year, date.month) != (month.year, month.month):
                stat['other_month'] += 1
                continue
            stat['in_month'] += 1
            national[(act, mask)] += 1
            known = {c: m for c, m in by_place.items() if c is not None}
            stat['multi_municipality'] += len(known) > 1
            if not known:
                stat['no_municipality'] += 1
                known = {'-': mask}
            for code, kinds in known.items():
                places[(code, act, kinds)] += 1
    # an extract mostly holds its own month; otherwise the file is not what the catalogue says it is
    if stat['in_month'] * 2 < stat['documents'] or not stat['documents']:
        raise ShapeError(f'екстрактът за {month:%m.%Y} има {stat["in_month"]} от {stat["documents"]} документа за месеца')
    rows = {'stat': dict(stat)}
    rows.update({f'a|{a}|{k}': {'n': n} for (a, k), n in national.items()})
    rows.update({f'm|{c}|{a}|{k}': {'n': n} for (c, a, k), n in places.items()})
    return rows


def hold_when(old, rows):
    """An extract read again with under 60 % of the documents it had is held."""
    return 1 if rows['stat']['documents'] < 0.6 * old['stat']['documents'] else 0
