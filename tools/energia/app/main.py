"""The site of Енергия. Every page, JSON and CSV reads the serving layer through one snapshot per request."""
import csv
import datetime as dt
import io
import os
from decimal import ROUND_HALF_UP, Decimal
from email.utils import format_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from . import feedback, queries
from ingest.config import DATA, GAS_URL, GEN_URL, LOAD_URL

ROOT = Path(__file__).resolve().parent
SOFIA = ZoneInfo('Europe/Sofia')
NBSP = chr(0xa0)   # a number is never broken between its thousands, or from its unit
MONTHS = ('януари', 'февруари', 'март', 'април', 'май', 'юни', 'юли', 'август', 'септември', 'октомври', 'ноември', 'декември')
# hydro is teal and solar orange: blue is the EU and yellow the euro area on every site
COLORS = {'nuclear': '#8a5cb8', 'tec_cond': '#464c55', 'tec_heat': '#8a7a6b', 'tec_factory': '#b9a089', 'hydro': '#0e7c8c',
          'hydro_small': '#6dbcb0', 'wind': '#7a8b2c', 'solar': '#e0731d', 'bio': '#0b7a5e', 'battery': '#c2587a'}
SOURCES = {'eso-load': ('Товар, ЕСО', LOAD_URL), 'eso-forecast': ('Прогноза на товара, ЕСО', LOAD_URL),
           'eso-gen': ('Производство по видове централи, ЕСО', GEN_URL.split('&')[0]),
           'gas': ('Регулирана цена на газа, Булгаргаз', GAS_URL)}
STATES = {'ok': 'наред', 'held': 'задържан до второ четене', 'invalid': 'невалиден отговор'}
HELP = {
    'res': {'title': 'Дял на ВЕИ', 'source': GEN_URL.split('&')[0],
            'text': 'ВЕЦ, малки ВЕЦ, вятърни, слънчеви и биомаса, разделени на цялото производство. Батериите не се '
                    'броят: връщат вече произведен ток. Дялът е от производството, не от потреблението. ЕСО не отделя '
                    'помпените централи от ВЕЦ.',
            'example': 'Пример: при 150 GWh производство и 30 GWh от тези източници делът е 20%.'},
    'load': {'title': 'Товар', 'source': LOAD_URL,
             'text': 'Мощността, която страната тегли в даден час, по оперативните данни на ЕСО. Не се знае дали в нея '
                     'влизат помпите и зареждането на батериите, затова не е равна на производството.',
             'example': 'Пример: 5 000 MW през целия час са 5 000 MWh.'},
    'mwh': {'title': 'MW и MWh', 'source': GEN_URL.split('&')[0],
            'text': 'MW е мощност в момента, MWh е количество ток за време. Дневните и месечните сборове са в GWh '
                    '(1 GWh = 1 000 MWh).',
            'example': 'Пример: 2 000 MW денонощно са 48 GWh за деня.'},
    'gas': {'title': 'Регулирана цена на газа', 'source': GAS_URL,
            'text': 'Цената, по която „Булгаргаз“ продава на крайните снабдители и топлофикациите, по решение на КЕВР. '
                    'Без акциз и ДДС и не е крайната цена за дома.',
            'example': 'Пример: при 50 €/MWh за 10 MWh газ се плащат 500 € без данъци.'},
}

app = FastAPI(title='Енергия', docs_url=None, redoc_url=None)
app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
app.include_router(feedback.router('DenislavDenev/prozrachnost',
                                   Path(os.environ.get('ENERGIA_FEEDBACK', str(DATA / 'feedback'))), 'Енергия'))
templates = Jinja2Templates(directory=ROOT / 'templates')


# ---------------------------------------------------------------- formatting

def number(v, digits=0):
    """A number as Bulgarians write it: a space between thousands, a comma before the decimals; None is "няма данни"."""
    if v is None:
        return 'няма данни'
    q = Decimal(str(v)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return f'{q:,.{digits}f}'.replace(',', NBSP).replace('.', ',').replace('-', '−')


def date(v):
    return 'няма данни' if not v else v.strftime('%d.%m.%Y')


def moment(v):
    return 'няма данни' if not v else v.astimezone(SOFIA).strftime('%d.%m.%Y, %H:%M')


def month(v):
    return 'няма данни' if not v else f'{MONTHS[v.month - 1]} {v.year}'


templates.env.filters.update(num=number, date=date, moment=moment, month=month)
templates.env.globals.update(HELP=HELP)


def gwh(mwh):
    return None if mwh is None else mwh / 1000


def hour_labels(starts):
    """'00:00' ... for the hours of one day; the hour that comes twice in autumn is marked with a prime."""
    out = []
    for at in starts:
        label = at.astimezone(SOFIA).strftime('%H:00')
        out.append(label + '′' if label in out else label)
    return out


def total(values):
    """The sum of the values there are, None when there are none."""
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def shares(fuels, values):
    """(production, renewable share in percent) of {fuel: energy}; the batteries are not production."""
    made = total(values.get(f['fuel']) for f in fuels if f['generation'])
    renewable = total(values.get(f['fuel']) for f in fuels if f['renewable'])
    return made, (renewable * 100 / made if made and renewable is not None else None)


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
    """None is an empty cell; the decimals keep the point, so the file is read by a program."""
    out = io.StringIO()
    csv.writer(out).writerows([['' if v is None else v for v in row] for row in rows])
    return Response(chr(0xfeff) + out.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{name}.csv"'})


def parse_day(text, fallback):
    if not text:
        return fallback
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        raise HTTPException(400, 'Невалидна дата') from None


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
    fuels = queries.fuels(c)
    day = queries.latest_full_day(c)
    made = share = used = None
    if day:
        values = {}
        for r in queries.gen_hours(c, day):
            values[r['fuel']] = total([values.get(r['fuel']), r['mw']])
        made, share = shares(fuels, values)
        loads = queries.load_hours(c, day)
        good = [r['mw'] for r in loads if r['mw'] is not None and not r['suspect']]
        if loads and len(good) == len(loads):   # a day with an hour missing has no daily total
            used = sum(good)
    prices = queries.gas(c)
    return render(request, c, 'home.html', 'Табло', day=day, made=gwh(made), share=share, used=gwh(used),
                  price=prices[-1] if prices else None)


# ---------------------------------------------------------------- production

VIEWS = [('chasove', 'По часове'), ('dni', 'По дни'), ('meseci', 'По месеци')]


def produced(c, v='chasove', d=None, m=None):
    """The chart, the table and the CSV of the production page come from this one function."""
    if v not in dict(VIEWS):
        raise HTTPException(400, 'Невалиден изглед')
    fuels = queries.fuels(c)
    days = queries.gen_days(c)
    months = sorted({x.replace(day=1) for x in days}, reverse=True)
    out = dict(view=v, views=VIEWS, fuels=fuels, days=days, months=months, day=None, month=None, rows=[], unit='MW', digits=0)
    if v == 'chasove':
        day = parse_day(d, queries.latest_full_day(c) or (days[0] if days else None))
        if d and day not in days:
            raise HTTPException(404, 'Няма данни за този ден')
        out.update(day=day, query=f'v={v}&d={day}' if day else f'v={v}', title=f'На {date(day)}' if day else '')
        if day:
            hours = queries.gen_hours(c, day)
            by_hour, starts = {}, {}
            for r in hours:
                by_hour.setdefault(r['hour'], {})[r['fuel']] = r['mw']
                starts[r['hour']] = r['at']
            load = {r['hour']: None if r['suspect'] else r['mw'] for r in queries.load_hours(c, day)}
            for n, label in zip(sorted(starts), hour_labels(starts[n] for n in sorted(starts))):
                made, share = shares(fuels, by_hour[n])
                out['rows'].append(dict(x=label, label=label, fuels=by_hour[n], made=made, share=share, load=load.get(n)))
        return out
    month_ = None
    if v == 'dni':
        month_ = parse_day(f'{m}-01' if m else None, months[0] if months else None)
        if m and month_ not in months:
            raise HTTPException(404, 'Няма данни за този месец')
    found = queries.production(c, v, month_)
    out.update(month=month_, unit='GWh', digits=1, query=f'v={v}&m={month_:%Y-%m}' if month_ else f'v={v}',
               title=month(month_) if month_ else '')
    for period, p in found.items():
        values = {f: gwh(x) for f, x in p['fuels'].items()}
        made, share = shares(fuels, values)
        out['rows'].append(dict(x=period.isoformat()[:7 if v == 'meseci' else 10],
                                label=month(period) if v == 'meseci' else date(period), fuels=values, made=made,
                                share=share, load=None, partial=p['partial']))
    return out


@app.get('/proizvodstvo', response_class=HTMLResponse)
def production_page(request: Request, v: str = 'chasove', d: str = '', m: str = '', c=Depends(snap)):
    return render(request, c, 'proizvodstvo.html', 'Производство', source=GEN_URL.split('&')[0], **produced(c, v, d, m))


@app.get('/proizvodstvo.csv')
def production_csv(v: str = 'chasove', d: str = '', m: str = '', c=Depends(snap)):
    data = produced(c, v, d, m)
    head = ['Период', *[f"{f['name_bg']}, {data['unit']}" for f in data['fuels']], f"Производство, {data['unit']}",
            'Дял на ВЕИ, %']
    if v == 'chasove':
        head.append('Товар, MW')
    body = []
    for r in data['rows']:
        line = [r['x'] if v != 'chasove' else f"{data['day']} {r['x']}", *[r['fuels'].get(f['fuel']) for f in data['fuels']],
                r['made'], None if r['share'] is None else round(r['share'], 2)]
        body.append(line + [r['load']] if v == 'chasove' else line)
    return csv_response(f'energia-proizvodstvo-{v}', [head, *body])


# ---------------------------------------------------------------- load

@app.get('/tovar', response_class=HTMLResponse)
def load_page(request: Request, d: str = '', c=Depends(snap)):
    days = queries.load_days(c)
    measured = [r['day'] for r in days if r['hours']]
    day = parse_day(d, measured[-1] if measured else None)
    if d and day not in [r['day'] for r in days]:
        raise HTTPException(404, 'Няма данни за този ден')
    hours = queries.load_hours(c, day) if day else []
    labels = hour_labels(r['at'] for r in hours)
    return render(request, c, 'tovar.html', 'Товар', day=day, days=days[::-1], source=LOAD_URL,
                  hours=[dict(r, label=label) for r, label in zip(hours, labels)],
                  missing=sum(1 for r in days if not r['hours'] and measured and r['day'] < measured[-1]))


def full(r, value):
    """A daily total only of a day with every hour; a day with a hole has none."""
    return value if r['hours'] == r['expected'] and r['hours'] else None


@app.get('/tovar.csv')
def load_csv(c=Depends(snap)):
    return csv_response('energia-tovar-dni', [['Ден', 'Часове с данни', 'Часове в деня', 'Потребление, MWh', 'Прогноза, MWh']]
                        + [[r['day'], r['hours'] or 0, r['expected'], full(r, r['mwh']), r['forecast_mwh']]
                           for r in queries.load_days(c)])


@app.get('/tovar-chasove.csv')
def load_hours_csv(d: str = '', c=Depends(snap)):
    day = parse_day(d, None)
    if not day:
        raise HTTPException(400, 'Липсва ден')
    hours = queries.load_hours(c, day)
    return csv_response(f'energia-tovar-{day}', [['Начало на часа', 'Товар, MW', 'Извън възможното', 'Прогноза, MW']]
                        + [[r['at'].astimezone(SOFIA).isoformat(), r['mw'], 'да' if r['suspect'] else '', r['forecast_mw']]
                           for r in hours])


# ---------------------------------------------------------------- prices, years

@app.get('/ceni', response_class=HTMLResponse)
def prices(request: Request, c=Depends(snap)):
    found = queries.gas(c)
    return render(request, c, 'ceni.html', 'Цени', gas=found[::-1], source=GAS_URL)


@app.get('/ceni.csv')
def prices_csv(c=Depends(snap)):
    return csv_response('energia-gaz-ceni', [['Месец', 'Цена, EUR/MWh', 'Цена, BGN/MWh', 'Основание']]
                        + [[r['month'].isoformat()[:7], r['eur_mwh'], r['bgn_mwh'], r['decision']] for r in queries.gas(c)])


def years(c):
    fuels = queries.fuels(c)
    out = []
    for period, p in queries.production(c, 'godini').items():
        values = {f: gwh(x) for f, x in p['fuels'].items()}
        made, share = shares(fuels, values)
        out.append(dict(year=period.year, fuels=values, made=made, share=share, days=p['days'], partial=p['partial']))
    return fuels, out


@app.get('/godini', response_class=HTMLResponse)
def years_page(request: Request, c=Depends(snap)):
    fuels, found = years(c)
    return render(request, c, 'godini.html', 'Години', fuels=fuels, rows=found[::-1], source=GEN_URL.split('&')[0])


@app.get('/godini.csv')
def years_csv(c=Depends(snap)):
    fuels, found = years(c)
    return csv_response('energia-godini', [['Година', 'Дни с данни', 'Дни с липсващ час',
                                            *[f"{f['name_bg']}, GWh" for f in fuels], 'Производство, GWh', 'Дял на ВЕИ, %']]
                        + [[r['year'], r['days'], r['partial'], *[r['fuels'].get(f['fuel']) for f in fuels], r['made'],
                            None if r['share'] is None else round(r['share'], 2)] for r in found])


# ---------------------------------------------------------------- the series of the charts

def point(v, digits=2):
    return None if v is None else round(float(v), digits)


def stacked(fuels, rows):
    return [dict(name=f['name_bg'], color=COLORS[f['fuel']], type='bar', stack=True,
                 points=[[r['x'], point(r['fuels'].get(f['fuel']))] for r in rows])
            for f in fuels if any(r['fuels'].get(f['fuel']) is not None for r in rows)]


@app.get('/api/series.json')
def series(k: str, d: str = '', m: str = '', v: str = 'chasove', c=Depends(snap)):
    if k == 'production':
        data = produced(c, v, d, m)
        found = stacked(data['fuels'], data['rows'])
        if v == 'chasove' and any(r['load'] is not None for r in data['rows']):
            found.append(dict(name='Товар', color='#121417', type='line', points=[[r['x'], point(r['load'])] for r in data['rows']]))
    elif k == 'load-day':
        day = parse_day(d, None)
        hours = queries.load_hours(c, day) if day else []
        labels = hour_labels(r['at'] for r in hours)
        found = [dict(name=name, color=color, points=[[x, point(r[column]) if column != 'mw' or not r['suspect'] else None]
                                                      for x, r in zip(labels, hours)])
                 for name, color, column in (('Товар', '#0b7a5e', 'mw'), ('Прогноза', '#c2587a', 'forecast_mw'))
                 if any(r[column] is not None for r in hours)]
    elif k == 'load-days':
        days = queries.load_days(c)
        found = [dict(name=name, color=color, points=[[r['day'].isoformat(), point(gwh(value(r)))] for r in days])
                 for name, color, value in (('Потребление', '#0b7a5e', lambda r: full(r, r['mwh'])),
                                            ('Прогноза', '#c2587a', lambda r: r['forecast_mwh']))]
    elif k == 'gas':
        found = [dict(name='€/MWh', color='#0b7a5e',
                      points=[[r['month'].isoformat()[:7], point(r['eur_mwh'])] for r in queries.gas(c)])]
    elif k == 'years':
        fuels, found_years = years(c)
        rows = [dict(x=str(r['year']), fuels={f['fuel']: r['fuels'][f['fuel']] * 100 / r['made'] for f in fuels
                                              if f['generation'] and r['made'] and r['fuels'].get(f['fuel']) is not None})
                for r in found_years]
        found = stacked(fuels, rows)
    else:
        raise HTTPException(400, 'Невалидна графика')
    return {'series': found}


# ---------------------------------------------------------------- sources

def source_rows(c):
    state = queries.source_state(c)
    return [dict(source=key, title=title, url=url, last_read=s['last_read'], last_ok=s['last_ok'], rows=s['rows'],
                 status=s['status'], state=STATES.get(s['status'], s['status']), error=s['error'])
            for key, (title, url) in SOURCES.items() for s in [state.get(key)] if s]


@app.get('/sources', response_class=HTMLResponse)
def sources_page(request: Request, c=Depends(snap)):
    problems = [dict(p, title=SOURCES.get(p['source'], (p['source'],))[0], state=STATES.get(p['status'], p['status']))
                for p in queries.source_problems(c)]
    days = queries.load_days(c)
    measured = [r['day'] for r in days if r['hours']]
    gaps = [r['day'] for r in days if not r['hours'] and measured and r['day'] < measured[-1]]
    return render(request, c, 'sources.html', 'Източници', rows=source_rows(c), problems=problems, gaps=gaps)


@app.get('/sources.json')
def sources_json(c=Depends(snap)):
    return [dict(source=r['source'], label=r['title'], last_ok=r['last_ok'].isoformat() if r['last_ok'] else None,
                 status=r['status'], rows=r['rows'], url=r['url']) for r in source_rows(c)]


@app.get('/sources.csv')
def sources_csv(c=Depends(snap)):
    return csv_response('energia-iztochnitsi', [['Източник', 'Адрес', 'Последно четене', 'Последно успешно', 'Състояние', 'Грешка']]
                        + [[r['title'], r['url'], r['last_read'], r['last_ok'], r['state'], r['error']] for r in source_rows(c)])


@app.get('/how', response_class=HTMLResponse)
def how(request: Request, c=Depends(snap)):
    return render(request, c, 'how.html', '')
