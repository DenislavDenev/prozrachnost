"""The site of Избори. Every page, JSON and CSV reads the serving layer through one snapshot per request."""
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
from ingest.config import DATA, SOURCE

ROOT = Path(__file__).resolve().parent
SOFIA = ZoneInfo('Europe/Sofia')
NBSP = chr(0xa0)   # a number is never broken between its thousands, or from its unit
LIMIT = 500   # rows of a long list on a page; the CSV has all of them

app = FastAPI(title='Избори', docs_url=None, redoc_url=None)
app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
app.include_router(feedback.router('DenislavDenev/prozrachnost',
                                   Path(os.environ.get('IZBORI_FEEDBACK', str(DATA / 'feedback'))), 'Избори'))
templates = Jinja2Templates(directory=ROOT / 'templates')


# ---------------------------------------------------------------- formatting

def number(v, digits=0):
    """A number as Bulgarians write it: a space between thousands, a comma before the decimals; None is "няма данни"."""
    if v is None:
        return 'няма данни'
    q = Decimal(str(v)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return f'{q:,.{digits}f}'.replace(',', NBSP).replace('.', ',').replace('-', '−')


def share(part, whole):
    """Percent with its meaning kept: None when a number is missing or there is nothing to divide by."""
    return None if part is None or not whole else 100 * part / whole


def percent(v, digits=2):
    return 'няма данни' if v is None else number(v, digits) + '%'


def turnout_of(row):
    """Voted, of the voters on the list together with those added on the day. None where the source has no figure."""
    if not row or row.get('voted') is None or row.get('voters_list') is None:
        return None
    return share(row['voted'], row['voters_list'] + (row.get('added') or 0))


def invalid_of(row):
    if not row or row.get('invalid') is None:
        return None
    return share(row['invalid'], row['valid_votes'] + (row.get('none_support') or 0) + row['invalid'])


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


templates.env.filters.update(num=number, pct=percent, date=date, moment=moment, q=lambda s: quote(str(s), safe=''))
templates.env.globals.update(labels=labels, urlencode=urlencode, share=share, turnout_of=turnout_of, invalid_of=invalid_of)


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


def plain(rows):
    """Values for CSV: nothing for "няма данни", a point for the decimals."""
    return [['' if v is None else round(v, 4) if isinstance(v, float) else v for v in row] for row in rows]


@app.get('/healthz')
def health(request: Request, c=Depends(snap)):
    publication = request.state.publication
    return {'ok': True, 'publication': publication[0] if publication else None}


@app.get('/favicon.svg')
def favicon():
    return Response((ROOT / 'static/favicon.svg').read_text(encoding='utf-8'), media_type='image/svg+xml')


# ---------------------------------------------------------------- the choices

def chosen_election(c, code):
    """(the election, all of them). Without a code: the newest one that is read; None before the first read."""
    everything = queries.elections(c)
    read = [e for e in everything if e['read']]
    if not code:
        return (read[0] if read else None), everything
    for e in read:
        if e['election_code'] == code:
            return e, everything
    raise HTTPException(404, 'Няма такъв прочетен избор')


def chosen_place(c, o, obsht):
    """(oblast row or None, municipality row or None, 'abroad'). A municipality outside the chosen oblast is dropped:
    changing the oblast clears the old municipality."""
    obl = queries.oblasts(c)[0]
    if o == 'abroad':
        return None, None, True
    oblast = None
    if o:
        oblast = next((r for r in obl if r['oblast_code'] == o), None)
        if not oblast:
            raise HTTPException(404, 'Няма такава област')
    place = None
    if obsht:
        place = queries.municipality(c, obsht)
        if not place:
            raise HTTPException(404, 'Няма такава община')
        if oblast and place['oblast_code'] != oblast['oblast_code']:
            place = None
        elif not oblast:
            oblast = next(r for r in obl if r['oblast_code'] == place['oblast_code'])
    return oblast, place, False


def scope(c, e, o, obsht):
    """The level and place a results page or CSV is about."""
    oblast, place, abroad = chosen_place(c, o, obsht)
    if abroad:
        return dict(level='abroad', code='', name='Чужбина', oblast=None, municipality=None, o='abroad')
    if place:
        return dict(level='municipality', code=place['municipality_code'], name=f'община {place["name_bg"]}',
                    oblast=oblast, municipality=place, o=oblast['oblast_code'])
    if oblast:
        return dict(level='oblast', code=oblast['oblast_code'], name=oblast['label_bg'], oblast=oblast,
                    municipality=None, o=oblast['oblast_code'])
    return dict(level='total', code='', name='всички секции', oblast=None, municipality=None, o=None)


def party_table(rows):
    whole = sum(r['votes'] for r in rows)
    return [dict(r, share=share(r['votes'], whole)) for r in rows]


def breakdown(c, e, s):
    """The places under the chosen one: their turnout and the two parties with most votes."""
    code = e['election_code']
    names = {p['party_id']: p['party_name'] for p in queries.parties(c, code)}
    out = []

    def add(label, row, leaders, href):
        whole = row['valid_votes']
        out.append(dict(name=label, href=href, sections=row['sections'], voters=row['voters_list'], voted=row['voted'],
                        turnout=turnout_of(row), valid=whole,
                        leaders=[(names[p], share(v, whole)) for p, v in leaders[:2] if v]))

    link = lambda **kw: '/rezultati?' + urlencode(dict(e=code, **kw))
    if s['level'] == 'total':
        turnout = queries.turnout(c, code, 'oblast')
        votes = queries.results_by_place(c, code, 'oblast')
        for o in queries.oblasts(c)[0]:
            row = turnout.get(o['oblast_code'])
            if row:
                add(o['label_bg'], row, votes.get(o['oblast_code'], []), link(o=o['oblast_code']))
        abroad = queries.turnout(c, code, 'abroad').get('')
        if abroad:
            add('Чужбина', abroad, queries.results_by_place(c, code, 'abroad').get('', []), link(o='abroad'))
        return 'Област', out
    if s['level'] == 'oblast':
        turnout = queries.turnout(c, code, 'municipality')
        votes = queries.results_by_place(c, code, 'municipality', list(turnout))
        for m in queries.municipalities(c, s['code']):
            row = turnout.get(m['municipality_code'])
            if row:
                add(m['name_bg'], row, votes.get(m['municipality_code'], []), link(o=s['code'], obsht=m['municipality_code']))
        return 'Община', out
    if s['level'] == 'municipality':
        sections = queries.sections(c, code, municipality_code=s['code'])
        votes = {}
        for x in sections:
            for party, v in x['votes'].items():
                votes.setdefault(x['ekatte'], {}).setdefault(int(party), 0)
                votes[x['ekatte']][int(party)] += v[0]
        for row in queries.settlements_of(c, code, s['code']):
            leaders = sorted(votes.get(row['ekatte'], {}).items(), key=lambda kv: (-kv[1], kv[0]))
            add(row['name'], row, leaders, f'/myasto?ekatte={row["ekatte"]}')
        return 'Населено място', out
    return 'Секция', out


# ---------------------------------------------------------------- the start page

@app.get('/', response_class=HTMLResponse)
def home(request: Request, c=Depends(snap)):
    e, everything = chosen_election(c, None)
    total = abroad = None
    top = []
    if e:
        code = e['election_code']
        total = queries.turnout(c, code, 'total').get('')
        abroad = queries.turnout(c, code, 'abroad').get('')
        top = party_table(queries.result(c, code, 'total'))
    history = queries.totals(c)
    return render(request, c, 'home.html', 'Табло', e=e, elections=everything, total=total, abroad=abroad, top=top[:8],
                  turnouts={r['election_code']: turnout_of(r) for r in history})


# ---------------------------------------------------------------- the map

MEASURES = {'aktivnost': 'Активност', 'dyal': 'Дял на партия', 'nedeystvitelni': 'Недействителни'}
LEVELS = [('obshtini', 'Общини'), ('oblasti', 'Области'), ('rayoni', 'Райони'), ('makrorayoni', 'Макрорайони')]
# level -> the key of the outlines in static/*.json, the word for one place
OUTLINES = {'obshtini': (4, 'Община'), 'oblasti': (3, 'Област'), 'rayoni': (2, 'Район'), 'makrorayoni': (1, 'Макрорайон')}


def place_groups(c, level):
    """([(code on the map, name, the municipality codes in it, link parameters)]). Several municipalities can share one
    outline (a new municipality drawn with its old one); their figures are added."""
    obl, regions = queries.oblasts(c)
    municipalities = queries.municipalities(c)
    if level == 'obshtini':
        groups = {}
        for m in municipalities:
            g = groups.setdefault(m['drawn_as_eik'], dict(code=m['drawn_as_eik'], names=[], members=[], link={}))
            g['names'].append(m['name_bg'])
            g['members'].append(m['municipality_code'])
            g['link'] = dict(o=m['oblast_code'], obsht=m['municipality_code'])
        return [dict(g, name=' и '.join(g['names'])) for g in groups.values()]
    column = {'oblasti': 'nuts3_code', 'rayoni': 'nuts2', 'makrorayoni': 'nuts1'}[level]
    groups = {}
    for o in obl:
        g = groups.setdefault(o[column], dict(code=o[column], members=[], link={},
                                              name=o['label_bg'] if level == 'oblasti' else regions[o[column]]))
        g['members'] += [m['municipality_code'] for m in municipalities if m['oblast_code'] == o['oblast_code']]
        if level == 'oblasti':
            g['link'] = dict(o=o['oblast_code'])
    return list(groups.values())


def mapdata(c, e=None, m='aktivnost', l='obshtini', p=None):
    """The map, the list beside it and its CSV come from this one function."""
    if m not in MEASURES or l not in OUTLINES:
        raise HTTPException(400, 'Невалиден показател или ниво')
    election, everything = chosen_election(c, e)
    options = [[x['election_code'], x['title_bg']] for x in everything if x['read']]
    base = dict(m=m, l=l, nuts=OUTLINES[l][0], single=OUTLINES[l][1], plural=dict(LEVELS)[l], measures=list(MEASURES.items()),
                levels=LEVELS, elections=options, e=None, p=None, parties=[], items=[], title=MEASURES[m], unit='%',
                lede='Още няма прочетени избори.', source=SOURCE, dataset='ЦИК', csv=f'/karta.csv?m={m}&l={l}')
    if not election:
        return base
    code = election['election_code']
    parties = queries.parties(c, code)
    party = None
    if m == 'dyal':
        party = next((x for x in parties if x['party_id'] == (p or 1)), None)
        if not party:
            raise HTTPException(404, 'Няма такава партия в тези избори')
    turnout = queries.turnout(c, code, 'municipality')
    votes = queries.results_by_place(c, code, 'municipality') if party else {}
    items = []
    for g in place_groups(c, l):
        found = [turnout[x] for x in g['members'] if x in turnout]
        value = None
        if found:
            summed = {k: (None if any(r[k] is None for r in found) else sum(r[k] for r in found))
                      for k in ('voters_list', 'added', 'voted', 'invalid', 'none_support', 'valid_votes')}
            if m == 'aktivnost':
                value = turnout_of(summed)
            elif m == 'nedeystvitelni':
                value = invalid_of(summed)
            else:
                mine = sum(v for x in g['members'] for q, v in votes.get(x, []) if q == party['party_id'])
                value = share(mine, summed['valid_votes'])
        href = '/rezultati?' + urlencode(dict(e=code, **g['link'])) if g['link'] else None
        items.append(dict(code=g['code'], name=g['name'], v=None if value is None else round(value, 2), href=href, rank=None))
    items.sort(key=lambda r: (r['v'] is None, -(r['v'] or 0), r['name']))
    for rank, r in enumerate(items, 1):
        r['rank'] = rank if r['v'] is not None else None
    total = queries.turnout(c, code, 'bg').get('')
    abroad = queries.turnout(c, code, 'abroad').get('')
    title = f'Дял на {party["party_name"]}' if party else MEASURES[m]
    lede = f'{election["title_bg"]}: активността в страната е {percent(turnout_of(total))}.'
    if m == 'dyal':
        lede = f'{election["title_bg"]}: дял на {party["party_name"]} от гласовете за партии.'
    elif m == 'nedeystvitelni':
        lede = f'{election["title_bg"]}: недействителните бюлетини в страната са {percent(invalid_of(total))}.'
    if abroad and abroad['voted'] is not None:
        lede += f' Чужбина не е на картата: там са гласували {number(abroad["voted"])}.'
    query = dict(e=code, m=m, l=l, **({'p': party['party_id']} if party else {}))
    base.update(e=code, p=party['party_id'] if party else None, items=items, title=title, lede=lede,
                parties=[[x['party_id'], x['party_name']] for x in parties] if m == 'dyal' else [],
                source=election['results_url'], csv='/karta.csv?' + urlencode(query))
    return base


@app.get('/karta', response_class=HTMLResponse)
def karta(request: Request, e: str | None = None, m: str = 'aktivnost', l: str = 'obshtini', p: int | None = None,
          c=Depends(snap)):
    return render(request, c, 'karta.html', 'Карта', d=mapdata(c, e, m, l, p))


@app.get('/api/karta.json')
def karta_json(e: str | None = None, m: str = 'aktivnost', l: str = 'obshtini', p: int | None = None, c=Depends(snap)):
    return mapdata(c, e, m, l, p)


@app.get('/karta.csv')
def karta_csv(e: str | None = None, m: str = 'aktivnost', l: str = 'obshtini', p: int | None = None, c=Depends(snap)):
    d = mapdata(c, e, m, l, p)
    return csv_response('izbori-karta', [[d['single'], f'{d["title"]}, %', 'Избор', 'Източник']]
                        + plain([[r['name'], r['v'], d['e'], d['source']] for r in d['items']]))


# ---------------------------------------------------------------- results

@app.get('/rezultati', response_class=HTMLResponse)
def results(request: Request, e: str | None = None, o: str | None = None, obsht: str | None = None, c=Depends(snap)):
    election, everything = chosen_election(c, e)
    s = scope(c, election, o, obsht)
    context = dict(e=election, elections=everything, s=s, oblasts=queries.oblasts(c)[0], municipalities=[], total=None,
                   table=[], unit=None, places=[], sections=[], source=SOURCE)
    if election:
        code = election['election_code']
        level = s['level']
        total = queries.turnout(c, code, level, s['code']).get(s['code'])
        unit, places = breakdown(c, election, s)
        listed = []
        if level in ('municipality', 'abroad'):
            names = {p['party_id']: p['party_name'] for p in queries.parties(c, code)}
            found = queries.sections(c, code, municipality_code=s['code'] or None, abroad=level == 'abroad')
            for x in found:
                leader = max(x['votes'].items(), key=lambda kv: (kv[1][0], -int(kv[0])), default=None)
                listed.append(dict(x, turnout=turnout_of(x),
                                   leader=names[int(leader[0])] if leader and leader[1][0] else None,
                                   leader_share=share(leader[1][0], x['valid_votes']) if leader else None))
        context.update(total=total, table=party_table(queries.result(c, code, level, s['code'])), unit=unit,
                       places=places, sections=listed, source=election['results_url'],
                       municipalities=queries.municipalities(c, s['o']) if s['o'] not in (None, 'abroad') else [],
                       query=urlencode({k: v for k, v in [('e', code), ('o', s['o']),
                                                          ('obsht', s['code'] if level == 'municipality' else None)] if v}))
    return render(request, c, 'rezultati.html', 'Резултати', **context)


@app.get('/rezultati.csv')
def results_csv(e: str | None = None, o: str | None = None, obsht: str | None = None, c=Depends(snap)):
    election, _ = chosen_election(c, e)
    if not election:
        raise HTTPException(404, 'Още няма прочетени избори')
    s = scope(c, election, o, obsht)
    rows = party_table(queries.result(c, election['election_code'], s['level'], s['code']))
    return csv_response('izbori-rezultati', [['Избор', 'Място', 'Партия или коалиция', 'Гласове', 'Хартия', 'Машини', 'Дял, %']]
                        + plain([[election['title_bg'], s['name'], r['party_name'], r['votes'], r['paper'], r['machine'],
                                  r['share']] for r in rows]))


@app.get('/mesta.csv')
def places_csv(e: str | None = None, o: str | None = None, obsht: str | None = None, c=Depends(snap)):
    election, _ = chosen_election(c, e)
    if not election:
        raise HTTPException(404, 'Още няма прочетени избори')
    s = scope(c, election, o, obsht)
    unit, rows = breakdown(c, election, s)
    return csv_response('izbori-mesta', [['Избор', unit, 'Секции', 'По списък', 'Гласували', 'Активност, %',
                                          'Гласове за партии', 'Първа', 'Дял, %', 'Втора', 'Дял, %']]
                        + plain([[election['title_bg'], r['name'], r['sections'], r['voters'], r['voted'], r['turnout'],
                                  r['valid']] + [x for pair in (r['leaders'] + [(None, None)] * 2)[:2] for x in pair]
                                 for r in rows]))


@app.get('/sektsii.csv')
def sections_csv(e: str | None = None, obsht: str | None = None, c=Depends(snap)):
    """Every section of an election, or of one municipality, one row per section and party."""
    election, _ = chosen_election(c, e)
    if not election:
        raise HTTPException(404, 'Още няма прочетени избори')
    if obsht:
        chosen_place(c, None, obsht)
    code = election['election_code']
    names = {p['party_id']: p['party_name'] for p in queries.parties(c, code)}
    out = [['Избор', 'Секция', 'ЕКАТТЕ', 'Място', 'По списък', 'Дописани', 'Гласували', 'Недействителни',
            'Не подкрепям никого', 'Партия или коалиция', 'Гласове', 'Хартия', 'Машини']]
    for x in queries.sections(c, code, municipality_code=obsht):
        head = [election['title_bg'], x['section_id'], x['ekatte'], x['place'], x['voters_list'], x['added'], x['voted'],
                x['invalid'], x['none_support']]
        for party, v in sorted(x['votes'].items(), key=lambda kv: int(kv[0])):
            out.append(head + [names[int(party)], *v])
    return csv_response('izbori-sektsii', [out[0]] + plain(out[1:]))


# ---------------------------------------------------------------- one section, one settlement

@app.get('/sektsia', response_class=HTMLResponse)
def section_page(request: Request, e: str, id: str, c=Depends(snap)):
    election, everything = chosen_election(c, e)
    row = queries.section(c, election['election_code'], id)
    if not row:
        raise HTTPException(404, 'Няма такава секция')
    names = {p['party_id']: p['party_name'] for p in queries.parties(c, election['election_code'])}
    votes = [dict(party_name=names[int(p)], votes=v[0], paper=v[1], machine=v[2]) for p, v in row['votes'].items()]
    votes.sort(key=lambda r: (-r['votes'], r['party_name']))
    history = queries.section_history(c, id, row['source_ekatte'])
    return render(request, c, 'sektsia.html', 'Резултати', e=election, s=row, table=party_table(votes),
                  place=queries.settlement(c, row['ekatte']) if row['ekatte'] else None,
                  history=[dict(h, turnout=turnout_of(h)) for h in history],
                  signals=queries.section_signals(c, election['election_code'], id), source=election['results_url'])


@app.get('/myasto', response_class=HTMLResponse)
def settlement_page(request: Request, ekatte: str, c=Depends(snap)):
    place = queries.settlement(c, ekatte)
    if not place:
        raise HTTPException(404, 'Няма такова населено място')
    leaders = queries.settlement_leaders(c, ekatte)
    history = [dict(h, turnout=turnout_of(h),
                    leaders=[(name, share(v, h['valid_votes'])) for name, v in leaders.get(h['election_code'], [])[:3] if v])
               for h in queries.settlement_history(c, ekatte)]
    latest = history[0]['election_code'] if history else None
    return render(request, c, 'myasto.html', 'Резултати', place=place, history=history, latest=latest,
                  sections=queries.sections(c, latest, ekatte=ekatte) if latest else [], source=SOURCE)


@app.get('/sektsia.csv')
def section_csv(e: str, id: str, c=Depends(snap)):
    election, _ = chosen_election(c, e)
    row = queries.section(c, election['election_code'], id)
    if not row:
        raise HTTPException(404, 'Няма такава секция')
    names = {p['party_id']: p['party_name'] for p in queries.parties(c, election['election_code'])}
    return csv_response('izbori-sektsia', [['Избор', 'Секция', 'Партия или коалиция', 'Гласове', 'Хартия', 'Машини']]
                        + plain([[election['title_bg'], id, names[int(p)], *v]
                                 for p, v in sorted(row['votes'].items(), key=lambda kv: -kv[1][0])]))


@app.get('/myasto.csv')
def settlement_csv(ekatte: str, c=Depends(snap)):
    place = queries.settlement(c, ekatte)
    if not place:
        raise HTTPException(404, 'Няма такова населено място')
    leaders = queries.settlement_leaders(c, ekatte)
    out = [['Дата', 'Избор', 'Населено място', 'Секции', 'По списък', 'Дописани', 'Гласували', 'Активност, %',
            'Партия или коалиция', 'Гласове']]
    for h in queries.settlement_history(c, ekatte):
        head = [h['held_on'].isoformat(), h['title_bg'], place['name_bg'], h['sections'], h['voters_list'], h['added'],
                h['voted'], turnout_of(h)]
        out += plain([head + [name, votes] for name, votes in leaders.get(h['election_code'], []) if votes])
    return csv_response('izbori-myasto', out)


# ---------------------------------------------------------------- signals

@app.get('/signali', response_class=HTMLResponse)
def signals_page(request: Request, e: str | None = None, k: str | None = None, o: str | None = None,
                 obsht: str | None = None, c=Depends(snap)):
    election, everything = chosen_election(c, e)
    if k and k not in labels.SIGNALS:
        raise HTTPException(404, 'Няма такъв сигнал')
    oblast, place, _ = chosen_place(c, None if o == 'abroad' else o, obsht)
    o = oblast['oblast_code'] if oblast else None
    obsht = place['municipality_code'] if place else None
    rows, counts = [], {}
    if election:
        code = election['election_code']
        counts = queries.signal_counts(c, code, o, obsht)
        rows = queries.signals(c, code, k, o, obsht, LIMIT)
    total = counts.get(k, 0) if k else sum(counts.values())
    return render(request, c, 'signali.html', 'Сигнали', e=election, elections=everything, kind=k, rows=rows, counts=counts,
                  total=total, limit=LIMIT, oblasts=queries.oblasts(c)[0], o=o, obsht=obsht,
                  municipalities=queries.municipalities(c, o) if o else [],
                  query=urlencode({a: b for a, b in [('e', election and election['election_code']), ('k', k), ('o', o),
                                                     ('obsht', obsht)] if b}))


@app.get('/signali.csv')
def signals_csv(e: str | None = None, k: str | None = None, o: str | None = None, obsht: str | None = None, c=Depends(snap)):
    election, _ = chosen_election(c, e)
    if not election:
        raise HTTPException(404, 'Още няма прочетени избори')
    rows = queries.signals(c, election['election_code'], k, o, obsht)
    return csv_response('izbori-signali', [['Избор', 'Секция', 'Сигнал', 'Стойност', 'Сравнение', 'Място', 'Община']]
                        + plain([[election['title_bg'], r['section_id'], labels.SIGNALS[r['kind']][0], float(r['value']),
                                  None if r['reference'] is None else float(r['reference']), r['place'],
                                  r['municipality']] for r in rows]))


# ---------------------------------------------------------------- preferences

@app.get('/preferentsii', response_class=HTMLResponse)
def preferences_page(request: Request, e: str | None = None, mir: str | None = None, party: int | None = None,
                     c=Depends(snap)):
    election, everything = chosen_election(c, e)
    mirs, names, parties, rows = [], {}, [], []
    if election:
        code = election['election_code']
        mirs, names = queries.preference_mirs(c, code), queries.mir_names(c, code)
        if mir and mir not in mirs:
            raise HTTPException(404, 'Няма преференции за този район')
        parties = queries.parties(c, code)
        rows = queries.preferences(c, code, mir, party, LIMIT)
    return render(request, c, 'preferentsii.html', 'Преференции', e=election, elections=everything, mirs=mirs, names=names,
                  mir=mir, parties=parties, party=party, rows=rows, limit=LIMIT,
                  source=election['results_url'] if election else SOURCE,
                  query=urlencode({a: b for a, b in [('e', election and election['election_code']), ('mir', mir),
                                                     ('party', party)] if b}))


@app.get('/preferentsii.csv')
def preferences_csv(e: str | None = None, mir: str | None = None, party: int | None = None, c=Depends(snap)):
    election, _ = chosen_election(c, e)
    if not election:
        raise HTTPException(404, 'Още няма прочетени избори')
    rows = queries.preferences(c, election['election_code'], mir, party)
    return csv_response('izbori-preferentsii', [['Избор', 'МИР', 'Партия или коалиция', 'Номер', 'Кандидат', 'Преференции']]
                        + plain([[election['title_bg'], r['mir'], r['party_name'], r['candidate_no'], r['candidate_name'],
                                  r['votes']] for r in rows]))


# ---------------------------------------------------------------- charts and API

@app.get('/api/series.json')
def series(k: str, ekatte: str | None = None, c=Depends(snap)):
    """{'unit', 'series': [{'name', 'points': [[period, value]]}]}; an election without the figure has no point."""
    if k == 'turnout':
        if ekatte:
            history = queries.settlement_history(c, ekatte)
        else:
            history = queries.totals(c)
        lines = {}
        for h in sorted(history, key=lambda h: h['held_on']):
            value = turnout_of(h)
            if value is not None:
                lines.setdefault(h['kind'], []).append([h['held_on'].isoformat(), round(value, 2)])
        return {'unit': '%', 'series': [{'name': labels.KINDS[kind], 'points': points} for kind, points in lines.items()]}
    if k == 'abroad':
        return {'unit': 'души', 'series': [{'name': 'Гласували в чужбина', 'points': [
            [h['held_on'].isoformat(), h['voted']] for h in queries.totals(c, 'abroad')
            if h['voted'] is not None and h['round'] == 1]}]}
    raise HTTPException(400, 'Непозната графика')


@app.get('/api/obshtini/{ident}.json')
def municipality_api(ident: str, c=Depends(snap)):
    """The figures of one municipality for the other tools and for the public API: by the id of the municipality."""
    found = [m for m in queries.municipalities(c) if ident in (m['eik'], m['municipality_code'])]
    if not found:
        raise HTTPException(404, 'Няма такава община')
    m = found[0]
    out = []
    for e in queries.elections(c):
        if not e['read']:
            continue
        row = queries.turnout(c, e['election_code'], 'municipality', m['municipality_code']).get(m['municipality_code'])
        if not row:
            continue
        rows = party_table(queries.result(c, e['election_code'], 'municipality', m['municipality_code']))
        value = turnout_of(row)
        out.append(dict(election=e['election_code'], title=e['title_bg'], date=e['held_on'].isoformat(), kind=e['kind'],
                        round=e['round'], sections=row['sections'], voters_list=row['voters_list'], voted=row['voted'],
                        turnout_percent=None if value is None else round(value, 2), valid_votes=row['valid_votes'],
                        parties=[dict(name=r['party_name'], votes=r['votes']) for r in rows if r['votes']],
                        source=e['results_url']))
    return dict(id=m['eik'], name=m['name_bg'], elections=out)


# ---------------------------------------------------------------- sources and method

def source_rows(c):
    return [dict(r, state=labels.STATES.get(r['status'], 'не е четен')) for r in queries.elections(c)]


@app.get('/sources', response_class=HTMLResponse)
def sources_page(request: Request, c=Depends(snap)):
    rows = source_rows(c)
    return render(request, c, 'sources.html', 'Източници', rows=rows, problems=[r for r in rows if r['error']])


@app.get('/sources.json')
def sources_json(c=Depends(snap)):
    return [dict(source=r['election_code'], label=r['title_bg'], status=r['status'],
                 last_ok=r['last_read'].isoformat() if r['last_read'] and r['status'] == 'ok' else None,
                 url=r['export_url'] or r['results_url']) for r in source_rows(c)]


@app.get('/sources.csv')
def sources_csv(c=Depends(snap)):
    return csv_response('izbori-iztochnitsi', [['Избор', 'Дата', 'Страница на ЦИК', 'Архив', 'Последно четене', 'Състояние', 'Бележка']]
                        + plain([[r['title_bg'], r['held_on'].isoformat(), r['results_url'], r['export_url'],
                                  r['last_read'].isoformat() if r['last_read'] else None,
                                  r['state'] if r['is_imported'] else 'не се чете', r['note']] for r in source_rows(c)]))


@app.get('/how', response_class=HTMLResponse)
def how(request: Request, c=Depends(snap)):
    return render(request, c, 'how.html', '')
