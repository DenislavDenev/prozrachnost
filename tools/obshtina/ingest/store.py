"""One read of one indicator: from the serving layer of its tool into obshtina_src and, in the same transaction, into
obshtina.observation with its history. The ledger, the hold and the change log are pipeline.load()."""
from decimal import Decimal

import psycopg

from . import pipeline
from .config import TOOL
from .contract import COLUMNS

# The row every read has, however many places it found. With it an indicator that has nothing yet is a successful read,
# and one that had data and returns nothing loses keys, so it is held like any other loss.
COUNT = '_count'

# A source that may lose a few rows in a normal day (a shop closes, a report is withdrawn): held only above this share.
TOLERANT = {'stores': 0.05, 'chains': 0.05, 'audits': 0.05, 'inspections': 0.05}


class NotShown(RuntimeError):
    """The dataset of the indicator has no right to be shown: it is not read."""


def displayable(conn, dataset):
    row = conn.execute('SELECT is_displayable FROM core.dataset WHERE dataset = %s', (dataset,)).fetchone()
    return bool(row and row[0])


def read(conn, ind):
    """{key: row} of one indicator from the tool that has it, in one snapshot of that database."""
    if not displayable(conn, ind['dataset']):
        raise NotShown(f'наборът {ind["dataset"]} няма право да се показва')
    with conn.transaction():
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        found = conn.execute(ind['sql']).fetchall()
    rows = {}
    for record in found:
        row = dict(zip(COLUMNS, record))
        key = f"{row['municipality_code']}/{row['bucket']}/{row['sub']}"
        if key in rows:
            raise pipeline.ShapeError(f'две стойности за един ключ: {key}')
        rows[key] = row
    rows[COUNT] = {'rows': len(found)}
    return rows


def current(conn, load_id):
    """The rows of a load back in the shape of read(), for the hold and the field by field difference."""
    with conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
        found = cur.execute(f'SELECT {", ".join(COLUMNS)} FROM obshtina_src.row WHERE load_id = %s', (load_id,)).fetchall()
    rows = {f"{r['municipality_code']}/{r['bucket']}/{r['sub']}": r for r in found}
    rows[COUNT] = {'rows': len(found)}
    return rows


def writer(ind):
    """write() for pipeline.load(): the landing rows and the observations in the transaction of the load."""
    def write(conn, load_id, rows):
        data = [r for k, r in rows.items() if k != COUNT]
        with conn.cursor().copy(f'COPY obshtina_src.row (load_id, {", ".join(COLUMNS)}) FROM STDIN') as copy:
            for r in data:
                copy.write_row((load_id, *(r[c] for c in COLUMNS)))
        build(conn, load_id, ind)
    return write


def build(conn, load_id, ind):
    """A value that did not change stays as it is; a changed or vanished one gets superseded_at and the new one is added."""
    args = dict(i=ind['code'], d=ind['dataset'], load=load_id)
    same = ' AND '.join(f'n.{c} IS NOT DISTINCT FROM o.{c}'
                        for c in ('period_start', 'period_end', 'value', 'weight', 'label', 'url', 'note'))
    conn.execute(f'''UPDATE obshtina.observation o SET superseded_at = now()
        WHERE o.indicator = %(i)s AND o.superseded_at IS NULL AND NOT EXISTS (
          SELECT FROM obshtina_src.row n WHERE n.load_id = %(load)s AND n.municipality_code = o.municipality_code
            AND n.bucket = o.bucket AND n.sub = o.sub AND {same} AND o.dataset = %(d)s)''', args)
    conn.execute(f'''INSERT INTO obshtina.observation (indicator, dataset, load_id, {", ".join(COLUMNS)})
        SELECT %(i)s, %(d)s, n.load_id, {", ".join("n." + c for c in COLUMNS)} FROM obshtina_src.row n
        WHERE n.load_id = %(load)s AND NOT EXISTS (
          SELECT FROM obshtina.observation o WHERE o.indicator = %(i)s AND o.superseded_at IS NULL
            AND o.municipality_code = n.municipality_code AND o.bucket = n.bucket AND o.sub = n.sub)''', args)


def refresh(conn, r, indicators):
    """Read every indicator. One that fails is recorded and the others go on; what was stored stays."""
    problems = []
    for ind in indicators:
        try:
            rows = read(conn, ind)
        except (NotShown, pipeline.ShapeError, psycopg.Error) as e:
            reason = str(e).splitlines()[0]
            pipeline.reject(conn, r, ind['code'], 'all', reason)
            problems.append(f'{ind["code"]}: {reason}')
            continue
        hold_when = pipeline.missing_over(TOLERANT[ind['code']]) if ind['code'] in TOLERANT else None
        done = pipeline.load(conn, r, ind['code'], 'all', rows, writer(ind), current=current, hold_when=hold_when)
        r.count(f'rows_{ind["code"]}', rows[COUNT]['rows'])
        if done.status == 'held':
            r.count('held_indicators')
    return problems


def register(conn, indicators):
    """Every indicator is a source of this tool in ops.source: its freshness, its holds and its state on the pages."""
    with conn.transaction():
        for ind in indicators:
            conn.execute('''INSERT INTO ops.source (tool, source, title_bg, url, channel, dataset, cadence, stale_after, landing,
                  hold_alert_after)
                VALUES (%s,%s,%s,NULL,'derived',%s,'всеки ден','36 hours','versions','36 hours')
                ON CONFLICT (tool, source) DO UPDATE SET title_bg=EXCLUDED.title_bg, dataset=EXCLUDED.dataset,
                  stale_after=EXCLUDED.stale_after, hold_alert_after=EXCLUDED.hold_alert_after''',
                         (TOOL, ind['code'], ind['title'], ind['dataset']))
