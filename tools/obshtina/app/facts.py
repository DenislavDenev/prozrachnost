"""From points to what the pages say: the newest fact of a municipality, „на човек“, the figure of the oblast and of the
country for the same period, and the levels of the map.

Rules: numbers of different periods are never added or compared; „на човек“ is only by Население and names its date;
a place without a figure stays without one, it never counts as zero."""
from . import queries
from ingest.contract import BY_CODE, INDICATORS

PER = '_pp'   # the key of the „на човек“ form of an indicator, on the table and the map


def split(key):
    per = key.endswith(PER)
    ind = BY_CODE.get(key.removesuffix(PER))
    if not ind or per and not ind['per_person']:
        return None, False
    return ind, per


def period_label(point):
    start, end = point['period_start'], point['period_end']
    bucket = point['bucket']
    if '/' in bucket:
        return f'учебна {bucket} г.'
    if start and start != end:
        if bucket.isdigit() and len(bucket) == 4 and (start.month, start.day) != (1, 1):
            return f'ФГ {bucket} ({start:%d.%m.%Y} - {end:%d.%m.%Y})'
        if bucket.isdigit() and len(bucket) == 4:
            return f'{bucket} г.' if (end.month, end.day) == (12, 31) else f'{bucket} г. (към {end:%d.%m.%Y})'
        if start.day == 1 and (end - start).days < 32:
            return f'{start:%m.%Y} г.'
    if start and start == end and bucket.isdigit() and len(bucket) == 4:
        return f'{bucket} г. (към {end:%d.%m.%Y})'
    return f'към {end:%d.%m.%Y}'


def total(ind, per, codes, points, people):
    """(figure, places with data) of a group of municipalities: a sum, a sum over the residents of the same places,
    or a weighted mean. None when the indicator cannot be joined or nothing is known."""
    found = [(code, points[code]) for code in codes if code in points and points[code]['value'] is not None]
    if per:
        found = [(code, p) for code, p in found if people.get(code)]
        residents = sum(people[code] for code, _ in found)
        return (sum(p['value'] for _, p in found) / residents if residents else None), len(found)
    if ind['compare'] == 'sum':
        return (sum(p['value'] for _, p in found) if found else None), len(found)
    if ind['compare'] == 'weighted':
        weight = sum(p['weight'] or 0 for _, p in found)
        return (sum(p['value'] * p['weight'] for _, p in found if p['weight']) / weight if weight else None), len(found)
    return None, len(found)


def facts_of(c, ref, place):
    """The newest fact of each single-value indicator of one municipality, with the oblast and the country."""
    own = {}
    for p in queries.of_municipality(c, place['code']):
        own.setdefault(p['indicator'], []).append(p)
    oblast = [r['code'] for r in ref.values() if r['oblast_code'] == place['oblast_code']]
    everyone = [r['code'] for r in ref.values()]
    people_cache = {}
    out = []
    for ind in INDICATORS:
        series = own.get(ind['code'], [])
        if ind['items'] or not series:
            continue
        p = series[0]
        fact = dict(ind=ind, point=p, value=p['value'], period=period_label(p), series=series, per_person=None,
                    people_date=None, oblast=None, country=None, oblast_per=None, country_per=None, places=None)
        if ind['per_person']:
            if p['period_end'] not in people_cache:
                people_cache[p['period_end']] = queries.population(c, p['period_end'])
            day, people = people_cache[p['period_end']]
            if people.get(place['code']):
                fact.update(per_person=p['value'] / people[place['code']], people_date=day)
        if ind['scope'] == 'municipality' and ind['compare']:
            points = queries.of_period(c, ind['code'], p['bucket'])
            fact['oblast'], n = total(ind, False, oblast, points, {})
            fact['country'], fact['places'] = total(ind, False, everyone, points, {})
            if fact['per_person'] is not None:
                people = people_cache[p['period_end']][1]
                fact['oblast_per'] = total(ind, True, oblast, points, people)[0]
                fact['country_per'] = total(ind, True, everyone, points, people)[0]
        out.append(fact)
    return out, own


def default_bucket(c, code):
    """The period the table and the map show: the newest one, but a calendar year only when it is complete."""
    found = queries.buckets(c, code)
    for bucket, start, end in found:
        if bucket.isdigit() and len(bucket) == 4 and start and (start.month, start.day) == (1, 1) \
                and (end.month, end.day) != (12, 31) and len(found) > 1:
            continue
        return bucket, start, end
    return None


def column(c, key, bucket=None):
    """One indicator for every municipality in one period: {code: figure}, with what it needs to be joined into
    levels. None when there is no data."""
    ind, per = split(key)
    found = default_bucket(c, ind['code']) if bucket is None else next(
        (b for b in queries.buckets(c, ind['code']) if b[0] == bucket), None)
    if not found:
        return None
    bucket, start, end = found
    points = queries.of_period(c, ind['code'], bucket)
    day, people = queries.population(c, end) if per else (None, {})
    values = {}
    for code, p in points.items():
        if p['value'] is None or per and not people.get(code):
            continue
        values[code] = p['value'] / people[code] if per else p['value']
    label = period_label(dict(bucket=bucket, period_start=start, period_end=end))
    return dict(ind=ind, per=per, bucket=bucket, label=label, end=end, points=points, people=people, people_date=day,
                values=values, title=ind['title'] + (' на човек' if per else ''),
                unit=ind['unit'] + (' на човек' if per else ''), digits=(0 if ind['unit'] == '€' else 2) if per else ind['digits'])


def measures():
    """The indicators the map can colour, as (key, title): „на човек“ first where it exists."""
    out = []
    for ind in INDICATORS:
        if ind['items'] or not ind['compare']:
            continue
        if ind['per_person']:
            out.append((ind['code'] + PER, ind['title'] + ' на човек'))
        out.append((ind['code'], ind['title']))
    return out
