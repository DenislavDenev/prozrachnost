"""The steps of Администрация и ЗДОИ: python -m ingest.run --step <step>

    migrate     the tables and the registers (the foundation of danni must be there)
    foi-rss     the newest and changed applications from the feed
    foi-stats   the counters and the two statistics of the platform
    foi-list    the list of all applications: id, institution, day filed, status
    foi-detail  application pages, a part each time: never read first, then changed, open and old ones.
                --limit and --minutes bound a run; an interrupted run goes on where it stopped
    iisda       the register: every category and the staff of every structure
    ombudsman   the complaints register: the months never read and the last twelve; --limit bounds the months
    check       every quality rule
    freshness   the list of problems, empty when all is well

A page of an application carries the text of the request. Only the fields named in ingest/pitay.py are taken from it,
and only those are kept as the raw answer.

Ingest and serving are apart. The steps above fill administracia_src and administracia; the pages read
pub_administracia, which changes only by a publication at the end of a step whose rules all hold."""
import argparse
import datetime as dt
import json
import time

from . import http, iisda, ombudsman, pipeline, pitay, store
from .config import DSN, IISDA, PITAY, RAW, ROOT, TOOL
from .pipeline import ShapeError

LIMIT = 3600                # application pages in one run: about a seventh of them all
MINUTES = 80
GIVE_UP = 5                 # unanswered requests in a row: the source is down
RECENT = 12                 # months of the complaints register read again each run
STATISTICS = '?from=01.01.2000&to=31.12.2030&search=1'


def today():
    return dt.datetime.now(dt.timezone.utc).date()


def keep(conn, r, source, ref, extracted, name):
    """The extract of an answer is its raw file: the page itself is never written anywhere."""
    return pipeline.save_raw(conn, r, source, ref, pitay.raw(extracted), RAW / source, name=name,
                             media_type='application/json')


# ---------------------------------------------------------------- one application

def tried(conn, app_id, outcome, now):
    conn.execute('''INSERT INTO administracia_src.crawl (app_id, tried_at, outcome, missing_since)
        VALUES (%s, %s, %s, %s) ON CONFLICT (app_id) DO UPDATE SET tried_at = EXCLUDED.tried_at, outcome = EXCLUDED.outcome,
          missing_since = CASE WHEN EXCLUDED.outcome = 'missing'
                               THEN COALESCE(administracia_src.crawl.missing_since, EXCLUDED.missing_since) END''',
                 (app_id, now, outcome, now if outcome == 'missing' else None))


def missing(conn, r, app_id, now):
    """404 is "no such application". One already stored is marked gone only when a second read at least a day later
    says the same; nothing is deleted."""
    tried(conn, app_id, 'missing', now)
    since = conn.execute('SELECT missing_since FROM administracia_src.crawl WHERE app_id = %s', (app_id,)).fetchone()[0]
    r.count('missing')
    if now - since >= pipeline.HOLD:
        for table in ('administracia.application', 'administracia.listed'):
            n = conn.execute(f'UPDATE {table} SET gone_at = %s WHERE app_id = %s AND superseded_at IS NULL AND gone_at IS NULL',
                             (now, app_id)).rowcount
            if n:
                pipeline.log_change(conn, r, 'foi-detail', str(app_id), None, None, None, 'gone', now)


def read_app(conn, r, get, app_id, now=None):
    """Read one application page. Returns 'ok', 'missing' or 'invalid'; a source that does not answer raises."""
    now = now or pipeline.utcnow()
    ref = str(app_id)
    try:
        page = get(f'{PITAY}/application/{app_id}/view')
    except http.Missing:
        missing(conn, r, app_id, now)
        return 'missing'
    try:
        extracted = pitay.extract_application(page)
        row = pitay.parse_application(extracted)
    except ShapeError as e:
        pipeline.reject(conn, r, 'foi-detail', ref, e, now=now)
        tried(conn, app_id, 'invalid', now)
        return 'invalid'
    file = keep(conn, r, 'foi-detail', ref, extracted, f'{app_id}.json')
    pipeline.load(conn, r, 'foi-detail', ref, {ref: row}, store.write_application(now), raw_file_id=file.raw_file_id,
                  current=store.read_application, now=now, hold_when=lambda old, new: 0)
    conn.execute('UPDATE administracia.application SET gone_at = NULL WHERE app_id = %s AND superseded_at IS NULL', (app_id,))
    tried(conn, app_id, 'ok', now)
    return 'ok'


def read_many(conn, r, get, ids, minutes=MINUTES, clock=time.monotonic):
    deadline = clock() + minutes * 60
    problems, invalid, silent = [], [], 0
    for app_id in ids:
        if clock() > deadline:
            break
        try:
            outcome = read_app(conn, r, get, app_id)
        except http.Refused as e:
            problems.append(f'платформата отказва достъп: {e}')
            break
        except http.Unreachable as e:
            silent += 1
            r.count('unreachable')
            if silent >= GIVE_UP:
                problems.append(f'платформата не отговаря, обхождането е спряно: {e}')
                break
            continue
        silent = 0
        r.count(f'pages_{outcome}')
        if outcome == 'invalid':
            invalid.append(app_id)
            if len(invalid) >= 30:
                problems.append('над 30 страници с непознат вид, обхождането е спряно')
                break
    if invalid:
        problems.append(f'{len(invalid)} страници с непознат вид, първите: {", ".join(map(str, invalid[:5]))}')
    return problems


def candidates(conn, limit, now=None):
    """Which applications to read next. Every id up to the highest one seen: never tried first (newest first), then
    those whose status the list saw change, open ones after a week, and the rest after three months. A missing id is
    asked again after a day when something is stored for it (to confirm it is gone), else after three months."""
    now = now or pipeline.utcnow()
    return [i for (i,) in conn.execute('''
        WITH top AS (SELECT greatest(COALESCE((SELECT max(app_id) FROM administracia.listed), 0),
                                     COALESCE((SELECT max(app_id) FROM administracia.application), 0),
                                     COALESCE((SELECT max(app_id) FROM administracia_src.crawl WHERE outcome = 'ok'), 0)) AS id)
        SELECT g.id FROM top CROSS JOIN LATERAL generate_series(1, top.id) g(id)
        LEFT JOIN administracia_src.crawl c ON c.app_id = g.id
        LEFT JOIN administracia.listed l ON l.app_id = g.id AND l.superseded_at IS NULL
        LEFT JOIN administracia.application a ON a.app_id = g.id AND a.superseded_at IS NULL
        WHERE c.app_id IS NULL
           OR (l.status <> a.status AND l.first_seen_at > c.tried_at)
           OR (a.status IN ('received', 'awaiting', 'processing', 'reopened') AND c.tried_at < %(now)s - interval '7 days')
           OR (c.outcome = 'missing' AND (l.app_id IS NOT NULL OR a.app_id IS NOT NULL) AND a.gone_at IS NULL
               AND c.tried_at < %(now)s - interval '1 day')
           OR (c.outcome = 'invalid' AND c.tried_at < %(now)s - interval '7 days')
           OR c.tried_at < %(now)s - interval '90 days'
        ORDER BY (c.app_id IS NOT NULL), c.tried_at, g.id DESC
        LIMIT %(limit)s''', {'now': now, 'limit': limit})]


def read_detail(conn, r, get=http.fetch, limit=LIMIT, minutes=MINUTES):
    ids = candidates(conn, limit)
    if not ids:
        if not conn.execute('SELECT 1 FROM administracia.listed LIMIT 1').fetchone():
            return ['няма списък на заявленията: първо стъпка foi-list']
        r.stats['nothing_due'] = True
        return []
    problems = read_many(conn, r, get, ids, minutes)
    r.stats['never_read'] = conn.execute('''SELECT count(*) FROM administracia.listed l WHERE l.superseded_at IS NULL
        AND NOT EXISTS (SELECT 1 FROM administracia_src.crawl c WHERE c.app_id = l.app_id)''').fetchone()[0]
    return problems


def read_feed(conn, r, get=http.fetch):
    try:
        extracted = pitay.extract_feed(get(f'{PITAY}/applications.rss'))
    except (ShapeError, http.Missing, http.Refused, http.Unreachable) as e:
        pipeline.reject(conn, r, 'foi-rss', 'feed', e)
        return [f'RSS: {e}']
    file = keep(conn, r, 'foi-rss', 'feed', extracted, 'feed.json')
    pipeline.load(conn, r, 'foi-rss', 'feed', {str(i): 1 for i in extracted['ids']}, lambda *a: None,
                  raw_file_id=file.raw_file_id)
    return read_many(conn, r, get, extracted['ids'])


# ---------------------------------------------------------------- the list

def read_list(conn, r, get=http.fetch, now=None):
    """Every page of the list, oldest first so that new applications join at the end while it is read. All pages
    together are one read; it is stored only when it covers the platform's own count."""
    now = now or pipeline.utcnow()
    pages, items, total, legend = 0, {}, 0, {}
    try:
        while True:
            page = pitay.extract_list(get(f'{PITAY}/application?sort=apply_date&ord=asc&page={pages + 1}'))
            pages += 1
            if pages == 1:
                total, legend = page['total'], page['legend']
            total_now = page['total']
            for row in page['items']:
                items[row[0]] = row
            if len(page['items']) < 20:
                break
            if pages > total_now // 20 + 5:
                raise ShapeError('Списъкът няма край')
        if len(items) < total * 0.998:
            raise ShapeError(f'Прочетени са {len(items)} заявления, а платформата брои {total}')
    except (ShapeError, http.Missing, http.Refused, http.Unreachable) as e:
        pipeline.reject(conn, r, 'foi-list', 'all', e, now=now)
        return [f'списък на заявленията: {e}']
    extracted = {'total': total, 'legend': legend, 'items': [items[k] for k in sorted(items)]}
    r.stats.update(list_pages=pages, listed=len(items), counted=total, legend=sum(legend.values()))
    try:
        rows = {str(k): v for k, v in pitay.parse_list(extracted).items()}
    except ShapeError as e:
        pipeline.reject(conn, r, 'foi-list', 'all', e, now=now)
        return [f'списък на заявленията: {e}']
    file = keep(conn, r, 'foi-list', 'all', extracted, 'list.json')
    loaded = pipeline.load(conn, r, 'foi-list', 'all', rows, store.write_list(now), raw_file_id=file.raw_file_id,
                           current=store.read_list, now=now, hold_when=pipeline.missing_over(0.01))
    return [] if loaded.status != 'held' else ['списъкът е задържан: липсват заявления спрямо предишното четене']


# ---------------------------------------------------------------- counters and statistics

def read_stats(conn, r, get=http.fetch, now=None):
    now = now or pipeline.utcnow()
    try:
        home = pitay.parse_home(get(f'{PITAY}/'))
        by_kind = pitay.extract_stats(get(f'{PITAY}/statistic/1/view{STATISTICS}'))
        by_institution = pitay.extract_stats(get(f'{PITAY}/statistic/2/view{STATISTICS}'))
        counts = pitay.parse_stats(by_kind, True)
        pitay.check_stats(counts, pitay.parse_stats(by_institution, False))
    except (ShapeError, http.Missing, http.Refused, http.Unreachable) as e:
        pipeline.reject(conn, r, 'foi-stats', 'all', e, now=now)
        return [f'статистика на платформата: {e}']
    file = keep(conn, r, 'foi-stats', 'home', home, 'home.json')
    pipeline.load(conn, r, 'foi-stats', 'home', home, store.write_counter(now), raw_file_id=file.raw_file_id,
                  now=now, hold=dt.timedelta(0), hold_when=None)
    file = keep(conn, r, 'foi-stats', 'all', by_kind, 'statistics.json')
    rows = {f'{i}|{k}|{s}': n for (i, k, s), n in counts.items() if n}
    loaded = pipeline.load(conn, r, 'foi-stats', 'all', rows, store.write_stats(now), raw_file_id=file.raw_file_id,
                           current=store.read_stats, now=now, hold_when=store.missing_institutions)
    r.stats.update(counted=home['filed'], in_statistics=sum(rows.values()))
    return [] if loaded.status != 'held' else ['статистиката е задържана: липсват институции спрямо предишното четене']


# ---------------------------------------------------------------- the register

def category_items(get, category):
    """Every [name, path] of a category, in as many pages as the register's own count needs."""
    if category == iisda.SINGLE:
        path = f'/ras/adm_structures/{category}'
        iisda_id, name = iisda.chart_root(get(IISDA + path))
        return [[name, f'{path}/{iisda_id}']]
    total, items = iisda.parse_category(get(f'{IISDA}/ras/adm_structures/{category}'))
    page = 1
    while len(items) < total:
        items += iisda.parse_page(get(IISDA + iisda.page_path(category, page, total)))
        page += 1
    if len(items) != total or len({(n, p) for n, p in items}) != total:
        raise ShapeError(f'регистърът брои {total} структури, а списъкът дава {len(items)}')
    return items


def category_rows(get, category):
    rows = {}
    for name, path in category_items(get, category):
        iisda_id = int(path.rsplit('/', 1)[1]) if path else None
        row = {c: None for c in store.STRUCTURE}
        row.update(name=name, iisda_id=iisda_id)
        if path and category not in iisda.NO_STAFF:
            chart = f'/ras/adm_structures/{category}' if category == iisda.SINGLE else path
            info = iisda.parse_info(get(IISDA + iisda.info_path(chart, iisda_id)))
            row.update({c: info[c] for c in store.STRUCTURE if c in info and c != 'name'})
        key = str(iisda_id) if iisda_id is not None else name
        if key in rows:
            raise ShapeError('два реда с един и същ номер в категорията')
        rows[key] = row
    return rows


def read_iisda(conn, r, get=http.fetch, now=None, categories=None):
    problems = []
    for category in categories or iisda.CATEGORIES:
        at = now or pipeline.utcnow()
        try:
            rows = category_rows(get, category)
        except (ShapeError, http.Missing, http.Unreachable) as e:
            pipeline.reject(conn, r, 'iisda', category, e, now=at)
            problems.append(f'ИИСДА, {iisda.CATEGORIES[category]}: {e}')
            continue
        except http.Refused as e:
            pipeline.reject(conn, r, 'iisda', category, e, now=at)
            return problems + [f'ИИСДА отказва достъп: {e}']
        file = keep(conn, r, 'iisda', category, rows, f'{category}.json')
        loaded = pipeline.load(conn, r, 'iisda', category, rows, store.write_category(category, at),
                               raw_file_id=file.raw_file_id, current=store.read_category, now=at,
                               hold_when=pipeline.missing_over(0.1))
        r.count('structures', len(rows))
        if loaded.status == 'held':
            problems.append(f'ИИСДА, {iisda.CATEGORIES[category]}: задържано, липсват структури')
    return problems


# ---------------------------------------------------------------- the Ombudsman

def months_to_read(conn, day):
    every = list(ombudsman.months(ombudsman.FROM, day))
    known = {m for (m,) in conn.execute('SELECT month FROM administracia_src.ombudsman_month')}
    recent = [m for m in every[-RECENT:] if m in known]
    return recent[::-1] + [m for m in every if m not in known][::-1]


def read_ombudsman(conn, r, get=http.fetch, limit=None, day=None):
    day = day or today()
    problems, failed = [], 0
    for month in months_to_read(conn, day)[:limit]:
        ref, now = month.strftime('%Y-%m'), pipeline.utcnow()
        end = min((month.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1), day)
        try:
            found = ombudsman.search(get, month, end, problems)
        except (ShapeError, http.Missing, http.Refused, http.Unreachable) as e:
            pipeline.reject(conn, r, 'ombudsman', ref, e, now=now)
            problems.append(f'Омбудсман {ref}: {e}')
            failed += 1
            if failed >= 3 or isinstance(e, http.Refused):
                problems.append('Омбудсман: спряно след поредни грешки')
                break
            continue
        failed = 0
        rows = ombudsman.month_rows(found)
        had = conn.execute('SELECT rows FROM administracia_src.ombudsman_month WHERE month = %s', (month,)).fetchone()
        if not rows:
            if had and had[0]:
                problems.append(f'Омбудсман {ref}: регистърът не връща нищо за месец с {had[0]} реда')
                continue
        else:
            file = keep(conn, r, 'ombudsman', ref, found, f'{ref}.json')
            loaded = pipeline.load(conn, r, 'ombudsman', ref, rows, store.write_month(month, now),
                                   raw_file_id=file.raw_file_id, current=store.read_month, now=now,
                                   hold_when=pipeline.missing_over(0.05))
            if loaded.status == 'held':
                problems.append(f'Омбудсман {ref}: задържано, липсват редове')
                continue
        conn.execute('''INSERT INTO administracia_src.ombudsman_month (month, read_at, rows) VALUES (%s,%s,%s)
            ON CONFLICT (month) DO UPDATE SET read_at = EXCLUDED.read_at, rows = EXCLUDED.rows''', (month, now, len(rows)))
        r.count('months')
        r.count('complaints', len(rows))
    return problems


STEPS = {'foi-rss': read_feed, 'foi-stats': read_stats, 'foi-list': read_list, 'foi-detail': read_detail,
         'iisda': read_iisda, 'ombudsman': read_ombudsman}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--step', choices=['migrate', 'check', 'freshness', *STEPS], required=True)
    p.add_argument('--limit', type=int, help='foi-detail: pages; ombudsman: months')
    p.add_argument('--minutes', type=int, default=MINUTES, help='foi-detail: the longest a run takes')
    a = p.parse_args(argv)
    with pipeline.connect(DSN) as conn:
        if a.step == 'migrate':
            pipeline.require_core(conn, '0008')
            result = {'migrations': pipeline.migrate(conn, TOOL, ROOT)}
        elif a.step == 'freshness':
            result = {'problems': pipeline.freshness(conn, TOOL)}
        else:
            try:
                with pipeline.run(conn, TOOL, a.step, params={'limit': a.limit}, sha=pipeline.code_sha(ROOT)) as r:
                    problems = []
                    if a.step == 'foi-detail':
                        problems = read_detail(conn, r, limit=a.limit or LIMIT, minutes=a.minutes)
                    elif a.step == 'ombudsman':
                        problems = read_ombudsman(conn, r, limit=a.limit)
                    elif a.step != 'check':
                        problems = STEPS[a.step](conn, r)
                    failed = pipeline.run_checks(conn, r)
                    # The serving layer follows only when every rule holds. A read that was refused is not a
                    # reason to hold the rest: what is stored is still sound.
                    problems += failed or pipeline.publish(conn, r, ROOT).problems
                    result = {'step': a.step, 'stats': r.stats, 'problems': problems}
            except pipeline.Busy as e:
                result = {'step': a.step, 'status': 'skipped', 'note': str(e)}
            except (ShapeError, pipeline.CorruptRaw) as e:
                result = {'step': a.step, 'problems': [str(e)]}
    return pipeline.report(result)


if __name__ == '__main__':
    raise SystemExit(main())
