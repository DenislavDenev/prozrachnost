from pathlib import Path

import pytest

from ingest import nkr, parse, store

FIXTURES = Path(__file__).parent / 'fixtures' / 'nkr'


def test_catalogue_checks_range_and_accepts_empty_procedure_cell():
    raw = (FIXTURES / 'catalogue.html').read_bytes()
    rows, total = nkr.listing(raw, 0)
    assert total == 1447 and len(rows) == 20
    assert rows[1]['reg_number'] == '221-471/18.11.2026'
    assert rows[1]['related_id'] and rows[3]['related_id'] is None
    with pytest.raises(parse.ShapeError):
        nkr.listing(raw, 20)
    with pytest.raises(parse.ShapeError):
        nkr.listing(raw.replace('Местонахождение'.encode(), b'changed', 1), 0)
    with pytest.raises(parse.ShapeError):
        nkr.catalogue(lambda *_: raw, [])


def test_same_number_alone_cannot_merge_concessions():
    def row(key, number):
        return dict(id=key, reg_number=number, source_url=nkr.CATALOGUE + '/' + key)
    old = row('311d4d71-7ddb-4da2-be61-b19c6bf04155', 'D-000189')
    migrated = row('311d4d71-7ddb-7da2-be61-b19c6bf04155', 'D-000189')
    other = row('907b4257-8212-7b2f-928d-4693e938df8e', 'D-000189')
    nkr.preserve_ids([migrated, other], [old])
    assert migrated['id'] == old['id']
    assert other['id'] == '907b4257-8212-7b2f-928d-4693e938df8e'
    assert migrated['source_url'] != old['source_url']


def test_profile_reads_award_pdf_and_verifies_identity_and_downloads():
    rows, _ = nkr.listing((FIXTURES / 'catalogue.html').read_bytes(), 0)
    row = rows[1]
    profile = (FIXTURES / 'profile.html').read_bytes()
    pdf = (FIXTURES / 'notice-excerpt.pdf').read_bytes()
    def fetch(_source, url):
        return profile if url == row['source_url'] else pdf
    result = nkr.detail(fetch, row)
    assert len(result['documents']) == 2
    notice, = result['notices']
    assert notice['location_places'] == [dict(oblast='Велико Търново', municipality='Горна Оряховица')]
    assert notice['term_months'] == 420
    assert store.lost({'#profile': result}, {'#profile': {**result, 'notices': []}}) == 1
    with pytest.raises(parse.ShapeError, match='незавършена'):
        nkr.detail(lambda src, url: fetch(src, url).split(b'</main>')[0], row)
    with pytest.raises(parse.ShapeError):
        nkr.detail(fetch, dict(row, reg_number='D-000189'))
    with pytest.raises(parse.ShapeError):
        nkr.detail(lambda src, url: fetch(src, url).replace(b'%%EOF', b'cut'), row)
    with pytest.raises(parse.ShapeError):
        nkr.detail(lambda src, url: fetch(src, url).replace(b'/concessions/publications/', b'/other/'), row)


def test_migration_supersedes_the_old_queue_and_holds_a_missing_notice(conn, monkeypatch, tmp_path):
    from ingest import pipeline, progress, run
    monkeypatch.setattr(progress, 'DATA', tmp_path)
    rows, _ = nkr.listing((FIXTURES / 'catalogue.html').read_bytes(), 0)
    row = rows[1]
    old = dict(row, source_url=parse.NCR + '/ConcessionaireProcedures/ConcessionaireProcedureInfo/' + row['id'])
    progress.Queue('ncr', 'details', [old]).advance()
    profile = (FIXTURES / 'profile.html').read_bytes()
    pdf = (FIXTURES / 'notice-excerpt.pdf').read_bytes()
    def fetch(_source, url):
        if url == row['source_url']:
            return profile
        assert url.startswith(nkr.ROOT + '/concessions/publications/')
        return pdf

    with pipeline.run(conn, 'sobstvenost', 'ncr-details') as r:
        store.load_catalogue(conn, r, 'ncr', 'catalogue', [row], dict(pages=1, source_count=1))
        old_detail = nkr.detail(fetch, row)
        old_detail['notices'].append(dict(old_detail['notices'][0], source_url=parse.NCR + '/Preview/AssignedConcession/old'))
        store.load_concession(conn, r, old_detail)
        result = run.details(conn, r, fetch, 'ncr', continue_pending=True)
    assert result['refused'] == [row['id']]
    assert list((tmp_path / 'checkpoints').glob('ncr-details.superseded-*.json'))
    assert not conn.execute("SELECT 1 FROM ops.load WHERE tool='sobstvenost' AND source='ncr-full'").fetchone()


def test_legacy_card_omits_the_threshold_and_procedure():
    card = parse.soup((FIXTURES / 'legacy-card.html').read_bytes()).li
    row = nkr.catalogue_row(card)
    assert row['reg_number'] == '216-426/19.05.2026'
    assert row['related_id'] is None and row['area_extent'] == ''
    card.select(':scope > div > div')[-1].decompose()
    with pytest.raises(parse.ShapeError):
        nkr.catalogue_row(card)
