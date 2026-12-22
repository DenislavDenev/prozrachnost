"""The site of Околна среда. Every page, JSON and CSV reads the serving layer through one snapshot per request."""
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
from ingest.config import DATA, DATASET_URL, FIRES_URL, GAMMA_URL

ROOT = Path(__file__).resolve().parent
SOFIA = ZoneInfo('Europe/Sofia')
QUAKES_PAGE = 'https://ndc.niggg.bas.bg/'
QUAKE_DAYS = 30
NBSP = chr(0xa0)   # a number is never broken between its thousands, or from its unit

app = FastAPI(title='Околна среда', docs_url=None, redoc_url=None)
app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
app.include_router(feedback.router('DenislavDenev/prozrachnost',
                                   Path(os.environ.get('SREDA_FEEDBACK', str(DATA / 'feedback'))), 'Околна среда'))
templates = Jinja2Templates(directory=ROOT / 'templates')


# ---------------------------------------------------------------- formatting

def number(v, digits=0):
    """A number as Bulgarians write it: a space between thousands, a comma before the decimals; None is "няма данни"."""
    if v is None:
        return 'няма данни'
    q = Decimal(str(v)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return f'{q:,.{digits}f}'.replace(',', NBSP).replace('.', ',').replace('-', '−')


def count(n, one, many):
    """A number with its word: "1 превишение", "5 превишения"."""
    return f'{number(n)}{NBSP}{one if n == 1 else many}'


def trimmed(v, digits=2):
    """number() without the zeros after the comma."""
    text = number(v, digits)
    return text.rstrip('0').rstrip(',') if v is not None and digits else text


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


def quarter(start):
    return f'{("I", "II", "III", "IV")[(start.month - 1) // 3]} тримесечие {start.year}'


templates.env.filters.update(num=number, count=count, short=trimmed, date=date, moment=moment, month=month, quarter=quarter,
                             region=labels.region, q=lambda s: quote(str(s), safe=''))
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


# ---------------------------------------------------------------- the start page

@app.get('/', response_class=HTMLResponse)
def home(request: Request, c=Depends(snap)):
    events = queries.quakes(c, days=QUAKE_DAYS)
    strongest = max(events, key=lambda e: (e['mag'], e['occurred_at']), default=None)
    years = queries.fire_years(c)
    year = years[-1] if years else None
    gamma = [g for g in queries.gamma_latest(c)]
    newest = max((g['measured_on'] for g in gamma), default=None)
    values = [g['value_usvh'] for g in gamma if g['measured_on'] == newest and g['value_usvh'] is not None]
    air = queries.air_latest_day(c)
    return render(request, c, 'home.html', 'Табло', events=events, strongest=strongest, year=year, years=years,
                  gamma=gamma, gamma_day=newest, low=min(values, default=None), high=max(values, default=None), air=air,
                  air_stations=queries.air_station_days(c, 30), days=QUAKE_DAYS)


# ---------------------------------------------------------------- the map

MEASURES = {'zemetreseniya': 'Земетресения', 'plosht': 'Опожарена площ', 'broy': 'Горски пожари'}
LEVELS = [('oblasti', 'Области'), ('rayoni', 'Райони'), ('makrorayoni', 'Макрорайони')]
NUTS = {'oblasti': ('nuts3_code', 3, 'Област'), 'rayoni': ('nuts2', 2, 'Район'), 'makrorayoni': ('nuts1', 1, 'Макрорайон')}


def mapdata(c, m='zemetreseniya', l='oblasti', y=None):
    """The map, the list beside it and its CSV come from this one function."""
    if m not in MEASURES or l not in NUTS:
        raise HTTPException(400, 'Невалиден показател или ниво')
    base = dict(m=m, l=l, nuts=NUTS[l][1], measures=list(MEASURES.items()), levels=LEVELS, single=NUTS[l][2],
                plural=dict(LEVELS)[l], title=MEASURES[m], items=[], years=[], y=None)
    if m == 'zemetreseniya':
        events = queries.quakes(c, days=QUAKE_DAYS)
        latest = events[0]['occurred_at'] if events else None
        base.update(unit='магнитуд', levels=[], latest=date(latest) if latest else None, source=QUAKES_PAGE, dataset='НИГГГ-БАН',
                    lede=f'Земетресенията от последните {QUAKE_DAYS} дни до {date(latest)}: {len(events)}.' if events else 'Още няма данни.',
                    csv=f'/zemetreseniya.csv?days={QUAKE_DAYS}', single='Земетресение', plural='Земетресения',
                    items=[dict(code=str(e['event_id']), name=f'{moment(e["occurred_at"])}, {e["municipality"] or labels.region(e["region"])}',
                                v=float(e['mag']), x=float(e['map_x']), y=float(e['map_y']), depth=float(e['depth_km']))
                           for e in events])
        return base
    obl, regions = queries.places(c)
    years = [r['year'] for r in queries.fire_years(c)][::-1]
    year = int(y) if y else (default_year(c, years))
    if years and year not in years:
        raise HTTPException(404, 'Няма данни за тази година')
    column, _, _ = NUTS[l]
    found = queries.fire_by_oblast(c, year) if year else {}
    items = {}
    for o in obl:
        code = o[column]
        name = o['label_bg'] if l == 'oblasti' else regions[code]
        items.setdefault(code, dict(code=code, name=name, v=None, rank=None, href=None))
        if l == 'oblasti':
            items[code]['href'] = f'/pozhari?o={o["oblast_code"]}&y={year}' if year else None
    # an oblast ИАГ does not list in a month it reports had no fire there: 0 in a year that has data
    if year and years:
        for o in obl:
            v = found.get(o['oblast_code'], (0, 0, 0))
            add = v[0] if m == 'broy' else v[1]
            item = items[o[column]]
            item['v'] = float(add) + (item['v'] or 0)
    data = sorted(items.values(), key=lambda r: (r['v'] is None, -(r['v'] or 0), r['name']))
    for rank, r in enumerate(data, 1):
        r['rank'] = rank if r['v'] else None
    total = next((r for r in queries.fire_years(c) if r['year'] == year), None)
    text = 'Още няма данни.'
    if total:
        text = (f'{year} г. (до {month(total["last_month"])}): {count(total["fires"], "горски пожар", "горски пожара")}, '
                f'{count(total["area"], "декар", "декара")}.')
    base.update(items=data, years=years, y=year, unit='декара' if m == 'plosht' else 'пожара', lede=text,
                source=FIRES_URL, dataset=f'ИАГ, {year}' if year else 'ИАГ', csv=f'/karta.csv?m={m}&l={l}' + (f'&y={year}' if year else ''))
    return base


def default_year(c, years):
    """The newest year with all twelve months, else the newest one."""
    full = [r['year'] for r in queries.fire_years(c) if r['months'] == 12]
    return max(full) if full else (years[0] if years else None)


@app.get('/karta', response_class=HTMLResponse)
def karta(request: Request, m: str = 'zemetreseniya', l: str = 'oblasti', y: int | None = None, c=Depends(snap)):
    return render(request, c, 'karta.html', 'Карта', d=mapdata(c, m, l, y))


@app.get('/api/karta.json')
def karta_json(m: str = 'zemetreseniya', l: str = 'oblasti', y: int | None = None, c=Depends(snap)):
    return mapdata(c, m, l, y)


@app.get('/karta.csv')
def karta_csv(m: str = 'plosht', l: str = 'oblasti', y: int | None = None, c=Depends(snap)):
    d = mapdata(c, m, l, y)
    return csv_response('sreda-karta', [[d['single'], f'{d["title"]} ({d["unit"]})', 'Година', 'Източник']]
                        + plain([[r['name'], r['v'], d['y'], d['source']] for r in d['items']]))


# ---------------------------------------------------------------- earthquakes

@app.get('/zemetreseniya', response_class=HTMLResponse)
def earthquakes(request: Request, o: str | None = None, mag: float | None = None, c=Depends(snap)):
    obl = known_oblast(c, o)
    events = queries.quakes(c, oblast=o, min_mag=mag)
    return render(request, c, 'zemetreseniya.html', 'Земетресения', events=events, oblasts=queries.places(c)[0],
                  oblast=obl, mag=mag, source=QUAKES_PAGE, query=urlencode({k: v for k, v in [('o', o), ('mag', mag)] if v}))


@app.get('/zemetreseniya.csv')
def earthquakes_csv(o: str | None = None, mag: float | None = None, days: int | None = None, c=Depends(snap)):
    known_oblast(c, o)
    events = queries.quakes(c, oblast=o, min_mag=mag, days=days)
    return csv_response('sreda-zemetreseniya', [['Време (българско)', 'Магнитуд', 'Дълбочина, km', 'Ширина', 'Дължина',
                                                 'Район по НИГГГ', 'Община', 'Област', 'Номер при НИГГГ']]
                        + plain([[e['occurred_at'], e['mag'], e['depth_km'], e['lat'], e['lon'], e['region'],
                                  e['municipality'], e['oblast'], e['event_id']] for e in events]))


# ---------------------------------------------------------------- fires

@app.get('/pozhari', response_class=HTMLResponse)
def fires_page(request: Request, o: str | None = None, y: int | None = None, c=Depends(snap)):
    obl = known_oblast(c, o)
    years = queries.fire_years(c, o)
    all_years = [r['year'] for r in queries.fire_years(c)]
    year = y if y is not None else default_year(c, all_years[::-1])
    if y is not None and y not in all_years:
        raise HTTPException(404, 'Няма данни за тази година')
    total = next((r for r in years if r['year'] == year), None)
    oblasts = queries.places(c)[0]
    found = queries.fire_by_oblast(c, year) if year else {}
    table = [dict(code=p['oblast_code'], name=p['label_bg'],
                  fires=found.get(p['oblast_code'], (0, 0, 0))[0], area=found.get(p['oblast_code'], (0, 0, 0))[1],
                  crown=found.get(p['oblast_code'], (0, 0, 0))[2]) for p in oblasts] if year else []
    table.sort(key=lambda r: (-r['area'], r['name']))
    return render(request, c, 'pozhari.html', 'Пожари', years=years, all_years=all_years, year=year, total=total,
                  months=queries.fire_months(c, year, o), table=table, oblast=obl, oblasts=oblasts,
                  breakdown=queries.fire_breakdown(c, year) if year and not o else {}, source=FIRES_URL,
                  query=urlencode({k: v for k, v in [('o', o), ('y', year)] if v}))


@app.get('/pozhari.csv')
def fires_csv(o: str | None = None, y: int | None = None, c=Depends(snap)):
    obl = known_oblast(c, o)
    rows = queries.fire_months(c, y, o)
    name = obl['label_bg'] if obl else 'България'
    return csv_response('sreda-pozhari', [['Месец', 'Място', 'Пожари', 'Опожарена площ, дка', 'От тях върхови, дка']]
                        + plain([[r['month'], name, r['fires'], r['area'], r['crown']] for r in rows]))


# ---------------------------------------------------------------- air

def stat_table(stats):
    """One row per station with its metrics as columns, keyed by (metric, threshold)."""
    columns, table = [], {}
    for s in stats:
        key = (s['metric'], s['threshold'])
        if key not in columns:
            columns.append(key)
        table.setdefault(s['station'], {})[key] = s['value']
    columns.sort(key=lambda k: (labels.METRIC_ORDER.index(k[0]), k[1] or 0))
    return columns, sorted(table.items())


@app.get('/vazduh', response_class=HTMLResponse)
def air_page(request: Request, p: str | None = None, t: str | None = None, z: str | None = None, c=Depends(snap)):
    periods = queries.air_periods(c)
    start = dt.date.fromisoformat(t) if t else (periods[0][0] if periods else None)
    if t and start not in [x[0] for x in periods]:
        raise HTTPException(404, 'Няма обобщения за това тримесечие')
    available = queries.air_pollutants(c, start) if start else []
    chosen = next((a for a in available if f'{a[0]}-{a[1]}' == z), None) if z else None
    if z and not chosen:
        raise HTTPException(404, 'Няма такава таблица')
    chosen = chosen or next((a for a in available if a == ('PM10', '24h')), available[0] if available else None)
    columns, table = stat_table(queries.air_stats(c, start, chosen[0], chosen[1])) if chosen else ([], [])
    if p and p not in queries.AIR_POLLUTANTS:
        raise HTTPException(404, 'Няма такъв замърсител')
    latest = queries.air_latest_day(c)
    return render(request, c, 'vazduh.html', 'Въздух', latest=latest, recent=queries.air_exceedances(c, days=30, pollutant=p),
                  pollutant=p, stations=queries.air_station_days(c), periods=periods, start=start, available=available,
                  chosen=chosen, columns=columns, table=table, source=DATASET_URL, all_stations=queries.air_stations(c))


@app.get('/vazduh/stantsiya', response_class=HTMLResponse)
def air_station(request: Request, s: str, c=Depends(snap)):
    if s not in queries.air_stations(c):
        raise HTTPException(404, 'Няма такава станция')
    quarters = {}
    for r in queries.air_stats(c, station=s):
        quarters.setdefault((r['period_from'], r['pollutant'], r['averaging'], r['unit']), []).append(r)
    return render(request, c, 'stantsiya.html', 'Въздух', station=s, exceedances=queries.air_exceedances(c, station=s),
                  quarters=quarters, source=DATASET_URL)


@app.get('/vazduh.csv')
def air_csv(s: str | None = None, p: str | None = None, c=Depends(snap)):
    rows = queries.air_exceedances(c, station=s, pollutant=p)
    return csv_response('sreda-vazduh', [['Ден', 'Станция', 'Замърсител', 'Норма', 'Пъти над прага', 'Праг', 'Единица']]
                        + plain([[r['day'], r['station'], labels.POLLUTANTS[r['pollutant']], labels.AVERAGING[r['averaging']],
                                  r['ratio'], r['threshold'], r['unit']] for r in rows]))


@app.get('/vazduh-obobshteniya.csv')
def air_stats_csv(t: str | None = None, z: str | None = None, s: str | None = None, c=Depends(snap)):
    start = dt.date.fromisoformat(t) if t else None
    pollutant, _, averaging = (z or '').partition('-')
    rows = queries.air_stats(c, start, pollutant or None, averaging or None, s)
    return csv_response('sreda-vazduh-obobshteniya', [['От', 'До', 'Замърсител', 'Осредняване', 'Станция', 'Показател', 'Праг',
                                                       'Стойност', 'Единица']]
                        + plain([[r['period_from'], r['period_to'], labels.POLLUTANTS[r['pollutant']],
                                  labels.AVERAGING[r['averaging']], r['station'], labels.METRICS[r['metric']], r['threshold'],
                                  r['value'], r['unit']] for r in rows]))


# ---------------------------------------------------------------- radiation

@app.get('/radiatsiya', response_class=HTMLResponse)
def radiation(request: Request, n: str = 'national', c=Depends(snap)):
    if n not in labels.NETWORKS:
        raise HTTPException(404, 'Няма такава мрежа')
    latest = [g for g in queries.gamma_latest(c) if g['network'] == n]
    latest.sort(key=lambda g: (g['value_usvh'] is None, -(g['value_usvh'] or 0), g['station']))
    stations = [g['station'] for g in sorted(latest, key=lambda g: g['station']) if g['value_usvh'] is not None]
    return render(request, c, 'radiatsiya.html', 'Радиация', network=n, latest=latest, stations=stations,
                  chosen=stations[:3], source=GAMMA_URL)


@app.get('/radiatsiya.csv')
def radiation_csv(n: str | None = None, c=Depends(snap)):
    rows = queries.gamma_history(c, n)
    return csv_response('sreda-radiatsiya', [['Ден', 'Мрежа', 'Станция', 'µSv/h', 'Бележка на източника']]
                        + plain([[r['measured_on'], labels.NETWORKS[r['network']], r['station'], r['value_usvh'], r['note']]
                                 for r in rows]))


# ---------------------------------------------------------------- charts

@app.get('/api/series.json')
def series(k: str, o: str | None = None, y: int | None = None, mag: float | None = None, s: str | None = None,
           n: str = 'national', p: str | None = None, c=Depends(snap)):
    """{'unit', 'series': [{'name', 'points': [[period, value]]}]}; a period without data has no point."""
    if k == 'fires-year':
        known_oblast(c, o)
        rows = queries.fire_years(c, o)
        return chart('декара', [('Опожарена площ', [[str(r['year']), float(r['area'])] for r in rows])])
    if k == 'fires-count':
        known_oblast(c, o)
        rows = queries.fire_years(c, o)
        return chart('пожара', [('Горски пожари', [[str(r['year']), r['fires']] for r in rows])])
    if k == 'fires-month':
        known_oblast(c, o)
        rows = queries.fire_months(c, y, o)
        return chart('декара', [('Опожарена площ', [[r['month'].strftime('%Y-%m'), float(r['area'])] for r in rows])])
    if k == 'quakes-day':
        known_oblast(c, o)
        return chart('брой', [('Земетресения', [[str(d), n_] for d, n_ in queries.quake_days(c, o, mag)])])
    if k == 'air-month':
        months = queries.air_months(c, s)
        wanted = [x for x in (p or 'PM10').split(',') if x in queries.AIR_POLLUTANTS]
        return chart('превишения', [(labels.POLLUTANTS[x], [[m.strftime('%Y-%m'), found.get(x, 0)] for m, found, _ in months])
                                    for x in wanted])
    if k == 'gamma':
        if n not in labels.NETWORKS:
            raise HTTPException(404, 'Няма такава мрежа')
        wanted = [x for x in (s or '').split('|') if x]
        rows = queries.gamma_series(c, n, wanted)
        return chart('µSv/h', [(x, [[str(r['measured_on']), float(r['value_usvh'])] for r in rows
                                    if r['station'] == x and r['value_usvh'] is not None]) for x in wanted])
    raise HTTPException(400, 'Непозната графика')


def chart(unit, series_):
    return {'unit': unit, 'series': [{'name': name, 'points': points} for name, points in series_]}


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
    return csv_response('sreda-iztochnitsi', [['Източник', 'Адрес', 'Последно четене', 'Последно успешно', 'Състояние', 'Грешка']]
                        + plain([[r['title'], r['url'], r['last_read'], r['last_ok'], r['state'], r['error']]
                                 for r in source_rows(c)]))


@app.get('/how', response_class=HTMLResponse)
def how(request: Request, c=Depends(snap)):
    return render(request, c, 'how.html', '')
