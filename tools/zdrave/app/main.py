"""The site of Здравни пари. Every page, JSON and CSV reads the serving layer through one snapshot per request."""
import csv
import datetime as dt
import io
import os
from decimal import ROUND_HALF_UP, Decimal
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from . import feedback, labels, queries
from ingest.config import DATA, SEBRA_URL

ROOT = Path(__file__).resolve().parent
SOFIA = ZoneInfo('Europe/Sofia')
NBSP = chr(0xa0)   # a number is never broken between its thousands, or from its unit
MONTHS = ['януари', 'февруари', 'март', 'април', 'май', 'юни', 'юли', 'август', 'септември', 'октомври', 'ноември',
          'декември']

app = FastAPI(title='Здравни пари', docs_url=None, redoc_url=None)
app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
app.include_router(feedback.router('DenislavDenev/prozrachnost',
                                   Path(os.environ.get('ZDRAVE_FEEDBACK', str(DATA / 'feedback'))), 'Здравни пари'))
templates = Jinja2Templates(directory=ROOT / 'templates')


# ---------------------------------------------------------------- formatting

def number(v, digits=0):
    """A number as Bulgarians write it: a space between thousands, a comma before the decimals; None is "няма данни"."""
    if v is None:
        return 'няма данни'
    q = Decimal(str(v)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return f'{q:,.{digits}f}'.replace(',', NBSP).replace('.', ',').replace('-', '−')


def money(v):
    """Short money: from 1000 million in billions, millions only below a billion."""
    if v is None:
        return 'няма данни'
    a = abs(v)
    if a >= 1_000_000_000:
        return f'{number(v / 1_000_000_000, 2)}{NBSP}млрд.{NBSP}€'
    if a >= 1_000_000:
        return f'{number(v / 1_000_000, 2 if a < 10_000_000 else 1)}{NBSP}млн.{NBSP}€'
    return f'{number(v)}{NBSP}€'


def euro(v):
    return 'няма данни' if v is None else f'{number(v)}{NBSP}€'


def change(now, before):
    """The growth in percent against the same period a year before; None when it cannot be compared."""
    if now is None or not before or before < 0:
        return None
    return (now - before) * 100 / before


def percent(v):
    return 'няма данни' if v is None else f'{"+" if v > 0 else ""}{number(v, 1)}%'


def date(d):
    if d is None:
        return 'няма данни'
    return d.strftime('%d.%m.%Y')


def month(d):
    return 'няма данни' if d is None else f'{MONTHS[d.month - 1]} {d.year}'


def moment(t):
    return 'няма данни' if t is None else t.astimezone(SOFIA).strftime('%d.%m.%Y %H:%M')


def count(n, one, many):
    return f'{number(n)}{NBSP}{one if n == 1 else many}'


templates.env.filters.update(num=number, money=money, euro=euro, pct=percent, date=date, month=month, moment=moment,
                             count=count, q=lambda s: quote(str(s), safe=''))
templates.env.globals.update(labels=labels, change=change, MONTHS=MONTHS)


# ---------------------------------------------------------------- the request

def snap(request: Request):
    with queries.snapshot() as c:
        request.state.publication = queries.version(c)
        yield c


@app.middleware('http')
async def publication_headers(request: Request, call_next):
    response = await call_next(request)
    publication = getattr(request.state, 'publication', None)
    if publication:
        response.headers['X-Publication'] = str(publication[0])
        response.headers['ETag'] = f'W/"pub-{publication[0]}"'
        response.headers['Last-Modified'] = format_datetime(publication[1].astimezone(dt.timezone.utc), usegmt=True)
    return response


def render(request, c, name, nav, **context):
    hub = os.environ.get('HUB_URL', '/')
    return templates.TemplateResponse(request=request, name=name, context=dict(
        v='1', nav=nav, hub_url=hub, feedback_button=Markup(feedback.BUTTON),
        support_link=Markup(feedback.support_link(hub)), fresh=queries.fresh(c), **context))


def csv_response(name, header, rows):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows([['' if v is None else v for v in row] for row in rows])
    return Response('﻿' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{name}.csv"'})


def chart(unit, series):
    return {'unit': unit, 'series': [{'name': name, 'points': points} for name, points in series]}


@app.get('/healthz')
def health(request: Request, c=Depends(snap)):
    publication = request.state.publication
    return {'ok': True, 'publication': publication[0] if publication else None}


@app.get('/favicon.svg')
def favicon():
    return Response((ROOT / 'static/favicon.svg').read_text(encoding='utf-8'), media_type='image/svg+xml')


def known_oblast(c, code):
    if not code:
        return None
    for o in queries.places(c)[0]:
        if o['oblast_code'] == code:
            return o
    raise HTTPException(404, 'Няма такава област')


def known_category(k):
    if k and k not in labels.CATEGORIES:
        raise HTTPException(404, 'Няма такъв вид плащане')
    return k or None


def known_year(c, y, category=None):
    """The year asked for, or the newest one; None while nothing is read."""
    years = queries.years(c, category)
    if y is None:
        return (years[0] if years else None), years
    if y not in years:
        raise HTTPException(404, 'Няма данни за тази година')
    return y, years


def period(c, year, category=None):
    """(the last day of the newest report of the year, whether its categories end on different days)."""
    days = {}
    for r in queries.reports(c):
        if r['as_of'].year == year and (not category or r['category'] == category):
            days[r['category']] = max(r['as_of'], days.get(r['category'], r['as_of']))
    return (max(days.values()), len(set(days.values())) > 1) if days else (None, False)


# ---------------------------------------------------------------- the start page

@app.get('/', response_class=HTMLResponse)
def home(request: Request, c=Depends(snap)):
    latest = queries.latest(c)
    parts = [dict(latest[k], name=labels.CATEGORIES[k]) for k in labels.CATEGORIES if k in latest]
    together = len({p['as_of'] for p in parts}) == 1 and len(parts) == 3
    year = max((p['year'] for p in parts), default=None)
    top = queries.hospitals(c, year)[:10] if year else []
    return render(request, c, 'home.html', 'Табло', parts=parts, total=sum(p['total_eur'] for p in parts) if together else None,
                  year=year, top=top, period=period(c, year) if year else (None, False), lists=queries.pls_files(c)[:4])


# ---------------------------------------------------------------- the map

MEASURES = [('vsichki', 'Всичко', None), ('bolnichna', 'Болнична помощ', 'care'), ('lekarstva', 'Лекарства', 'drugs'),
            ('izdeliya', 'Медицински изделия', 'devices')]
LEVELS = [('oblasti', 'Области'), ('rayoni', 'Райони'), ('makrorayoni', 'Макрорайони')]
NUTS = {'oblasti': ('nuts3_code', 3, 'Област'), 'rayoni': ('nuts2', 2, 'Район'), 'makrorayoni': ('nuts1', 1, 'Макрорайон')}


def mapdata(c, m='vsichki', l='oblasti', y=None):
    """The map, the list beside it and its CSV come from this one function."""
    measure = {key: (name, category) for key, name, category in MEASURES}
    if m not in measure or l not in NUTS:
        raise HTTPException(400, 'Невалиден показател или ниво')
    title, category = measure[m]
    year, years = known_year(c, y, category)
    column, level, single = NUTS[l]
    obl, regions = queries.places(c)
    found = {}
    if year:
        for h in queries.hospitals(c, year, category):
            found[h['oblast_code']] = found.get(h['oblast_code'], 0) + h['amount']
    items = {}
    for o in obl:
        code = o[column]
        item = items.setdefault(code, dict(code=code, name=o['label_bg'] if l == 'oblasti' else regions[code], v=None,
                                           rank=None, href=None))
        if o['oblast_code'] in found:
            item['v'] = (item['v'] or 0) + float(found[o['oblast_code']])
        if l == 'oblasti' and year:
            item['href'] = '/bolnici?' + urlencode({k: v for k, v in [('o', o['oblast_code']), ('k', category), ('y', year)] if v})
    data = sorted(items.values(), key=lambda r: (r['v'] is None, -(r['v'] or 0), r['name']))
    for rank, r in enumerate(data, 1):
        r['rank'] = rank if r['v'] is not None else None
    last, mixed = period(c, year, category) if year else (None, False)
    lede = 'Още няма данни.'
    if year:
        lede = (f'{title}, {year} г. (до {month(last)}): {money(sum(found.values()))} по областта на лечебното заведение.'
                + (' Видовете плащане свършват в различни месеци.' if mixed else ''))
    return dict(m=m, l=l, nuts=level, y=year, years=years, measures=[(k, n) for k, n, _ in MEASURES], levels=LEVELS,
                single=single, plural=dict(LEVELS)[l], title=title, unit='€', items=data, lede=lede,
                source=labels.PAYMENTS, dataset=f'НЗОК, {year}' if year else 'НЗОК',
                csv='/karta.csv?' + urlencode({k: v for k, v in [('m', m), ('l', l), ('y', year)] if v}))


@app.get('/karta', response_class=HTMLResponse)
def karta(request: Request, m: str = 'vsichki', l: str = 'oblasti', y: int | None = None, c=Depends(snap)):
    return render(request, c, 'karta.html', 'Карта', d=mapdata(c, m, l, y))


@app.get('/api/karta.json')
def karta_json(m: str = 'vsichki', l: str = 'oblasti', y: int | None = None, c=Depends(snap)):
    return mapdata(c, m, l, y)


@app.get('/karta.csv')
def karta_csv(m: str = 'vsichki', l: str = 'oblasti', y: int | None = None, c=Depends(snap)):
    d = mapdata(c, m, l, y)
    return csv_response('zdrave-karta', [d['single'], f'{d["title"]} ({d["unit"]})', 'Година', 'Източник'],
                        [[r['name'], r['v'], d['y'], d['source']] for r in d['items']])


# ---------------------------------------------------------------- hospitals

@app.get('/bolnici', response_class=HTMLResponse)
def hospitals_page(request: Request, o: str | None = None, k: str | None = None, y: int | None = None, c=Depends(snap)):
    oblast, category = known_oblast(c, o), known_category(k)
    year, years = known_year(c, y, category)
    rows = queries.hospitals(c, year, category, o or None) if year else []
    total = sum(r['amount'] for r in rows) if rows else None
    return render(request, c, 'bolnici.html', 'Болници', rows=rows, total=total, year=year, years=years, oblast=oblast,
                  category=category, oblasts=queries.places(c)[0],
                  period=period(c, year, category) if year else (None, False),
                  query=urlencode({key: v for key, v in [('o', o), ('k', category), ('y', year)] if v}))


@app.get('/bolnici.csv')
def hospitals_csv(o: str | None = None, k: str | None = None, y: int | None = None, c=Depends(snap)):
    known_oblast(c, o)
    category = known_category(k)
    year, _ = known_year(c, y, category)
    rows = queries.hospitals(c, year, category, o or None) if year else []
    return csv_response('zdrave-bolnici',
                        ['Рег. №', 'Лечебно заведение', 'Област', 'Година', 'Вид плащане', 'До дата', 'Изплатено, €',
                         'Същият период година по-рано, €', 'Болнична помощ, €', 'Лекарства, €', 'Медицински изделия, €'],
                        [[r['reg_no'] if r['numbered'] else '', r['name'], r['oblast'], year,
                          labels.CATEGORIES.get(category, 'всички'), r['as_of'], r['amount'], r['previous'], r['care'],
                          r['drugs'], r['devices']] for r in rows])


def known_hospital(c, reg_no):
    found = queries.hospital(c, reg_no)
    if not found:
        raise HTTPException(404, 'Няма такова лечебно заведение')
    return found


@app.get('/bolnitsa', response_class=HTMLResponse)
def hospital_page(request: Request, r: str, c=Depends(snap)):
    h = known_hospital(c, r)
    found = queries.hospital_years(c, r)
    table = {}
    for row in found:
        table.setdefault(row['year'], {})[row['category']] = row
    return render(request, c, 'bolnitsa.html', 'Болници', h=h, table=sorted(table.items(), reverse=True),
                  corrections=queries.corrections(c, r))


@app.get('/bolnitsa.csv')
def hospital_csv(r: str, c=Depends(snap)):
    h = known_hospital(c, r)
    return csv_response('zdrave-bolnitsa', ['Лечебно заведение', 'Вид плащане', 'Месец', 'Изплатено, €'],
                        [[h['name'], labels.CATEGORIES[k], m.strftime('%Y-%m'), v] for m, k, v in queries.months(c, r)])


@app.get('/popravki.csv')
def corrections_csv(c=Depends(snap)):
    return csv_response('zdrave-popravki', ['Месец', 'Вид плащане', 'Рег. №', 'Лечебно заведение', 'Разлика, €'],
                        [[x['month'].strftime('%Y-%m'), labels.CATEGORIES[x['category']], x['reg_no'], x['name'],
                          x['difference_eur']] for x in queries.corrections(c)])


# ---------------------------------------------------------------- SEBRA

@app.get('/sebra', response_class=HTMLResponse)
def sebra_page(request: Request, y: int | None = None, c=Depends(snap)):
    found = queries.sebra_months(c)
    years = sorted({m.year for m, *_ in found}, reverse=True)
    if y is not None and y not in years:
        raise HTTPException(404, 'Няма данни за тази година')
    year = y or (years[0] if years else None)
    codes = queries.sebra_codes(c)
    totals = {}
    for m, code, amount, n in found:
        if m.year == year:
            have = totals.get(code, (0, 0))
            totals[code] = (have[0] + amount, have[1] + n)
    table = sorted((dict(code=k, description=codes[k], amount=a, count=n) for k, (a, n) in totals.items()),
                   key=lambda r: (-r['amount'], r['code']))
    last = max((d['day'] for d in queries.sebra_days(c, year)), default=None) if year else None
    return render(request, c, 'sebra.html', 'СЕБРА', year=year, years=years, table=table, last=last,
                  total=sum(r['amount'] for r in table) if table else None, source=SEBRA_URL)


@app.get('/sebra.csv')
def sebra_csv(y: int | None = None, c=Depends(snap)):
    return csv_response('zdrave-sebra', ['Ден', 'Код', 'Описание', 'Брой плащания', 'Сума, €'],
                        [[r['day'], r['code'], r['description'], r['count'], r['amount_eur']]
                         for r in queries.sebra_days(c, y)])


# ---------------------------------------------------------------- the drug list

CHANGES = {'added': 'влиза', 'removed': 'излиза'}


def known_list(files, t):
    if t is None:
        return next((f for f in files if f['previous']), files[0] if files else None)
    found = next((f for f in files if f['effective'].isoformat() == t), None)
    if not found:
        raise HTTPException(404, 'Няма списък с тази дата')
    return found


@app.get('/lekarstva', response_class=HTMLResponse)
def drugs_page(request: Request, t: str | None = None, c=Depends(snap)):
    files = queries.pls_files(c)
    chosen = known_list(files, t)
    changes = queries.pls_changes(c, chosen['effective']) if chosen else []
    return render(request, c, 'lekarstva.html', 'Лекарства', files=files, chosen=chosen, changes=changes, CHANGES=CHANGES)


@app.get('/lekarstva.csv')
def drugs_csv(t: str | None = None, c=Depends(snap)):
    effective = known_list(queries.pls_files(c), t)['effective'] if t else None
    return csv_response('zdrave-lekarstva',
                        ['В сила от', 'Промяна', 'АТС код', 'Международно наименование', 'Продукт', 'Лекарствена форма',
                         'Количество', 'Единица', 'Опаковка', 'Притежател на разрешението'],
                        [[r['effective'], CHANGES[r['change']], r['atc'], r['inn'], r['product'], r['form'], r['strength'],
                          r['unit'], r['pack'], r['holder']] for r in queries.pls_changes(c, effective)])


# ---------------------------------------------------------------- charts

@app.get('/api/series.json')
def series(k: str, r: str | None = None, s: str | None = None, c=Depends(snap)):
    """{'unit', 'series': [{'name', 'points': [[period, value]]}]}; a period without data has no point."""
    if k in ('months', 'hospital'):
        if k == 'hospital':
            known_hospital(c, r)
        found = queries.months(c, r if k == 'hospital' else None)
        scale, unit = (1e6, 'млн. €') if k == 'months' else (1e3, 'хил. €')
        return chart(unit, [(f'{name}, {unit}', [[m.strftime('%Y-%m'), round(float(v) / scale, 3)] for m, cat, v in found
                                                 if cat == key]) for key, name in labels.CATEGORIES.items()])
    if k == 'sebra':
        found = queries.sebra_months(c)
        codes = queries.sebra_codes(c)
        wanted = [x for x in (s or '').split(',') if x in codes]
        if not wanted:
            totals = {}
            for m, _, amount, _ in found:
                totals[m] = totals.get(m, 0) + amount
            return chart('млн. €', [('Всички плащания, млн. €',
                                     [[m.strftime('%Y-%m'), round(float(v) / 1e6, 3)] for m, v in sorted(totals.items())])])
        return chart('млн. €', [(f'{code}, млн. €', [[m.strftime('%Y-%m'), round(float(a) / 1e6, 3)]
                                                     for m, k_, a, _ in found if k_ == code]) for code in wanted])
    raise HTTPException(400, 'Непозната графика')


# ---------------------------------------------------------------- sources and method

def source_rows(c):
    out = []
    for r in queries.source_state(c):
        title, url = labels.SOURCES.get(r['source'], (r['source'], None))
        out.append(dict(r, title=title, url=url, state=labels.STATES.get(r['status'], 'не е четен')))
    return out


@app.get('/sources', response_class=HTMLResponse)
def sources_page(request: Request, c=Depends(snap)):
    problems = [dict(p, title=labels.SOURCES.get(p['source'], (p['source'], None))[0],
                     state=labels.STATES.get(p['status'], p['status'])) for p in queries.source_problems(c)]
    return render(request, c, 'sources.html', 'Източници', rows=source_rows(c), problems=problems,
                  reports=queries.reports(c))


@app.get('/sources.json')
def sources_json(c=Depends(snap)):
    return [dict(source=r['source'], label=r['title'], last_ok=r['last_ok'].isoformat() if r['last_ok'] else None,
                 status=r['status'], rows=r['rows'], url=r['url']) for r in source_rows(c)]


@app.get('/sources.csv')
def sources_csv(c=Depends(snap)):
    return csv_response('zdrave-iztochnitsi',
                        ['Източник', 'Адрес', 'Последно четене', 'Последно успешно', 'Състояние', 'Грешка'],
                        [[r['title'], r['url'], moment(r['last_read']), moment(r['last_ok']), r['state'], r['error']]
                         for r in source_rows(c)])


@app.get('/otcheti.csv')
def reports_csv(c=Depends(snap)):
    return csv_response('zdrave-otcheti', ['Вид плащане', 'До дата', 'От 1 януари, €', 'За месеца, €',
                                           'Лечебни заведения', 'Валута в оригинала', 'Файл', 'Бележки'],
                        [[labels.CATEGORIES[r['category']], r['as_of'], r['total_eur'], r['month_eur'], r['hospitals'],
                          r['currency'], r['url'], ' | '.join(r['notes'])] for r in queries.reports(c)])


@app.get('/how', response_class=HTMLResponse)
def how(request: Request, c=Depends(snap)):
    return render(request, c, 'how.html', '')
