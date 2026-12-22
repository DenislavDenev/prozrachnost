"""What the pages read: the serving layer only (pub_izbori.* and pub.*). One request is one snapshot, so every query of
a request sees the same publication.

A missing number stays None: "няма данни" is never 0."""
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
    return c.execute("SELECT publication_id, published_at FROM pub.publication ORDER BY publication_id DESC LIMIT 1").fetchone()


def fresh(c):
    """When the newest of the archives was read."""
    return c.execute('SELECT max(last_read) FROM pub_izbori.election').fetchone()[0]


def rows(c, sql, params=()):
    cur = c.execute(sql, params)
    names = [d.name for d in cur.description]
    return [dict(zip(names, r)) for r in cur]


def one(c, sql, params=()):
    found = rows(c, sql, params)
    return found[0] if found else None


# ---------------------------------------------------------------- places

def oblasts(c):
    """The oblasts with the codes of their region and macro-region, and the names of those."""
    obl = rows(c, '''SELECT o.oblast_code, o.label_bg, o.nuts3_code, n3.parent_code AS nuts2, n2.parent_code AS nuts1
        FROM pub.oblast o JOIN pub.nuts n3 ON n3.nuts_code = o.nuts3_code
        JOIN pub.nuts n2 ON n2.nuts_code = n3.parent_code ORDER BY o.label_bg''')
    regions = dict(c.execute('SELECT nuts_code, label_bg FROM pub.nuts WHERE level IN (1, 2)'))
    return obl, regions


def municipalities(c, oblast=None):
    return rows(c, '''SELECT municipality_code, oblast_code, name_bg, eik, drawn_as_eik FROM pub.municipality
        WHERE NOT is_gone AND (%(o)s::text IS NULL OR oblast_code = %(o)s) ORDER BY name_bg''', dict(o=oblast))


def municipality(c, code):
    return one(c, '''SELECT municipality_code, oblast_code, name_bg, eik, drawn_as_eik FROM pub.municipality
        WHERE municipality_code = %s''', (code,))


def settlement(c, ekatte):
    return one(c, '''SELECT s.ekatte, s.kind_prefix, s.name_bg, s.municipality_code, m.name_bg AS municipality,
          m.oblast_code, o.label_bg AS oblast
        FROM pub.settlement s JOIN pub.municipality m USING (municipality_code)
        JOIN pub.oblast o ON o.oblast_code = m.oblast_code WHERE s.ekatte = %s''', (ekatte,))


# ---------------------------------------------------------------- elections

def elections(c):
    """Every election of the list, newest first; `read` tells whether its figures are here."""
    return rows(c, '''SELECT e.*, EXISTS (SELECT FROM pub_izbori.turnout t WHERE t.election_code = e.election_code
          AND t.level = 'total') AS read FROM pub_izbori.election e ORDER BY e.held_on DESC, e.election_code''')


def turnout(c, election, level, place=None):
    """{place_code: row} of one level."""
    found = rows(c, '''SELECT * FROM pub_izbori.turnout WHERE election_code = %(e)s AND level = %(l)s
        AND (%(p)s::text IS NULL OR place_code = %(p)s)''', dict(e=election, l=level, p=place))
    return {r['place_code']: r for r in found}


def totals(c, level='total'):
    """The turnout row of every election read, oldest first."""
    return rows(c, '''SELECT e.election_code, e.kind, e.held_on, e.round, e.title_bg, t.* FROM pub_izbori.election e
        JOIN pub_izbori.turnout t USING (election_code) WHERE t.level = %s ORDER BY e.held_on, e.election_code''', (level,))


def parties(c, election):
    return rows(c, '''SELECT party_id, party_name, party_no, votes FROM pub_izbori.party WHERE election_code = %s
        ORDER BY party_id''', (election,))


def result(c, election, level, place=''):
    return rows(c, '''SELECT r.party_id, p.party_name, r.votes, r.paper, r.machine FROM pub_izbori.result r
        JOIN pub_izbori.party p USING (election_code, party_id)
        WHERE r.election_code = %s AND r.level = %s AND r.place_code = %s ORDER BY r.votes DESC, p.party_name''',
                (election, level, place))


def results_by_place(c, election, level, places=None):
    """{place_code: [(party_id, votes)] by votes}."""
    out = {}
    for place, party, votes in c.execute('''SELECT place_code, party_id, votes FROM pub_izbori.result
            WHERE election_code = %(e)s AND level = %(l)s AND (%(p)s::text[] IS NULL OR place_code = ANY(%(p)s))
            ORDER BY place_code, votes DESC, party_id''', dict(e=election, l=level, p=places)):
        out.setdefault(place, []).append((party, votes))
    return out


# ---------------------------------------------------------------- settlements and sections

def settlements_of(c, election, municipality_code):
    """One row per settlement of a municipality, summed from its sections."""
    return rows(c, '''SELECT s.ekatte, concat_ws(' ', t.kind_prefix, t.name_bg) AS name, count(*) AS sections,
          sum(s.voters_list) AS voters_list, sum(s.added) AS added, sum(s.voted) AS voted, sum(s.invalid) AS invalid,
          sum(s.none_support) AS none_support, sum(s.valid_votes) AS valid_votes
        FROM pub_izbori.section s JOIN pub.settlement t USING (ekatte)
        WHERE s.election_code = %s AND s.municipality_code = %s GROUP BY s.ekatte, t.kind_prefix, t.name_bg
        ORDER BY t.name_bg''', (election, municipality_code))


def sections(c, election, municipality_code=None, ekatte=None, abroad=False):
    return rows(c, '''SELECT section_id, ekatte, place, area, address, voters_list, added, voted, invalid, none_support,
          valid_votes, votes, mobile, ship, mismatch, abroad FROM pub_izbori.section
        WHERE election_code = %(e)s AND (%(m)s::text IS NULL OR municipality_code = %(m)s)
          AND (%(k)s::text IS NULL OR ekatte = %(k)s) AND (NOT %(a)s OR abroad) ORDER BY section_id''',
                dict(e=election, m=municipality_code, k=ekatte, a=abroad))


def section(c, election, section_id):
    return one(c, 'SELECT * FROM pub_izbori.section WHERE election_code = %s AND section_id = %s', (election, section_id))


def section_history(c, section_id, source_ekatte):
    """The same section number in the same settlement in the other elections. Abroad a number is not kept, so there is
    no history there."""
    if not source_ekatte:
        return []
    return rows(c, '''SELECT e.election_code, e.title_bg, e.held_on, s.voters_list, s.added, s.voted, s.valid_votes
        FROM pub_izbori.section s JOIN pub_izbori.election e USING (election_code)
        WHERE s.section_id = %s AND s.source_ekatte = %s ORDER BY e.held_on DESC, e.election_code''', (section_id, source_ekatte))


def settlement_history(c, ekatte):
    return rows(c, '''SELECT e.election_code, e.kind, e.title_bg, e.held_on, count(*) AS sections,
          sum(s.voters_list) AS voters_list, sum(s.added) AS added, sum(s.voted) AS voted, sum(s.valid_votes) AS valid_votes
        FROM pub_izbori.section s JOIN pub_izbori.election e USING (election_code)
        WHERE s.ekatte = %s GROUP BY e.election_code, e.kind, e.title_bg, e.held_on ORDER BY e.held_on DESC, e.election_code''', (ekatte,))


def settlement_leaders(c, ekatte):
    """{election: [(party name, votes)]} of one settlement, by votes."""
    out = {}
    for election, name, votes in c.execute('''SELECT s.election_code, p.party_name, sum((v.value->>0)::int) AS votes
            FROM pub_izbori.section s CROSS JOIN jsonb_each(s.votes) v
            JOIN pub_izbori.party p ON p.election_code = s.election_code AND p.party_id = v.key::int
            WHERE s.ekatte = %s GROUP BY 1, 2 ORDER BY 1, 3 DESC, 2''', (ekatte,)):
        out.setdefault(election, []).append((name, votes))
    return out


# ---------------------------------------------------------------- signals and preferences

SIGNAL_WHERE = '''FROM pub_izbori.signal g JOIN pub_izbori.section s USING (election_code, section_id)
    LEFT JOIN pub.municipality m ON m.municipality_code = s.municipality_code
    WHERE g.election_code = %(e)s AND (%(k)s::text IS NULL OR g.kind = %(k)s)
      AND (%(o)s::text IS NULL OR m.oblast_code = %(o)s) AND (%(m)s::text IS NULL OR s.municipality_code = %(m)s)'''


def signals(c, election, kind=None, oblast=None, municipality_code=None, limit=None):
    return rows(c, f'''SELECT g.section_id, g.kind, g.value, g.reference, s.place, s.ekatte, m.name_bg AS municipality,
          s.valid_votes, s.voted {SIGNAL_WHERE} ORDER BY g.kind, g.value DESC, g.section_id LIMIT %(n)s''',
                dict(e=election, k=kind, o=oblast, m=municipality_code, n=limit))


def signal_counts(c, election, oblast=None, municipality_code=None):
    return dict(c.execute(f'SELECT g.kind, count(*) {SIGNAL_WHERE} GROUP BY 1',
                          dict(e=election, k=None, o=oblast, m=municipality_code)).fetchall())


def section_signals(c, election, section_id):
    return rows(c, 'SELECT kind, value, reference FROM pub_izbori.signal WHERE election_code = %s AND section_id = %s',
                (election, section_id))


def preference_mirs(c, election):
    return [r[0] for r in c.execute('SELECT DISTINCT mir FROM pub_izbori.preference WHERE election_code = %s ORDER BY 1', (election,))]


def preferences(c, election, mir=None, party=None, limit=None):
    return rows(c, '''SELECT f.mir, f.party_id, p.party_name, f.candidate_no, f.candidate_name, f.votes
        FROM pub_izbori.preference f JOIN pub_izbori.party p USING (election_code, party_id)
        WHERE f.election_code = %(e)s AND (%(m)s::text IS NULL OR f.mir = %(m)s) AND (%(p)s::int IS NULL OR f.party_id = %(p)s)
        ORDER BY f.votes DESC, f.mir, f.party_id, f.candidate_no LIMIT %(n)s''', dict(e=election, m=mir, p=party, n=limit))


def mir_names(c, election):
    """{mir: the name of the multi-member constituency as the export writes it}."""
    return dict(c.execute('''SELECT mir, min(area) FROM pub_izbori.section WHERE election_code = %s AND area IS NOT NULL
        AND NOT abroad GROUP BY mir''', (election,)).fetchall())
