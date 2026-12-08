from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

from ingest import eop_offers


def test_read_participation_uses_the_public_procedure_page_endpoint(monkeypatch):
    conn = Mock()
    response = conn.getresponse.return_value
    response.status = 200
    response.will_close = False
    response.read.return_value = b'{}'
    monkeypatch.setattr(eop_offers, '_conn', conn)
    sleep = Mock()
    monkeypatch.setattr(eop_offers.time, 'sleep', sleep)
    assert eop_offers.call('GetPublicTenderParticipation', tenderId=56580, cultureId=3) == b'{}'
    method, path = conn.request.call_args.args
    url = urlsplit(path)
    assert method == 'GET'
    assert url.path == '/api/v1/PublishedTenders/GetPublicTenderParticipation'
    assert parse_qs(url.query) == {'tenderId': ['56580'], 'cultureId': ['3'], 'ianaTimeZone': ['Europe/Sofia']}
    assert 'body' not in conn.request.call_args.kwargs
    assert sleep.call_args.args[0] >= 1


def test_public_submission_times_match_the_original_archived_offers():
    import json
    from pathlib import Path

    import pytest

    fixture = Path(__file__).parent / 'fixtures' / 'eop_svc'
    part = json.loads((fixture / '495012.json').read_bytes())['participation']
    older = {row['offer_id']: row['submitted_at'] for row in eop_offers.parse(495012, part)}
    current = json.loads((fixture / '495012-public-dates.json').read_bytes())
    assert all(older.values())
    assert {row['OfferId']: eop_offers.when(row['SubmissionDate']) for row in current} == older
    with pytest.raises(eop_offers.ShapeError, match='timezone'):
        eop_offers.when('2025-06-09T07:46:07.797')
