"""The steps against a database: lists and declarations into the tables, then into the serving layer."""
import json

import pytest

from ingest import pipeline, run

from tests.conftest import BASE, FIX


def step(conn, register, name, year=None, limit=None, retry=False):
    """One step as run.main() runs it, against the fixture register."""
    args = type('A', (), dict(step=name, year=year, limit=limit, hours=None, retry=retry))
    with pipeline.run(conn, 'deklaracii', name) as r:
        return run.step(conn, r, args, register.get)


def one(conn, sql, *params):
    return conn.execute(sql, params).fetchone()[0]


def read_all(conn, register):
    step(conn, register, 'index', year=2026)
    return step(conn, register, 'fetch', year=2026)


def test_the_list_and_its_declarations_reach_the_serving_layer(conn, register):
    result = read_all(conn, register)
    assert result['problems'] == []
    assert one(conn, 'SELECT count(*) FROM pub_deklaracii.entry') == 18
    stat = conn.execute('''SELECT persons, declarations, files, files_read, files_failed, no_file
                           FROM pub_deklaracii.year_stat WHERE year = 2026''').fetchone()
    files = len(register.files)
    assert stat == (11, 17, files, files, 0, 1)
    assert one(conn, 'SELECT count(*) FROM pub_deklaracii.declaration') == files
    assert one(conn, 'SELECT count(*) FROM pub_deklaracii.item') > 0


def test_a_year_the_register_does_not_have_is_an_error_not_an_empty_year(conn, register):
    result = step(conn, register, 'index')
    assert any('2025' in p and '404' in p for p in result['problems'])
    assert one(conn, 'SELECT count(*) FROM deklaracii.entry WHERE year <> 2026') == 0
    assert one(conn, "SELECT status FROM ops.load WHERE tool = 'deklaracii' AND source = 'list' AND ref = '2025'") == 'rejected'


def test_nothing_of_a_person_other_than_the_declarant_is_in_any_table(conn, register):
    read_all(conn, register)
    declarants = {r for (r,) in conn.execute('SELECT declarant::text FROM deklaracii.declaration')}
    for schema in ('deklaracii_src', 'deklaracii', 'pub_deklaracii'):
        for (table,) in conn.execute('SELECT table_name FROM information_schema.tables WHERE table_schema = %s', (schema,)):
            text = json.dumps([r for (r,) in conn.execute(f'SELECT row_to_json(t) FROM {schema}.{table} t')], ensure_ascii=False)
            for name in declarants:
                text = text.replace(name, '')
            # the lists name other office holders, the declarations other people: none of those may be left
            if table not in ('entry', 'list_entry'):
                assert 'Примерен' not in text, f'{schema}.{table}'
            assert 'Примерна' not in text, f'{schema}.{table}'


def test_a_second_run_writes_nothing_and_asks_for_no_file_again(conn, register):
    read_all(conn, register)
    state = lambda: (one(conn, 'SELECT count(*) FROM deklaracii.declaration'), one(conn, 'SELECT count(*) FROM deklaracii.item'),
                     one(conn, "SELECT count(*) FROM ops.change_log WHERE tool = 'deklaracii'"))
    before, version = state(), one(conn, 'SELECT max(publication_id) FROM pub.publication')
    register.asked.clear()
    result = read_all(conn, register)
    assert result['problems'] == [] and register.asked == ['2026/list.xml']
    assert state() == before
    assert one(conn, 'SELECT count(*) FROM deklaracii.declaration WHERE superseded_at IS NOT NULL') == 0
    # only the time of the reading moves: no row of a line, a declaration or a table is published again
    changed = {t for (c,) in conn.execute('SELECT changes FROM pub.publication WHERE publication_id > %s', (version,)) for t in c}
    assert changed <= {'pub_deklaracii.source_state', 'pub_deklaracii.year_stat'}, changed


def test_the_stored_answers_give_the_same_rows_again(conn, register):
    read_all(conn, register)
    register.asked.clear()
    assert step(conn, register, 'reparse', year=2026)['problems'] == []
    assert register.asked == []
    assert one(conn, 'SELECT count(*) FROM deklaracii.declaration WHERE superseded_at IS NOT NULL') == 0


def test_a_rewritten_declaration_keeps_the_earlier_version(conn, register):
    read_all(conn, register)
    ref, raw = next((k, v) for k, v in register.files.items() if b'168158' in v)
    name = ref.split('/')[1]
    changed = raw.replace(b'168158', b'170000')
    with pipeline.run(conn, 'deklaracii', 'fetch') as r:
        file = pipeline.save_raw(conn, r, 'decl', ref, changed, run.RAW, name=name)
        assert run.take(conn, r, 2026, name, changed, file.raw_file_id, {}) is None
    versions = conn.execute('''SELECT superseded_at IS NULL FROM deklaracii.declaration WHERE year = 2026 AND xml_file = %s
                               ORDER BY declaration_id''', (name,)).fetchall()
    assert versions == [(False,), (True,)]
    assert one(conn, "SELECT count(*) FROM ops.change_log WHERE tool = 'deklaracii' AND old LIKE '168158%%'") > 0


def test_a_line_that_leaves_the_list_is_held_and_then_marked_not_deleted(conn, register, monkeypatch):
    step(conn, register, 'index', year=2026)
    text = register.lists[2026].decode('utf-8')
    start = text.index('<Person>')
    register.lists[2026] = (text[:start] + text[text.index('</Person>', start) + len('</Person>'):]).encode('utf-8')
    step(conn, register, 'index', year=2026)
    # one of eleven is more than the share a list may lose between two reads: the old one stays
    assert one(conn, 'SELECT count(*) FROM deklaracii.entry WHERE gone_at IS NULL') == 18
    conn.execute("UPDATE ops.hold SET first_at = first_at - interval '2 days' WHERE tool = 'deklaracii'")
    step(conn, register, 'index', year=2026)
    assert one(conn, 'SELECT count(*) FROM deklaracii.entry') == 18
    gone = one(conn, 'SELECT count(*) FROM deklaracii.entry WHERE gone_at IS NOT NULL')
    assert gone > 0 and one(conn, 'SELECT count(*) FROM pub_deklaracii.entry') == 18 - gone


def test_a_file_of_a_new_shape_is_refused_named_and_read_again_only_when_asked(conn, register):
    ref = sorted(register.files)[0]
    good = register.files[ref]
    register.files[ref] = good.replace(b'<ExportVersion>C1', b'<ExportVersion>C9')
    result = read_all(conn, register)
    assert any(ref in p for p in result['problems'])
    name = ref.split('/')[1]
    assert one(conn, 'SELECT count(*) FROM deklaracii.declaration WHERE xml_file = %s', name) == 0
    assert one(conn, 'SELECT files_failed FROM pub_deklaracii.year_stat') == 1
    register.asked.clear()
    step(conn, register, 'fetch', year=2026)
    assert register.asked == []
    register.files[ref] = good
    step(conn, register, 'fetch', year=2026, retry=True)
    assert one(conn, 'SELECT files_failed FROM pub_deklaracii.year_stat') == 0


def test_a_missing_file_is_reported_and_the_others_are_read(conn, register):
    ref = sorted(register.files)[0]
    del register.files[ref]
    result = read_all(conn, register)
    assert any('404' in p for p in result['problems'])
    assert one(conn, 'SELECT count(*) FROM deklaracii.declaration') == len(register.files)


def test_a_publication_that_does_not_add_up_is_refused(conn, register):
    read_all(conn, register)
    version = one(conn, 'SELECT max(publication_id) FROM pub.publication')
    conn.execute('DELETE FROM deklaracii.item')
    conn.execute("UPDATE ops.check_rule SET sql = 'SELECT 1, 2' WHERE tool = 'deklaracii' AND name = 'published_items'")
    try:
        result = step(conn, register, 'check')
        assert result['problems']
        assert one(conn, 'SELECT count(*) FROM pub_deklaracii.item') > 0
        assert one(conn, 'SELECT max(publication_id) FROM pub.publication') == version
    finally:
        pipeline.sync_registry(conn, 'deklaracii', run.ROOT)


def test_a_fetch_stops_at_the_limit(conn, register):
    step(conn, register, 'index', year=2026)
    step(conn, register, 'fetch', year=2026, limit=2)
    assert one(conn, 'SELECT count(*) FROM deklaracii.declaration') == 2


def test_every_column_with_a_name_has_a_decision(conn, register):
    assert conn.execute("SELECT * FROM core.person_column_undecided WHERE schema_name LIKE '%%deklaracii%%'").fetchall() == []
    assert conn.execute("SELECT * FROM core.serving_violation").fetchall() == []
