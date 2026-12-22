"""The site of Правосъдие. Every page, JSON and CSV reads the serving layer through one snapshot per request."""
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
from ingest import prb
from ingest.config import DATA, PRB_UI, VSS_INDEX

ROOT = Path(__file__).resolve().parent
SOFIA = ZoneInfo('Europe/Sofia')
NBSP = chr(0xa0)   # a number is never broken between its thousands, or from its unit

app = FastAPI(title='Правосъдие', docs_url=None, redoc_url=None)
app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
app.include_router(feedback.router('DenislavDenev/prozrachnost',
                                   Path(os.environ.get('PRAVOSADIE_FEEDBACK', str(DATA / 'feedback'))), 'Правосъдие'))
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


def percent(v, digits=0):
    """A share between 0 and 1 as a percentage."""
    return 'няма данни' if v is None else number(v * 100, digits) + '%'


def change(now, before):
    """The change between two counts as a signed percentage; None when either is missing."""
    if now is None or not before:
        return None
    v = (now - before) / before * 100
    return ('+' if v > 0 else '') + number(v, 1) + '%'


templates.env.filters.update(num=number, count=count, short=trimmed, date=date, moment=moment, pct=percent)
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


def pick_year(found, y):
    """The asked year, else the newest one; a year without data is not a page."""
    if y is None:
        return found[0] if found else None
    if y not in found:
        raise HTTPException(404, 'Няма данни за тази година')
    return y


def pick_kind(kind):
    if kind and kind not in labels.KINDS:
        raise HTTPException(404, 'Няма такъв вид съдилища')
    return labels.KIND_CODES.get(kind)


def query(**values):
    return urlencode({k: v for k, v in values.items() if v not in (None, '')})


def known_court(c, code):
    found = queries.court(c, code)
    if not found:
        raise HTTPException(404, 'Няма такъв съд')
    return found


@app.get('/healthz')
def health(request: Request, c=Depends(snap)):
    publication = request.state.publication
    return {'ok': True, 'publication': publication[0] if publication else None}


@app.get('/favicon.svg')
def favicon():
    return Response((ROOT / 'static/favicon.svg').read_text(encoding='utf-8'), media_type='image/svg+xml')


# ---------------------------------------------------------------- the start page

@app.get('/', response_class=HTMLResponse)
def home(request: Request, k: str = 'rs', c=Depends(snap)):
    kinds = pick_kind(k or 'rs')
    nat = queries.national(c)
    nat_years = sorted({y for g, i, y in nat if g == 'all' and i == 'received'})
    latest = nat_years[-1] if nat_years else None

    def value(indicator, year, group='all'):
        row = nat.get((group, indicator, year))
        return row['value'] if row else None

    facts = None
    if latest:
        finished, fast = value('finished', latest), value('finished_3m', latest)
        facts = dict(year=latest, received=value('received', latest), finished=finished,
                     change=change(value('received', latest), value('received', latest - 1)),
                     share=fast / finished if fast is not None and finished else None,
                     pending=value('pending_end', latest), judges=value('judges', latest))
    years = queries.years(c)
    ranked = sorted((r for r in queries.courts(c, years[0], kinds) if r['share_3m'] is not None),
                    key=lambda r: (-r['share_3m'], r['title'])) if years else []
    return render(request, c, 'home.html', 'Табло', facts=facts, kind=k or 'rs', ranked=ranked,
                  year=years[0] if years else None)


# ---------------------------------------------------------------- the courts

@app.get('/sadilishta', response_class=HTMLResponse)
def courts_page(request: Request, y: int | None = None, k: str | None = None, o: str | None = None, c=Depends(snap)):
    kinds = pick_kind(k)
    oblasts = queries.oblasts(c)
    if o and o not in [r['oblast_code'] for r in oblasts]:
        raise HTTPException(404, 'Няма такава област')
    years = queries.years(c)
    year = pick_year(years, y)
    table = queries.courts(c, year, kinds, o or None) if year else []
    return render(request, c, 'courts.html', 'Съдилища', table=table, years=years, year=year, kind=k, oblast=o,
                  oblasts=oblasts, query=query(y=year, k=k, o=o), source=VSS_INDEX)


COURT_COLUMNS = [('received', 'Постъпили'), ('for_review', 'За разглеждане'), ('finished', 'Свършени'),
                 ('within_3m', 'Свършени до 3 месеца'), ('share_3m', 'Дял до 3 месеца'), ('pending_end', 'Висящи'),
                 ('judges', 'Съдии по щат'), ('load_finished', 'Свършени на съдия на месец, по щат'),
                 ('actual_finished', 'Свършени на съдия на месец, действително')]


@app.get('/sadilishta.csv')
def courts_csv(y: int | None = None, k: str | None = None, o: str | None = None, c=Depends(snap)):
    kinds = pick_kind(k)
    year = pick_year(queries.years(c), y)
    table = queries.courts(c, year, kinds, o or None) if year else []
    return csv_response('pravosadie-sadilishta', [['Година', 'Съд', 'Код', 'Област', *[t for _, t in COURT_COLUMNS], 'Източник']]
                        + plain([[r['year'], r['title'], r['court_code'], r['oblast'], *[r[f] for f, _ in COURT_COLUMNS],
                                  VSS_INDEX] for r in table]))


@app.get('/sadilishta/{code}', response_class=HTMLResponse)
def court_page(request: Request, code: str, y: int | None = None, c=Depends(snap)):
    court = known_court(c, code)
    history = queries.court_years(c, code)
    moves = queries.court_movement(c, code)
    move_years = sorted({m['year'] for m in moves}, reverse=True)
    move_year = y if y in move_years else (move_years[0] if move_years else None)
    return render(request, c, 'court.html', 'Съдилища', court=court, history=history,
                  last=history[-1] if history else None, move_years=move_years, move_year=move_year,
                  moves=[m for m in moves if m['year'] == move_year], source=VSS_INDEX)


@app.get('/sadilishta/{code}/csv')
def court_csv(code: str, c=Depends(snap)):
    court = known_court(c, code)
    return csv_response(f'pravosadie-{code}', [['Година', 'Съд', *[t for _, t in COURT_COLUMNS], 'Източник']]
                        + plain([[r['year'], court['title'], *[r[f] for f, _ in COURT_COLUMNS], VSS_INDEX]
                                 for r in queries.court_years(c, code)]))


@app.get('/sadilishta/{code}/dela.csv')
def court_movement_csv(code: str, c=Depends(snap)):
    court = known_court(c, code)
    return csv_response(f'pravosadie-{code}-dela', [['Година', 'Съд', 'Вид дела', 'Висящи в началото', 'Постъпили',
                                                     'За разглеждане', 'Свършени', 'До 3 месеца', 'Висящи в края', 'Източник']]
                        + plain([[m['year'], court['title'], labels.CATEGORIES[m['category']], m['pending_start'],
                                  m['received'], m['total'], m['finished'], m['within_3m'], m['pending_end'], VSS_INDEX]
                                 for m in queries.court_movement(c, code)]))


# ---------------------------------------------------------------- the prosecution

def prosecution_table(c, r, m=0):
    """(years, rows) of one report: an indicator in a row, the years across. Report 4 is shown one measure at a time."""
    if r not in prb.REPORTS or (r == 4 and m not in range(len(prb.MEASURES))):
        raise HTTPException(404, 'Няма такава справка')
    found = queries.prosecution(c, r)
    prefix = f'{prb.MEASURES[m]}: ' if r == 4 else ''
    table = {}
    for row in found:   # the newest report first, so its order of rows leads
        if row['indicator'].startswith(prefix):
            name = row['indicator'][len(prefix):]
            table.setdefault(name, dict(name=name, key=row['indicator'], values={}))['values'][row['year']] = row
    for row in table.values():   # a row of shares, not of counts: «Съотношение на общо решени към наблюдавани преписки»
        values = [v['value'] for v in row['values'].values() if v['value'] is not None]
        row['percent'] = bool(values) and 0 < max(values) <= 1
    return sorted({row['year'] for row in found}), list(table.values())


@app.get('/prokuratura', response_class=HTMLResponse)
def prosecution_page(request: Request, r: int = 3, m: int = 0, c=Depends(snap)):
    years, table = prosecution_table(c, r, m)
    return render(request, c, 'prosecution.html', 'Прокуратура', years=years, table=table, r=r, m=m,
                  reports=prb.REPORTS, measures=prb.MEASURES, source=PRB_UI)


@app.get('/prokuratura.csv')
def prosecution_csv(r: int = 3, m: int = 0, c=Depends(snap)):
    years, table = prosecution_table(c, r, m)
    out = [['Показател', 'Година', 'Стойност', 'Дял', 'Звездичка при източника', 'Несъвпадение в оригинала',
            'Ревизирано', 'От справката за', 'Източник']]
    for row in table:
        for year in years:
            v = row['values'].get(year)
            if v:
                out.append([row['key'], year, v['value'], v['share'], 'да' if v['footnote'] else '',
                            'да' if v['mismatch'] else '', 'да' if v['revised'] else '', v['report_year'], PRB_UI])
    return csv_response(f'pravosadie-prokuratura-{r}', plain(out))


# ---------------------------------------------------------------- the council and its files

@app.get('/vss', response_class=HTMLResponse)
def council_page(request: Request, c=Depends(snap)):
    return render(request, c, 'vss.html', 'ВСС', files=queries.files(c))


@app.get('/vss.csv')
def council_csv(c=Depends(snap)):
    return csv_response('pravosadie-vss-faylove', [['Година', 'Файл', 'Заглавие', 'Какво е направено', 'Грешка', 'Адрес']]
                        + plain([[f['year'], f['table_no'], f['title'], labels.FILE_KINDS[f['kind']], f['error'], f['url']]
                                 for f in queries.files(c)]))


# ---------------------------------------------------------------- series for the charts

def series(c, k, i=None, code=None, r=3):
    if k == 'national':
        nat = queries.national(c)
        names = [x for x in (i or 'received,finished').split(',') if x in labels.INDICATORS]
        return [dict(name=labels.INDICATORS[x], points=[[str(y), float(v['value'])] for (g, ind, y), v in sorted(nat.items())
                     if g == 'all' and ind == x and v['value'] is not None]) for x in names]
    if k == 'speed':
        nat = queries.national(c)
        out = []
        for group in [x for x in (i or 'all').split(',') if x in labels.GROUPS]:
            points = []
            for (g, ind, y), v in sorted(nat.items()):
                fast = nat.get((g, 'finished_3m', y))
                if g == group and ind == 'finished' and v['value'] and fast and fast['value'] is not None:
                    points.append([str(y), float(round(fast['value'] / v['value'] * 100, 2))])
            out.append(dict(name=labels.GROUPS[group], points=points))
        return out
    if k in ('court-cases', 'court-speed', 'court-load'):
        known_court(c, code)
        history = queries.court_years(c, code)
        fields = {'court-cases': [('received', 'Постъпили дела'), ('finished', 'Свършени дела'), ('pending_end', 'Висящи')],
                  'court-speed': [('share_3m', 'Свършени до 3 месеца, %')],
                  'court-load': [('load_finished', 'По щат'), ('actual_finished', 'Действителна')]}[k]
        scale = 100 if k == 'court-speed' else 1
        return [dict(name=name, points=[[str(h['year']), float(round(h[f] * scale, 2))] for h in history if h[f] is not None])
                for f, name in fields]
    if k == 'prb':
        if r not in prb.REPORTS:
            raise HTTPException(404, 'Няма такава справка')
        found = queries.prosecution(c, r)
        return [dict(name=name, points=sorted([str(x['year']), float(x['value'])] for x in found
                                              if x['indicator'] == name and x['value'] is not None))
                for name in (i or '').split('|')[:3] if name]
    raise HTTPException(400, 'Няма такава графика')


@app.get('/api/series.json')
def series_json(k: str, i: str | None = None, code: str | None = None, r: int = 3, c=Depends(snap)):
    return {'series': series(c, k, i, code, r)}


@app.get('/api/sadilishta.json')
def courts_json(y: int | None = None, k: str | None = None, o: str | None = None, c=Depends(snap)):
    kinds = pick_kind(k)
    year = pick_year(queries.years(c), y)
    return {'year': year, 'source': VSS_INDEX, 'courts': queries.courts(c, year, kinds, o or None) if year else []}


# ---------------------------------------------------------------- sources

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
                 status=r['status'], url=r['url']) for r in source_rows(c)]


@app.get('/sources.csv')
def sources_csv(c=Depends(snap)):
    return csv_response('pravosadie-iztochnitsi', [['Източник', 'Адрес', 'Последно четене', 'Последно успешно', 'Състояние', 'Грешка']]
                        + plain([[r['title'], r['url'], r['last_read'], r['last_ok'], r['state'], r['error']]
                                 for r in source_rows(c)]))


@app.get('/how', response_class=HTMLResponse)
def how(request: Request, c=Depends(snap)):
    return render(request, c, 'how.html', '')
