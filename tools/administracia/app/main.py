"""The site of Администрация и ЗДОИ. Every page, JSON and CSV reads the serving layer through one snapshot per request."""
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
from ingest.config import DATA

ROOT = Path(__file__).resolve().parent
SOFIA = ZoneInfo('Europe/Sofia')
NBSP = chr(0xa0)   # a number is never broken between its thousands, or from its unit
SHOWN = 500        # requests listed on the page of an institution; the CSV has all

app = FastAPI(title='Администрация и ЗДОИ', docs_url=None, redoc_url=None)
app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
app.include_router(feedback.router('DenislavDenev/prozrachnost',
                                   Path(os.environ.get('ADMINISTRACIA_FEEDBACK', str(DATA / 'feedback'))),
                                   'Администрация и ЗДОИ'))
templates = Jinja2Templates(directory=ROOT / 'templates')


# ---------------------------------------------------------------- formatting

def number(v, digits=0):
    """A number as Bulgarians write it: a space between thousands, a comma before the decimals; None is "няма данни"."""
    if v is None:
        return 'няма данни'
    q = Decimal(str(v)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return f'{q:,.{digits}f}'.replace(',', NBSP).replace('.', ',').replace('-', '−')


def positions(v):
    """A count of positions: halves are written, whole numbers are not."""
    return number(v, 0 if v is None or Decimal(str(v)) == int(v) else 1)


def count(n, one, many):
    return f'{positions(n)}{NBSP}{one if n == 1 else many}'


def share(part, whole):
    """The share in percent, or None: nothing to divide by is not 0%."""
    return None if not whole or part is None else Decimal(part) * 100 / Decimal(whole)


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


templates.env.filters.update(num=number, pos=positions, count=count, date=date, moment=moment,
                             q=lambda s: quote(str(s), safe=''))
templates.env.globals.update(labels=labels, urlencode=urlencode, share=share)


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


def cell(v):
    """A value for CSV: nothing for "няма данни", a point for the decimals."""
    if v is None:
        return ''
    if isinstance(v, dt.datetime):
        return v.astimezone(SOFIA).isoformat(sep=' ', timespec='seconds')
    if isinstance(v, str) and v[:1] in ('=', '+', '-', '@'):
        return "'" + v   # a spreadsheet would run it as a formula
    return v


def csv_response(name, head, rows):
    out = io.StringIO()
    csv.writer(out).writerows([head, *[[cell(v) for v in row] for row in rows]])
    return Response('﻿' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{name}.csv"'})


@app.get('/healthz')
def health(request: Request, c=Depends(snap)):
    publication = request.state.publication
    return {'ok': True, 'publication': publication[0] if publication else None}


@app.get('/favicon.svg')
def favicon():
    return Response((ROOT / 'static/favicon.svg').read_text(encoding='utf-8'), media_type='image/svg+xml')


# ---------------------------------------------------------------- the start page

@app.get('/', response_class=HTMLResponse)
def home(request: Request, c=Depends(snap)):
    found = queries.institutions(c)
    worst = sorted((i for i in found if i['no_decision']), key=lambda i: (-i['no_decision'], i['institution']))
    cats = queries.categories(c)
    staff = [r['staff'] for r in cats if r['staff'] is not None]
    return render(request, c, 'home.html', 'Табло', counter=queries.counter(c), worst=worst[:12], most=found[:12],
                  t=queries.timeliness(c), staff=sum(staff) if staff else None,
                  structures=sum(r['structures'] for r in cats), complaints=queries.complaint_years(c))


# ---------------------------------------------------------------- the map

MEASURES = {'shtat': ('Щат на общинската администрация', 'бройки', 'iisda'),
            'nezaeti': ('Незаети места в общинската администрация', '% от щата', 'iisda'),
            'zayavleniya': ('Заявления по ЗДОИ до общинската администрация', 'заявления', 'pitay'),
            'prosrocheni': ('Непроизнесени в срок', '% от заявленията', 'pitay')}
LEVELS = [('obshtini', 'Общини'), ('oblasti', 'Области')]
TABS = {'shtat': 'Щат', 'nezaeti': 'Незаети места', 'zayavleniya': 'Заявления по ЗДОИ', 'prosrocheni': 'Непроизнесени в срок'}


def mapdata(c, m='shtat', l='obshtini'):
    """The map, the list beside it and its CSV come from this one function."""
    if m not in MEASURES or l not in dict(LEVELS):
        raise HTTPException(400, 'Невалиден показател или ниво')
    title, unit, source = MEASURES[m]
    groups = {}
    for p in queries.places(c):
        if l == 'obshtini':
            code, name, href = p['drawn_as_eik'], p['name_bg'], '/administracii?m=' + p['municipality_code']
        else:
            code, name, href = p['nuts3_code'], p['oblast'], None
        g = groups.setdefault(code, dict(code=code, name=name, href=href, staff=None, vacant=None, total=None, no_decision=None))
        if l == 'obshtini' and name not in g['name'].split(' и '):   # a municipality younger than the outlines
            g['name'] += f' и {name}'
        for key in ('staff', 'vacant', 'total', 'no_decision'):
            if p[key] is not None:
                g[key] = (g[key] or 0) + p[key]
    items = []
    for g in groups.values():
        v = {'shtat': g['staff'], 'nezaeti': share(g['vacant'], g['staff']), 'zayavleniya': g['total'],
             'prosrocheni': share(g['no_decision'], g['total'])}[m]
        items.append(dict(code=g['code'], name=g['name'], href=g['href'], v=None if v is None else round(float(v), 1), rank=None))
    items.sort(key=lambda r: (r['v'] is None, -(r['v'] or 0), r['name']))
    for rank, r in enumerate(items, 1):
        r['rank'] = rank if r['v'] is not None else None
    known = sum(1 for r in items if r['v'] is not None)
    lede = f'{title}: данни за {known} от {len(items)} {dict(LEVELS)[l].lower()}.' if known else 'Още няма данни.'
    return dict(m=m, l=l, title=title, unit=unit, items=items, lede=lede, single='Община' if l == 'obshtini' else 'Област',
                plural=dict(LEVELS)[l], measures=[(k, TABS[k]) for k in MEASURES], levels=LEVELS,
                source=labels.IISDA if source == 'iisda' else labels.PITAY,
                dataset='ИИСДА' if source == 'iisda' else 'Платформа за достъп до обществена информация',
                csv=f'/karta.csv?m={m}&l={l}', digits=1 if '%' in unit else 0)


@app.get('/karta', response_class=HTMLResponse)
def karta(request: Request, m: str = 'shtat', l: str = 'obshtini', c=Depends(snap)):
    return render(request, c, 'karta.html', 'Карта', d=mapdata(c, m, l))


@app.get('/api/karta.json')
def karta_json(m: str = 'shtat', l: str = 'obshtini', c=Depends(snap)):
    return mapdata(c, m, l)


@app.get('/karta.csv')
def karta_csv(m: str = 'shtat', l: str = 'obshtini', c=Depends(snap)):
    d = mapdata(c, m, l)
    return csv_response('administracia-karta', [d['single'], f'{d["title"]} ({d["unit"]})', 'Източник'],
                        [[r['name'], r['v'], d['source']] for r in d['items']])


# ---------------------------------------------------------------- ЗДОИ

@app.get('/zdoi', response_class=HTMLResponse)
def requests_page(request: Request, c=Depends(snap)):
    return render(request, c, 'zdoi.html', 'ЗДОИ', rows=queries.institutions(c), counter=queries.counter(c),
                  t=queries.timeliness(c))


@app.get('/zdoi.csv')
def requests_csv(q: str | None = None, c=Depends(snap)):
    head = ['Институция', 'ЕИК', 'Заявления (статистика)', 'От физически лица', 'От юридически лица', 'Одобрени',
            'Частично одобрени', 'Неодобрени', 'Информацията не съществува', 'Непроизнесени в срок', 'Препратени',
            'Оставени без разглеждане', 'В ход', 'Прочетени страници', 'Решени в срок', 'Решени след срока', 'Просрочени',
            'Средно дни до решение']
    keys = ('institution', 'eik', 'total', 'person', 'legal', 'approved', 'partial', 'refused', 'no_info', 'no_decision',
            'forwarded', 'not_considered', 'open', 'read', 'on_time', 'late', 'overdue')
    return csv_response('administracia-zdoi', head, [[*(r[k] for k in keys), None if r['days'] is None else round(r['days'], 1)]
                                                     for r in queries.institutions(c, q)])


def known_institution(c, name):
    found = queries.institution(c, name)
    if not found:
        raise HTTPException(404, 'Няма такава институция')
    return found


@app.get('/zdoi/institutsiya', response_class=HTMLResponse)
def institution_page(request: Request, i: str, c=Depends(snap)):
    found = known_institution(c, i)
    return render(request, c, 'institutsiya.html', 'ЗДОИ', i=found, t=queries.timeliness(c, i),
                  rows=queries.requests(c, i, SHOWN), shown=SHOWN)


@app.get('/zdoi/institutsiya.csv')
def institution_csv(i: str, c=Depends(snap)):
    known_institution(c, i)
    head = ['Номер в платформата', 'Заявител', 'Статус', 'Подадено', 'Срок', 'Решение', 'Спазен срок', 'Основание за отказ',
            'Удължен срок', 'Документи', 'Адрес']
    return csv_response('administracia-zayavleniya', head, [
        [r['app_id'], labels.KINDS[r['kind']], labels.STATUSES[r['status']], r['submitted'], r['deadline'], r['decided'],
         labels.OUTCOMES.get(r['outcome']), labels.REASONS.get(r['reason']), 'да' if r['extended'] else 'не', r['documents'],
         f'{labels.PITAY}application/{r["app_id"]}/view'] for r in queries.requests(c, i)])


# ---------------------------------------------------------------- the register

def register_filters(c, k, o, m):
    """The oblast narrows the municipalities; a municipality of another oblast is dropped."""
    if k and k not in labels.CATEGORIES:
        raise HTTPException(404, 'Няма такава категория')
    if o and o not in queries.districts(c):
        raise HTTPException(404, 'Няма такава област')
    choices = queries.district_municipalities(c, o or None)
    if m and m not in {code for code, _ in choices}:
        m = None
    return k or None, o or None, m or None, choices


@app.get('/administracii', response_class=HTMLResponse)
def register_page(request: Request, k: str | None = None, o: str | None = None, m: str | None = None, c=Depends(snap)):
    k, o, m, choices = register_filters(c, k, o, m)
    order = list(labels.CATEGORIES)
    cats = sorted(queries.categories(c), key=lambda r: order.index(r['category']))
    return render(request, c, 'administracii.html', 'Администрации', cats=cats, rows=queries.structures(c, k, o, m), k=k,
                  o=o, m=m, districts=queries.districts(c), municipalities=choices)


@app.get('/administracii.csv')
def register_csv(k: str | None = None, o: str | None = None, m: str | None = None, c=Depends(snap)):
    k, o, m, _ = register_filters(c, k, o, m)
    head = ['Категория', 'Структура', 'ЕИК', 'Област', 'Община', 'Щат', 'От тях по служебно правоотношение',
            'По трудово правоотношение', 'Незаети', 'Прочетено']
    return csv_response('administracia-strukturi', head, [
        [labels.CATEGORIES[r['category']], r['name'], r['eik'], r['district'], r['municipality_name'], r['staff_total'],
         r['staff_civil'], r['staff_labour'], r['vacant_total'], r['read_on']] for r in queries.structures(c, k, o, m)])


# ---------------------------------------------------------------- the Ombudsman

@app.get('/ombudsman', response_class=HTMLResponse)
def ombudsman_page(request: Request, y: str | None = None, c=Depends(snap)):
    years = queries.complaint_years(c)
    year = None
    if y:
        year = next((r['year'] for r in years if str(r['year']) == y), None)
        if year is None:
            raise HTTPException(404, 'Няма жалби за тази година')
    return render(request, c, 'ombudsman.html', 'Омбудсман', years=years, year=year,
                  bodies=queries.complaints(c, 'body', year), rights=queries.complaints(c, 'right_area', year),
                  categories=queries.complaints(c, 'body_category', year), states=queries.complaints(c, 'state', year))


@app.get('/ombudsman.csv')
def ombudsman_csv(y: int | None = None, c=Depends(snap)):
    head = ['Година', 'Подател', 'Категория на органа', 'Вид на органа', 'Засегнато право', 'Състояние', 'Брой']
    return csv_response('administracia-ombudsman', head, [
        [r['year'], labels.KINDS[r['applicant']], r['body_category'], r['body'], r['right_area'], r['state'], r['n']]
        for r in queries.complaint_table(c, y)])


# ---------------------------------------------------------------- charts, sources

@app.get('/api/series.json')
def series(k: str, i: str | None = None, c=Depends(snap)):
    if k == 'requests-month':
        return {'series': [{'name': 'Заявления', 'points': [[r['month'], r['n']] for r in queries.by_month(c, i)]}]}
    if k == 'complaints-year':
        return {'series': [{'name': 'Жалби', 'points': [[str(r['year']), int(r['n'])] for r in queries.complaint_years(c)]}]}
    raise HTTPException(404, 'Няма такава графика')


def source_rows(c):
    return [dict(title=labels.SOURCES[r['source']][0], url=labels.SOURCES[r['source']][1], state=labels.STATES[r['status']],
                 **{k: r[k] for k in ('source', 'last_read', 'last_ok', 'error', 'rows')})
            for r in queries.source_states(c) if r['source'] in labels.SOURCES]


@app.get('/sources', response_class=HTMLResponse)
def sources_page(request: Request, c=Depends(snap)):
    problems = [dict(p, title=labels.SOURCES.get(p['source'], (p['source'],))[0], state=labels.STATES[p['status']])
                for p in queries.source_problems(c)]
    return render(request, c, 'sources.html', 'Източници', rows=source_rows(c), problems=problems)


@app.get('/sources.json')
def sources_json(c=Depends(snap)):
    return {'sources': source_rows(c)}


@app.get('/sources.csv')
def sources_csv(c=Depends(snap)):
    return csv_response('administracia-iztochnitsi', ['Източник', 'Адрес', 'Последно четене', 'Последно успешно', 'Състояние'],
                        [[r['title'], r['url'], r['last_read'], r['last_ok'], r['state']] for r in source_rows(c)])


@app.get('/how', response_class=HTMLResponse)
def how(request: Request, c=Depends(snap)):
    return render(request, c, 'how.html', '')
