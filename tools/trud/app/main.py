"""The site of Труд и пенсии. Every page, JSON and CSV reads the serving layer through one snapshot per request."""
import csv
import datetime as dt
import io
import os
from decimal import ROUND_HALF_UP, Decimal
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from . import feedback, labels, queries
from ingest.config import AZ_LIST_URL, DATA, NOI_PAGE, NSI_PAGE
from ingest.noi import DATASETS

ROOT = Path(__file__).resolve().parent
SOFIA = ZoneInfo('Europe/Sofia')
NBSP = chr(0xa0)   # a number is never broken between its thousands, or from its unit

app = FastAPI(title='Труд и пенсии', docs_url=None, redoc_url=None)
app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
app.include_router(feedback.router('DenislavDenev/prozrachnost',
                                   Path(os.environ.get('TRUD_FEEDBACK', str(DATA / 'feedback'))), 'Труд и пенсии'))
templates = Jinja2Templates(directory=ROOT / 'templates')


# ---------------------------------------------------------------- formatting

def number(v, digits=0):
    """A number as Bulgarians write it: a space between thousands, a comma before the decimals; None is "няма данни"."""
    if v is None:
        return 'няма данни'
    q = Decimal(str(v)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return f'{q:,.{digits}f}'.replace(',', NBSP).replace('.', ',').replace('-', '−')


def date(v):
    if not v:
        return 'няма данни'
    if isinstance(v, str):
        v = dt.date.fromisoformat(v[:10])
    if isinstance(v, dt.datetime):
        v = v.astimezone(SOFIA)
    return v.strftime('%d.%m.%Y')


def moment(v):
    return 'няма данни' if not v else v.astimezone(SOFIA).strftime('%d.%m.%Y, %H:%M')


def month(v):
    return 'няма данни' if not v else f'{labels.MONTHS[v.month - 1]} {v.year}'


def money(v):
    return 'няма данни' if v is None else f'{number(v)}{NBSP}€'


def signed(v, digits=0):
    return 'няма данни' if v is None else ('+' if v > 0 else '') + number(v, digits)


templates.env.filters.update(num=number, date=date, moment=moment, month=month, money=money, signed=signed)
templates.env.globals.update(labels=labels, urlencode=urlencode)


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


def csv_response(name, rows):
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return Response('﻿' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{name}.csv"'})


def cell(v):
    """A value for CSV: nothing for "няма данни", a point for the decimals, the time in Bulgaria."""
    if v is None:
        return ''
    if isinstance(v, dt.datetime):
        return v.astimezone(SOFIA).isoformat(sep=' ', timespec='seconds')
    return v


def plain(rows):
    return [[cell(v) for v in row] for row in rows]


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


def wanted_month(c, text):
    """The month asked for as "2026-10", else the newest one with data."""
    months = queries.months(c)
    if not text:
        return months, months[0] if months else None
    found = next((m for m in months if m.strftime('%Y-%m') == text), None)
    if not found:
        raise HTTPException(404, 'Няма данни за този месец')
    return months, found


def wanted_year(years, year):
    if year is None:
        return years[0] if years else None
    if year not in years:
        raise HTTPException(404, 'Няма данни за тази година')
    return year


def known_dataset(d):
    if d not in labels.NOI:
        raise HTTPException(404, 'Няма такъв набор')
    return d


# ---------------------------------------------------------------- data with one scope for page, CSV and JSON

U_HEAD = ['Месец', 'Място', 'Регистрирани безработни', 'Прираст', 'Постъпили на работа', 'До 29 г.', 'Над 1 година',
          'Свободни работни места', 'Равнище, %', 'Изменение, пункта', 'Колони, които не равняват в оригинала', 'Файл']
U_KEYS = ['registered', 'delta', 'hired', 'youth', 'long_term', 'vacancies', 'rate', 'rate_delta']


def unemployment(c, m=None, o=None):
    """The rows of one month, or the whole history of one oblast when `o` is given."""
    obl = known_oblast(c, o)
    months, month_ = wanted_month(c, m)
    if obl:
        found = [dict(r, label_bg=obl['label_bg']) for r in queries.history(c, o)]
    else:
        found = queries.month_rows(c, month_) if month_ else []
    return months, month_, obl, found


def unemployment_table(found):
    return plain([[r['month'].strftime('%Y-%m'), r['label_bg'] or 'България', *[r[k] for k in U_KEYS],
                   ' '.join(labels.COLUMNS[x] for x in r['mismatch'].split()), r['file_url']] for r in found])


N_HEAD = ['Набор', 'Година', 'Поделение', 'Брой', '„Общо“ без граждани на други държави', 'Източник']


def noi_table(found):
    return plain([[labels.NOI[r['dataset']][0], r['year'], r['tp_name'], r['value'],
                   'да' if r['excludes_foreign'] else '', NOI_PAGE + DATASETS[r['dataset']][0]] for r in found])


W_HEAD = ['Година', 'Ниво', 'Място', 'Средна годишна брутна заплата, €', 'Източник']


def wage_table(found):
    return plain([[r['year'], 'област' if r['level'] == 'oblast' else 'район', r['label_bg'] or r['name'], r['wage_eur'],
                   NSI_PAGE] for r in found])


def as_json(head, table):
    return [dict(zip(head, row)) for row in table]


# ---------------------------------------------------------------- the start page

@app.get('/', response_class=HTMLResponse)
def home(request: Request, c=Depends(snap)):
    _, month_, _, found = unemployment(c)
    country = next((r for r in found if r['place'] == 'BG'), None)
    oblasts = sorted((r for r in found if r['place'] != 'BG'), key=lambda r: -r['rate'])
    years = queries.noi_years(c, 'pensioners')
    pensioners = queries.noi(c, 'pensioners', years[0], total=True)[0] if years else None
    wage_years = queries.wage_years(c)
    wages = [w for w in queries.wages(c, wage_years[0], level='oblast')] if wage_years else []
    return render(request, c, 'home.html', 'Табло', month=month_, country=country, oblasts=oblasts, pensioners=pensioners,
                  wages=wages, source=AZ_LIST_URL, noi_source=NOI_PAGE + DATASETS['pensioners'][0], nsi=NSI_PAGE)


# ---------------------------------------------------------------- the map

MEASURES = {'bezrabotica': 'Равнище на безработица', 'zaplata': 'Средна годишна заплата', 'pensioneri': 'Пенсионери'}
NUTS = {'oblasti': ('nuts3_code', 3, 'Област'), 'rayoni': ('nuts2', 2, 'Район'), 'makrorayoni': ('nuts1', 1, 'Макрорайон')}
PLURALS = {'oblasti': 'Области', 'rayoni': 'Райони', 'makrorayoni': 'Макрорайони'}
# a rate is not added up over oblasts, and НСИ gives no macro-regions for the wage
LEVELS = {'bezrabotica': ['oblasti'], 'zaplata': ['oblasti', 'rayoni'], 'pensioneri': ['oblasti', 'rayoni', 'makrorayoni']}


def mapdata(c, m='bezrabotica', l='oblasti', y=None):
    """The map, the list beside it and its CSV come from this one function. `y` is a month or a year."""
    if m not in MEASURES or l not in LEVELS[m]:
        raise HTTPException(400, 'Невалиден показател или ниво')
    column, nuts, single = NUTS[l]
    obl, regions = queries.places(c)
    values, hrefs = {}, {}
    if m == 'bezrabotica':
        months, when = wanted_month(c, y)
        periods = [[x.strftime('%Y-%m'), month(x)] for x in months]
        chosen = when.strftime('%Y-%m') if when else None
        found = queries.month_rows(c, when) if when else []
        values = {r['oblast_code']: float(r['rate']) for r in found if r['oblast_code']}
        country = next((r for r in found if r['place'] == 'BG'), None)
        lede = (f'{month(when).capitalize()} г.: равнище на регистрираната безработица в страната {number(country["rate"], 2)}%.'
                if country else 'Още няма данни.')
        unit, digits, linear, source, dataset = '%', 2, True, AZ_LIST_URL, 'Агенция по заетостта'
    else:
        years = queries.noi_years(c, 'pensioners') if m == 'pensioneri' else queries.wage_years(c)
        if y and not str(y).isdigit():
            raise HTTPException(404, 'Няма данни за тази година')
        year = wanted_year(years, int(y) if y else None)
        periods, chosen = [[str(x), str(x)] for x in years], str(year) if year else None
        digits, linear = 0, False
        if m == 'pensioneri':
            found = queries.noi(c, 'pensioners', year) if year else []
            by_oblast = {r['oblast_code']: r['value'] for r in found if r['oblast_code']}
            for o in obl:
                v = by_oblast.get(o['oblast_code'])
                if v is not None:
                    values[o['oblast_code']] = values.get(o['oblast_code'], 0) + v
            unit, source, dataset = 'души', NOI_PAGE + DATASETS['pensioners'][0], 'НОИ'
            lede = f'{year} г.: пенсионери по поделения на НОИ, средномесечен брой.' if found else 'Още няма данни.'
        else:
            found = queries.wages(c, year) if year else []
            values = {r['oblast_code'] if l == 'oblasti' else r['nuts2_code']: r['wage_eur']
                      for r in found if r['level'] == ('oblast' if l == 'oblasti' else 'region')}
            unit, source, dataset = '€', NSI_PAGE, 'НСИ'
            lede = f'{year} г.: средна годишна брутна заплата на наетите, в евро.' if found else 'Още няма данни.'
    items = {}
    for o in obl:
        code = o[column]
        item = items.setdefault(code, dict(code=code, name=o['label_bg'] if l == 'oblasti' else regions[code], v=None,
                                           rank=None, href=None))
        key = o['oblast_code'] if (l == 'oblasti' or m == 'pensioneri') else code
        v = values.get(key)
        if l == 'oblasti':
            item['v'], item['href'] = v, f'/oblasti/{o["oblast_code"]}'
        elif m == 'zaplata':
            item['v'] = v                       # the region's own number of НСИ
        elif v is not None:
            item['v'] = v + (item['v'] or 0)    # a count adds up
    data = sorted(items.values(), key=lambda r: (r['v'] is None, -(r['v'] or 0), r['name']))
    for rank, r in enumerate(data, 1):
        r['rank'] = rank if r['v'] is not None else None
    return dict(m=m, l=l, nuts=nuts, measures=list(MEASURES.items()), levels=[[k, PLURALS[k]] for k in LEVELS[m]],
                single=single, plural=PLURALS[l], title=MEASURES[m], unit=unit, digits=digits, linear=linear, items=data,
                years=periods, y=chosen, lede=lede, source=source, dataset=dataset,
                csv=f'/karta.csv?m={m}&l={l}' + (f'&y={chosen}' if chosen else ''))


@app.get('/karta', response_class=HTMLResponse)
def karta(request: Request, m: str = 'bezrabotica', l: str = 'oblasti', y: str | None = None, c=Depends(snap)):
    return render(request, c, 'karta.html', 'Карта', d=mapdata(c, m, l, y))


@app.get('/api/karta.json')
def karta_json(m: str = 'bezrabotica', l: str = 'oblasti', y: str | None = None, c=Depends(snap)):
    return mapdata(c, m, l, y)


@app.get('/karta.csv')
def karta_csv(m: str = 'bezrabotica', l: str = 'oblasti', y: str | None = None, c=Depends(snap)):
    d = mapdata(c, m, l, y)
    return csv_response('trud-karta', [[d['single'], f'{d["title"]} ({d["unit"]})', 'Период', 'Източник']]
                        + plain([[r['name'], r['v'], d['y'], d['source']] for r in d['items']]))


# ---------------------------------------------------------------- unemployment

@app.get('/bezrabotica', response_class=HTMLResponse)
def jobless(request: Request, m: str | None = None, o: str | None = None, c=Depends(snap)):
    months, month_, obl, found = unemployment(c, m, o)
    country = next((r for r in queries.month_rows(c, month_) if r['place'] == 'BG'), None) if month_ else None
    query = urlencode({k: v for k, v in [('m', m), ('o', o)] if v})
    return render(request, c, 'bezrabotica.html', 'Безработица', months=months, chosen=month_, oblast=obl, country=country,
                  table=found[::-1] if obl else found, oblasts=queries.places(c)[0], query=query, source=AZ_LIST_URL,
                  columns=labels.COLUMNS)


@app.get('/bezrabotica.csv')
def jobless_csv(m: str | None = None, o: str | None = None, c=Depends(snap)):
    return csv_response('trud-bezrabotica', [U_HEAD] + unemployment_table(unemployment(c, m, o)[3]))


@app.get('/bezrabotica.json')
def jobless_json(m: str | None = None, o: str | None = None, c=Depends(snap)):
    return as_json(U_HEAD, unemployment_table(unemployment(c, m, o)[3]))


# ---------------------------------------------------------------- one oblast

@app.get('/oblasti/{code}', response_class=HTMLResponse)
def oblast_page(request: Request, code: str, c=Depends(snap)):
    obl = known_oblast(c, code)
    history = queries.history(c, code)
    latest = history[-1] if history else None
    wages = queries.wages(c, oblast=code)
    noi = {}
    for r in queries.noi(c, oblast=code):
        noi.setdefault(r['year'], {})[r['dataset']] = r['value']
    return render(request, c, 'oblast.html', 'Безработица', oblast=obl, latest=latest, wages=wages,
                  noi=sorted(noi.items(), reverse=True), source=AZ_LIST_URL, noi_source=NOI_PAGE, nsi=NSI_PAGE)


# ---------------------------------------------------------------- pensions and benefits

def noi_scope(c, d, y):
    known_dataset(d)
    years = queries.noi_years(c, d)
    return years, wanted_year(years, y)


@app.get('/pensii', response_class=HTMLResponse)
def pensions(request: Request, d: str = 'pensioners', y: int | None = None, c=Depends(snap)):
    years, year = noi_scope(c, d, y)
    found = queries.noi(c, d, year) if year else []
    before = {r['tp_no']: r['value'] for r in queries.noi(c, d, year - 1)} if year else {}
    for r in found:
        old = before.get(r['tp_no'])
        r['change'] = None if old is None or r['value'] is None else r['value'] - old
    return render(request, c, 'pensii.html', 'Пенсии', d=d, years=years, year=year,
                  total=next((r for r in found if r['tp_no'] == 0), None),
                  table=[r for r in found if r['tp_no'] != 0], source=NOI_PAGE + DATASETS[d][0])


@app.get('/pensii.csv')
def pensions_csv(d: str = 'pensioners', y: int | None = None, o: str | None = None, c=Depends(snap)):
    if known_oblast(c, o):      # the oblast page: every set and year of one office
        return csv_response('trud-noi', [N_HEAD] + noi_table(queries.noi(c, oblast=o)))
    _, year = noi_scope(c, d, y)
    return csv_response('trud-noi', [N_HEAD] + noi_table(queries.noi(c, d, year) if year else []))


@app.get('/pensii.json')
def pensions_json(d: str = 'pensioners', y: int | None = None, c=Depends(snap)):
    _, year = noi_scope(c, d, y)
    return as_json(N_HEAD, noi_table(queries.noi(c, d, year) if year else []))


# ---------------------------------------------------------------- wages

def wage_scope(c, y=None, o=None):
    """One year, or the history of one oblast."""
    known_oblast(c, o)
    years = queries.wage_years(c)
    year = None if o else wanted_year(years, y)
    found = queries.wages(c, year, o) if (year or o) else []
    return years, year, found


@app.get('/zaplati', response_class=HTMLResponse)
def wages_page(request: Request, y: int | None = None, c=Depends(snap)):
    years, year, found = wage_scope(c, y)
    before = {(r['level'], r['name']): r['wage_eur'] for r in queries.wages(c, year - 1)} if year else {}
    for r in found:
        old = before.get((r['level'], r['name']))
        r['change'] = None if not old or r['wage_eur'] is None else (r['wage_eur'] - old) * 100 / old
    obl = [r for r in found if r['level'] == 'oblast']
    return render(request, c, 'zaplati.html', 'Заплати', years=years, year=year, oblasts=obl,
                  regions=[r for r in found if r['level'] == 'region'], source=NSI_PAGE,
                  chips=sorted(obl, key=lambda r: r['label_bg']), chosen=[r['oblast_code'] for r in obl[:3]])


@app.get('/zaplati.csv')
def wages_csv(y: int | None = None, o: str | None = None, c=Depends(snap)):
    return csv_response('trud-zaplati', [W_HEAD] + wage_table(wage_scope(c, y, o)[2]))


@app.get('/zaplati.json')
def wages_json(y: int | None = None, o: str | None = None, c=Depends(snap)):
    return as_json(W_HEAD, wage_table(wage_scope(c, y, o)[2]))


# ---------------------------------------------------------------- charts

def chart(unit, series_):
    return {'unit': unit, 'series': [{'name': name, 'points': points} for name, points in series_]}


def monthly(c, field, o):
    """The country, and the oblast beside it when asked for."""
    wanted = [('BG', 'България')] + ([(o, known_oblast(c, o)['label_bg'])] if o else [])
    return [(name, [[r['month'].strftime('%Y-%m'), float(r[field])] for r in queries.history(c, place)])
            for place, name in wanted]


@app.get('/api/series.json')
def series(k: str, o: str | None = None, d: str = 'pensioners', s: str | None = None, c=Depends(snap)):
    """{'unit', 'series': [{'name', 'points': [[period, value]]}]}; a period without data has no point."""
    if k == 'rate':
        return chart('%', monthly(c, 'rate', o))
    if k == 'registered':
        obl = known_oblast(c, o)
        found = queries.history(c, o or 'BG')
        return chart('души', [(obl['label_bg'] if obl else 'България',
                               [[r['month'].strftime('%Y-%m'), r['registered']] for r in found])])
    if k == 'noi':
        known_dataset(d)
        obl = known_oblast(c, o)
        found = queries.noi(c, d, oblast=o, total=not o)
        return chart('брой', [(obl['label_bg'] if obl else 'България',
                               [[str(r['year']), r['value']] for r in found if r['value'] is not None])])
    if k == 'wage':
        codes = [x for x in (s or o or '').split(',') if x][:3]
        out = []
        for code in codes:
            obl = known_oblast(c, code)
            out.append((obl['label_bg'], [[str(r['year']), r['wage_eur']] for r in queries.wages(c, oblast=code)
                                          if r['wage_eur'] is not None]))
        return chart('€', out)
    raise HTTPException(400, 'Непозната графика')


# ---------------------------------------------------------------- sources and method

def source_rows(c):
    out = {r['source']: r for r in queries.source_state(c)}
    # a source that has never been read is named too
    return [dict(out.get(key, dict(last_read=None, last_ok=None, status=None, error=None, rows=None)), source=key,
                 title=title, url=url, state=labels.STATES.get(out.get(key, {}).get('status'), 'не е четен'))
            for key, (title, url) in labels.SOURCES.items()]


@app.get('/sources', response_class=HTMLResponse)
def sources_page(request: Request, c=Depends(snap)):
    problems = [dict(p, title=labels.SOURCES.get(p['source'], (p['source'], None))[0],
                     state=labels.STATES.get(p['status'], p['status'])) for p in queries.source_problems(c)]
    return render(request, c, 'sources.html', 'Източници', rows=source_rows(c), problems=problems)


@app.get('/sources.json')
def sources_json(c=Depends(snap)):
    return [dict(source=r['source'], label=r['title'], last_ok=r['last_ok'].isoformat() if r['last_ok'] else None,
                 status=r['status'], rows=r['rows'], url=r['url']) for r in source_rows(c)]


@app.get('/sources.csv')
def sources_csv(c=Depends(snap)):
    return csv_response('trud-iztochnitsi', [['Източник', 'Адрес', 'Последно четене', 'Последно успешно', 'Състояние', 'Грешка']]
                        + plain([[r['title'], r['url'], r['last_read'], r['last_ok'], r['state'], r['error']]
                                 for r in source_rows(c)]))


@app.get('/how', response_class=HTMLResponse)
def how(request: Request, c=Depends(snap)):
    return render(request, c, 'how.html', '')
