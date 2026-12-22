"""The site of Имоти. Every page, JSON and CSV reads the serving layer through one snapshot per request."""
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
from ingest.config import DATA, DATASET_URL, SALES_URL

ROOT = Path(__file__).resolve().parent
SOFIA = ZoneInfo('Europe/Sofia')
NBSP = chr(0xa0)   # a number is never broken between its thousands, or from its unit
LEVELS = [('obshtini', 'Общини'), ('oblasti', 'Области'), ('rayoni', 'Райони'), ('makrorayoni', 'Макрорайони')]
NUTS = {'obshtini': 4, 'oblasti': 3, 'rayoni': 2, 'makrorayoni': 1}
SINGLE = {'obshtini': 'Община', 'oblasti': 'Област', 'rayoni': 'Район', 'makrorayoni': 'Макрорайон'}

app = FastAPI(title='Имоти', docs_url=None, redoc_url=None)
app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
app.include_router(feedback.router('DenislavDenev/prozrachnost',
                                   Path(os.environ.get('IMOTI_FEEDBACK', str(DATA / 'feedback'))), 'Имоти'))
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


templates.env.filters.update(num=number, date=date, moment=moment, month=month)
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


def series_of(c, bit=None, oblast=None, code=None):
    """Month by month, oldest first: {'month', 'has_data', <group>: acts or None, 'total': acts or None}."""
    found = queries.counts(c, bit, oblast, code)
    out = []
    for m in reversed(queries.months(c)):
        row = {'month': m['month'], 'has_data': m['has_data'], 'total': None}
        for key, (_, acts) in labels.GROUPS.items():
            row[key] = sum(found.get((m['month'], a), 0) for a in acts) if m['has_data'] else None
        if m['has_data']:
            row['total'] = sum(n for (month_, _), n in found.items() if month_ == m['month'])
        out.append(row)
    return out


def latest(c):
    return next((m for m in queries.months(c) if m['has_data']), None)


def chosen_place(ref, o, code):
    """(oblast code, municipality code) of the filters: a municipality outside the chosen oblast is dropped."""
    oblasts = {r['oblast_code'] for r in ref.values()}
    if o and o not in oblasts:
        raise HTTPException(404, 'Няма такава област')
    by_code = {r['code']: r for r in ref.values()}
    if code and code not in by_code:
        raise HTTPException(404, 'Няма такава община')
    if code and o and by_code[code]['oblast_code'] != o:
        code = None
    return o or None, code or None


def kind_bit(v):
    if v and v not in labels.KINDS:
        raise HTTPException(404, 'Няма такъв вид имот')
    return labels.KINDS[v][1] if v else None


@app.get('/', response_class=HTMLResponse)
def home(request: Request, c=Depends(snap)):
    rows = series_of(c)
    last = latest(c)
    now = next((r for r in rows if last and r['month'] == last['month']), None)
    before = next((r for r in rows if last and r['month'] == last['month'].replace(year=last['month'].year - 1)), None)
    return render(request, c, 'home.html', 'Табло', last=last, now=now, before=before if before and before['has_data'] else None,
                  missing=[m['month'] for m in queries.months(c) if not m['has_data']])


# ---------------------------------------------------------------- the map

def mapdata(c, m='prodazhbi', l='obshtini', y=None):
    """The map, the list beside it and its CSV come from this one function."""
    if m not in labels.GROUPS or l not in NUTS:
        raise HTTPException(400, 'Невалиден показател или ниво')
    ref, regions = queries.reference(c)
    periods = [x['month'].strftime('%Y-%m') for x in queries.months(c) if x['has_data']]
    y = y or (periods[0] if periods else None)
    if y and y not in periods:
        raise HTTPException(404, 'Няма данни за този месец')
    name, acts = labels.GROUPS[m]
    found = queries.by_municipality(c, dt.date.fromisoformat(y + '-01'), acts) if y else {}
    items = {}
    for r in ref.values():
        code = r['eik'] if l == 'obshtini' else r['nuts' + str(NUTS[l])]
        label = r['name'] if l == 'obshtini' else r['oblast'] if l == 'oblasti' else regions[code]
        item = items.setdefault(code, dict(code=code, name=label, v=None, rank=None,
                                           href='/obshtini/' + r['code'] if l == 'obshtini' else None))
        if y:
            item['v'] = (item['v'] or 0) + found.get(r['code'], 0)
    data = sorted(items.values(), key=lambda r: (r['v'] is None, -(r['v'] or 0), r['name']))
    for rank, r in enumerate(data, 1):
        r['rank'] = rank if r['v'] else None
    total = next((x for x in series_of(c) if x['month'].strftime('%Y-%m') == y), None)
    when = month(dt.date.fromisoformat(y + '-01')) if y else None
    lede = 'Още няма данни.'
    if total:
        lede = f'{when} г.: {number(total[m])} вписани {labels.COUNTED[m]} в страната.'
    query = urlencode({'m': m, 'l': l, **({'y': y} if y else {})})
    return dict(m=m, l=l, o='bg', nuts=NUTS[l], title=name, plural=dict(LEVELS)[l], single=SINGLE[l], unit='вписани актове',
                digits=0, items=data, y=y, years=[[p, month(dt.date.fromisoformat(p + '-01'))] for p in periods], when=when,
                levels=LEVELS, countries={}, lede=lede, dataset='Имотен регистър', url=DATASET_URL, csv='/karta.csv?' + query,
                measures=[[k, v[0]] for k, v in labels.GROUPS.items()])


@app.get('/karta', response_class=HTMLResponse)
def karta(request: Request, m: str = 'prodazhbi', l: str = 'obshtini', y: str | None = None, c=Depends(snap)):
    return render(request, c, 'karta.html', 'Карта', d=mapdata(c, m, l, y))


@app.get('/api/karta.json')
def karta_json(m: str = 'prodazhbi', l: str = 'obshtini', y: str | None = None, c=Depends(snap)):
    return mapdata(c, m, l, y)


@app.get('/karta.csv')
def karta_csv(m: str = 'prodazhbi', l: str = 'obshtini', y: str | None = None, c=Depends(snap)):
    d = mapdata(c, m, l, y)
    return csv_response('imoti-karta', [[d['single'], d['title'], 'Месец', 'Източник']]
                        + plain([[r['name'], r['v'], d['y'], d['url']] for r in d['items']]))


# ---------------------------------------------------------------- acts

@app.get('/sdelki', response_class=HTMLResponse)
def deeds(request: Request, o: str | None = None, ob: str | None = None, v: str | None = None, t: str | None = None,
          c=Depends(snap)):
    ref, _ = queries.reference(c)
    oblast, code = chosen_place(ref, o, ob)
    bit = kind_bit(v)
    periods = [x['month'].strftime('%Y-%m') for x in queries.months(c) if x['has_data']]
    t = t or (periods[0] if periods else None)
    if t and t not in periods:
        raise HTTPException(404, 'Няма данни за този месец')
    oblasts = sorted({(r['oblast'], r['oblast_code']) for r in ref.values()})
    places = [r for r in ref.values() if not oblast or r['oblast_code'] == oblast]
    query = urlencode({k: x for k, x in [('o', oblast), ('ob', code), ('v', v)] if x})
    acts = queries.act_table(c, dt.date.fromisoformat(t + '-01')) if t else []
    return render(request, c, 'sdelki.html', 'Сделки', rows=series_of(c, bit, oblast, code)[::-1], oblasts=oblasts,
                  places=places, oblast=oblast, code=code, kind=v, t=t, periods=periods, acts=acts, query=query)


@app.get('/sdelki.csv')
def deeds_csv(o: str | None = None, ob: str | None = None, v: str | None = None, c=Depends(snap)):
    ref, _ = queries.reference(c)
    oblast, code = chosen_place(ref, o, ob)
    rows = series_of(c, kind_bit(v), oblast, code)[::-1]
    place = next((r['name'] for r in ref.values() if r['code'] == code), None) \
        or next((r['oblast'] for r in ref.values() if r['oblast_code'] == oblast), 'България')
    return csv_response('imoti-sdelki', [['Месец', 'Място', 'Вид имот', *[x[0] for x in labels.GROUPS.values()],
                                         'Всички актове']]
                        + plain([[r['month'].strftime('%Y-%m'), place, labels.KINDS[v][0] if v else 'всички',
                                  *[r[k] for k in labels.GROUPS], r['total']] for r in rows]))


@app.get('/aktove.csv')
def acts_csv(t: str, c=Depends(snap)):
    found = next((x for x in queries.months(c) if x['has_data'] and x['month'].strftime('%Y-%m') == t), None)
    if not found:
        raise HTTPException(404, 'Няма данни за този месец')
    return csv_response('imoti-aktove', [['Месец', 'Вид акт', 'Брой']]
                        + plain([[t, r['act_name'], r['n']] for r in queries.act_table(c, found['month'])]))


@app.get('/obshtini', response_class=HTMLResponse)
def municipalities(request: Request, c=Depends(snap)):
    ref, _ = queries.reference(c)
    last = latest(c)
    found = {k: queries.by_municipality(c, last['month'], acts) for k, (_, acts) in labels.GROUPS.items()} if last else {}
    table = [dict(code=r['code'], name=r['name'], oblast=r['oblast'],
                  values={k: v.get(r['code'], 0) for k, v in found.items()}) for r in ref.values()]
    return render(request, c, 'obshtini.html', 'Общини', rows=table if last else [], last=last)


@app.get('/obshtini/{code}', response_class=HTMLResponse)
def municipality(request: Request, code: str, c=Depends(snap)):
    ref, _ = queries.reference(c)
    found = next((r for r in ref.values() if r['code'] == code), None)
    if not found:
        raise HTTPException(404, 'Няма такава община')
    return render(request, c, 'obshtina.html', 'Общини', place=found, rows=series_of(c, code=code)[::-1])


# ---------------------------------------------------------------- the sales of the bailiffs

def sales_of(c, o, k):
    ref, _ = queries.reference(c)
    if o and o not in {r['oblast_code'] for r in ref.values()}:
        raise HTTPException(404, 'Няма такава област')
    if k and k not in queries.sale_kinds(c):
        raise HTTPException(404, 'Няма обяви за този вид')
    return queries.sales(c, o, k), ref


@app.get('/prinuditelni', response_class=HTMLResponse)
def forced(request: Request, o: str | None = None, k: str | None = None, c=Depends(snap)):
    rows, ref = sales_of(c, o, k)
    return render(request, c, 'prinuditelni.html', 'Публични продажби', rows=rows, oblasts=sorted({(r['oblast'], r['oblast_code']) for r in ref.values()}),
                  kinds=queries.sale_kinds(c), o=o, k=k, source=SALES_URL,
                  query=urlencode({a: b for a, b in [('o', o), ('k', k)] if b}))


@app.get('/prinuditelni.csv')
def forced_csv(o: str | None = None, k: str | None = None, c=Depends(snap)):
    rows, _ = sales_of(c, o, k)
    return csv_response('imoti-publichni-prodazhbi', [['Вид', 'Площ, кв. м', 'Начална цена', 'Валута', 'Населено място',
                                                      'Община', 'Окръжен съд', 'Срок от', 'Срок до', 'Обява']]
                        + plain([[r['kind'], r['area_m2'], r['price'], r['currency'], r['settlement'], r['municipality'],
                                  r['court'], r['term_from'], r['term_to'], f'{SALES_URL}/{r["id"]}'] for r in rows]))


# ---------------------------------------------------------------- charts

@app.get('/api/series.json')
def series(k: str, ob: str | None = None, g: str = 'prodazhbi', c=Depends(snap)):
    """{'unit', 'series': [{'name', 'points': [[month, value]]}]}; a month without data is a point with no value, so the line breaks."""
    if k != 'acts':
        raise HTTPException(400, 'Непозната графика')
    ref, _ = queries.reference(c)
    _, code = chosen_place(ref, None, ob)
    wanted = [x for x in g.split(',') if x in labels.GROUPS]
    rows = series_of(c, code=code)
    return {'unit': 'актове', 'series': [{'name': labels.GROUPS[x][0],
                                          'points': [[r['month'].strftime('%Y-%m'), r[x]] for r in rows]}
                                         for x in wanted]}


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
    return render(request, c, 'sources.html', 'Източници', rows=source_rows(c), problems=problems)


@app.get('/sources.json')
def sources_json(c=Depends(snap)):
    return [dict(source=r['source'], label=r['title'], last_ok=r['last_ok'].isoformat() if r['last_ok'] else None,
                 status=r['status'], rows=r['rows'], url=r['url']) for r in source_rows(c)]


@app.get('/sources.csv')
def sources_csv(c=Depends(snap)):
    return csv_response('imoti-iztochnitsi', [['Източник', 'Адрес', 'Последно четене', 'Последно успешно', 'Състояние', 'Грешка']]
                        + plain([[r['title'], r['url'], r['last_read'], r['last_ok'], r['state'], r['error']]
                                 for r in source_rows(c)]))


@app.get('/how', response_class=HTMLResponse)
def how(request: Request, c=Depends(snap)):
    return render(request, c, 'how.html', '', months=queries.months(c))
