"""The site of Декларации. Every page, JSON and CSV reads the serving layer through one snapshot per request."""
import csv
import datetime as dt
import io
import os
from decimal import Decimal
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
from ingest.config import BASE, DATA

ROOT = Path(__file__).resolve().parent
SOFIA = ZoneInfo('Europe/Sofia')
NBSP = chr(0xa0)
TENDER = os.environ.get('TENDER_URL', 'https://tender.denev.work')

app = FastAPI(title='Декларации', docs_url=None, redoc_url=None)
app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
app.include_router(feedback.router('DenislavDenev/prozrachnost',
                                   Path(os.environ.get('DEKLARACII_FEEDBACK', str(DATA / 'feedback'))), 'Декларации'))
templates = Jinja2Templates(directory=ROOT / 'templates')


# ---------------------------------------------------------------- formatting

def number(v):
    """As Bulgarians write it: a space between thousands, a comma before the decimals, no zeros after it;
    None is "няма данни"."""
    if v is None:
        return 'няма данни'
    text = f'{Decimal(str(v)):,f}'
    if '.' in text:
        text = text.rstrip('0').rstrip('.')
    return text.replace(',', NBSP).replace('.', ',')


def date(v):
    if not v:
        return 'няма данни'
    if isinstance(v, dt.datetime):
        v = v.astimezone(SOFIA)
    return v.strftime('%d.%m.%Y')


def moment(v):
    return 'няма данни' if not v else v.astimezone(SOFIA).strftime('%d.%m.%Y, %H:%M')


def cell(row, field):
    """One cell of a declared row as text; an empty string where the declaration says nothing."""
    v = row.get(field)
    if field == 'party' and row.get('party_name'):
        return row['party_name']
    if v is None:
        return ''
    if field in ('amount', 'family_amount'):
        return number(v) + (NBSP + row['currency'] if row.get('currency') else f'{NBSP}(без посочена валута)')
    if field == 'equivalent':
        return number(v) + (NBSP + row['equivalent_currency'] if row.get('equivalent_currency') else '')
    if field == 'area':
        return number(v) + (NBSP + row['area_unit'] if row.get('area_unit') else '')
    if field == 'year_acquired':
        return str(v)
    if field == 'belongs_to':
        return labels.BELONGS[v]
    if field == 'party':
        return labels.PARTY[v]
    if isinstance(v, bool):
        return 'да' if v else 'не'
    if field == 'third_parties':
        return 'не се назовава'
    if isinstance(v, (Decimal, int)):
        return number(v)
    return v


def columns(table_rows):
    """The columns of a table that hold something in at least one row."""
    return [(f, title) for f, title in labels.COLUMNS if any(cell(r, f) for r in table_rows)]


templates.env.filters.update(num=number, date=date, moment=moment, q=lambda s: quote(str(s), safe=''))
templates.env.globals.update(labels=labels, urlencode=urlencode, cell=cell, columns=columns, TENDER=TENDER, BASE=BASE)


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


def safe(v):
    """A CSV value that a spreadsheet cannot run as a formula; nothing for a missing one."""
    if v is None:
        return ''
    if isinstance(v, str) and v[:1] in ('=', '+', '-', '@', '\t'):
        return "'" + v
    return v


def csv_response(name, header, rows):
    out = io.StringIO()
    csv.writer(out).writerows([header, *[[safe(v) for v in row] for row in rows]])
    return Response('﻿' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{name}.csv"'})


def pick_year(c, y):
    """The stats of every year and the chosen one: the newest by default. An unknown year is 404."""
    stats = queries.year_stats(c)
    if y is None:
        return stats, stats[0] if stats else None
    found = [s for s in stats if s['year'] == y]
    if not found:
        raise HTTPException(404, 'Няма такава година')
    return stats, found[0]


@app.get('/healthz')
def health(request: Request, c=Depends(snap)):
    publication = request.state.publication
    return {'ok': True, 'publication': publication[0] if publication else None}


@app.get('/favicon.svg')
def favicon():
    return Response((ROOT / 'static/favicon.svg').read_text(encoding='utf-8'), media_type='image/svg+xml')


# ---------------------------------------------------------------- pages

@app.get('/', response_class=HTMLResponse)
def home(request: Request, godina: int | None = None, c=Depends(snap)):
    stats, year = pick_year(c, godina)
    return render(request, c, 'home.html', 'Табло', stats=stats, year=year,
                  categories=queries.categories(c, year['year']) if year else [])


@app.get('/index.csv')
def home_csv(godina: int | None = None, c=Depends(snap)):
    _, year = pick_year(c, godina)
    found = queries.categories(c, year['year']) if year else []
    return csv_response('deklaracii-kategorii',
                        ['Година', 'Категория', 'Декларации в списъка', 'Файлове', 'Прочетени', 'С имоти', 'С превозни средства',
                         'Със задължения', 'С дружества'],
                        [[r[k] for k in ('year', 'category', 'declarations', 'files', 'files_read', 'with_property',
                                         'with_vehicle', 'with_debt', 'with_company')] for r in found])


@app.get('/lica', response_class=HTMLResponse)
def people(request: Request, godina: int | None = None, k: str = '', q: str = '', c=Depends(snap)):
    stats, year = pick_year(c, godina)
    found, total = queries.entries(c, year['year'], k or None, q.strip() or None) if year else ([], 0)
    return render(request, c, 'lica.html', 'Лица', stats=stats, year=year, rows=found, total=total, k=k, q=q,
                  categories=[r['category'] for r in queries.categories(c, year['year'])] if year else [])


@app.get('/lica.csv')
def people_csv(godina: int | None = None, k: str = '', q: str = '', c=Depends(snap)):
    _, year = pick_year(c, godina)
    found = queries.entries(c, year['year'], k or None, q.strip() or None, limit=None)[0] if year else []
    return csv_response('deklaracii-lica', ['Година', 'Категория', 'Институция', 'Име', 'Длъжност', 'Декларация в регистъра'],
                        [[year['year'], r['category'], r['institution'], r['declarant'], r['position'],
                          f'{BASE}{year["year"]}/{r["xml_file"]}' if r['xml_file'] else None] for r in found])


@app.get('/lica.json')
def people_json(godina: int | None = None, k: str = '', q: str = '', c=Depends(snap)):
    _, year = pick_year(c, godina)
    found, total = queries.entries(c, year['year'], k or None, q.strip() or None) if year else ([], 0)
    return {'year': year['year'] if year else None, 'total': total, 'rows': found}


@app.get('/kategorii', response_class=HTMLResponse)
def category(request: Request, k: str, godina: int | None = None, c=Depends(snap)):
    stats, year = pick_year(c, godina)
    found = queries.category_entries(c, year['year'], k) if year else []
    if not found:
        raise HTTPException(404, 'Няма такава категория')
    return render(request, c, 'kategoriya.html', 'Лица', stats=stats, year=year, k=k, rows=found)


@app.get('/kategorii.csv')
def category_csv(k: str, godina: int | None = None, c=Depends(snap)):
    _, year = pick_year(c, godina)
    found = queries.category_entries(c, year['year'], k) if year else []
    return csv_response('deklaracii-kategoriya',
                        ['Година', 'Категория', 'Институция', 'Име', 'Длъжност', 'Прочетена', 'Имоти', 'Превозни средства',
                         'Задължения', 'Дружества'],
                        [[year['year'], k, r['institution'], r['declarant'], r['position'], 'да' if r['read'] else 'не',
                          *[(r[f] or 0) if r['read'] else None for f in ('property', 'vehicle', 'debt', 'company')]]
                         for r in found])


def one_declaration(c, year, xml_file):
    listed = queries.file_entries(c, year, xml_file)
    found = queries.declaration(c, year, xml_file)
    if not listed and not found:
        raise HTTPException(404, 'Няма такава декларация')
    return listed, found, queries.tables(c, year, xml_file) if found else []


@app.get('/deklaracii/{year}/{xml_file}.csv')
def declaration_csv(year: int, xml_file: str, c=Depends(snap)):
    _, _, tables = one_declaration(c, year, xml_file)
    fields = [f for f, _ in labels.COLUMNS]
    return csv_response('deklaraciya', ['Таблица', 'Раздел', *[title for _, title in labels.COLUMNS]],
                        [[t['table_num'], labels.SECTIONS[t['section']], *[cell(r, f) for f in fields]]
                         for t in tables for r in t['rows']])


@app.get('/deklaracii/{year}/{xml_file}', response_class=HTMLResponse)
def declaration_page(request: Request, year: int, xml_file: str, c=Depends(snap)):
    listed, found, tables = one_declaration(c, year, xml_file)
    return render(request, c, 'declaration.html', 'Лица', year=year, xml_file=xml_file, listed=listed, d=found,
                  tables=tables, source=f'{BASE}{year}/{xml_file}')


@app.get('/druzhestva', response_class=HTMLResponse)
def companies(request: Request, godina: int | None = None, q: str = '', c=Depends(snap)):
    stats, year = pick_year(c, godina)
    found, total = queries.companies(c, year['year'], q.strip() or None) if year else ([], 0)
    return render(request, c, 'druzhestva.html', 'Дружества', stats=stats, year=year, rows=found, total=total, q=q)


@app.get('/druzhestva.csv')
def companies_csv(godina: int | None = None, q: str = '', c=Depends(snap)):
    _, year = pick_year(c, godina)
    found = queries.companies(c, year['year'], q.strip() or None, limit=None)[0] if year else []
    return csv_response('deklaracii-druzhestva',
                        ['Година', 'Дружество', 'ЕИК от декларацията', 'Раздел', 'Дял', 'Участие', 'На кого', 'Декларатор',
                         'Длъжност', 'Декларация'],
                        [[year['year'], r['company_name'], r['declared_eik'], labels.SECTIONS[r['section']], r['share'],
                          r['role'], labels.BELONGS.get(r['belongs_to']), r['declarant'], r['position'],
                          f'{BASE}{year["year"]}/{r["xml_file"]}'] for r in found])


@app.get('/druzhestva.json')
def companies_json(godina: int | None = None, q: str = '', c=Depends(snap)):
    _, year = pick_year(c, godina)
    found, total = queries.companies(c, year['year'], q.strip() or None) if year else ([], 0)
    return {'year': year['year'] if year else None, 'total': total, 'rows': found}


# ---------------------------------------------------------------- sources and method

def source_rows(c):
    out = []
    for r in queries.source_state(c):
        title, url = labels.SOURCES.get(r['source'], (r['source'], None))
        out.append(dict(r, title=title, url=url, state=labels.STATES.get(r['status'], 'не е четен')))
    return out


@app.get('/sources', response_class=HTMLResponse)
def sources_page(request: Request, c=Depends(snap)):
    found, total = queries.source_problems(c)
    problems = [dict(p, title=labels.SOURCES.get(p['source'], (p['source'], None))[0],
                     state=labels.STATES.get(p['status'], p['status'])) for p in found]
    return render(request, c, 'sources.html', 'Източници', rows=source_rows(c), problems=problems, total=total,
                  stats=queries.year_stats(c))


@app.get('/sources.json')
def sources_json(c=Depends(snap)):
    return [dict(source=r['source'], label=r['title'], last_ok=r['last_ok'].isoformat() if r['last_ok'] else None,
                 status=r['status'], rows=r['rows'], url=r['url']) for r in source_rows(c)]


@app.get('/sources.csv')
def sources_csv(c=Depends(snap)):
    return csv_response('deklaracii-iztochnitsi',
                        ['Източник', 'Адрес', 'Последно четене', 'Последно успешно', 'Състояние', 'Грешка'],
                        [[r['title'], r['url'], moment(r['last_read']), moment(r['last_ok']), r['state'], r['error']]
                         for r in source_rows(c)])


@app.get('/how', response_class=HTMLResponse)
def how(request: Request, c=Depends(snap)):
    return render(request, c, 'how.html', None)
