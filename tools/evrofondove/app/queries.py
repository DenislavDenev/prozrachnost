"""What the pages read: the serving layer only (pub_evrofondove.* and pub.*). One request is one snapshot, so every
query of a request sees the same publication. A missing amount stays None: "няма данни" is never 0."""
import contextlib

import psycopg

from ingest.config import DSN

PAGE = 100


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


def fresh(c):
    return c.execute('SELECT max(read_at) FROM pub_evrofondove.programme').fetchone()[0]


def programmes(c):
    return rows(c, 'SELECT * FROM pub_evrofondove.programme ORDER BY total_eur DESC NULLS LAST, name')


def programme(c, programme_id):
    found = rows(c, 'SELECT * FROM pub_evrofondove.programme WHERE programme_id = %s', (programme_id,))
    return found[0] if found else None


def overview(c):
    return rows(c, '''SELECT count(*) FILTER (WHERE projects > 0) AS programmes, sum(projects) AS projects,
        sum(contracts) AS contracts, sum(total_eur) AS total_eur, sum(paid_eur) AS paid_eur
        FROM pub_evrofondove.programme''')[0]


FILTERS = '''(%(programme)s::bigint IS NULL OR p.programme_id = %(programme)s)
  AND (%(status)s::text IS NULL OR p.status = %(status)s)
  AND (%(q)s::text IS NULL OR p.name ILIKE %(q)s OR p.project_id ILIKE %(q)s OR p.org_name ILIKE %(q)s OR p.eik = %(exact)s)
  AND (%(oblast)s::text IS NULL OR EXISTS (SELECT 1 FROM pub_evrofondove.project_place l WHERE l.programme_id = p.programme_id
       AND l.project_id = p.project_id AND l.oblast_code = %(oblast)s
       AND (%(municipality)s::text IS NULL OR l.municipality_code = %(municipality)s)))'''
ORDER = {'total': 'p.total_eur DESC', 'paid': 'p.paid_eur DESC NULLS LAST', 'name': 'p.name',
         'new': 'p.start_date DESC NULLS LAST'}


def filters(programme=None, status=None, oblast=None, municipality=None, q=None):
    like = '%' + q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%' if q else None
    return dict(programme=programme, status=status or None, oblast=oblast or None,
                municipality=municipality or None if oblast else None, q=like, exact=q or None)


def projects(c, args, sort='total', page=1, limit=PAGE):
    """(rows of one page, (count, total, paid) of everything the filters match)."""
    total = c.execute(f'SELECT count(*), sum(total_eur), sum(paid_eur) FROM pub_evrofondove.project p WHERE {FILTERS}',
                      args).fetchone()
    sql = f'''SELECT p.* FROM pub_evrofondove.project p WHERE {FILTERS}
        ORDER BY {ORDER[sort]}, p.project_id'''
    if limit:
        sql += f' LIMIT {int(limit)} OFFSET {int((page - 1) * limit)}'
    return rows(c, sql, args), total


def statuses(c, programme=None):
    return [s for (s,) in c.execute('''SELECT DISTINCT status FROM pub_evrofondove.project
        WHERE status IS NOT NULL AND (%(p)s::bigint IS NULL OR programme_id = %(p)s) ORDER BY 1''', dict(p=programme))]


def places(c):
    oblasts = rows(c, '''SELECT o.oblast_code, o.label_bg, o.nuts3_code, n3.parent_code AS nuts2, n2.parent_code AS nuts1
        FROM pub.oblast o JOIN pub.nuts n3 ON n3.nuts_code = o.nuts3_code
        JOIN pub.nuts n2 ON n2.nuts_code = n3.parent_code ORDER BY o.label_bg''')
    regions = dict(c.execute('SELECT nuts_code, label_bg FROM pub.nuts WHERE level IN (1, 2)'))
    municipalities = rows(c, 'SELECT municipality_code, eik, name_bg, oblast_code FROM pub.municipality ORDER BY name_bg')
    return oblasts, regions, municipalities


# the column of a place that holds its code at each level of the map
LEVEL_COLUMN = {'obshtini': 'l.municipality_code', 'oblasti': 'o.nuts3_code', 'rayoni': 'n3.parent_code',
                'makrorayoni': 'n2.parent_code'}


def projects_by_place(c, level, programme=None):
    """{code: number of projects with a place of execution there}. A project with several places counts once in each
    area, whatever the number of its places inside it."""
    column = LEVEL_COLUMN[level]
    return dict(c.execute(f'''SELECT {column}, count(DISTINCT (l.programme_id, l.project_id))::int
        FROM pub_evrofondove.project_place l JOIN pub.oblast o USING (oblast_code)
        JOIN pub.nuts n3 ON n3.nuts_code = o.nuts3_code JOIN pub.nuts n2 ON n2.nuts_code = n3.parent_code
        WHERE {column} IS NOT NULL AND (%(p)s::bigint IS NULL OR l.programme_id = %(p)s) GROUP BY 1''', dict(p=programme)))


def project(c, project_id):
    found = rows(c, 'SELECT * FROM pub_evrofondove.project WHERE project_id = %s ORDER BY programme_id', (project_id,))
    if not found:
        return None
    p = found[0]
    key = dict(p=p['programme_id'], i=project_id)
    p['partners'] = rows(c, '''SELECT * FROM pub_evrofondove.partner WHERE programme_id = %(p)s AND project_id = %(i)s
        ORDER BY n''', key)
    p['contracts'] = rows(c, '''SELECT * FROM pub_evrofondove.contract WHERE programme_id = %(p)s AND project_id = %(i)s
        ORDER BY amount_eur DESC, contract_id, occurrence''', key)
    subs = rows(c, '''SELECT s.* FROM pub_evrofondove.contract_sub s JOIN pub_evrofondove.contract t
        USING (programme_id, contract_id, occurrence) WHERE t.programme_id = %(p)s AND t.project_id = %(i)s
        ORDER BY s.n''', key)
    for t in p['contracts']:
        t['subs'] = [s for s in subs if (s['contract_id'], s['occurrence']) == (t['contract_id'], t['occurrence'])]
    return p


ROLES = {'beneficiary': ('projects', 'total_eur'), 'contractor': ('contracts', 'contract_eur'),
         'sub': ('sub_contracts', 'sub_contracts')}


def ranking(c, role, limit=200, q=None):
    count, amount = ROLES[role]
    like = f'%{q}%' if q else None
    return rows(c, f'''SELECT * FROM pub_evrofondove.org WHERE {count} IS NOT NULL
        AND (%(q)s::text IS NULL OR org_name ILIKE %(q)s OR eik = %(e)s)
        ORDER BY {amount} DESC NULLS LAST, org_name LIMIT {int(limit)}''', dict(q=like, e=q))


def org(c, eik):
    found = rows(c, 'SELECT * FROM pub_evrofondove.org WHERE eik = %s', (eik,))
    return found[0] if found else None


def org_contracts(c, eik, limit=PAGE):
    return rows(c, '''SELECT * FROM pub_evrofondove.contract WHERE eik = %s ORDER BY amount_eur DESC, contract_id LIMIT %s''',
                (eik, limit))


def org_subs(c, eik, limit=PAGE):
    return rows(c, '''SELECT s.contract_id, t.project_id, t.amount_eur, t.org_name, t.eik, t.signed_on
        FROM pub_evrofondove.contract_sub s JOIN pub_evrofondove.contract t USING (programme_id, contract_id, occurrence)
        WHERE s.eik = %s ORDER BY t.amount_eur DESC, s.contract_id LIMIT %s''', (eik, limit))


def org_pairs(c, eik, column, limit=PAGE):
    """The partners of an organisation: column is buyer_eik (its contractors) or supplier_eik (its clients)."""
    other = 'supplier_eik' if column == 'buyer_eik' else 'buyer_eik'
    return rows(c, f'''SELECT x.{other} AS eik, o.org_name, x.contracts, x.amount_eur FROM pub_evrofondove.pair x
        JOIN pub_evrofondove.org o ON o.eik = x.{other} WHERE x.{column} = %s ORDER BY x.amount_eur DESC LIMIT %s''',
                (eik, limit))


def source_state(c):
    return rows(c, 'SELECT * FROM pub_evrofondove.source_state ORDER BY source')


def source_problems(c):
    return rows(c, 'SELECT * FROM pub_evrofondove.source_problem ORDER BY last_read DESC')
