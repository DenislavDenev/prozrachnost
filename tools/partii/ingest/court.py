"""Load only the public registration facts. The court page also contains addresses."""
import json

from . import pipeline
from .http import Client
from .registers import court_register
from .parse import Mismatch

URL = "https://sgs.justice.bg/bg/14755"


def snapshot(records):
    return {f"{year}/{number}": {"party": party, "registered_on": day.isoformat(), "statute_url": statute}
            for year, number, party, day, statute in records}


def current(conn, load_id):
    return snapshot(conn.execute("""SELECT case_year, case_number, party, registered_on, statute_url
                                    FROM partii_src.court_party WHERE load_id=%s""", (load_id,)))


def load(conn, run, body, raw_dir):
    records = [(*key, *row) for key, row in court_register(body).items()]
    rows = snapshot(records)
    projected = json.dumps(rows, ensure_ascii=False).encode()
    file = pipeline.save_raw(conn, run, "sgs", "register", projected, raw_dir, "court-public-fields.json", "application/json")

    def write(c, load_id, expected):
        with c.cursor() as cur:
            cur.executemany("INSERT INTO partii_src.court_party VALUES (%s,%s,%s,%s,%s,%s)",
                            [(load_id, *record) for record in records])
        if current(c, load_id) != expected:
            raise Mismatch("записаните регистрации се различават от СГС")

    return pipeline.load(conn, run, "sgs", "register", rows, write, current=current, raw_file_id=file.raw_file_id)


def refresh(conn, run, raw_dir):
    client = Client()
    try:
        body = client.get(URL)
    finally:
        client.close()
    return load(conn, run, body, raw_dir)
