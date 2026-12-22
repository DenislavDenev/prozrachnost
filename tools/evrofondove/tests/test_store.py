"""The import against PostgreSQL: what is taken in, what is refused or held, and what reaches the serving layer.

The fixtures are cut answers, so the totals of ИСУН are rewritten for them: the real export with the two rows of the
fixture programmes set to the sums of the answers given."""
import datetime as dt
import gzip
import io
import json
import xml.etree.ElementTree as ET
from decimal import Decimal

from ingest import http, parse, pipeline, run, store
from ingest.config import ROOT, TOOL

from .conftest import FIX, NOW, Source

ROWS = {'1': 'ОПДУ', '8010777': 'ПТП 2021-2027'}


def data(name='programme-1'):
    return json.loads((FIX / f'{name}.json').read_text(encoding='utf-8'))


def body(d):
    d['totalProjects'], d['totalContracts'], d['totalEntities'] = len(d['projects']), len(d['contracts']), len(d['entities'])
    return json.dumps(d, ensure_ascii=False).encode()


def totals_for(answers):
    root = ET.fromstring((FIX / 'totals.xml').read_bytes())
    for key, label in ROWS.items():
        _, total, paid = parse.sums(parse.programme(io.BytesIO(answers[key])))
        row = next(r for r in root.iter('Row') if r.find('.//Value').text == label)
        cells = [c.find('Value') for c in row.iter('Cell')]
        cells[5].text = str(json.loads(answers[key])['totalProjects'])
        cells[6].text, cells[10].text = str(total), str(paid)
    return ET.tostring(root, encoding='utf-8')


def source(**answers):
    s = Source(**answers)
    if 'totals' not in answers and all(isinstance(s.answers[k], bytes) for k in ROWS):
        s.answers['totals'] = totals_for(s.answers)
    return s


def step(conn, get, now=NOW, only=(1, 8010777)):
    with pipeline.run(conn, TOOL, 'fetch') as r:
        problems = run.fetch(conn, r, get=get, only=only, now=now)
        problems += pipeline.run_checks(conn, r)
        published = pipeline.publish(conn, r, ROOT)
    return problems + published.problems, published, r


def one(conn, sql, *args):
    return conn.execute(sql, args).fetchone()


def test_a_read_reaches_the_serving_layer(conn):
    problems, published, _ = step(conn, source())
    assert problems == [] and published.publication_id
    assert one(conn, 'SELECT count(*), sum(total_eur) FROM pub_evrofondove.project') == (13, Decimal('30157785.21'))
    assert one(conn, 'SELECT count(*) FROM pub_evrofondove.contract') == (53,)
    assert one(conn, '''SELECT total_eur, paid_eur, kind, org_name IS NOT NULL FROM pub_evrofondove.project
        WHERE project_id = 'BG05SFOP001-5.001-0001' ''') == (Decimal('4098118.06'), Decimal('4098118.06'), 'eik', True)
    # a project with no payments has no amount paid, not zero
    assert one(conn, "SELECT paid_eur FROM pub_evrofondove.project WHERE project_id = 'BG05SFOP001-2.006-0023'") == (None,)
    assert one(conn, 'SELECT projects, source_projects, total_eur - source_total_eur FROM pub_evrofondove.programme WHERE programme_id = 1') \
        == (9, 9, Decimal('0.00'))
    assert one(conn, "SELECT count(*) FROM pub_evrofondove.project_place WHERE project_id = 'BG05SFOP001-4.001-0024'") == (1,)
    assert one(conn, "SELECT count(*) FROM pub_evrofondove.contract WHERE kind = 'person' AND org_name IS NULL AND eik IS NULL")[0] > 0
    assert one(conn, 'SELECT count(*) FROM pub_evrofondove.org WHERE contracts IS NOT NULL')[0] > 0
    assert one(conn, 'SELECT count(*) FROM pub_evrofondove.pair')[0] > 0
    assert one(conn, 'SELECT count(*) FROM core.serving_violation') == (0,)
    assert one(conn, 'SELECT count(*) FROM core.person_column_undecided') == (0,)


def test_the_same_answer_again_changes_nothing(conn):
    step(conn, source())
    changes = one(conn, 'SELECT count(*) FROM ops.change_log WHERE tool = %s', TOOL)
    later = data()
    later['generatedAt'] = '2026-12-23T21:00:00+02:00'
    problems, published, r = step(conn, source(**{'1': body(later)}), now=NOW + dt.timedelta(days=1))
    assert problems == [] and r.stats['unchanged'] == 2
    # only the time of the read moves on; no table of data is published again
    assert set(published.changes) <= {'pub_evrofondove.programme', 'pub_evrofondove.source_state'}
    assert one(conn, 'SELECT count(*) FROM ops.change_log WHERE tool = %s', TOOL) == changes
    assert one(conn, 'SELECT count(*) FROM evrofondove.project') == (13,)


def test_a_correction_is_a_new_row_and_the_old_one_stays(conn):
    step(conn, source())
    d = data()
    d['projects'][0]['name'] = 'Поправено име'
    project_id = d['projects'][0]['id']
    problems, _, _ = step(conn, source(**{'1': body(d)}), now=NOW + dt.timedelta(days=1))
    assert problems == []
    assert conn.execute('''SELECT name = 'Поправено име', superseded_at IS NULL FROM evrofondove.project
        WHERE project_id = %s ORDER BY row_id''', (project_id,)).fetchall() == [(False, False), (True, True)]
    assert one(conn, 'SELECT name FROM pub_evrofondove.project WHERE project_id = %s', project_id) == ('Поправено име',)
    assert one(conn, "SELECT count(*) FROM ops.change_log WHERE tool = %s AND cause = 'rewritten'", TOOL) == (1,)


def without(project_id):
    d = data()
    d['projects'] = [p for p in d['projects'] if p['id'] != project_id]
    d['contracts'] = [c for c in d['contracts'] if not c['contractId'].startswith(project_id + '(')]
    return body(d)


def test_a_missing_project_is_held_until_a_second_read(conn):
    step(conn, source())
    smaller = source(**{'1': without('BG05SFOP001-2.006-0013')})
    problems, _, r = step(conn, smaller, now=NOW + dt.timedelta(days=1))
    assert r.stats['held'] == 1 and problems == []
    assert one(conn, 'SELECT count(*) FROM pub_evrofondove.project WHERE programme_id = 1') == (9,)
    step(conn, smaller, now=NOW + dt.timedelta(days=2, hours=1))
    assert one(conn, 'SELECT count(*) FROM pub_evrofondove.project WHERE programme_id = 1') == (8,)
    assert one(conn, "SELECT gone_at IS NOT NULL FROM evrofondove.project WHERE project_id = 'BG05SFOP001-2.006-0013'") == (True,)


def test_a_total_down_by_more_than_one_percent_is_held(conn):
    step(conn, source())
    d = data()
    d['projects'][0]['totalValue'] = 1000.0
    _, _, r = step(conn, source(**{'1': body(d)}), now=NOW + dt.timedelta(days=1))
    assert r.stats['held'] == 1
    assert one(conn, "SELECT total_eur FROM pub_evrofondove.project WHERE project_id = %s", d['projects'][0]['id'])[0] > 1000


def test_a_programme_that_disagrees_with_the_totals_of_the_source_is_not_taken(conn):
    real = Source()   # the whole programmes' totals against cut answers
    problems, _, r = step(conn, real)
    assert len(problems) == 2 and all('по обобщението на ИСУН' in p for p in problems)
    assert real.asked.count('totals') == 3   # asked once more for each before refusing
    assert one(conn, 'SELECT count(*) FROM evrofondove.project') == (0,)
    assert one(conn, "SELECT count(*) FROM pub_evrofondove.source_problem WHERE status = 'rejected'") == (2,)
    assert len(run.stale(conn, NOW)) == 60


def test_a_refusal_stops_the_read_and_is_reported(conn):
    get = Source(**{'8010777': http.Refused('сайтът отказва достъп (Request Rejected): x'),
                    '1': http.Refused('сайтът отказва достъп (Request Rejected): x')})
    problems, _, _ = step(conn, get)
    assert len(problems) == 3 and 'две поредни' in problems[-1]
    assert len([a for a in get.asked if a.isdigit()]) == 2
    assert one(conn, "SELECT count(*) FROM pub_evrofondove.source_problem WHERE status = 'rejected'") == (2,)


def test_one_refused_programme_does_not_stop_the_others(conn):
    get = source()
    get.answers['1'] = http.Refused('сайтът отказва достъп (Request Rejected): x')
    problems, _, _ = step(conn, get)
    assert len(problems) == 1 and 'Добро управление' in problems[0]
    assert one(conn, 'SELECT count(*) FROM pub_evrofondove.project') == (4,)


def test_a_bad_answer_keeps_what_is_stored(conn):
    step(conn, source())
    get = source()
    get.answers['1'] = b'<html>error</html>'
    problems, _, _ = step(conn, get, now=NOW + dt.timedelta(days=1))
    assert len(problems) == 1 and 'Добро управление' in problems[0]
    assert one(conn, 'SELECT count(*) FROM pub_evrofondove.project') == (13,)


def test_places(conn):
    oblasts, municipalities = store.places_index(conn)
    at = lambda text: store.place(text, oblasts, municipalities)
    south = 'България, Югозападна и южно-централна България (BG4), Югозападен (BG41), '
    assert at(south + 'София-Град (BG411), Столична, гр.София')[:2] == ('municipality', 'SOF')
    assert at(south + 'София-Област (BG412), Сливница, гр.Сливница')[:2] == ('municipality', 'SFO')
    assert at('България, Северна и югоизточна България, Северозападен, Враца, Враца, гр.Враца')[:2] == ('municipality', 'VRC')
    assert at(south + 'Благоевград (BG413)') == ('oblast', 'BLG', None)
    assert at('България') == ('country', None, None)
    assert at('Територията на ЕС') == ('outside', None, None)
    assert at('България, Странджа (BG0002040)') == ('other', None, None)


class Answer(io.BytesIO):
    def __init__(self, data, content_type):
        super().__init__(data)
        self.headers = {'Content-Type': content_type}

    def __enter__(self):
        return self


def test_the_refusal_page_is_a_refusal_even_with_200(monkeypatch):
    monkeypatch.setattr(http.urllib.request, 'urlopen',
                        lambda *a, **k: Answer(b'<html><title>Request Rejected</title></html>', 'text/html'))
    waits = []
    try:
        http.fetch('https://2020.eufunds.bg/x', sleep=waits.append)
    except http.Refused as e:
        assert 'Request Rejected' in str(e)
    else:
        raise AssertionError('not refused')
    assert [w for w in waits if w >= 100] == [120, 600]


def test_an_answer_comes_back_gzipped(monkeypatch):
    monkeypatch.setattr(http.urllib.request, 'urlopen', lambda *a, **k: Answer(b'{"a":1}', 'application/json; charset=utf-8'))
    assert gzip.decompress(http.fetch('https://2020.eufunds.bg/x', sleep=lambda s: None)) == b'{"a":1}'
