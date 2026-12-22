"""The rows of one election in the landing zone, and the clean tables built from the current rows.

One election is one load: its sections (with protocol and votes), parties, candidates and preference sums. The clean
tables of that election are rebuilt whole from the load, in the same transaction."""
from psycopg.types.json import Jsonb

SECTION = ('rik', 'area', 'ekatte', 'place', 'address', 'abroad', 'mobile', 'ship', 'machines', 'form', 'voters_list',
           'added', 'voted', 'invalid_paper', 'invalid_machine', 'none_paper', 'none_machine', 'valid_paper',
           'valid_machine', 'votes', 'mismatch')


# ---------------------------------------------------------------- landing

def rows(data):
    """{key: row} of a parsed election, the shape pipeline.load() compares."""
    out = {}
    for sid, s in data['sections'].items():
        p = data['protocols'][sid]
        row = {**{k: s.get(k) for k in SECTION[:9]}, **{k: p[k] for k in SECTION[9:19]},
               'votes': data['votes'][sid], 'mismatch': sid in data['mismatched']}
        out[f's|{sid}'] = row
    for (rik, no), name in data['parties'].items():
        out[f'p|{rik}|{no}'] = {'name': name}
    for (rik, party, candidate), name in data['candidates'].items():
        out[f'c|{rik}|{party}|{candidate}'] = {'name': name}
    for (rik, party, candidate), votes in data['preferences'].items():
        out[f'r|{rik}|{party}|{candidate}'] = {'votes': votes}
    return out


def write(conn, load_id, found):
    split = {'s': [], 'p': [], 'c': [], 'r': []}
    for key, row in found.items():
        kind, _, rest = key.partition('|')
        split[kind].append((rest.split('|'), row))
    with conn.cursor().copy(f'COPY izbori_src.section (load_id, section_id, {", ".join(SECTION)}) FROM STDIN') as copy:
        for (sid,), row in split['s']:
            copy.write_row([load_id, sid] + [Jsonb(row[k]) if k == 'votes' else row[k] for k in SECTION])
    with conn.cursor().copy('COPY izbori_src.party (load_id, rik, party_no, party_name) FROM STDIN') as copy:
        for (rik, no), row in split['p']:
            copy.write_row([load_id, rik, int(no), row['name']])
    with conn.cursor().copy('COPY izbori_src.candidate (load_id, rik, party_no, candidate_no, candidate_name) FROM STDIN') as copy:
        for (rik, party, candidate), row in split['c']:
            copy.write_row([load_id, rik, int(party), int(candidate), row['name']])
    with conn.cursor().copy('COPY izbori_src.preference (load_id, rik, party_no, candidate_no, votes) FROM STDIN') as copy:
        for (rik, party, candidate), row in split['r']:
            copy.write_row([load_id, rik, int(party), int(candidate), row['votes']])


def current(conn, load_id):
    out = {}
    for row in conn.execute(f'SELECT section_id, {", ".join(SECTION)} FROM izbori_src.section WHERE load_id = %s', (load_id,)):
        out[f's|{row[0]}'] = dict(zip(SECTION, row[1:]))
    for rik, no, name in conn.execute('SELECT rik, party_no, party_name FROM izbori_src.party WHERE load_id = %s', (load_id,)):
        out[f'p|{rik}|{no}'] = {'name': name}
    for rik, party, candidate, name in conn.execute(
            'SELECT rik, party_no, candidate_no, candidate_name FROM izbori_src.candidate WHERE load_id = %s', (load_id,)):
        out[f'c|{rik}|{party}|{candidate}'] = {'name': name}
    for rik, party, candidate, votes in conn.execute(
            'SELECT rik, party_no, candidate_no, votes FROM izbori_src.preference WHERE load_id = %s', (load_id,)):
        out[f'r|{rik}|{party}|{candidate}'] = {'votes': votes}
    return out


# ---------------------------------------------------------------- clean

def write_elections(conn, elections):
    for e in elections:
        conn.execute('''INSERT INTO izbori.election (election_code, kind, held_on, round, title_bg, results_url, export_url,
              note, is_imported) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (election_code) DO UPDATE SET kind=EXCLUDED.kind, held_on=EXCLUDED.held_on, round=EXCLUDED.round,
              title_bg=EXCLUDED.title_bg, results_url=EXCLUDED.results_url, export_url=EXCLUDED.export_url,
              note=EXCLUDED.note, is_imported=EXCLUDED.is_imported''',
                     (e['code'], e['kind'], e['date'], int(e['round']), e['title'], e['results_url'], e['export_url'] or None,
                      e['note'] or None, e['imported'] == '1'))


def built(conn, code):
    return conn.execute('SELECT 1 FROM izbori.section WHERE election_code = %s LIMIT 1', (code,)).fetchone() is not None


PARTY_MAP = '''
INSERT INTO party_map (rik, party_no, party_name, national_no)
WITH used AS (SELECT DISTINCT s.rik, e.key::int AS party_no FROM izbori_src.section s, jsonb_each(s.votes) e WHERE s.load_id = %(load)s)
SELECT u.rik, u.party_no,
       -- the national list names a party the same way everywhere; a РИК list is read for independent candidates
       CASE WHEN l.party_name IS NOT NULL AND (g.party_name IS NULL OR l.party_name LIKE 'ИК %%' OR l.party_name LIKE 'Инициативен комитет%%')
            THEN l.party_name ELSE coalesce(g.party_name, l.party_name) END AS party_name,
       CASE WHEN g.party_name IS NOT NULL AND coalesce(l.party_name, '') NOT LIKE 'ИК %%'
                 AND coalesce(l.party_name, '') NOT LIKE 'Инициативен комитет%%' THEN u.party_no END AS national_no
FROM used u
LEFT JOIN izbori_src.party l ON l.load_id = %(load)s AND l.rik = u.rik AND l.party_no = u.party_no
LEFT JOIN izbori_src.party g ON g.load_id = %(load)s AND g.rik = '' AND g.party_no = u.party_no
'''

PARTIES = '''
INSERT INTO izbori.party (election_code, party_id, party_name, party_no, votes)
SELECT %(code)s, row_number() OVER (ORDER BY sum((e.value->>0)::int) DESC, m.party_name), m.party_name, min(m.national_no), sum((e.value->>0)::int)
FROM izbori_src.section s CROSS JOIN jsonb_each(s.votes) e JOIN party_map m ON m.rik = s.rik AND m.party_no = e.key::int
WHERE s.load_id = %(load)s GROUP BY m.party_name
'''

# The municipality of a section is that of its settlement (ЕКАТТЕ). ЦИК writes codes of its own for the quarters of Sofia
# and a few resorts, which the register does not have: for those it is the municipality of the other sections with the
# same first four digits of the number (constituency and municipality), when nine of ten of them agree.
SECTIONS = '''
WITH prefix AS (
  SELECT left(s.section_id, 4) AS prefix, t.municipality_code,
         count(*)::numeric / sum(count(*)) OVER (PARTITION BY left(s.section_id, 4)) AS share
  FROM izbori_src.section s JOIN core.settlement t ON t.ekatte = s.ekatte
  WHERE s.load_id = %(load)s GROUP BY 1, 2)
INSERT INTO izbori.section (election_code, section_id, mir, rik, area, ekatte, source_ekatte, municipality_code, place, address, abroad,
  mobile, ship, machines, form, voters_list, added, voted, invalid, none_support, valid_votes, paper_votes, machine_votes,
  votes, mismatch)
SELECT %(code)s, s.section_id, left(s.section_id, 2), s.rik, s.area, t.ekatte, s.ekatte,
       coalesce(t.municipality_code, x.municipality_code), s.place, s.address,
       s.abroad, s.mobile, s.ship, s.machines, s.form, s.voters_list, s.added, s.voted,
       CASE WHEN s.invalid_paper IS NULL AND s.invalid_machine IS NULL THEN NULL
            ELSE coalesce(s.invalid_paper, 0) + coalesce(s.invalid_machine, 0) END,
       CASE WHEN s.none_paper IS NULL AND s.none_machine IS NULL THEN NULL
            ELSE coalesce(s.none_paper, 0) + coalesce(s.none_machine, 0) END,
       v.total, v.paper, v.machine, v.votes, s.mismatch
FROM izbori_src.section s
LEFT JOIN core.settlement t ON t.ekatte = s.ekatte
LEFT JOIN prefix x ON x.prefix = left(s.section_id, 4) AND x.share >= 0.9 AND NOT s.abroad
CROSS JOIN LATERAL (
  SELECT coalesce(sum(x.total), 0)::int AS total, coalesce(sum(x.paper), 0)::int AS paper,
         coalesce(sum(x.machine), 0)::int AS machine,
         coalesce(jsonb_object_agg(x.party_id, jsonb_build_array(x.total, x.paper, x.machine)), '{}') AS votes
  FROM (SELECT p.party_id, sum((e.value->>0)::int) AS total, sum((e.value->>1)::int) AS paper, sum((e.value->>2)::int) AS machine
        FROM jsonb_each(s.votes) e
        JOIN party_map m ON m.rik = s.rik AND m.party_no = e.key::int
        JOIN izbori.party p ON p.election_code = %(code)s AND p.party_name = m.party_name
        GROUP BY p.party_id) x) v
WHERE s.load_id = %(load)s
'''

# the place levels: the code of the place a section counts under, and which sections count there
LEVELS = (('total', "''", 'true'), ('bg', "''", 'NOT s.abroad'), ('abroad', "''", 's.abroad'), ('mir', 's.mir', 'true'),
          ('oblast', 'm.oblast_code', 'm.oblast_code IS NOT NULL'),
          ('municipality', 's.municipality_code', 's.municipality_code IS NOT NULL'))

TURNOUT = '''
INSERT INTO izbori.turnout (election_code, level, place_code, sections, voters_list, added, voted, invalid, none_support, valid_votes)
SELECT %(code)s, '{level}', {place}, count(*), sum(s.voters_list), sum(s.added), sum(s.voted), sum(s.invalid),
       sum(s.none_support), sum(s.valid_votes)
FROM izbori.section s LEFT JOIN core.municipality m ON m.municipality_code = s.municipality_code
WHERE s.election_code = %(code)s AND {where} GROUP BY 3
'''

RESULT = '''
INSERT INTO izbori.result (election_code, level, place_code, party_id, votes, paper, machine)
SELECT %(code)s, '{level}', {place}, e.key::int, sum((e.value->>0)::int), sum((e.value->>1)::int), sum((e.value->>2)::int)
FROM izbori.section s CROSS JOIN jsonb_each(s.votes) e LEFT JOIN core.municipality m ON m.municipality_code = s.municipality_code
WHERE s.election_code = %(code)s AND {where} GROUP BY 3, 4
'''

PREFERENCES = '''
INSERT INTO izbori.preference (election_code, rik, party_id, candidate_no, candidate_name, votes)
SELECT %(code)s, r.rik, p.party_id, r.candidate_no, min(coalesce(c.candidate_name, n.candidate_name)), sum(r.votes)
FROM izbori_src.preference r
JOIN party_map m ON m.rik = r.rik AND m.party_no = r.party_no
JOIN izbori.party p ON p.election_code = %(code)s AND p.party_name = m.party_name
LEFT JOIN izbori_src.candidate c ON c.load_id = %(load)s AND c.rik = r.rik AND c.party_no = r.party_no AND c.candidate_no = r.candidate_no
LEFT JOIN izbori_src.candidate n ON n.load_id = %(load)s AND n.rik = '' AND n.party_no = r.party_no AND n.candidate_no = r.candidate_no
WHERE r.load_id = %(load)s GROUP BY r.rik, p.party_id, r.candidate_no
'''


def build(conn, code, load_id):
    args = {'code': code, 'load': load_id}
    for table in ('signal', 'preference', 'result', 'turnout', 'section', 'party'):
        conn.execute(f'DELETE FROM izbori.{table} WHERE election_code = %s', (code,))
    conn.execute('DROP TABLE IF EXISTS party_map')
    conn.execute('CREATE TEMP TABLE party_map (rik text, party_no integer, party_name text, national_no integer) ON COMMIT DROP')
    conn.execute(PARTY_MAP, args)
    conn.execute(PARTIES, args)
    conn.execute(SECTIONS, args)
    for level, place, where in LEVELS:
        conn.execute(TURNOUT.format(level=level, place=place, where=where), args)
        conn.execute(RESULT.format(level=level, place=place, where=where), args)
    conn.execute(PREFERENCES, args)


# ---------------------------------------------------------------- signals

# The thresholds of the indicators; the page "Как работи" states the same numbers.
SIGNALS = (
    # one party has 90 % or more of at least 50 votes
    ('one_party', '''SELECT s.election_code, s.section_id, 'one_party', round(x.top / s.valid_votes, 6), NULL::numeric
        FROM izbori.section s CROSS JOIN LATERAL (SELECT max((e.value->>0)::numeric) AS top FROM jsonb_each(s.votes) e) x
        WHERE s.valid_votes >= 50 AND x.top >= 0.9 * s.valid_votes'''),
    # 10 % or more of the found ballots are invalid
    ('invalid', '''SELECT s.election_code, s.section_id, 'invalid', round(s.invalid::numeric / n.found, 6), NULL::numeric
        FROM izbori.section s
        CROSS JOIN LATERAL (SELECT s.valid_votes + coalesce(s.none_support, 0) + s.invalid AS found) n
        WHERE s.invalid IS NOT NULL AND n.found >= 50 AND s.invalid >= 0.1 * n.found'''),
    # turnout 30 points higher than in the last earlier election of the same kind, for the same section number in the
    # same settlement; mobile and ship sections are not compared
    ('turnout_jump', '''WITH turnout AS (
          SELECT s.election_code, s.section_id, s.source_ekatte, e.kind, e.held_on,
                 s.voted::numeric / nullif(s.voters_list + coalesce(s.added, 0), 0) AS share
          FROM izbori.section s JOIN izbori.election e USING (election_code)
          WHERE e.round = 1 AND NOT s.abroad AND NOT s.mobile AND NOT s.ship AND s.source_ekatte IS NOT NULL
            AND s.voters_list + coalesce(s.added, 0) >= 100),
        pairs AS (
          SELECT *, lag(share) OVER (PARTITION BY kind, section_id, source_ekatte ORDER BY held_on) AS before FROM turnout)
        SELECT election_code, section_id, 'turnout_jump', round(share, 6), round(before, 6) FROM pairs
        WHERE before IS NOT NULL AND share - before >= 0.3'''),
    # a party's share of the paper votes differs by 50 points or more from its share of the machine votes (25 points
    # would mark a quarter of all sections in 2023: paper and machine voters differ as groups)
    ('paper_machine', '''SELECT s.election_code, s.section_id, 'paper_machine', round(x.gap, 6), NULL::numeric
        FROM izbori.section s CROSS JOIN LATERAL (
          SELECT max(abs((e.value->>1)::numeric / nullif(s.paper_votes, 0) - (e.value->>2)::numeric / nullif(s.machine_votes, 0))) AS gap
          FROM jsonb_each(s.votes) e) x
        WHERE s.paper_votes >= 50 AND s.machine_votes >= 50 AND x.gap >= 0.5'''),
    # the protocol's own count of valid votes differs from the sum of the parties, or a row does not add up
    ('protocol', '''SELECT s.election_code, s.section_id, 'protocol',
          greatest(abs(coalesce(p.valid_paper, s.paper_votes) - s.paper_votes),
                   abs(coalesce(p.valid_machine, s.machine_votes) - s.machine_votes), s.mismatch::int), NULL::numeric
        FROM izbori.section s
        JOIN ops.load l ON l.tool = 'izbori' AND l.source = 'cik' AND l.ref = s.election_code AND l.is_current
        JOIN izbori_src.section p ON p.load_id = l.load_id AND p.section_id = s.section_id
        WHERE p.valid_paper <> s.paper_votes OR p.valid_machine <> s.machine_votes OR s.mismatch'''),
)


def signals(conn):
    """All signals again: a jump of turnout depends on the election before, which may have been read later."""
    conn.execute('DELETE FROM izbori.signal')
    for _, sql in SIGNALS:
        conn.execute('INSERT INTO izbori.signal (election_code, section_id, kind, value, reference) ' + sql)
