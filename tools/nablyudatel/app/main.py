"""The site of Наблюдател. Every page, JSON and CSV reads the serving layer through one snapshot per request."""
import csv
import datetime as dt
import io
import os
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

ROOT = Path(__file__).resolve().parent
SOFIA = ZoneInfo('Europe/Sofia')
NBSP = chr(0xa0)
SHOWN = 1000   # rows of the list by state on the page; the CSV has all

app = FastAPI(title='Наблюдател на данните', docs_url=None, redoc_url=None)
app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
app.include_router(feedback.router('DenislavDenev/prozrachnost', Path(os.environ.get(
    'NABLYUDATEL_FEEDBACK', '/var/lib/nablyudatel-web')), 'Наблюдател'))
templates = Jinja2Templates(directory=ROOT / 'templates')


def number(v):
    return 'няма данни' if v is None else f'{v:,.0f}'.replace(',', NBSP)


def days(v):
    """The rhythm in days: a whole number without ",0"."""
    return 'няма данни' if v is None else f'{v:g}'.replace('.', ',') if float(v) % 1 else f'{v:.0f}'


def date(v):
    if not v:
        return 'няма данни'
    if isinstance(v, dt.datetime):
        v = v.astimezone(SOFIA)
    return v.strftime('%d.%m.%Y')


def moment(v):
    return 'няма данни' if not v else v.astimezone(SOFIA).strftime('%d.%m.%Y, %H:%M')


templates.env.filters.update(num=number, days=days, date=date, moment=moment)
templates.env.globals.update(labels=labels)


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
        support_link=Markup(feedback.support_link(hub)), sweep=queries.sweep(c), **context))


def cell(v):
    """A value for CSV: nothing for "няма данни", the time in Bulgaria; a text that would start a formula is quoted."""
    if v is None:
        return ''
    if isinstance(v, dt.datetime):
        return v.astimezone(SOFIA).isoformat(sep=' ', timespec='seconds')
    if isinstance(v, str) and v[:1] in '=+-@\t':
        return "'" + v
    return v


def csv_response(name, head, rows):
    out = io.StringIO()
    csv.writer(out).writerows([head] + [[cell(v) for v in row] for row in rows])
    return Response('﻿' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{name}.csv"'})


DATASET_HEAD = ['Организация', 'Набор', 'Адрес', 'Ресурси', 'Ритъм (дни)', 'Последно обновяване', 'Дни с обновяване', 'Състояние',
                'Изчезнал']


def dataset_rows(found):
    return [[d['org_name'], d['name'], labels.DATASET_URL + d['uri'], d['n_resources'], d['median_days'], d['last_update'],
             d['updates'], labels.STATUS[d['status']], d['gone_at']] for d in found]


EVENT_HEAD = ['Кога', 'Какво', 'Организация', 'Набор', 'Адрес', 'Преди', 'Сега']


def event_rows(found):
    return [[e['at'], labels.EVENT[e['kind']], e['org_name'], e['name'], labels.DATASET_URL + e['dataset_uri'], e['was'],
             e['now']] for e in found]


# ---------------------------------------------------------------- pages

@app.get('/healthz')
def health(request: Request, c=Depends(snap)):
    publication = request.state.publication
    return {'ok': True, 'publication': publication[0] if publication else None}


@app.get('/favicon.svg')
def favicon():
    return Response((ROOT / 'static' / 'favicon.svg').read_bytes(), media_type='image/svg+xml')


@app.get('/', response_class=HTMLResponse)
def home(request: Request, c=Depends(snap)):
    found = queries.orgs(c)
    return render(request, c, 'home.html', 'Табло', totals=queries.totals(c), orgs=[o for o in found if o['stopped']][:15],
                  events=queries.events(c, ('gone', 'rewritten', 'resource-gone', 'back'), limit=100),
                  has_events=bool(queries.event_days(c)))


@app.get('/api/series.json')
def series(c=Depends(snap)):
    days_ = queries.event_days(c)
    return {'series': [{'name': labels.EVENT[k].capitalize(), 'points': [[d.isoformat(), n] for d, kind, n in days_ if kind == k]}
                       for k in ('gone', 'rewritten', 'resource-gone')]}


@app.get('/events.csv')
def events_csv(c=Depends(snap)):
    return csv_response('nablyudatel-sabitiya', EVENT_HEAD, event_rows(queries.events(c, labels.EVENT)))


@app.get('/organizacii', response_class=HTMLResponse)
def organisations(request: Request, c=Depends(snap)):
    return render(request, c, 'orgs.html', 'Организации', orgs=queries.orgs(c))


@app.get('/organizacii.csv')
def organisations_csv(c=Depends(snap)):
    keys = ['name', 'datasets', 'ok', 'late', 'stopped', 'unknown', 'gone']
    return csv_response('nablyudatel-organizacii', ['Организация', 'Набори', 'Обновяват се', 'Закъсняват', 'Спрели',
                                                    'Малко история', 'Изчезнали'],
                        [[o[k] for k in keys] for o in queries.orgs(c)])


def found_org(c, org_id):
    o = queries.org(c, org_id)
    if not o:
        raise HTTPException(404)
    return o


@app.get('/organizacii/{org_id}', response_class=HTMLResponse)
def organisation(request: Request, org_id: int, c=Depends(snap)):
    return render(request, c, 'org.html', 'Организации', org=found_org(c, org_id), datasets=queries.org_datasets(c, org_id))


@app.get('/organizacii/{org_id}/nabori.csv')
def organisation_csv(org_id: int, c=Depends(snap)):
    found_org(c, org_id)
    return csv_response(f'nablyudatel-organizaciya-{org_id}', DATASET_HEAD, dataset_rows(queries.org_datasets(c, org_id)))


@app.get('/nabori', response_class=HTMLResponse)
def datasets_page(request: Request, s: str = 'stopped', q: str = '', c=Depends(snap)):
    if s not in labels.STATUS:
        raise HTTPException(404)
    q = q.strip()[:100]
    found = queries.by_status(c, s, q)
    return render(request, c, 'datasets.html', 'Набори', status=s, q=q, total=len(found), datasets=found[:SHOWN],
                  csv_query=urlencode({'s': s, 'q': q} if q else {'s': s}))


@app.get('/nabori.csv')
def datasets_csv(s: str = 'stopped', q: str = '', c=Depends(snap)):
    if s not in labels.STATUS:
        raise HTTPException(404)
    return csv_response(f'nablyudatel-nabori-{s}', DATASET_HEAD, dataset_rows(queries.by_status(c, s, q.strip()[:100])))


def found_dataset(c, uri):
    d = queries.dataset(c, uri)
    if not d:
        raise HTTPException(404)
    return d


@app.get('/nabori/{uri}', response_class=HTMLResponse)
def dataset_page(request: Request, uri: str, c=Depends(snap)):
    return render(request, c, 'dataset.html', 'Набори', d=found_dataset(c, uri), resources=queries.resources(c, uri),
                  events=queries.events(c, labels.EVENT, uri))


@app.get('/nabori/{uri}/resursi.csv')
def resources_csv(uri: str, c=Depends(snap)):
    found_dataset(c, uri)
    return csv_response('nablyudatel-resursi', ['Ресурс', 'Адрес', 'Версия', 'Добавен', 'Сменен', 'Изчезнал', 'Различни копия в архива',
                                                'Последно копие'],
                        [[r['name'], labels.PORTAL + 'data/resourceView/' + r['uri'], r['version'], r['created_at'], r['updated_at'],
                          r['gone_at'], r['copies'], r['copy_at']] for r in queries.resources(c, uri)])


@app.get('/izchezvashti', response_class=HTMLResponse)
def disappearing(request: Request, c=Depends(snap)):
    return render(request, c, 'gone.html', 'Изчезващи', datasets=queries.by_status(c, 'gone'),
                  events=queries.events(c, ('resource-gone',)))


@app.get('/izchezvashti.csv')
def disappearing_csv(c=Depends(snap)):
    return csv_response('nablyudatel-izcheznali', DATASET_HEAD, dataset_rows(queries.by_status(c, 'gone')))


@app.get('/resursi-izcheznali.csv')
def gone_resources_csv(c=Depends(snap)):
    return csv_response('nablyudatel-mahnati-resursi', EVENT_HEAD, event_rows(queries.events(c, ('resource-gone',))))


@app.get('/nashite', response_class=HTMLResponse)
def ours(request: Request, c=Depends(snap)):
    return render(request, c, 'ours.html', 'Нашите', sources=queries.tool_sources(c), datasets=queries.used_datasets(c))


@app.get('/nashite.csv')
def ours_csv(c=Depends(snap)):
    return csv_response('nablyudatel-nashite', ['Инструмент', 'Източник', 'Адрес', 'Състояние', 'Последно успешно', 'Редове', 'Грешка'],
                        [[s['slug'], s['label'], s['url'], labels.STATES.get(s['status'], s['status']), s['last_ok'],
                          s['row_count'], s['error']] for s in queries.tool_sources(c)])


@app.get('/nashite-nabori.csv')
def ours_datasets_csv(c=Depends(snap)):
    return csv_response('nablyudatel-nashite-nabori', ['За какво'] + DATASET_HEAD,
                        [[d['used_by']] + row for d, row in zip(queries.used_datasets(c), dataset_rows(queries.used_datasets(c)))])


def own_sources(c):
    s = queries.sweep(c)
    return [{'source': 'catalog', 'label': 'data.egov.bg, каталогът на всички набори', 'url': labels.PORTAL,
             'last_ok': s['read_at'] if s else None, 'rows': s['datasets'] if s else None,
             'status': 'не е четен' if not s else 'held' if s['held_at'] else 'ok'}]


@app.get('/sources', response_class=HTMLResponse)
def sources_page(request: Request, c=Depends(snap)):
    return render(request, c, 'sources.html', 'Източници', rows=own_sources(c))


@app.get('/sources.json')
def sources_json(c=Depends(snap)):
    return [dict(r, last_ok=r['last_ok'].isoformat() if r['last_ok'] else None) for r in own_sources(c)]


@app.get('/sources.csv')
def sources_csv(c=Depends(snap)):
    return csv_response('nablyudatel-iztochnitsi', ['Източник', 'Адрес', 'Последно успешно', 'Набори', 'Състояние'],
                        [[r['label'], r['url'], r['last_ok'], r['rows'], labels.STATES.get(r['status'], r['status'])]
                         for r in own_sources(c)])


@app.get('/how', response_class=HTMLResponse)
def how(request: Request, c=Depends(snap)):
    return render(request, c, 'how.html', '')
