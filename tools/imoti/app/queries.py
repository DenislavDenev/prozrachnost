"""What the pages read: the serving layer only (pub_imoti.* and pub.*). One request is one snapshot.

A month without documents at the source stays None: "няма данни" is never 0. In a month with documents a place or
a group without acts is a true zero, because an extract holds every act."""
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


def fresh(c):
    return c.execute('SELECT max(last_ok) FROM pub_imoti.source_state').fetchone()[0]


def reference(c):
    """{ЕИК: the municipality with its oblast, region and macro-region} and the names of the regions."""
    ref = {r['eik']: r for r in rows(c, '''SELECT m.eik, m.municipality_code AS code, m.name_bg AS name, m.oblast_code,
            o.label_bg AS oblast, o.nuts3_code AS nuts3, n3.parent_code AS nuts2, n2.parent_code AS nuts1
        FROM pub.municipality m JOIN pub.oblast o USING (oblast_code) JOIN pub.nuts n3 ON n3.nuts_code = o.nuts3_code
        JOIN pub.nuts n2 ON n2.nuts_code = n3.parent_code WHERE NOT m.is_gone ORDER BY m.name_bg, m.municipality_code''')}
    regions = dict(c.execute('SELECT nuts_code, label_bg FROM pub.nuts WHERE level IN (1, 2)'))
    return ref, regions


def months(c):
    """Newest first: every month of the catalogue, with or without data."""
    return rows(c, '''SELECT month, resource_uri, has_data, documents, in_month, other_month, no_date, multi_municipality,
        no_municipality, identical FROM pub_imoti.month ORDER BY month DESC''')


def counts(c, bit=None, oblast=None, code=None):
    """{(month, act type): acts}. For the country each act once; for an oblast or a municipality once per municipality."""
    if oblast or code:
        sql = '''SELECT p.month, p.act_type_id, sum(p.n) FROM pub_imoti.place_count p
            JOIN pub.municipality m USING (municipality_code)
            WHERE (%(oblast)s::text IS NULL OR m.oblast_code = %(oblast)s)
              AND (%(code)s::text IS NULL OR p.municipality_code = %(code)s)
              AND (%(bit)s::int IS NULL OR p.kinds & %(bit)s::int <> 0) GROUP BY 1, 2'''
    else:
        sql = '''SELECT p.month, p.act_type_id, sum(p.n) FROM pub_imoti.act_count p
            WHERE (%(bit)s::int IS NULL OR p.kinds & %(bit)s::int <> 0) GROUP BY 1, 2'''
    return {(m, a): int(n) for m, a, n in c.execute(sql, {'bit': bit, 'oblast': oblast, 'code': code})}


def by_municipality(c, month, acts):
    """{municipality code: acts of these types in the month}."""
    return {m: int(n) for m, n in c.execute('''SELECT municipality_code, sum(n) FROM pub_imoti.place_count
        WHERE month = %s AND act_type_id = ANY(%s) GROUP BY 1''', (month, list(acts)))}


def act_table(c, month):
    return rows(c, '''SELECT t.act_name, sum(a.n)::int AS n FROM pub_imoti.act_count a
        JOIN pub_imoti.act_type t USING (act_type_id) WHERE a.month = %s GROUP BY t.act_name ORDER BY n DESC, t.act_name''',
                (month,))


def sales(c, oblast=None, kind=None):
    """The listings the site has now."""
    return rows(c, '''SELECT s.id, s.kind, s.area_m2, s.price, s.currency, s.settlement, s.court, s.term_from, s.term_to,
            s.announce_at, s.first_seen_at, m.name_bg AS municipality, m.oblast_code
        FROM pub_imoti.forced_sale s LEFT JOIN pub.municipality m USING (municipality_code)
        WHERE s.gone_at IS NULL AND (%(oblast)s::text IS NULL OR m.oblast_code = %(oblast)s)
          AND (%(kind)s::text IS NULL OR s.kind = %(kind)s)
        ORDER BY s.term_to, s.id''', {'oblast': oblast, 'kind': kind})


def sale_kinds(c):
    return [k for (k,) in c.execute('SELECT kind FROM pub_imoti.forced_sale WHERE gone_at IS NULL GROUP BY kind ORDER BY kind')]


def source_state(c):
    return rows(c, 'SELECT source, last_read, last_ok, status, error, rows FROM pub_imoti.source_state ORDER BY source')


def source_problems(c):
    return rows(c, 'SELECT source, ref, status, error, last_read FROM pub_imoti.source_problem ORDER BY source, ref DESC')
