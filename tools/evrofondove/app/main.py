"""The site of Еврофондове. Every page, JSON and CSV reads the serving layer through one snapshot per request."""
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
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from . import feedback, queries
from ingest.config import DATA, SITE

ROOT = Path(__file__).resolve().parent
SOFIA = ZoneInfo('Europe/Sofia')
SOURCE_URL = SITE + '/bg/0/0/OpenData'
TENDER_URL = os.environ.get('TENDER_URL', 'https://tender.denev.work')
NBSP = chr(0xa0)   # a number is never broken between its thousands, or from its unit

app = FastAPI(title='Еврофондове', docs_url=None, redoc_url=None)
app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
app.include_router(feedback.router('DenislavDenev/prozrachnost',
                                   Path(os.environ.get('EVROFONDOVE_FEEDBACK', str(DATA / 'feedback'))), 'Еврофондове'))
templates = Jinja2Templates(directory=ROOT / 'templates')

HELP = {
    'total': {'title': 'Обща стойност', 'text': 'Цялата стойност на проекта по ИСУН: европейското и националното '
              'финансиране и собственият принос.', 'example': 'Проект за 100 000 € може да получи 85 000 € безвъзмездно.',
              'source': SOURCE_URL},
    'paid': {'title': 'Реално изплатени суми', 'text': 'Колко е платено по проекта досега. „Няма данни“ значи, че ИСУН '
             'не дава нито едно плащане, а не че платеното е нула.', 'example': 'Стойност 100 000 €, изплатени 40 000 €: '
             'проектът върви или чака отчет.', 'source': SOURCE_URL},
    'org': {'title': 'Кой е показан с име', 'text': 'Само организация с валиден ЕИК. Физическите лица и номерата, които '
            'не са ЕИК, са без име и без номер.', 'example': 'Земеделски производител, записан с имената си, се вижда като „физическо лице“.',
            'source': SOURCE_URL},
    'contract': {'title': 'Договор с изпълнител', 'text': 'Договор, сключен по проекта с фирма или лице, което изпълнява '
                 'част от него. Сумата е тази, финансирана по проекта.', 'example': 'Община получава проект и наема фирма за ремонта: фирмата е изпълнител.',
                 'source': SOURCE_URL},
}
LEVELS = [('obshtini', 'Общини'), ('oblasti', 'Области'), ('rayoni', 'Райони'), ('makrorayoni', 'Макрорайони')]
NUTS = {'obshtini': (4, 'Община'), 'oblasti': (3, 'Област'), 'rayoni': (2, 'Район'), 'makrorayoni': (1, 'Макрорайон')}
ROLES = {'beneficiary': ('Бенефициенти', 'проекти', 'projects', 'total_eur'),
         'contractor': ('Изпълнители', 'договори', 'contracts', 'contract_eur'),
         'sub': ('Подизпълнители', 'договори', 'sub_contracts', None)}
STATES = {'loaded': 'наред', 'confirmed': 'наред', 'unchanged': 'наред', 'held': 'задържан до второ четене',
          'rejected': 'невалиден отговор'}


# ---------------------------------------------------------------- formatting

def number(v, digits=0):
    """A number as Bulgarians write it: a space between thousands, a comma before the decimals; None is "няма данни"."""
    if v is None:
        return 'няма данни'
    q = Decimal(str(v)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return f'{q:,.{digits}f}'.replace(',', NBSP).replace('.', ',').replace('-', '−')


def fmoney(v):
    """Short money for text and totals: billions from 1 000 million up, millions below that."""
    if v is None:
        return 'няма данни'
    v = Decimal(v)
    if abs(v) >= 10 ** 9:
        return f'{number(v / 10 ** 9, 2)}{NBSP}млрд.{NBSP}€'
    if abs(v) >= 10 ** 6:
        return f'{number(v / 10 ** 6, 1)}{NBSP}млн.{NBSP}€'
    return f'{number(v)}{NBSP}€'


def date(v):
    if not v:
        return 'няма данни'
    if isinstance(v, dt.datetime):
        v = v.astimezone(SOFIA)
    return v.strftime('%d.%m.%Y')


def moment(v):
    return 'няма данни' if not v else v.astimezone(SOFIA).strftime('%d.%m.%Y, %H:%M')


def who(row):
    """The name of a party as it may be shown."""
    if row['kind'] == 'eik':
        return row['org_name']
    return 'физическо лице' if row['kind'] == 'person' else 'участник без валиден ЕИК'


templates.env.filters.update(num=number, money=fmoney, date=date, moment=moment, q=lambda s: quote(str(s), safe=''))
templates.env.globals.update(who=who, urlencode=urlencode, tender_url=TENDER_URL, source_url=SOURCE_URL)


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
        v='1', nav=nav, hub_url=hub, feedback_button=Markup(feedback.BUTTON), help_data=HELP,
        support_link=Markup(feedback.support_link(hub)), fresh=queries.fresh(c), **context))


def cell(v):
    """A value for CSV: nothing for "няма данни", a point for the decimals, the time in Bulgaria. A text that a
    spreadsheet would run as a formula is kept as text."""
    if v is None:
        return ''
    if isinstance(v, dt.datetime):
        return v.astimezone(SOFIA).isoformat(sep=' ', timespec='seconds')
    if isinstance(v, str) and v[:1] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + v
    return v


def csv_response(name, header, rows):
    out = io.StringIO()
    csv.writer(out).writerows([header] + [[cell(v) for v in row] for row in rows])
    return Response('﻿' + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="evrofondove-{name}.csv"'})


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
    programmes = queries.programmes(c)
    top = max((p['total_eur'] or 0 for p in programmes), default=0)
    return render(request, c, 'home.html', 'Табло', d=queries.overview(c), programmes=programmes, top=top)


@app.get('/programi.csv')
def programmes_csv(c=Depends(snap)):
    return csv_response('programi', ['Програма', 'Период', 'Проекти', 'Договори', 'Обща стойност, €', 'Реално изплатени, €',
                                     'Прочетена'],
                        [[p['name'], p['period_name'], p['projects'], p['contracts'], p['total_eur'], p['paid_eur'],
                          p['read_at']] for p in queries.programmes(c)])


# ---------------------------------------------------------------- projects

def project_args(c, programme=None, status=None, oblast=None, municipality=None, q=None):
    oblasts, _, municipalities = queries.places(c)
    if oblast and oblast not in {o['oblast_code'] for o in oblasts}:
        raise HTTPException(404, 'Няма такава област')
    if municipality and (municipality, oblast) not in {(m['municipality_code'], m['oblast_code']) for m in municipalities}:
        municipality = None   # a municipality of another oblast is dropped, as the filter does
    return queries.filters(programme, status, oblast, municipality, q), oblasts, municipalities


def number_or_none(text, what):
    if not text:
        return None
    if not text.isdigit():
        raise HTTPException(400, f'Невалидна {what}')
    return int(text)


@app.get('/proekti', response_class=HTMLResponse)
def projects_page(request: Request, p: str = '', status: str = '', oblast: str = '', obshtina: str = '', q: str = '',
                  sort: str = 'total', page: int = 1, c=Depends(snap)):
    programme = number_or_none(p, 'програма')
    if sort not in queries.ORDER or not 1 <= page <= 100000:
        raise HTTPException(400, 'Невалидна подредба или страница')
    args, oblasts, municipalities = project_args(c, programme, status, oblast, obshtina, q.strip())
    found, total = queries.projects(c, args, sort, page)
    chosen = queries.programme(c, programme) if programme else None
    if programme and not chosen:
        raise HTTPException(404, 'Няма такава програма')
    keep = dict(p=p, status=status, oblast=oblast, obshtina=args['municipality'] or '', q=q.strip(), sort=sort)
    query = urlencode({k: v for k, v in keep.items() if v})
    return render(request, c, 'projects.html', 'Проекти', rows=found, total=total, chosen=chosen, keep=keep, query=query,
                  page=page, pages=max(1, -(-total[0] // queries.PAGE)), programmes=queries.programmes(c),
                  statuses=queries.statuses(c, programme), oblasts=oblasts, municipalities=municipalities)


@app.get('/proekti.csv')
def projects_csv(p: str = '', status: str = '', oblast: str = '', obshtina: str = '', q: str = '', c=Depends(snap)):
    args = project_args(c, number_or_none(p, 'програма'), status, oblast, obshtina, q.strip())[0]
    found, _ = queries.projects(c, args, 'total', limit=None)
    return csv_response('proekti', ['Номер', 'Проект', 'Бенефициент', 'ЕИК', 'Фонд', 'Статус', 'Начало', 'Край',
                                    'Обща стойност, €', 'Реално изплатени, €', 'Място на изпълнение', 'Източник'],
                        [[r['project_id'], r['name'], who(r), r['eik'], r['fund'], r['status'], r['start_date'],
                          r['end_date'], r['total_eur'], r['paid_eur'], r['places'], SOURCE_URL] for r in found])


@app.get('/proekt/{project_id:path}', response_class=HTMLResponse)
def project_page(request: Request, project_id: str, c=Depends(snap)):
    project = queries.project(c, project_id)
    if not project:
        raise HTTPException(404, 'Няма такъв проект')
    return render(request, c, 'project.html', 'Проекти', p=project,
                  programme=queries.programme(c, project['programme_id']))


@app.get('/dogovori.csv')
def contracts_csv(proekt: str, c=Depends(snap)):
    project = queries.project(c, proekt)
    if not project:
        raise HTTPException(404, 'Няма такъв проект')
    return csv_response('dogovori', ['Договор', 'Подписан', 'Изпълнител', 'ЕИК', 'Сума, €', 'Подизпълнители', 'Предмет'],
                        [[t['contract_id'], t['signed_on'], who(t), t['eik'], t['amount_eur'],
                          '; '.join(who(s) for s in t['subs']), t['description']] for t in project['contracts']])


# ---------------------------------------------------------------- organisations

def role_of(role):
    if role not in ROLES:
        raise HTTPException(400, 'Невалидна роля')
    return role


@app.get('/organizatsii', response_class=HTMLResponse)
def organisations(request: Request, role: str = 'beneficiary', q: str = '', c=Depends(snap)):
    role = role_of(role)
    return render(request, c, 'organisations.html', 'Изпълнители' if role == 'contractor' else 'Организации',
                  role=role, roles=ROLES, q=q.strip(), rows=queries.ranking(c, role, 200, q.strip()))


@app.get('/izpalniteli')
def contractors():
    return RedirectResponse('/organizatsii?role=contractor')


@app.get('/organizatsii.csv')
def organisations_csv(role: str = 'beneficiary', q: str = '', c=Depends(snap)):
    title, _, count, amount = ROLES[role_of(role)]
    found = queries.ranking(c, role, 100000, q.strip())
    return csv_response('organizatsii', ['ЕИК', 'Организация', title + ', брой', 'Сума, €'],
                        [[r['eik'], r['org_name'], r[count], r[amount] if amount else None] for r in found])


@app.get('/organizatsii/{eik}', response_class=HTMLResponse)
def organisation(request: Request, eik: str, c=Depends(snap)):
    found = queries.org(c, eik)
    if not found:
        raise HTTPException(404, 'Няма такава организация в прочетените проекти')
    projects = queries.rows(c, 'SELECT * FROM pub_evrofondove.project WHERE eik = %s ORDER BY total_eur DESC LIMIT %s',
                            (eik, queries.PAGE))
    return render(request, c, 'organisation.html', 'Организации', o=found, projects=projects,
                  contracts=queries.org_contracts(c, eik), subs=queries.org_subs(c, eik),
                  contractors=queries.org_pairs(c, eik, 'buyer_eik'), clients=queries.org_pairs(c, eik, 'supplier_eik'))


ORG_TABLES = {
    'izpalniteli': (['ЕИК', 'Организация', 'Договори', 'Сума, €'], ['eik', 'org_name', 'contracts', 'amount_eur'],
                    lambda c, eik: queries.org_pairs(c, eik, 'buyer_eik', None)),
    'vazlozhiteli': (['ЕИК', 'Организация', 'Договори', 'Сума, €'], ['eik', 'org_name', 'contracts', 'amount_eur'],
                     lambda c, eik: queries.org_pairs(c, eik, 'supplier_eik', None)),
    'dogovori': (['Проект', 'Договор', 'Подписан', 'Сума, €'], ['project_id', 'contract_id', 'signed_on', 'amount_eur'],
                 lambda c, eik: queries.org_contracts(c, eik, None)),
    'podizpalnitel': (['Проект', 'Договор', 'Главен изпълнител, ЕИК', 'Главен изпълнител', 'Сума на договора, €'],
                      ['project_id', 'contract_id', 'eik', 'org_name', 'amount_eur'],
                      lambda c, eik: queries.org_subs(c, eik, None)),
}


@app.get('/organizatsii/{eik}/{table}.csv')
def organisation_csv(eik: str, table: str, c=Depends(snap)):
    """Every row of one table of an organisation's page; the page itself shows the first ones."""
    if table not in ORG_TABLES or not queries.org(c, eik):
        raise HTTPException(404, 'Няма такава таблица')
    header, columns, read = ORG_TABLES[table]
    return csv_response(f'{eik}-{table}', header, [[r[k] for k in columns] for r in read(c, eik)])


# ---------------------------------------------------------------- the map

def mapdata(c, l='obshtini', p=None):
    """The map, the list beside it and its CSV come from this one function."""
    if l not in NUTS:
        raise HTTPException(400, 'Невалидно ниво')
    oblasts, regions, municipalities = queries.places(c)
    found = queries.projects_by_place(c, l, p)
    if l == 'obshtini':   # the outlines of the municipalities are keyed by their EIK
        names = {m['eik']: m['name_bg'] for m in municipalities}
        found = {m['eik']: found.get(m['municipality_code'], 0) for m in municipalities}
    elif l == 'oblasti':
        names = {o['nuts3_code']: o['label_bg'] for o in oblasts}
    else:
        names = {o['nuts2' if l == 'rayoni' else 'nuts1']: regions[o['nuts2' if l == 'rayoni' else 'nuts1']] for o in oblasts}
    items = sorted((dict(code=code, name=name, v=found.get(code, 0)) for code, name in names.items()),
                   key=lambda r: (-r['v'], r['name']))
    for rank, item in enumerate(items, 1):
        item['rank'] = rank
    level = dict(LEVELS)[l]
    return dict(l=l, p=p, o='bg', nuts=NUTS[l][0], levels=LEVELS, single=NUTS[l][1], plural=level, items=items,
                title='Проекти с място на изпълнение тук', unit='проекта', digits=0, countries={},
                csv=f'/karta.csv?l={l}' + (f'&p={p}' if p else ''))


@app.get('/karta', response_class=HTMLResponse)
def karta(request: Request, l: str = 'obshtini', p: str = '', c=Depends(snap)):
    return render(request, c, 'karta.html', 'Карта', d=mapdata(c, l, number_or_none(p, 'програма')),
                  programmes=queries.programmes(c))


@app.get('/api/karta.json')
def karta_json(l: str = 'obshtini', p: str = '', c=Depends(snap)):
    return mapdata(c, l, number_or_none(p, 'програма'))


@app.get('/karta.csv')
def karta_csv(l: str = 'obshtini', p: str = '', c=Depends(snap)):
    d = mapdata(c, l, number_or_none(p, 'програма'))
    return csv_response('karta', ['Код', d['single'], 'Проекти с място на изпълнение', 'Източник'],
                        [[r['code'], r['name'], r['v'], SOURCE_URL] for r in d['items']])


@app.get('/api/obshtini/{code}.json')
def municipality_json(code: str, c=Depends(snap)):
    if code not in {m['municipality_code'] for m in queries.places(c)[2]}:
        raise HTTPException(404, 'Няма такава община')
    found = queries.projects_by_place(c, 'obshtini').get(code, 0)
    return {'municipality_code': code, 'projects': found, 'source': SOURCE_URL,
            'read_at': queries.fresh(c), 'list': f'/proekti.csv?oblast={code[:3]}&obshtina={code}'}


# ---------------------------------------------------------------- sources and method

def source_rows(c):
    return [dict(r, title='ИСУН, отворени данни', url=SOURCE_URL, state=STATES.get(r['status'], 'не е четен'))
            for r in queries.source_state(c)]


@app.get('/sources', response_class=HTMLResponse)
def sources_page(request: Request, c=Depends(snap)):
    names = {f'programme/{p["programme_id"]}': p['name'] for p in queries.programmes(c)}
    problems = [dict(p, title=names.get(p['ref'], p['ref']), state=STATES.get(p['status'], p['status']))
                for p in queries.source_problems(c)]
    return render(request, c, 'sources.html', 'Източници', rows=source_rows(c), problems=problems,
                  programmes=queries.programmes(c))


@app.get('/sources.json')
def sources_json(c=Depends(snap)):
    return [dict(source=r['source'], label=r['title'], last_ok=r['last_ok'].isoformat() if r['last_ok'] else None,
                 status=r['status'], rows=r['rows'], url=r['url']) for r in source_rows(c)]


@app.get('/sources.csv')
def sources_csv(c=Depends(snap)):
    return csv_response('iztochnitsi', ['Програма', 'Прочетена', 'Проекти при нас', 'Проекти по ИСУН', 'Стойност при нас, €',
                                        'Стойност по ИСУН, €', 'Платено при нас, €', 'Платено по ИСУН, €'],
                        [[p['name'], p['read_at'], p['projects'], p['source_projects'], p['total_eur'],
                          p['source_total_eur'], p['paid_eur'], p['source_paid_eur']] for p in queries.programmes(c)])


@app.get('/how', response_class=HTMLResponse)
def how(request: Request, c=Depends(snap)):
    return render(request, c, 'how.html', '')
