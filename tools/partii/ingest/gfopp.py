"""Read the public report lists through the form used by the register."""
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup

from .parse import ShapeError, decode
from .registers import annual_reports

BASE = "https://gfopp.bulnao.government.bg"
FLAGS = {
    "isValidReportsOnDate": "on_time",
    "didNotProvideReports": "not_filed",
    "isValidReportsOutOfDate": "late",
    "isInValidReportsOnDate": "invalid",
}
LIST_URL = "/Public/Home/TradeRegistriesReports"
TABLE_URL = "/Public/Home/GetTradeRegistriesReports"


def year_links(page):
    links = {}
    for link in BeautifulSoup(decode(page), "html.parser").select("a.gfop-year-item"):
        path = urlsplit(link["href"])
        fields = parse_qs(path.query)
        if path.netloc or path.path != "/Public" or set(fields) != {"name"} or len(fields["name"]) != 1:
            raise ShapeError("непозната връзка към година")
        year = fields["name"][0]
        if len(year) != 4 or not year.isascii() or not year.isdecimal() or int(year) in links:
            raise ShapeError("невалидна или повторена година")
        links[int(year)] = link["href"]
    if not set(range(2011, 2026)).issubset(links):
        raise ShapeError("липсва година от публикувания обхват")
    return links


def categories(page):
    found = {}
    for link in BeautifulSoup(decode(page), "html.parser").select("a.gfop-report-item"):
        path = urlsplit(link["href"])
        fields = parse_qs(path.query)
        flag = set(fields) & FLAGS.keys()
        if path.netloc or path.path != LIST_URL or len(flag) != 1:
            raise ShapeError("непознат списък с отчети")
        flag = flag.pop()
        if set(fields) != {flag, "AnnualType.Id"} or fields[flag] != ["true"] or flag in found:
            raise ShapeError("грешни параметри на списък с отчети")
        found[flag] = link["href"]
    if found.keys() != FLAGS.keys():
        raise ShapeError("липсва списък с отчети")
    return found


def form(page, flag, year):
    soup = BeautifulSoup(decode(page), "html.parser")
    table = soup.select_one("#tradeRegistriesReports")
    if table is None or table.get("data-url") != TABLE_URL:
        raise ShapeError("липсва таблица за годишните отчети")
    data = {"draw": "1", "start": "0", "length": "1000"}
    for field in FLAGS:
        name = field[0].upper() + field[1:]
        node = soup.find("input", id=name)
        value = node.get("value", "") if node else ""
        if value.lower() != ("true" if field == flag else "false"):
            raise ShapeError("формата е за друга категория")
        data[f"model[{field}]"] = value
    for field in ("Id", "Name", "EndDate", "IsPublished"):
        node = soup.find("input", id="AnnualType_" + field)
        if not node or not node.get("value"):
            raise ShapeError("липсва годишен параметър")
        data[f"model[AnnualType][{field}]"] = node["value"] if field != "IsPublished" else "false"
    if data["model[AnnualType][Name]"] != str(year):
        raise ShapeError("формата е за друга година")
    token = soup.select_one('input[name="__RequestVerificationToken"]')
    if not token or not token.get("value"):
        raise ShapeError("липсва проверка на формата")
    data["__RequestVerificationToken"] = token["value"]
    return data


def read_lists(fetch):
    """Yield only complete years. Each row id is local to this register."""
    for year, url in sorted(year_links(fetch("/Public")).items()):
        result = []
        seen = set()
        for flag, path in categories(fetch(url)).items():
            data = form(fetch(path), flag, year)
            raw = fetch(TABLE_URL, data)
            records = annual_reports(raw)
            if seen.intersection(records):
                raise ShapeError("отчетът е в два списъка за същата година")
            seen.update(records)
            result.append((FLAGS[flag], raw, records))
        yield year, result



def snapshot(lists, reports):
    rows = {f"{year}/{category}": {"count": count} for year, category, count in lists}
    rows.update({f"{year}/{category}/{report_id}": {"party": party}
                 for year, category, report_id, party in reports})
    return rows


def current(conn, load_id):
    return snapshot(conn.execute("SELECT report_year, category, source_count FROM partii_src.annual_list WHERE load_id=%s", (load_id,)),
                    conn.execute("SELECT report_year, category, report_id, party FROM partii_src.annual_report WHERE load_id=%s", (load_id,)))


def load_years(conn, run, years, raw_dir):
    import json
    from . import pipeline
    lists, reports, answers = [], [], {}
    for year, groups in years:
        for category, raw, records in groups:
            answer = json.loads(raw)
            lists.append((year, category, answer["recordsTotal"]))
            reports.extend((year, category, key, party) for key, party in records.items())
            answers[f"{year}/{category}"] = answer
    rows = snapshot(lists, reports)
    archive = json.dumps(answers, ensure_ascii=False).encode()
    file = pipeline.save_raw(conn, run, "gfopp", "all", archive, raw_dir, "annual-lists.json", "application/json")

    def write(c, load_id, expected):
        with c.cursor() as cur:
            cur.executemany("INSERT INTO partii_src.annual_list VALUES (%s,%s,%s,%s)",
                            [(load_id, *row) for row in lists])
            cur.executemany("INSERT INTO partii_src.annual_report VALUES (%s,%s,%s,%s,%s)",
                            [(load_id, *row) for row in reports])
        if current(c, load_id) != expected:
            raise ShapeError("записаните годишни отчети се различават от източника")

    return pipeline.load(conn, run, "gfopp", "all", rows, write, current=current, raw_file_id=file.raw_file_id)


def refresh(conn, run, raw_dir):
    from .http import Client
    client = Client()
    def fetch(path, data=None):
        return client.request("GET" if data is None else "POST", BASE + path, data=data)
    try:
        years = list(read_lists(fetch))
    finally:
        client.close()
    return load_years(conn, run, years, raw_dir)
