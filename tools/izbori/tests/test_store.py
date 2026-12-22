"""The step `read` against the test database: from the export of ЦИК to the serving layer. Figures that are not the
official ones write nothing, the same export writes nothing again, a smaller one waits."""
import pytest

from ingest import cik, pipeline, run, store
from ingest.config import ROOT

from .exports import export

FOLDER = 'Актуализирана база данни'
BANSKO = 'BLG01'


def listed(code='pe202604', date='2026-04-19', kind='ns', url='https://results.cik.bg/x/export.zip', round_='1'):
    return {'code': code, 'kind': kind, 'date': date, 'round': round_, 'title': code, 'results_url': 'https://results.cik.bg/',
            'export_url': url, 'folder': FOLDER, 'imported': '1', 'note': ''}


def expect(raw):
    """The official figures the trimmed export must reproduce: what its own sections add up to."""
    totals = cik.totals(cik.parse(cik.read_zip(raw, FOLDER)))
    return {**{k: totals[k] for k in ('voters_list', 'voted', 'invalid', 'none')},
            'party': [v for v in totals['parties'].values() if v]}


def step(conn, raw, election=None, expected=None, publish=True):
    election = election or listed()
    with pipeline.run(conn, 'izbori', 'read') as r:
        problems = run.read(conn, r, one=election['code'], get=lambda url: raw, listed=[election],
                            expected={election['code']: expected or expect(raw)})
        failed = pipeline.run_checks(conn, r)
        if publish and not failed:
            failed = pipeline.publish(conn, r, ROOT).problems
    return problems + failed, r.stats


def one(conn, sql, *params):
    return conn.execute(sql, params).fetchone()[0]


def version(conn):
    return one(conn, "SELECT COALESCE(max(publication_id), 0) FROM pub.publication WHERE tool = 'izbori'")


def data_changed(conn, since):
    """The serving tables with figures that a later publication touched. The list of elections also tells when an
    archive was last read and how that went, so it changes with every read."""
    return [r[0] for r in conn.execute("""SELECT DISTINCT k FROM pub.publication p, jsonb_object_keys(p.changes) k
        WHERE p.tool = 'izbori' AND p.publication_id > %s AND k <> 'pub_izbori.election'""", (since,))]


def without(section):
    """An export that lacks one section everywhere."""
    def cut(raw):
        return b'\n'.join(line for line in raw.split(b'\n') if section.encode() not in line)
    return export('pe202604', change={k: cut for k in ('sections', 'protocols', 'votes', 'preferences')})


def test_an_election_reaches_the_serving_layer(conn):
    problems, _ = step(conn, export('pe202604'))
    assert problems == []
    assert one(conn, 'SELECT count(*) FROM pub_izbori.section') == 4
    assert one(conn, "SELECT municipality_code FROM pub_izbori.section WHERE section_id = '010100001'") == BANSKO
    # abroad: no place, counted apart
    assert one(conn, "SELECT abroad AND municipality_code IS NULL FROM pub_izbori.section WHERE section_id = '321360492'")
    levels = dict(conn.execute("SELECT level, sum(valid_votes) FROM pub_izbori.turnout GROUP BY level").fetchall())
    assert levels['total'] == levels['bg'] + levels['abroad'] == levels['mir']
    assert levels['bg'] == levels['municipality'] == levels['oblast']
    bansko = one(conn, "SELECT voted FROM pub_izbori.turnout WHERE level = 'municipality' AND place_code = %s", BANSKO)
    assert bansko == one(conn, "SELECT sum(voted) FROM pub_izbori.section WHERE municipality_code = %s", BANSKO)
    # the parties are numbered by their votes, and the result carries paper and machine apart
    name, paper, machine = conn.execute('''SELECT p.party_name, r.paper, r.machine FROM pub_izbori.result r
        JOIN pub_izbori.party p USING (election_code, party_id) WHERE r.level = 'total' AND r.party_id = 1''').fetchone()
    assert name == 'ПРОГРЕСИВНА БЪЛГАРИЯ' and paper > 0 and machine > 0
    assert one(conn, "SELECT candidate_name FROM pub_izbori.preference WHERE mir = '01' AND candidate_no = 101 "
                     "AND party_id = (SELECT party_id FROM pub_izbori.party WHERE party_name = 'ПП ИМА ТАКЪВ НАРОД')"
               ) == 'Драгомир Стефанов Петров'
    assert one(conn, 'SELECT count(*) FROM core.serving_violation') == 0


def test_a_code_that_the_register_lacks_gets_the_municipality_of_its_neighbours(conn):
    def quarter(raw):
        return b'\n'.join(line.replace(b'02676', b'97015') if line.startswith(b'010100002;') else line
                          for line in raw.split(b'\n'))
    raw = export('pe202604', change={'sections': quarter})
    assert step(conn, raw)[0] == []
    row = conn.execute("SELECT ekatte, source_ekatte, municipality_code FROM pub_izbori.section "
                       "WHERE section_id = '010100002'").fetchone()
    assert row == (None, '97015', BANSKO)


def test_the_figures_of_the_clean_tables_are_those_of_the_export(conn):
    raw = export('pe202604')
    step(conn, raw)
    data = cik.parse(cik.read_zip(raw, FOLDER))
    want = cik.totals(data)
    got = conn.execute("SELECT voters_list, voted, invalid, none_support, valid_votes FROM pub_izbori.turnout "
                       "WHERE level = 'total'").fetchone()
    assert got == (want['voters_list'], want['voted'], want['invalid'], want['none'], want['valid'])
    row = one(conn, "SELECT votes FROM pub_izbori.section WHERE section_id = '010100001'")
    party = one(conn, "SELECT party_id FROM pub_izbori.party WHERE party_name = 'ПРОГРЕСИВНА БЪЛГАРИЯ'")
    assert row[str(party)] == [201, 78, 123]


def test_figures_that_are_not_the_official_ones_write_nothing(conn):
    raw = export('pe202604')
    wrong = expect(raw)
    wrong['voted'] += 1
    problems, stats = step(conn, raw, expected=wrong)
    assert any('гласували' in p or 'voted' in p for p in problems) and stats['rejected'] == 1
    assert one(conn, 'SELECT count(*) FROM izbori_src.section') == 0 == one(conn, 'SELECT count(*) FROM izbori.section')
    assert one(conn, "SELECT count(*) FROM ops.check_result WHERE name = 'official_totals' AND NOT ok") == 1


def test_an_election_without_official_figures_is_not_read(conn):
    problems, _ = step(conn, export('pe202604'), expected={'party': [], 'voted': -1, 'voters_list': 0, 'invalid': 0, 'none': 0})
    assert problems and one(conn, 'SELECT count(*) FROM izbori.section') == 0


def test_the_same_export_writes_nothing_again(conn):
    raw = export('pe202604')
    step(conn, raw)
    before, changes = version(conn), one(conn, "SELECT count(*) FROM ops.change_log WHERE tool = 'izbori'")
    problems, stats = step(conn, raw)
    assert problems == [] and stats['unchanged'] == 1
    assert data_changed(conn, before) == []
    assert one(conn, "SELECT count(*) FROM ops.change_log WHERE tool = 'izbori'") == changes


def test_a_corrected_vote_is_logged_and_published(conn):
    step(conn, export('pe202604'))
    before = version(conn)
    changed = export('pe202604', change={'votes': lambda raw: raw.replace(b';21;201;78;123;', b';21;202;79;123;')})
    problems, stats = step(conn, changed)
    assert problems == [] and stats['loaded'] == 1 and version(conn) > before
    assert one(conn, "SELECT count(*) FROM ops.change_log WHERE tool = 'izbori' AND cause = 'rewritten' "
                     "AND ref = 'pe202604' AND field LIKE 's|010100001%%'") >= 1


def test_an_export_with_fewer_sections_waits(conn):
    step(conn, export('pe202604'))
    before = version(conn)
    problems, stats = step(conn, without('010100002'))
    assert stats['held'] == 1 and data_changed(conn, before) == []
    assert one(conn, 'SELECT count(*) FROM pub_izbori.section') == 4
    assert one(conn, "SELECT status FROM pub_izbori.election WHERE election_code = 'pe202604'") == 'held'


def test_an_answer_that_is_not_an_export_is_refused_and_keeps_what_is_there(conn):
    step(conn, export('pe202604'))
    with pipeline.run(conn, 'izbori', 'read') as r:
        problems = run.read(conn, r, one='pe202604', get=lambda url: b'<html>Just a moment...</html>',
                            listed=[listed()], expected={'pe202604': {'party': []}})
    assert problems and one(conn, 'SELECT count(*) FROM izbori.section') == 4


def test_the_newest_and_the_never_read_are_read(conn):
    every = [listed('a', '2020-01-01'), listed('b', '2021-01-01'), listed('c', '2022-01-01'), listed('d', '2023-01-01')]
    store.write_elections(conn, every)
    assert [e['code'] for e in run.wanted(conn, every)] == ['a', 'b', 'c', 'd']
    conn.execute("INSERT INTO izbori.section (election_code, section_id, mir, rik, place, abroad, mobile, ship, form, "
                 "valid_votes, paper_votes, machine_votes, votes, mismatch) VALUES "
                 "('a','010100001','01','1','x',false,false,false,'26',0,0,0,'{}',false)")
    assert [e['code'] for e in run.wanted(conn, every)] == ['b', 'c', 'd']


def signals(conn, kind):
    return conn.execute('SELECT election_code, section_id FROM izbori.signal WHERE kind = %s ORDER BY 1, 2', (kind,)).fetchall()


def test_a_section_with_one_party_is_marked(conn):
    step(conn, export('pe202604'))
    assert signals(conn, 'one_party') == []
    conn.execute("UPDATE izbori.section SET votes = '{\"1\": [95, 45, 50], \"2\": [5, 5, 0]}', valid_votes = 100 "
                 "WHERE section_id = '010100001'")
    store.signals(conn)
    assert signals(conn, 'one_party') == [('pe202604', '010100001')]


def test_a_jump_of_turnout_compares_the_same_section_in_the_same_place(conn):
    step(conn, export('ns2023'), listed('ns2023', '2023-04-02'))
    step(conn, export('pe202604'))
    conn.execute("UPDATE izbori.section SET voted = 100, voters_list = 500, added = 0 WHERE section_id = '010100001' "
                 "AND election_code = 'ns2023'")
    conn.execute("UPDATE izbori.section SET voted = 400, voters_list = 500, added = 0 WHERE section_id = '010100001' "
                 "AND election_code = 'pe202604'")
    store.signals(conn)
    assert signals(conn, 'turnout_jump') == [('pe202604', '010100001')]
    # the same number in another settlement is another section
    conn.execute("UPDATE izbori.section SET source_ekatte = '68134' WHERE section_id = '010100001' AND election_code = 'ns2023'")
    store.signals(conn)
    assert signals(conn, 'turnout_jump') == []


def test_a_runoff_is_not_compared_for_a_jump(conn):
    raw = export('pvr202610_1')
    step(conn, raw, listed('first', '2026-10-25', 'pvr'))
    step(conn, raw, listed('second', '2026-11-01', 'pvr', round_='2'))
    conn.execute("UPDATE izbori.section SET voters_list = 500, added = 0, "
                 "voted = CASE election_code WHEN 'first' THEN 100 ELSE 400 END WHERE section_id = '010100001'")
    store.signals(conn)
    assert signals(conn, 'turnout_jump') == []


def test_paper_and_machine_that_differ_are_marked(conn):
    step(conn, export('pe202604'))
    conn.execute("UPDATE izbori.section SET votes = '{\"1\": [100, 90, 10], \"2\": [100, 10, 90]}', valid_votes = 200, "
                 "paper_votes = 100, machine_votes = 100 WHERE section_id = '010100001'")
    store.signals(conn)
    assert ('pe202604', '010100001') in signals(conn, 'paper_machine')
