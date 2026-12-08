import contextlib
import json
import sys

import pytest

from ingest import eop_offers, run


@pytest.mark.parametrize(('status', 'code'), [(401, 77), (403, 77), (503, 1)])
def test_offers_cli_reports_refusal_to_the_service_manager(monkeypatch, capsys, status, code):
    def fail(conn, budget, stats):
        raise eop_offers.HTTPStatus(status)

    monkeypatch.setattr(sys, 'argv', ['run', '--step', 'eop-offers'])
    monkeypatch.setattr(run.db, 'job', lambda *args, **kwargs: contextlib.nullcontext((None, {})))
    monkeypatch.setattr(eop_offers, 'enqueue', lambda conn: 0)
    monkeypatch.setattr(eop_offers, 'work', fail)
    with pytest.raises(SystemExit) as result:
        run.main()
    assert result.value.code == code
    assert json.loads(capsys.readouterr().out)['ok'] is False
