"""The site of Транспорт. Every page, JSON and CSV reads the serving layer through one snapshot per request."""
import csv
import datetime as dt
import io
import os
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
from ingest.config import ATTRIBUTION, DATA, DATASET_URL, LICENCE_URL, RT_DATASET_URL
from ingest.store import ON_TIME

ROOT = Path(__file__).resolve().parent
SOFIA = ZoneInfo('Europe/Sofia')
NBSP = chr(0xa0)
INCOMPLETE = 1800       # seconds without reading in a day before its counts are called incomplete

app = FastAPI(title='Транспорт', docs_url=None, redoc_url=None)
app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
app.include_router(feedback.router('DenislavDenev/prozrachnost',
                                   Path(os.environ.get('TRANSPORT_FEEDBACK', str(DATA / 'feedback'))), 'Транспорт'))
templates = Jinja2Templates(directory=ROOT / 'templates')


def number(v, digits=0):
    """A number as Bulgarians write it; None is "няма данни"."""
    if v is None:
        return 'няма данни'
    return f'{v:,.{digits}f}'.replace(',', NBSP).replace('.', ',').replace('-', '−')


def minutes(seconds):
    """Seconds of delay as minutes with one decimal."""
    if seconds is None:
        return 'няма данни'
    return number(seconds / 60, 1) + NBSP + 'мин'


def share(part, whole):
    """A percent, or None without a whole: no passes is no data, not 0%."""
    return None if not whole else 100 * part / whole


def percent(v):
    return 'няма данни' if v is None else number(v, 1) + '%'


def date(v):
    return 'няма данни' if not v else v.strftime('%d.%m.%Y')


def moment(v):
    return 'няма данни' if not v else v.astimezone(SOFIA).strftime('%d.%m.%Y, %H:%M')


def missed(r):
    """Trips that should have appeared and did not; None where nothing can be said."""
    return r['observable'] - r['seen'] - r['cancelled'] if r['observable'] else None


templates.env.filters.update(num=number, minutes=minutes, percent=percent, date=date, moment=moment, missed=missed,
                             q=lambda s: quote(str(s), safe=''))
templates.env.globals.update(labels=labels, urlencode=urlencode, share=share, incomplete=INCOMPLETE, on_time=ON_TIME // 60)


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
        v='1', nav=nav, hub_url=hub, feedback_button=Markup(feedback.BUTTON), support_link=Markup(feedback.support_link(hub)),
        fresh=queries.fresh(c), attribution=ATTRIBUTION, licence_url=LICENCE_URL, dataset_url=DATASET_URL,
        rt_url=RT_DATASET_URL, **context))


def csv_response(name, header, rows):
    """Every line carries the licence of the data (CC BY-SA asks for it on what is made from them)."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([*header, 'Източник и лиценз'])
    w.writerows([*['' if v is None else v for v in row], ATTRIBUTION] for row in rows)
    return Response('﻿' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{name}.csv"'})


def period(p):
    if p not in labels.PERIODS:
        raise HTTPException(404, 'Няма такъв период')
    return p


@app.get('/healthz')
def health(request: Request, c=Depends(snap)):
    publication = request.state.publication
    return {'ok': True, 'publication': publication[0] if publication else None}


@app.get('/favicon.svg')
def favicon():
    return Response((ROOT / 'static/favicon.svg').read_text(encoding='utf-8'), media_type='image/svg+xml')


@app.get('/', response_class=HTMLResponse)
def home(request: Request, c=Depends(snap)):
    history = queries.days(c, 90)
    # the sentence is about the newest day read in full; an incomplete one is named as such when there is no other
    day = next((d for d in history if d['gap_s'] <= INCOMPLETE and d['passes']), history[0] if history else None)
    top = [r for r in queries.routes(c, queries.since(c, 7)) if r['passes']]
    top.sort(key=lambda r: share(r['on_time'], r['passes']))
    lines, stops = queries.counts(c)
    return render(request, c, 'home.html', 'Табло', day=day, history=history, top=top[:15], lines=lines, stops=stops)


@app.get('/karta', response_class=HTMLResponse)
def stop_map(request: Request, p: int = 7, c=Depends(snap)):
    rows = queries.stops(c, queries.since(c, period(p)))
    rows.sort(key=lambda r: -(r['median_s'] or 0))
    return render(request, c, 'karta.html', 'Карта', rows=rows, p=p)


@app.get('/api/spirki.json')
def stop_points(p: int = 7, c=Depends(snap)):
    return {'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [float(r['lon']), float(r['lat'])]},
         'properties': {'id': r['stop_id'], 'name': r['name'], 'code': r['code'], 'median': r['median_s'],
                        'passes': r['passes'], 'on_time': share(r['on_time'], r['passes'])}}
        for r in queries.stops(c, queries.since(c, period(p)))]}


@app.get('/linii', response_class=HTMLResponse)
def lines(request: Request, p: int = 7, c=Depends(snap)):
    return render(request, c, 'linii.html', 'Линии', rows=queries.routes(c, queries.since(c, period(p))), p=p,
                  last=queries.last_day(c))


@app.get('/linii.csv')
def lines_csv(p: int = 7, c=Depends(snap)):
    return csv_response('transport-linii', ['Линия', 'Вид', 'Маршрут', 'Курсове по разписание', 'Наблюдаеми', 'Появили се',
                        'Отменени', 'Не са се появили', 'Преминавания', 'Навреме', 'По-рано', 'По-късно',
                        'Типично закъснение, s', '9 от 10, s'],
                        [[r['short_name'], labels.TYPES.get(r['route_type']), r['long_name'], r['planned'], r['observable'],
                          r['seen'], r['cancelled'], missed(r), r['passes'], r['on_time'], r['early'], r['late'],
                          r['median_s'], r['p90_s']] for r in queries.routes(c, queries.since(c, period(p)))])


def known_route(c, route_id):
    found = queries.route(c, route_id)
    if not found:
        raise HTTPException(404, 'Няма такава линия')
    return found


@app.get('/linii/{route_id}', response_class=HTMLResponse)
def line(request: Request, route_id: str, c=Depends(snap)):
    route = known_route(c, route_id)
    return render(request, c, 'liniya.html', 'Линии', route=route, days=queries.route_days(c, route_id),
                  hours=queries.route_hours(c, route_id, queries.since(c, 30)))


@app.get('/linii/{route_id}/dni.csv')
def line_csv(route_id: str, c=Depends(snap)):
    route = known_route(c, route_id)
    return csv_response(f'transport-liniya-{route["route_id"]}', ['Ден', 'Линия', 'Курсове по разписание', 'Наблюдаеми',
                        'Появили се', 'Отменени', 'Не са се появили', 'Преминавания', 'Навреме', 'Типично закъснение, s',
                        '9 от 10, s'],
                        [[d['service_date'], route['short_name'], d['planned'], d['observable'], d['seen'], d['cancelled'],
                          missed(d), d['passes'], d['on_time'], d['median_s'], d['p90_s']]
                         for d in queries.route_days(c, route_id)])


@app.get('/spirki', response_class=HTMLResponse)
def stop_list(request: Request, p: int = 7, c=Depends(snap)):
    return render(request, c, 'spirki.html', 'Спирки', rows=queries.stops(c, queries.since(c, period(p))), p=p)


@app.get('/spirki.csv')
def stops_csv(p: int = 7, c=Depends(snap)):
    return csv_response('transport-spirki', ['Спирка', 'Номер', 'Ширина', 'Дължина', 'Преминавания', 'Навреме',
                        'Типично закъснение, s'],
                        [[r['name'], r['code'], r['lat'], r['lon'], r['passes'], r['on_time'], r['median_s']]
                         for r in queries.stops(c, queries.since(c, period(p)))])


def known_stop(c, stop_id):
    found = queries.stop(c, stop_id)
    if not found:
        raise HTTPException(404, 'Няма такава спирка')
    return found


@app.get('/spirki/{stop_id}', response_class=HTMLResponse)
def one_stop(request: Request, stop_id: str, c=Depends(snap)):
    return render(request, c, 'spirka.html', 'Спирки', stop=known_stop(c, stop_id), days=queries.stop_days(c, stop_id))


@app.get('/spirki/{stop_id}/dni.csv')
def stop_csv(stop_id: str, c=Depends(snap)):
    stop = known_stop(c, stop_id)
    return csv_response(f'transport-spirka-{stop["stop_id"]}', ['Ден', 'Спирка', 'Преминавания', 'Навреме',
                        'Типично закъснение, s'],
                        [[d['service_date'], stop['name'], d['passes'], d['on_time'], d['median_s']]
                         for d in queries.stop_days(c, stop_id)])


@app.get('/api/series.json')
def series(k: str, id: str | None = None, c=Depends(snap)):
    """{'unit', 'series': [{'name', 'points': [[period, value]]}]}; a period without data has no point."""
    if k == 'days':
        rows = list(reversed(queries.days(c)))
        points = [[str(d['service_date']), round(share(d['on_time'], d['passes']), 1)] for d in rows if d['passes']]
        return chart('%', [('Навреме', points)])
    if k == 'route-days':
        known_route(c, id)
        rows = reversed(queries.route_days(c, id))
        return chart('мин', [('Типично закъснение', [[str(d['service_date']), round(d['median_s'] / 60, 2)]
                                                      for d in rows if d['median_s'] is not None])])
    if k == 'route-hours':
        known_route(c, id)
        return chart('мин', [('Типично закъснение', [[f'{h["hour"]:02d} ч.', round(h['median_s'] / 60, 2)]
                                                      for h in queries.route_hours(c, id, queries.since(c, 30))])])
    if k == 'stop-days':
        known_stop(c, id)
        rows = reversed(queries.stop_days(c, id))
        return chart('мин', [('Типично закъснение', [[str(d['service_date']), round(d['median_s'] / 60, 2)] for d in rows])])
    raise HTTPException(400, 'Непозната графика')


def chart(unit, series_):
    return {'unit': unit, 'series': [{'name': name, 'points': points} for name, points in series_]}


def source_rows(c):
    out = []
    for r in queries.source_state(c):
        title, url = labels.SOURCES.get(r['source'], (r['source'], None))
        out.append(dict(r, title=title, url=url, state=labels.STATES.get(r['status'], 'не е четен')))
    return out


@app.get('/sources', response_class=HTMLResponse)
def sources_page(request: Request, c=Depends(snap)):
    return render(request, c, 'sources.html', 'Източници', rows=source_rows(c),
                  gaps=[d for d in queries.days(c, 30) if d['gap_s'] > INCOMPLETE])


@app.get('/sources.csv')
def sources_csv(c=Depends(snap)):
    return csv_response('transport-iztochnitsi', ['Източник', 'Адрес', 'Последно четене', 'Последно успешно', 'Състояние'],
                        [[r['title'], r['url'], r['last_read'], r['last_ok'], r['state']] for r in source_rows(c)])


@app.get('/sources.json')
def sources_json(c=Depends(snap)):
    return [dict(source=r['source'], label=r['title'], last_ok=r['last_ok'].isoformat() if r['last_ok'] else None,
                 status=r['status'], url=r['url']) for r in source_rows(c)]


@app.get('/how', response_class=HTMLResponse)
def how(request: Request, c=Depends(snap)):
    return render(request, c, 'how.html', '')
