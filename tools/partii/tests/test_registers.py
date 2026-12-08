import json
from datetime import date
from pathlib import Path

import pytest

from ingest.parse import ShapeError, Mismatch
from ingest.registers import annual_reports, court_register

FIX = Path(__file__).parent / "fixtures"
LATE = (FIX / "gfopp/2025-late.json").read_bytes()
COURT = (FIX / "sgs/register.html").read_bytes()


def test_reports_real_nonempty_and_empty():
    assert annual_reports(LATE) == {2803: "БАЛКАНСКА ДЕМОКРАТИЧНА ЛИГА", 2805: "ДВИЖЕНИЕ БЪЛГАРИЯ НА ГРАЖДАНИТЕ"}
    assert annual_reports((FIX / "gfopp/2025-invalid.json").read_bytes()) == {}


def test_reports_reconcile_and_reject_duplicates():
    answer = json.loads(LATE)
    answer["data"].pop()
    with pytest.raises(Mismatch, match="редовете"):
        annual_reports(json.dumps(answer).encode())
    answer["data"] *= 2
    with pytest.raises(Mismatch, match="повторен"):
        annual_reports(json.dumps(answer).encode())


def test_court_projects_only_case_party_date_statute():
    records = court_register(COURT)
    assert set(records) == {(1990, 94), (1990, 572)}
    assert records[1990, 94] == ("“ДЕМОКРАТИЧЕСКА ПАРТИЯ” ПП", date(1990, 3, 21),
                                 "https://sgs.justice.bg/upload/26554/94-90.pdf")


@pytest.mark.parametrize("bad", [COURT.split(b"</tbody>")[0], COURT.replace(b">572<", b">94<"),
                                  COURT.replace(b"/upload/", b"https://example.org/"),
                                  COURT.replace(b"<td ", b"<td></td><td ", 1)])
def test_court_rejects_truncation_duplicate_cases_and_shape_changes(bad):
    with pytest.raises(ShapeError):
        court_register(bad)


def test_subsidy_recipients_preserve_the_published_scope():
    from ingest.registers import subsidy_recipients
    text = (FIX / "bulnao-subsidii/2025.txt").read_text()
    rows = subsidy_recipients(text, 2025)
    assert len(rows) == 12 and rows[0] == "ПП „Българска социалистическа партия“"
    for broken in (text.replace("7.", "8."), text.split("Източник:")[0], text.replace("2025", "2024")):
        with pytest.raises(ShapeError):
            subsidy_recipients(broken, 2025)
