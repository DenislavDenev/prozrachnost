"""The steps of Декларации: python -m ingest.run --step <step>

    migrate    the tables and the registers (the foundation of danni must be there)
    index      <year>/list.xml of every year (or --year); newest first
    fetch      the declarations of --year that are not read yet; --hours stops after that long, --limit after that
               many, --retry reads the refused ones again
    update     index, then fetch of every year, newest first: the weekly run (--hours bounds it)
    reparse    the stored XML of --year through the parser again, without a request
    check      every quality rule
    freshness  the list of problems, empty when all is well

Ingest and serving are apart. The steps above fill deklaracii_src and deklaracii; the pages read pub_deklaracii, which
changes only by a publication at the end of a step whose rules all hold (db/publish/*.sql).
"""
import argparse
import ssl
import time

from . import declaration, http, index, pipeline, store
from .config import BASE, DSN, RAW, ROOT, TOOL, YEARS
from .pipeline import ShapeError

SHOWN = 20   # problems with files listed in one report; the rest are counted


def read_lists(conn, r, get, years=YEARS):
    problems = []
    for year in sorted(years, reverse=True):
        url, file, now = f'{BASE}{year}/list.xml', None, pipeline.utcnow()
        try:
            raw = get(url)
            file = pipeline.save_raw(conn, r, 'list', str(year), raw, RAW, name=f'list-{year}.xml', media_type='text/xml')
            rows = index.parse(raw)
        except (http.Refused, ShapeError) as e:
            pipeline.reject(conn, r, 'list', str(year), e, file.raw_file_id if file else None)
            problems.append(f'списък {year}: {e}')
            continue
        # a few lines may leave a list between two weeks; more than that waits for a second read
        pipeline.load(conn, r, 'list', str(year), rows, store.write_list(year, now), raw_file_id=file.raw_file_id,
                      current=store.read_list, now=now, hold_when=pipeline.missing_over(0.005))
    return problems


def wanted(conn, year, retry=False):
    """The files the list of the year names that are not read yet."""
    return [f for (f,) in conn.execute('''SELECT DISTINCT e.xml_file FROM deklaracii.entry e
        WHERE e.year = %(year)s AND e.gone_at IS NULL AND e.xml_file IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM deklaracii.declaration d
                          WHERE d.year = e.year AND d.xml_file = e.xml_file AND d.superseded_at IS NULL)
          AND (%(retry)s OR NOT EXISTS (SELECT 1 FROM ops.load l WHERE l.tool = %(tool)s AND l.source = 'decl'
                          AND l.ref = e.year::text || '/' || e.xml_file AND l.status = 'rejected'))
        ORDER BY 1''', dict(year=year, retry=retry, tool=TOOL))]


def take(conn, r, year, name, raw, raw_file_id, municipalities):
    """One declaration into the database; None, or why it was refused."""
    ref = f'{year}/{name}'
    now = pipeline.utcnow()
    try:
        rows = declaration.parse(raw, municipalities)
    except ShapeError as e:
        pipeline.reject(conn, r, 'decl', ref, e, raw_file_id, now=now)
        return f'{ref}: {e}'
    pipeline.load(conn, r, 'decl', ref, rows, store.write_declaration(year, name, now), raw_file_id=raw_file_id,
                  current=store.read_declaration, now=now, hold_when=pipeline.missing_over(0.5))
    return None


def fetch(conn, r, get, year, limit=None, until=None, retry=False):
    problems, municipalities = [], store.municipalities(conn)
    files = wanted(conn, year, retry)
    r.stats['waiting'] = r.stats.get('waiting', 0) + len(files)
    for n, name in enumerate(files):
        if (limit is not None and n >= limit) or (until is not None and time.monotonic() > until):
            break
        ref, file = f'{year}/{name}', None
        try:
            raw = get(f'{BASE}{ref}')
        except http.Refused as e:
            pipeline.reject(conn, r, 'decl', ref, e)
            r.count('refused')
            problems.append(f'{ref}: {e}')
            continue
        except http.Unreachable as e:
            problems.append(str(e))
            break
        file = pipeline.save_raw(conn, r, 'decl', ref, raw, RAW, name=name, media_type='text/xml')
        problem = take(conn, r, year, name, raw, file.raw_file_id, municipalities)
        if problem:
            r.count('invalid')
            problems.append(problem)
    return problems


def reparse(conn, r, year):
    """The stored answers through the parser as it is now, the accepted and the refused ones."""
    municipalities, problems = store.municipalities(conn), []
    stored = conn.execute('''SELECT DISTINCT ON (ref) ref, raw_file_id FROM ops.load
        WHERE tool = %s AND source = 'decl' AND ref LIKE %s AND raw_file_id IS NOT NULL
        ORDER BY ref, loaded_at DESC, load_id DESC''', (TOOL, f'{year}/%')).fetchall()
    for ref, raw_file_id in stored:
        problem = take(conn, r, year, ref.split('/', 1)[1], pipeline.read_raw(conn, raw_file_id), raw_file_id, municipalities)
        if problem:
            problems.append(problem)
    return problems


def finish(conn, r, problems, year=None):
    """The rules, then the publication. A refused file is not a reason to hold the rest: what is stored is sound."""
    failed = pipeline.run_checks(conn, r)
    window = {'year': year} if year else None
    problems += failed or pipeline.publish(conn, r, ROOT, window=window).problems
    if len(problems) > SHOWN:
        problems = problems[:SHOWN] + [f'и още {len(problems) - SHOWN} проблема']
    return {'step': r.step, 'stats': r.stats, 'problems': problems}


def step(conn, r, a, get):
    until = time.monotonic() + a.hours * 3600 if a.hours else None
    if a.step == 'index':
        return finish(conn, r, read_lists(conn, r, get, [a.year] if a.year else YEARS))
    if a.step == 'fetch':
        return finish(conn, r, fetch(conn, r, get, a.year, a.limit, until, a.retry), a.year)
    if a.step == 'reparse':
        return finish(conn, r, reparse(conn, r, a.year), a.year)
    if a.step == 'update':
        problems = read_lists(conn, r, get)
        for year in sorted(YEARS, reverse=True):
            problems += fetch(conn, r, get, year, a.limit, until)
        return finish(conn, r, problems)
    return finish(conn, r, [])


def main(argv=None, get=None):
    p = argparse.ArgumentParser()
    p.add_argument('--step', choices=['migrate', 'index', 'fetch', 'update', 'reparse', 'check', 'freshness'], required=True)
    p.add_argument('--year', type=int, choices=YEARS)
    p.add_argument('--limit', type=int)
    p.add_argument('--hours', type=float)
    p.add_argument('--retry', action='store_true')
    a = p.parse_args(argv)
    if a.step in ('fetch', 'reparse') and not a.year:
        p.error('--year is required')
    client = None
    if get is None:
        client = http.Client()
        get = client.get
    with pipeline.connect(DSN) as conn:
        if a.step == 'migrate':
            pipeline.require_core(conn, '0008')
            result = {'migrations': pipeline.migrate(conn, TOOL, ROOT)}
        elif a.step == 'freshness':
            result = {'problems': pipeline.freshness(conn, TOOL)}
        else:
            try:
                with pipeline.run(conn, TOOL, a.step, params={'year': a.year, 'limit': a.limit, 'hours': a.hours},
                                  sha=pipeline.code_sha(ROOT)) as r:
                    result = step(conn, r, a, get)
            except pipeline.Busy as e:
                result = {'step': a.step, 'status': 'skipped', 'note': str(e)}
            except (ShapeError, pipeline.CorruptRaw, http.Unreachable, ssl.SSLError) as e:
                result = {'step': a.step, 'problems': [str(e)]}
            finally:
                if client:
                    client.close()
    return pipeline.report(result)


if __name__ == '__main__':
    raise SystemExit(main())
