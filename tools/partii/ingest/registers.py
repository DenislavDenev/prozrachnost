"""Public party registers. Source identifiers have meaning only within their own register."""
import re
from datetime import datetime
from urllib.parse import quote

from bs4 import BeautifulSoup

from .parse import Mismatch, ShapeError, clean, decode, table


def annual_reports(raw):
    answer = table(raw, [{"id", "tradeRegistiesName"}], extra=("additionalParameters",))
    if (answer["additionalParameters"] is not None or type(answer["draw"]) is not int
            or type(answer["recordsFiltered"]) is not int):
        raise ShapeError("непознати параметри на списъка с отчети")
    rows = {}
    for record in answer["data"]:
        key, party = record["id"], clean(record["tradeRegistiesName"])
        if type(key) is not int or key <= 0 or not isinstance(party, str) or not party:
            raise ShapeError("липсва номер или наименование на партията")
        if key in rows:
            raise Mismatch("повторен номер в списъка с отчети")
        rows[key] = party
    return rows


COURT_HEADER = ["Ф.дело", "Год.", "Наименование", "С-в", "Дата на рег-ция", "Представляващи", "", ""]


def court_register(raw):
    page = decode(raw)
    if "</tbody>" not in page or "</table>" not in page:
        raise ShapeError("отрязана таблица на СГС")
    soup = BeautifulSoup(page, "html.parser")
    tables = soup.select("table#tablepress-6")
    if len(tables) != 1:
        raise ShapeError("липсва еднозначна таблица на СГС")
    register = tables[0]
    headings = [[c.get_text(" ", strip=True) for c in r.find_all("th")] for r in register.select("thead tr")]
    if headings != [COURT_HEADER, [""] * 8]:
        raise ShapeError("променени колони на СГС")
    rows = {}
    for row in register.select("tbody > tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) != 8:
            raise ShapeError("липсваща или непозната колона на СГС")
        case, year, party = [clean(c.get_text(" ", strip=True)) for c in cells[:3]]
        if not case.isdecimal() or not re.fullmatch(r"[0-9]{4}", year) or not party:
            raise ShapeError("невалидно дело, година или име")
        try:
            date = datetime.strptime(cells[4].get_text(strip=True), "%d.%m.%Y").date()
        except ValueError as exc:
            raise ShapeError("невалидна дата на регистрация") from exc
        links = cells[7].select("a[href]")
        if len(links) != 1 or links[0].get_text(strip=True) != "Устав":
            raise ShapeError("липсва еднозначен устав")
        path = links[0]["href"]
        if not re.fullmatch(r"/upload/[0-9]+/[^/?#]+\.pdf", path, re.I):
            raise ShapeError("непозната връзка към устав")
        key = (int(year), int(case))
        if key in rows:
            raise Mismatch("повторено фирмено дело за годината")
        rows[key] = (party, date, "https://sgs.justice.bg" + quote(path, safe="/%"))
    if not rows:
        raise ShapeError("празен регистър на СГС")
    return rows


def subsidy_recipients(text, year):
    """The numbered annual list gives only the recipients, with no monetary values."""
    lines = [clean(line) for line in text.splitlines() if line.strip()]
    try:
        start = next(i for i, line in enumerate(lines) if re.match(r"^1\.", line))
        end = next(i for i, line in enumerate(lines) if line.startswith("Източник:"))
    except StopIteration as exc:
        raise ShapeError("непълна таблица за субсидиите") from exc
    title = f"Списък на политическите партии, получили държавна субсидия през {year} година № по ред Политическа партия"
    if " ".join(lines[:start]) != title or end <= start:
        raise ShapeError("непозната година или колони на списъка за субсидии")
    rows = []
    for expected, line in enumerate(lines[start:end], 1):
        m = re.fullmatch(r"(\d+)\. (ПП „.+“)", line)
        if not m or int(m[1]) != expected or m[2] in rows:
            raise Mismatch("непознат, повторен или пропуснат ред за субсидия")
        rows.append(m[2])
    return rows
