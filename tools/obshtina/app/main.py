import csv
import datetime as dt
import io
import os
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from . import facts, feedback, queries
from ingest.config import DATA
from ingest.contract import BLOCKS, BY_CODE, INDICATORS, TOOLS

ROOT = Path(__file__).resolve().parent
app = FastAPI(title='Моята община', docs_url=None, redoc_url=None)
app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
app.include_router(feedback.router('DenislavDenev/prozrachnost', Path(os.environ.get('OBSHTINA_FEEDBACK', str(DATA / 'feedback'))),
                                   'Моята община'))
templates = Jinja2Templates(directory=ROOT / 'templates')

LEVELS = [('obshtini', 'Общини'), ('oblasti', 'Области'), ('rayoni', 'Райони'), ('makrorayoni', 'Макрорайони')]
NUTS = {'obshtini': 4, 'oblasti': 3, 'rayoni': 2, 'makrorayoni': 1}
SINGLE = {'obshtini': 'Община', 'oblasti': 'Област', 'rayoni': 'Район', 'makrorayoni': 'Макрорайон'}
STATES = {'ok': 'наред', 'held': 'задържан до второ четене', 'invalid': 'неуспешно', 'none': 'не е четен'}
# the columns of the table on the first page
TABLE = ['pop_current', 'debt_pp', 'overdue_pp', 'tender_amount_pp', 'subsidii_amount_pp', 'turnout']
# the indicator drawn over time in each block
CHARTS = {'naselenie': 'pop_current', 'byudzhet': 'debt', 'tender': 'tender_amount', 'subsidii': 'subsidii_amount',
          'obrazovanie': 'nvo7_bel', 'izbori': 'turnout', 'imoti': 'sales', 'zakoni': 'consultations',
          'trud': 'unemployment', 'sigurnost': 'crime'}
SHARED = 'https://{}.denev.work'


def tool_url(slug):
    return os.environ.get(f'{slug.upper()}_URL', SHARED.format(slug)).rstrip('/')


def link(point, tool):
    url = point['url']
    return url if url.startswith('https://') else tool_url(tool) + url


def number(v, digits=0):
    if v is None:
        return 'няма данни'
    return f'{v:,.{digits}f}'.replace(',', ' ').replace('.', ',').replace('-', '−')


def figure(v, unit, digits=0):
    """A number with its unit; money from a thousand million up in billions, from a million in millions."""
    if v is None:
        return 'няма данни'
    if unit.startswith('€'):
        rest = unit[1:]
        for size, name, d in ((10 ** 9, ' млрд.', 2), (10 ** 6, ' млн.', 1)):
            if abs(v) >= size:
                return f'{number(v / size, d)}{name} €{rest}'
        return f'{number(v, 0 if abs(v) >= 100 else 2)} €{rest}'
    if unit == '%':
        return f'{number(v, digits)}%'
    return f'{number(v, digits)} {unit}'


def date(v):
    if not v:
        return 'няма данни'
    if isinstance(v, dt.datetime):
        v = v.astimezone(ZoneInfo('Europe/Sofia'))
        return v.strftime('%d.%m.%Y, %H:%M')
    s = str(v)
    return f'{s[8:10]}.{s[5:7]}.{s[:4]}'


templates.env.filters.update(num=number, date=date)
templates.env.globals.update(figure=figure, tool_url=tool_url, link=link, tool_names=TOOLS, states=STATES)


def snap(request: Request):
    """The one snapshot of the serving layer a request reads, and the publication it shows."""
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


def render(request, name, **context):
    hub = os.environ.get('HUB_URL', '/')
    publication = getattr(request.state, 'publication', None)
    return templates.TemplateResponse(request=request, name=name, context=dict(
        v='1', hub_url=hub, feedback_button=Markup(feedback.BUTTON), support_link=Markup(feedback.support_link(hub)),
        published=publication[1] if publication else None, **context))


def csv_response(head, rows, name='obshtina'):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(head)
    writer.writerows(rows)
    return Response('﻿' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{name}.csv"'})


def plain(v, digits=2):
    """A number for a CSV cell or JSON: empty when there is none."""
    return None if v is None else round(float(v), digits)


def find(ref, ident):
    """A municipality by its EIK or its code."""
    place = ref.get(ident) or next((r for r in ref.values() if r['code'] == ident), None)
    if not place:
        raise HTTPException(404, 'Няма такава община')
    return place


def label(place):
    return f'{place["name"]}, област {place["oblast"]}'


def lookup(ref, text):
    """The municipalities a search text can mean: the full label, the EIK or the code is exact; a name alone may be two."""
    text = ' '.join((text or '').split())
    if not text:
        return []
    exact = [r for r in ref.values() if text.casefold() in (label(r).casefold(), r['eik'], r['code'].casefold())]
    if exact:
        return exact
    same = [r for r in ref.values() if r['name'].casefold() == text.casefold()]
    return same or [r for r in ref.values() if text.casefold() in r['name'].casefold()]


# ---------------------------------------------------------------- the table of all municipalities

def table(c, oblast=''):
    ref, _ = queries.reference(c)
    oblasts = sorted({r['oblast'] for r in ref.values()})
    if oblast and oblast not in oblasts:
        raise HTTPException(404, 'Няма такава област')
    columns = [(key, facts.column(c, key)) for key in TABLE]
    heads = []
    for key, col in columns:
        ind, per = facts.split(key)
        heads.append(dict(key=key, title=ind['title'] + (' на човек' if per else ''), unit=col['unit'] if col else ind['unit'],
                          period=col['label'] if col else 'още няма', digits=col['digits'] if col else 0,
                          people_date=col['people_date'] if col else None))
    rows = [dict(place=r, values=[col['values'].get(r['code']) if col else None for _, col in columns])
            for r in ref.values() if not oblast or r['oblast'] == oblast]
    return dict(ref=ref, oblasts=oblasts, oblast=oblast, heads=heads, rows=rows)


@app.get('/', response_class=HTMLResponse)
def home(request: Request, oblast: str = '', c=Depends(snap)):
    d = table(c, oblast)
    pop = facts.column(c, 'pop_current')
    return render(request, 'home.html', nav='Табло', d=d, pop=pop, pop_total=sum(pop['values'].values()) if pop else None,
                  blocks=len(BLOCKS), labels=[label(r) for r in d['ref'].values()])


@app.get('/export.csv')
def export(oblast: str = '', c=Depends(snap)):
    d = table(c, oblast)
    head = ['Община', 'Област', 'ЕИК'] + [f'{h["title"]}, {h["unit"]} ({h["period"]})' for h in d['heads']]
    return csv_response(head, [[r['place']['name'], r['place']['oblast'], r['place']['eik']] + [plain(v) for v in r['values']]
                               for r in d['rows']], 'obshtini')


@app.get('/nameri', response_class=HTMLResponse)
def find_page(request: Request, q: str = '', c=Depends(snap)):
    ref, _ = queries.reference(c)
    found = lookup(ref, q)
    if len(found) == 1:
        return RedirectResponse('/obshtini/' + found[0]['eik'], status_code=302)
    return render(request, 'find.html', nav='Табло', q=q, found=found, labels=[label(r) for r in ref.values()])


@app.get('/obshtini')
def municipalities():
    return RedirectResponse('/', status_code=302)


# ---------------------------------------------------------------- the map

def mapdata(c, m='pop_current', l='obshtini', y=None):
    ind, per = facts.split(m)
    if not ind or ind['items'] or not ind['compare'] or l not in NUTS:
        raise HTTPException(400, 'Невалиден показател или ниво')
    ref, regions = queries.reference(c)
    col = facts.column(c, m, y)
    if y and not col:
        raise HTTPException(404, 'Няма данни за този период')
    points = col['points'] if col else {}
    people = col['people'] if col else {}
    groups = {}
    for r in ref.values():
        key = r['eik'] if l == 'obshtini' else r['nuts' + str(NUTS[l])]
        name = r['name'] if l == 'obshtini' else r['oblast'] if l == 'oblasti' else regions[key]
        groups.setdefault(key, (name, []))[1].append(r['code'])
    items = []
    for key, (name, codes) in groups.items():
        value = facts.total(ind, per, codes, points, people)[0] if col else None
        items.append(dict(code=key, name=name, v=None if value is None else float(value), change=None, rank=None,
                          href='/obshtini/' + key if l == 'obshtini' else None))
    items.sort(key=lambda r: (r['v'] is None, -(r['v'] or 0), r['name']))
    for rank, r in enumerate(items, 1):
        r['rank'] = rank if r['v'] is not None else None
    title = ind['title'] + (' на човек' if per else '')
    unit = col['unit'] if col else ind['unit'] + (' на човек' if per else '')
    period = col['label'] if col else 'още няма данни'
    known = sum(1 for r in items if r['v'] is not None)
    lede = f'{title}, {period}: има данни за {known} от {len(items)} ({dict(LEVELS)[l].lower()}).'
    if per and col and col['people_date']:
        lede += f' Жителите са към {date(col["people_date"])}.'
    if ind['scope'] == 'oblast':
        lede += ' Стойността е за областта, не за отделната община.'
    return dict(m=m, l=l, o='bg', nuts=NUTS[l], title=title, plural=dict(LEVELS)[l], single=SINGLE[l], unit=unit,
                digits=col['digits'] if col else ind['digits'], items=items, y=col['bucket'] if col else None, years=[],
                period=period, lede=lede, levels=LEVELS, countries={}, linear=ind['unit'] in ('%', 'точки', 'оценка'),
                dataset=TOOLS[ind['block']], url=tool_url(ind['block']), csv=f'/karta.csv?m={m}&l={l}')


@app.get('/karta', response_class=HTMLResponse)
def karta(request: Request, m: str = 'pop_current', l: str = 'obshtini', c=Depends(snap)):
    return render(request, 'karta.html', nav='Карта', d=mapdata(c, m, l), measures=facts.measures())


@app.get('/api/karta.json')
def karta_json(m: str = 'pop_current', l: str = 'obshtini', c=Depends(snap)):
    return mapdata(c, m, l)


@app.get('/karta.csv')
def karta_csv(m: str = 'pop_current', l: str = 'obshtini', c=Depends(snap)):
    d = mapdata(c, m, l)
    return csv_response([d['single'], d['title'], 'Мярка', 'Период'],
                        [[r['name'], plain(r['v']), d['unit'], d['period']] for r in d['items']], 'karta')


# ---------------------------------------------------------------- one municipality

def profile(c, ident):
    ref, _ = queries.reference(c)
    place = find(ref, ident)
    found, own = facts.facts_of(c, ref, place)
    state = queries.source_state(c)
    blocks = []
    for key, title, tool in BLOCKS:
        indicators = [i for i in INDICATORS if i['block'] == key]
        mine = [f for f in found if f['ind']['block'] == key]
        items = {i['code']: own.get(i['code'], []) for i in indicators if i['items']}
        if 'parties' in items and items['parties']:   # the newest election only, the largest first
            newest = items['parties'][0]['bucket']
            items['parties'] = [p for p in items['parties'] if p['bucket'] == newest]
        troubles = []
        for i in indicators:
            s = state.get(i['code'])
            if not s or s['status'] != 'ok':
                troubles.append(dict(title=i['title'], status=STATES[s['status'] if s else 'none'],
                                     last_ok=s['last_ok'] if s else None))
        chart = CHARTS.get(key)
        first = mine[0]['point'] if mine else next((v[0] for v in items.values() if v), None)
        blocks.append(dict(key=key, title=title, tool=tool, facts=mine, items=items, troubles=troubles,
                           chart=chart if chart and len(own.get(chart, [])) > 1 else None,
                           chart_ind=BY_CODE.get(chart), url=link(first, tool) if first else tool_url(tool) + '/',
                           empty=first is None))
    return place, ref, blocks


@app.get('/obshtini/{ident}.csv')
def municipality_csv(ident: str, c=Depends(snap)):
    ref, _ = queries.reference(c)
    place = find(ref, ident)
    rows = []
    for p in queries.of_municipality(c, place['code']):
        ind = BY_CODE.get(p['indicator'])
        if ind:
            rows.append([ind['title'], ind['unit'], 'областта' if ind['scope'] == 'oblast' else 'общината',
                         p['period_start'], p['period_end'], p['label'] or '', plain(p['value']), link(p, ind['block']),
                         p['dataset'], p['note'] or ''])
    return csv_response(['Показател', 'Мярка', 'Обхват', 'От', 'До', 'Ред', 'Стойност', 'Източник', 'Набор', 'Бележка'], rows,
                        'obshtina-' + place['eik'])


@app.get('/obshtini/{ident}', response_class=HTMLResponse)
def municipality(request: Request, ident: str, c=Depends(snap)):
    place, ref, blocks = profile(c, ident)
    head = {f['ind']['code']: f for b in blocks for f in b['facts']}
    return render(request, 'obshtina.html', nav='', place=place, blocks=blocks, head=head,
                  helps={i['code']: dict(title=i['title'], text=i['definition'], example=i['example'],
                                         source=tool_url(i['block']) + '/sources') for i in INDICATORS},
                  labels=[label(r) for r in ref.values()])


@app.get('/api/obshtini/{ident}/series.json')
def series(ident: str, i: str, c=Depends(snap)):
    ref, _ = queries.reference(c)
    place = find(ref, ident)
    ind = BY_CODE.get(i)
    if not ind or ind['items']:
        raise HTTPException(404, 'Няма такъв показател')
    found = queries.of_municipality(c, place['code'], i)[::-1]
    # a calendar, financial or school year is one point of the year it ends in; other periods stand on their last day
    yearly = bool(found) and all('/' in p['bucket'] or len(p['bucket']) == 4 and p['bucket'].isdigit() for p in found)
    points = [[str(p['period_end'].year) if yearly else str(p['period_end']), plain(p['value'])] for p in found]
    return {'unit': ind['unit'], 'series': [{'name': f'{ind["title"]}, {ind["unit"]}', 'color': '#0b7a5e', 'points': points}]}


@app.get('/api/obshtini/{ident}.json')
def municipality_json(ident: str, c=Depends(snap)):
    """The contract of README, „Договорът“: the newest fact of each indicator and its history, each with its dates,
    its unit and its dataset."""
    ref, _ = queries.reference(c)
    place = find(ref, ident)
    found, own = facts.facts_of(c, ref, place)
    publication = queries.version(c)
    out = []
    for f in found:
        ind, p = f['ind'], f['point']
        out.append(dict(key=ind['code'], label=ind['title'], value=plain(f['value']), unit=ind['unit'], scope=ind['scope'],
                        period_start=str(p['period_start']) if p['period_start'] else None, as_of=str(p['period_end']),
                        dataset=p['dataset'], source_url=link(p, ind['block']), note=p['note']))
    return dict(municipality=place['code'], eik=place['eik'], name=place['name'], oblast=place['oblast'],
                publication=publication[0] if publication else None, facts=out,
                series=[dict(key=f['ind']['code'], unit=f['ind']['unit'],
                             points=[[str(p['period_end']), plain(p['value'])] for p in f['series'][::-1]]) for f in found])


# ---------------------------------------------------------------- two municipalities side by side

def compare(c, a, b):
    ref, _ = queries.reference(c)
    chosen = []
    for text in (a, b):
        found = lookup(ref, text) if text else []
        if text and len(found) != 1:
            raise HTTPException(404, f'„{text}“ не е една община: добавете областта')
        chosen.append(found[0] if found else None)
    sides = []
    for place in chosen:
        sides.append({f['ind']['code']: f for f in facts.facts_of(c, ref, place)[0]} if place else {})
    rows = []
    for ind in INDICATORS:
        pair = [s.get(ind['code']) for s in sides]
        if any(pair):
            rows.append(dict(ind=ind, per=False, cells=[(f['value'], f['period']) if f else None for f in pair],
                             digits=ind['digits'], unit=ind['unit']))
            if ind['per_person']:
                rows.append(dict(ind=ind, per=True,
                                 cells=[(f['per_person'], f['period']) if f and f['per_person'] is not None else None
                                        for f in pair], digits=0 if ind['unit'] == '€' else 2,
                                 unit=ind['unit'] + ' на човек'))
    return ref, chosen, rows


@app.get('/sravni', response_class=HTMLResponse)
def compare_page(request: Request, a: str = '', b: str = '', c=Depends(snap)):
    ref, chosen, rows = compare(c, a, b)
    return render(request, 'sravni.html', nav='Сравнение', chosen=chosen, rows=rows,
                  a=label(chosen[0]) if chosen[0] else '', b=label(chosen[1]) if chosen[1] else '',
                  query=f'a={quote(a)}&b={quote(b)}', labels=[label(r) for r in ref.values()])


@app.get('/sravni.csv')
def compare_csv(a: str = '', b: str = '', c=Depends(snap)):
    _, chosen, rows = compare(c, a, b)
    names = [label(p) if p else '' for p in chosen]
    return csv_response(['Показател', 'Мярка', names[0], 'Период', names[1], 'Период'], [
        [r['ind']['title'] + (' на човек' if r['per'] else ''), r['unit']]
        + [x for cell in r['cells'] for x in (plain(cell[0]) if cell else None, cell[1] if cell else '')]
        for r in rows], 'sravnenie')


# ---------------------------------------------------------------- the sources

def source_rows(c):
    state = queries.source_state(c)
    out = []
    for ind in INDICATORS:
        s = state.get(ind['code'])
        out.append(dict(key=ind['code'], tool=TOOLS[ind['block']], title=ind['title'], dataset=ind['dataset'],
                        status=s['status'] if s else 'none', state=STATES[s['status'] if s else 'none'],
                        last_read=s['last_read'] if s else None, last_ok=s['last_ok'] if s else None,
                        rows=s['rows'] if s else None, as_of=s['as_of'] if s else None,
                        url=tool_url(ind['block']) + '/sources'))
    return out


@app.get('/sources', response_class=HTMLResponse)
def sources(request: Request, c=Depends(snap)):
    return render(request, 'sources.html', nav='Източници', rows=source_rows(c))


@app.get('/sources.csv')
def sources_csv(c=Depends(snap)):
    return csv_response(['Инструмент', 'Показател', 'Набор', 'Състояние', 'Последно успешно четене', 'Данни към', 'Редове', 'Адрес'],
                        [[r['tool'], r['title'], r['dataset'], r['state'], r['last_ok'], r['as_of'], r['rows'], r['url']]
                         for r in source_rows(c)], 'sources')


@app.get('/sources.json')
def sources_json(c=Depends(snap)):
    return [dict(source=r['key'], label=f'{r["tool"]}: {r["title"]}',
                 last_ok=r['last_ok'].isoformat() if r['last_ok'] else None, status=r['status'], rows=r['rows'], url=r['url'])
            for r in source_rows(c)]


@app.get('/how', response_class=HTMLResponse)
def how(request: Request, c=Depends(snap)):
    return render(request, 'how.html', nav='', indicators=INDICATORS)


@app.get('/healthz')
def health(request: Request, c=Depends(snap)):
    publication = request.state.publication
    return {'ok': True, 'publication': publication[0] if publication else None}


@app.get('/favicon.svg')
def favicon():
    return Response((ROOT / 'static/favicon.svg').read_text(encoding='utf-8'), media_type='image/svg+xml')
