"""What the pages read: the serving layer only (pub_nablyudatel.* and pub.*). One request is one snapshot, so every
query of a request sees the same publication. A missing value stays None."""
import contextlib

import psycopg

from ingest.config import DSN


@contextlib.contextmanager
def snapshot():
    with psycopg.connect(DSN) as c:
        c.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        c.read_only = True
        yield c


def version(c):
    return c.execute('SELECT publication_id, published_at FROM pub.publication ORDER BY publication_id DESC LIMIT 1').fetchone()


def rows(c, sql, params=()):
    cur = c.execute(sql, params)
    names = [d.name for d in cur.description]
    return [dict(zip(names, r)) for r in cur]


def sweep(c):
    found = rows(c, 'SELECT * FROM pub_nablyudatel.sweep')
    return found[0] if found else None


def totals(c):
    return rows(c, '''SELECT COALESCE(sum(datasets), 0)::int AS datasets, COALESCE(sum(ok), 0)::int AS ok,
        COALESCE(sum(late), 0)::int AS late, COALESCE(sum(stopped), 0)::int AS stopped, COALESCE(sum(unknown), 0)::int AS unknown,
        COALESCE(sum(gone), 0)::int AS gone, count(*) FILTER (WHERE datasets > 0)::int AS orgs FROM pub_nablyudatel.org''')[0]


def orgs(c):
    return rows(c, 'SELECT * FROM pub_nablyudatel.org ORDER BY stopped DESC, datasets DESC, name')


def org(c, org_id):
    found = rows(c, 'SELECT * FROM pub_nablyudatel.org WHERE org_id = %s', (org_id,))
    return found[0] if found else None


DATASETS = '''SELECT d.*, o.name AS org_name FROM pub_nablyudatel.dataset d JOIN pub_nablyudatel.org o USING (org_id)'''


def org_datasets(c, org_id):
    return rows(c, DATASETS + ' WHERE d.org_id = %s ORDER BY d.name, d.uri', (org_id,))


def by_status(c, status, q=''):
    """The data sets in a state; `q` narrows by a part of the name of the set or of the organisation."""
    sql, params = DATASETS + ' WHERE d.status = %s', [status]
    if q:
        sql += ' AND (strpos(lower(d.name), lower(%s)) > 0 OR strpos(lower(o.name), lower(%s)) > 0)'
        params += [q, q]
    return rows(c, sql + ' ORDER BY d.last_update DESC NULLS LAST, d.name, d.uri', params)


def used_datasets(c):
    return rows(c, DATASETS + ' WHERE d.used_by IS NOT NULL ORDER BY d.used_by, d.name')


def dataset(c, uri):
    found = rows(c, DATASETS + ' WHERE d.uri = %s', (uri,))
    return found[0] if found else None


def resources(c, uri):
    return rows(c, '''SELECT * FROM pub_nablyudatel.resource WHERE dataset_uri = %s
        ORDER BY updated_at DESC NULLS LAST, name, uri''', (uri,))


def events(c, kinds, uri=None, limit=None):
    sql = '''SELECT e.*, d.name, o.org_id, o.name AS org_name FROM pub_nablyudatel.event e
        JOIN pub_nablyudatel.dataset d ON d.uri = e.dataset_uri JOIN pub_nablyudatel.org o USING (org_id) WHERE e.kind = ANY(%s)'''
    params = [list(kinds)]
    if uri:
        sql += ' AND e.dataset_uri = %s'
        params.append(uri)
    sql += ' ORDER BY e.at DESC, e.event_id DESC'
    if limit:
        sql += ' LIMIT %s'
        params.append(limit)
    return rows(c, sql, params)


def event_days(c):
    return c.execute('''SELECT (at AT TIME ZONE 'Europe/Sofia')::date, kind, count(*) FROM pub_nablyudatel.event
        WHERE kind IN ('gone', 'rewritten', 'resource-gone') GROUP BY 1, 2 ORDER BY 1, 2''').fetchall()


def tool_sources(c):
    return rows(c, 'SELECT * FROM pub_nablyudatel.tool_source ORDER BY slug, source')
