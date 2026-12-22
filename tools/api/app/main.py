"""The public API of Прозрачност, version 1: read only, over the views of api_v1 (role api_ro).

Every answer is read in one snapshot and says which publication it is of; a cache keeps it until that number moves.
Errors are application/problem+json (RFC 9457). Only the datasets that may be handed out have views here."""
import base64
import collections
import contextlib
import csv
import datetime as dt
import io
import json
import os
import re
import time
from decimal import Decimal
from email.utils import format_datetime
from pathlib import Path

import psycopg
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from psycopg import sql
from starlette.exceptions import HTTPException

from . import feedback, registry

ROOT = Path(__file__).resolve().parent
DSN = os.environ.get('API_DSN', 'dbname=prozrachnost')
DATA = Path(os.environ.get('API_DATA', str(ROOT.parent / 'data')))
HUB_URL = os.environ.get('HUB_URL', 'https://prozrachnost.denev.work')
LICENCE = 'CC BY 4.0'
LICENCE_URL = 'https://creativecommons.org/licenses/by/4.0/deed.bg'
PAGE, PAGE_MAX = 100, 1000
# requests a minute from one address; a whole-set file is far dearer than a page
RATE, DUMP_RATE = int(os.environ.get('API_RATE', '120')), int(os.environ.get('API_DUMP_RATE', '6'))

RESOURCES = registry.load()

app = FastAPI(title='Прозрачност API', version='1.0.0', docs_url=None, redoc_url=None, openapi_url='/v1/openapi.json',
              description=f'Отворени данни на Прозрачност, само за четене. Лиценз: {LICENCE} ({LICENCE_URL}), '
                          'с посочен първоизточник.')
app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
app.include_router(feedback.router('DenislavDenev/prozrachnost', Path(os.environ.get('API_FEEDBACK', str(DATA / 'feedback'))), 'API'))
templates = Jinja2Templates(directory=ROOT / 'templates')


class Problem(Exception):
    def __init__(self, status, detail, headers=None):
        self.status, self.detail, self.headers = status, detail, headers or {}


class NotModified(Exception):
    def __init__(self, headers):
        self.headers = headers


TITLES = {400: 'Невалидна заявка', 404: 'Няма такъв ресурс', 405: 'Методът не се поддържа', 429: 'Твърде много заявки',
          500: 'Грешка на сървъра', 503: 'Услугата е временно недостъпна'}


def problem(status, detail, headers=None):
    body = {'type': 'about:blank', 'title': TITLES.get(status, 'Грешка'), 'status': status, 'detail': detail}
    return Response(json.dumps(body, ensure_ascii=False), status, headers, 'application/problem+json')


@app.exception_handler(Problem)
def on_problem(request, exc):
    return problem(exc.status, exc.detail, exc.headers)


@app.exception_handler(NotModified)
def on_not_modified(request, exc):
    return Response(status_code=304, headers=exc.headers)


@app.exception_handler(HTTPException)
def on_http(request, exc):
    return problem(exc.status_code, str(exc.detail), exc.headers)


@app.exception_handler(RequestValidationError)
def on_invalid(request, exc):
    return problem(400, '; '.join(f"{'.'.join(map(str, e['loc'][1:]))}: {e['msg']}" for e in exc.errors()))


@app.exception_handler(psycopg.OperationalError)
def on_database(request, exc):
    return problem(503, 'Базата не отговаря. Опитайте след малко.', {'Retry-After': '30'})


_hits = collections.defaultdict(collections.deque)


@app.middleware('http')
async def limit_rate(request: Request, call_next):
    path = request.url.path
    if path.startswith('/v1/'):
        dump = path.startswith('/v1/dumps/')
        now, most = time.monotonic(), DUMP_RATE if dump else RATE
        if len(_hits) > 10000:
            _hits.clear()
        q = _hits[(request.client.host if request.client else '', dump)]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= most:
            return problem(429, f'Най-много {most} заявки в минута от един адрес.', {'Retry-After': str(int(60 - (now - q[0])) + 1)})
        q.append(now)
    response = await call_next(request)
    if path.startswith('/v1/'):
        response.headers['Access-Control-Allow-Origin'] = '*'
    return response


@contextlib.contextmanager
def connect():
    with psycopg.connect(DSN) as conn:
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        conn.read_only = True
        yield conn


def versioned(conn, request=None):
    """(publication number, headers) of the snapshot; a request that already has this version gets a 304."""
    row = conn.execute('SELECT publication_id, published_at FROM api_v1.publication ORDER BY publication_id DESC LIMIT 1').fetchone()
    if not row:
        return None, {}
    headers = {'X-Publication': str(row[0]), 'ETag': f'W/"pub-{row[0]}"', 'Cache-Control': 'public, max-age=300',
               'Last-Modified': format_datetime(row[1].astimezone(dt.timezone.utc), usegmt=True)}
    if request is not None and request.headers.get('if-none-match') == headers['ETag']:
        raise NotModified(headers)
    return row[0], headers


def snapshot(request: Request):
    with connect() as conn:
        publication, headers = versioned(conn, request)
        yield conn, publication, headers


def plain(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return str(value)


def answer(body, headers):
    return Response(json.dumps(body, ensure_ascii=False, default=plain), 200, headers, 'application/json')


def rows_of(conn, query, args=()):
    cur = conn.execute(query, args)
    names = [c.name for c in cur.description]
    return [dict(zip(names, r)) for r in cur]


_columns = {}


def columns(conn, name):
    """[(column, type)] of the view. They change only with a deploy, which restarts the service."""
    if name not in _columns:
        found = conn.execute("SELECT column_name, data_type FROM information_schema.columns WHERE table_schema = 'api_v1' "
                             'AND table_name = %s ORDER BY ordinal_position', (name,)).fetchall()
        if not found:
            raise Problem(503, 'Този ресурс още не е публикуван.')
        _columns[name] = found
    return _columns[name]


def resource(name):
    if name not in RESOURCES:
        raise Problem(404, f'Няма ресурс „{name}“. Списъкът е на /v1/datasets.')
    return RESOURCES[name]


def datasets(conn, only=None):
    found = rows_of(conn, 'SELECT dataset, tool, title_bg, description_bg, source_org, source_url, licence AS source_licence, '
                          'licence_url AS source_licence_url, licence_checked_on, is_distributable, personal_data, cadence '
                          'FROM api_v1.dataset WHERE is_displayable AND (%(d)s::text IS NULL OR dataset = %(d)s) ORDER BY dataset',
                    {'d': only})
    for d in found:
        d['resources'] = [r.name for r in RESOURCES.values() if r.dataset == d['dataset'] and d['is_distributable']]
    return found


@app.get('/v1/datasets', summary='Наборите от данни, с лиценза и източника на всеки')
def all_datasets(snap=Depends(snapshot)):
    conn, publication, headers = snap
    return answer({'licence': LICENCE, 'licence_url': LICENCE_URL, 'publication': publication, 'datasets': datasets(conn)}, headers)


@app.get('/v1/datasets/{dataset}', summary='Един набор: ресурсите му, колоните и ключът им')
def one_dataset(dataset: str, snap=Depends(snapshot)):
    conn, publication, headers = snap
    found = datasets(conn, dataset)
    if not found:
        raise Problem(404, f'Няма набор „{dataset}“.')
    d = found[0]
    d['resources'] = [{'name': n, 'title': RESOURCES[n].title, 'url': f'/v1/data/{n}', 'csv': f'/v1/dumps/{n}.csv',
                       'key': list(RESOURCES[n].key), 'columns': [{'name': c, 'type': t} for c, t in columns(conn, n)]}
                      for n in d['resources']]
    return answer({'licence': LICENCE, 'licence_url': LICENCE_URL, 'publication': publication, **d}, headers)


def token(values):
    return base64.urlsafe_b64encode(json.dumps(values, default=plain).encode()).decode()


def read_token(text, n):
    try:
        values = json.loads(base64.urlsafe_b64decode(text.encode()))
    except Exception:
        values = None
    if not isinstance(values, list) or len(values) != n or not all(isinstance(v, (str, int, float, bool)) for v in values):
        raise Problem(400, 'after: невалиден указател за следваща страница.')
    return values


def query(conn, r, params):
    """The SELECT of a page: the chosen columns, the filters, after the last key of the page before."""
    have = dict(columns(conn, r.name))
    fields = [f for f in params.get('fields', '').split(',') if f] or list(have)
    unknown = [f for f in fields if f not in have]
    where, args = [], []
    for name in dict.fromkeys(params.keys()):
        if name in registry.RESERVED:
            continue
        values = params.getlist(name)
        if name in have:
            where.append(sql.SQL('{} = ANY(%s::{}[])').format(sql.Identifier(name), sql.SQL(base_type(have[name]))))
            args.append(values)
        elif name.endswith('_from') and name[:-5] in have:
            where.append(sql.SQL('{} >= %s').format(sql.Identifier(name[:-5])))
            args.append(values[-1])
        elif name.endswith('_to') and name[:-3] in have:
            where.append(sql.SQL('{} <= %s').format(sql.Identifier(name[:-3])))
            args.append(values[-1])
        else:
            unknown.append(name)
    if unknown:
        raise Problem(400, f'Непознати колони или параметри: {", ".join(unknown)}. Колоните: {", ".join(have)}.')
    order = sql.SQL(', ').join(map(sql.Identifier, r.key))
    if params.get('after'):
        where.append(sql.SQL('({}) > ({})').format(order, sql.SQL(', ').join([sql.Placeholder()] * len(r.key))))
        args += read_token(params['after'], len(r.key))
    select = list(dict.fromkeys([*fields, *r.key]))   # the key travels along for the next page
    statement = sql.SQL('SELECT {} FROM api_v1.{}{} ORDER BY {}').format(
        sql.SQL(', ').join(map(sql.Identifier, select)), sql.Identifier(r.name),
        sql.SQL(' WHERE ') + sql.SQL(' AND ').join(where) if where else sql.SQL(''), order)
    return statement, args, fields, select


def base_type(data_type):
    """The type of information_schema as it is written in a cast."""
    # 'character' alone is char(1): a cast to it would cut the value
    return {'USER-DEFINED': 'text', 'ARRAY': 'text', 'character': 'text', 'character varying': 'text'}.get(data_type, data_type)


SIGNED_NUMBER = re.compile(r'[+-]\d+([.,]\d+)?')


def cell(value):
    """A CSV cell that a spreadsheet does not read as a formula."""
    if value is None:
        return ''
    if isinstance(value, list):
        value = '; '.join(map(str, value))
    if isinstance(value, str) and value[:1] in ('=', '+', '-', '@', '\t', '\r') and not SIGNED_NUMBER.fullmatch(value):
        return "'" + value
    return value if isinstance(value, str) else plain(value)


def csv_lines(header, rows):
    out = io.StringIO(newline='')
    w = csv.writer(out)
    w.writerow(header)
    for row in rows:
        w.writerow([cell(v) for v in row])
    return out.getvalue()


def source_of(conn, r):
    d = datasets(conn, r.dataset)
    return d[0] if d else {}


def attribution(headers, source):
    """The licence and the first source of a file, in the headers: a CSV has no place of its own for them."""
    links = [f'<{LICENCE_URL}>; rel="license"']
    if source.get('source_url'):
        links.append(f'<{source["source_url"]}>; rel="via"')
    return {**headers, 'Link': ', '.join(links)}


@app.get('/v1/data/{name}', summary='Редовете на ресурс: филтри по колоните, fields, after, limit, format=csv')
def data(name: str, request: Request, limit: int = PAGE, format: str = 'json', snap=Depends(snapshot)):
    conn, publication, headers = snap
    r = resource(name)
    if not 1 <= limit <= PAGE_MAX:
        raise Problem(400, f'limit: от 1 до {PAGE_MAX}.')
    if format not in ('json', 'csv'):
        raise Problem(400, 'format: json или csv.')
    statement, args, fields, select = query(conn, r, request.query_params)
    try:
        found = conn.execute(statement + sql.SQL(' LIMIT {}').format(sql.Literal(limit + 1)), args).fetchall()
    except (psycopg.errors.DataError, psycopg.errors.ProgrammingError) as e:
        raise Problem(400, f'Невалидна стойност на филтър: {str(e).splitlines()[0]}')
    except psycopg.errors.QueryCanceled:
        raise Problem(503, 'Заявката е твърде тежка. Стеснете филтрите.', {'Retry-After': '30'})
    more, found = len(found) > limit, found[:limit]
    after = token([found[-1][select.index(k)] for k in r.key]) if more else None
    following = str(request.url.include_query_params(after=after)) if after else None
    source = source_of(conn, r)
    rows = [row[:len(fields)] for row in found]
    if format == 'csv':
        headers = attribution(headers, source)
        if following:
            headers['Link'] += f', <{following}>; rel="next"'
        return Response('\ufeff' + csv_lines(fields, rows), 200, headers, 'text/csv; charset=utf-8')
    return answer({'resource': r.name, 'dataset': r.dataset, 'licence': LICENCE, 'licence_url': LICENCE_URL,
                   'source': source.get('source_org'), 'source_url': source.get('source_url'), 'publication': publication,
                   'rows': [dict(zip(fields, row)) for row in rows], 'next': following}, headers)


@app.get('/v1/dumps/{name}.csv', summary='Целият ресурс като един CSV файл')
def dump(name: str, request: Request):
    r = resource(name)
    with connect() as conn:
        _, headers = versioned(conn, request)
        fields = [c for c, _ in columns(conn, r.name)]
        headers = attribution(headers, source_of(conn, r))

    def stream():
        with connect() as conn, conn.cursor(name='dump') as cur:
            cur.itersize = 2000
            cur.execute(sql.SQL('SELECT {} FROM api_v1.{} ORDER BY {}').format(
                sql.SQL(', ').join(map(sql.Identifier, fields)), sql.Identifier(r.name),
                sql.SQL(', ').join(map(sql.Identifier, r.key))))
            yield '\ufeff' + csv_lines(fields, [])
            while rows := cur.fetchmany(2000):
                yield csv_lines(fields, rows).split('\r\n', 1)[1]

    return StreamingResponse(stream(), media_type='text/csv; charset=utf-8',
                             headers={**headers, 'Content-Disposition': f'attachment; filename="{r.name}.csv"'})


@app.get('/v1/indicators', summary='Регистърът на показателите')
def indicators(snap=Depends(snapshot)):
    conn, publication, headers = snap
    return answer({'licence': LICENCE, 'publication': publication,
                   'indicators': rows_of(conn, 'SELECT * FROM api_v1.indicator ORDER BY indicator_code')}, headers)


@app.get('/v1/status', summary='Последното публикуване на всеки инструмент')
def status(snap=Depends(snapshot)):
    conn, publication, headers = snap
    return answer({'publication': publication, 'tools': rows_of(
        conn, 'SELECT DISTINCT ON (tool) tool, publication_id, published_at FROM api_v1.publication '
              'ORDER BY tool, publication_id DESC')}, headers)


@app.get('/healthz', include_in_schema=False)
def health():
    with connect() as conn:
        publication, _ = versioned(conn)
    return {'ok': True, 'publication': publication}


@app.get('/favicon.svg', include_in_schema=False)
def favicon():
    return Response((ROOT / 'static' / 'favicon.svg').read_text(encoding='utf-8'), media_type='image/svg+xml')


@app.get('/', response_class=HTMLResponse, include_in_schema=False)
def home(request: Request):
    with connect() as conn:
        found = datasets(conn)
        _, headers = versioned(conn)
    handed = [d for d in found if d['resources']]
    return templates.TemplateResponse(request, 'home.html', {
        'handed': handed, 'waiting': [d for d in found if not d['is_distributable'] and d['dataset'] != 'danni.catalog'],
        'resources': RESOURCES, 'licence': LICENCE, 'licence_url': LICENCE_URL, 'hub_url': HUB_URL,
        'rate': RATE, 'dump_rate': DUMP_RATE, 'page_max': PAGE_MAX,
        'feedback_button': Markup(feedback.BUTTON), 'support_link': Markup(feedback.support_link(HUB_URL))}, headers=headers)
