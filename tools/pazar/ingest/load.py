"""One day of "Колко струва" into the clean tables.

A price is a span (store, product, from_day, to_day, price): one row lasts while the price stays the same, a change
closes it and opens a new one. A span never crosses a month, so a day is read from one partition and a month can be
rebuilt alone. A chain that filed no usable file on a day does not close its spans: that day is a break, not a
vanished price (pazar.chain_day tells who filed).

The day is built in one transaction and checked against the file before it is committed: the rows that the spans
give back for the day must be, chain by chain, as many as the valid rows of the CSV and add up to the same prices.
The rows of the day pass through the landing table pazar_src.day_row, which is emptied in the same transaction.
"""
import collections
import datetime as dt
import json
import time

from . import config, parse, pipeline

CURRENCY_FROM = dt.date(2026, 1, 1)
IDENT_MASK = 255 & ~(parse.ROUNDED | parse.DECIMAL_COMMA | parse.JUMP)   # flags that make a span a different span
MATCH = """n.store_id = s.store_id AND n.product_id = s.product_id AND n.retail = s.retail
           AND n.promo IS NOT DISTINCT FROM s.promo AND n.category IS NOT DISTINCT FROM s.category
           AND (n.flags & %(mask)s) = (s.flags & %(mask)s)"""
MEMORY_DAYS = 7  # a chain's currency is remembered this long; after a longer break the date decides (EUR from 2026)
MIN_MATCHED = 5  # rows with an earlier price needed to find a change of currency (a few prices at the rate cannot be chance)
BAND = 0.015     # the euro rate is found when a price has moved by 1/1.95583 or by 1.95583 within this tolerance
DOWN = 1 / config.BGN_PER_EUR


class Mismatch(Exception):
    """What the spans give back for the day is not what the file holds: nothing is written."""


def default_currency(day):
    return "EUR" if day >= CURRENCY_FROM else "BGN"


def _ensure_chains(c, files, day):
    ids = {}
    for f in files:
        if not f.eik:
            continue
        row = c.execute(
            """INSERT INTO pazar.chain (eik, eik_valid, name, first_day) VALUES (%s, %s, %s, %s)
               ON CONFLICT (eik) DO UPDATE SET eik_valid = EXCLUDED.eik_valid,
                 name = CASE WHEN EXISTS (SELECT 1 FROM pazar.day WHERE status = 'built' AND day > EXCLUDED.first_day)
                             THEN pazar.chain.name ELSE EXCLUDED.name END,     -- the name of the newest day, not of a rebuilt older one
                 first_day = least(pazar.chain.first_day, EXCLUDED.first_day) RETURNING chain_id""",
            (f.eik, f.eik_valid, f.chain_name, day)).fetchone()
        ids[f.eik] = row[0]
    return ids


def _ensure_stores(c, chain_id, rows, day):
    have = {(p, n): i for i, p, n in c.execute("SELECT store_id, place_raw, name FROM pazar.store WHERE chain_id = %s", (chain_id,))}
    new = {}
    for r in rows:
        k = (r.place_raw, r.store)
        if k not in have and k not in new:
            new[k] = (r.ekatte, r.district)
    if new:
        with c.cursor() as cur:
            cur.executemany("INSERT INTO pazar.store (chain_id, place_raw, ekatte, district, name, first_day) VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                            [(chain_id, p, e, d, n, day) for (p, n), (e, d) in new.items()])
        have = {(p, n): i for i, p, n in c.execute("SELECT store_id, place_raw, name FROM pazar.store WHERE chain_id = %s", (chain_id,))}
    seen = {have[(r.place_raw, r.store)] for r in rows}
    c.execute("UPDATE pazar.store SET first_day = %s WHERE store_id = ANY(%s) AND first_day > %s", (day, list(seen), day))
    return have


def _ensure_products(c, r, chain_id, rows, day):
    """The chain's products by code. The name and the category are the last ones read: a day built after a later one (a
    month rebuilt) does not bring back an older name."""
    have = {code: (i, n, cat, fd) for i, code, n, cat, fd in
            c.execute("SELECT product_id, code, name, category, first_day FROM pazar.product WHERE chain_id = %s", (chain_id,))}
    seen = {}
    for row in rows:
        seen[row.code] = (row.name, row.category)          # the last row of the file wins
    new = [(chain_id, code, n, cat, day) for code, (n, cat) in seen.items() if code not in have]
    if new:
        with c.cursor() as cur:
            cur.executemany("INSERT INTO pazar.product (chain_id, code, name, category, first_day) VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING", new)
        have = {code: (i, n, cat, fd) for i, code, n, cat, fd in
                c.execute("SELECT product_id, code, name, category, first_day FROM pazar.product WHERE chain_id = %s", (chain_id,))}
    last = c.execute("SELECT max(day) FROM pazar.day WHERE status = 'built' AND day > %s", (day,)).fetchone()[0]
    if last is None:            # the newest day: its names are the last ones read
        changed = [(n, cat, have[code][0], code, have[code][1], have[code][2]) for code, (n, cat) in seen.items()
                   if code in have and (have[code][1] != n or have[code][2] != cat)]
        if changed:
            with c.cursor() as cur:
                cur.executemany("UPDATE pazar.product SET name = %s, category = %s WHERE product_id = %s", [(n, cat, i) for n, cat, i, *_ in changed])
                cur.executemany("""INSERT INTO ops.change_log (tool, source, ref, field, old, new, cause, run_id)
                                   VALUES ('pazar', 'kolkostruva', %s, %s, %s, %s, 'rewritten', %s)""",
                                [(f"{chain_id}/{code}", "name" if old_n != n else "category", old_n if old_n != n else str(old_c),
                                  n if old_n != n else str(cat), r.run_id) for n, cat, i, code, old_n, old_c in changed])
    earlier = [have[code][0] for code in seen if have[code][3] > day]
    if earlier:
        c.execute("UPDATE pazar.product SET first_day = %s WHERE product_id = ANY(%s)", (day, earlier))
    return {code: v[0] for code, v in have.items()}


def currencies(c, day, chain_ids, own):
    """{chain_id: (currency, matched, share, before)} of the chains of a day.

    The file has no currency mark, so it is found from the prices: the rows of the day are compared with the same store
    and product on the last day on which the chain filed a file of its own, within MEMORY_DAYS. A file that is a copy
    of another chain's file says nothing about the chain (comparing with one is how the change on 01.01 was missed), so
    it is neither compared nor used as the earlier day. `own` are the chains whose file of the day is their own."""
    refs = {cid: (ref_day, cur) for cid, ref_day, cur in c.execute(
        """SELECT DISTINCT ON (chain_id) chain_id, day, currency FROM pazar.chain_day
           WHERE chain_id = ANY(%s) AND day < %s AND day >= %s AND filed AND copy_of IS NULL ORDER BY chain_id, day DESC""",
        (chain_ids, day, day - dt.timedelta(days=MEMORY_DAYS))).fetchall()}
    compared = sorted(cid for cid in own if cid in refs)
    found = {}
    if compared:
        first = min(refs[cid][0] for cid in compared).replace(day=1)
        found = {cid: (m, dn, up) for cid, m, dn, up in c.execute(
            """SELECT r.chain_id, count(*), count(*) FILTER (WHERE n.retail::numeric / o.retail BETWEEN %(dlo)s AND %(dhi)s),
                      count(*) FILTER (WHERE n.retail::numeric / o.retail BETWEEN %(ulo)s AND %(uhi)s)
               FROM unnest(%(chains)s::integer[], %(refs)s::date[]) AS r(chain_id, ref_day)
               JOIN pazar.store st ON st.chain_id = r.chain_id
               JOIN pazar.price_span n ON n.store_id = st.store_id AND n.from_day BETWEEN %(ms)s AND %(d)s AND coalesce(n.to_day, 'infinity') >= %(d)s
               JOIN pazar.price_span o ON o.store_id = n.store_id AND o.product_id = n.product_id AND o.from_day BETWEEN %(first)s AND %(d)s
                    AND o.from_day >= date_trunc('month', r.ref_day)::date AND o.from_day <= r.ref_day AND coalesce(o.to_day, 'infinity') >= r.ref_day
               GROUP BY 1""",
            dict(chains=compared, refs=[refs[cid][0] for cid in compared], d=day, ms=day.replace(day=1), first=first,
                 dlo=DOWN * (1 - BAND), dhi=DOWN * (1 + BAND), ulo=config.BGN_PER_EUR * (1 - BAND), uhi=config.BGN_PER_EUR * (1 + BAND))).fetchall()}
    out = {}
    for cid in chain_ids:
        before = refs[cid][1] if cid in refs else default_currency(day)
        matched, dn, up = found.get(cid, (0, 0, 0))
        now_cur, share = before, None
        if matched >= MIN_MATCHED:
            if before == "BGN" and dn / matched >= 0.6:
                now_cur, share = "EUR", dn / matched
            elif before == "EUR" and up / matched >= 0.6:
                now_cur, share = "BGN", up / matched
        out[cid] = (now_cur, matched or None, share, before)
    return out


def recurrency(c, r, first=None, last=None):
    """The currency of every built day found again, in order, from the spans already built (no file is read). Returns
    what changed. The daily observations depend on it and are built again after it (gold --rebuild)."""
    days = [x for (x,) in c.execute("""SELECT day FROM pazar.day WHERE status = 'built' AND (%s::date IS NULL OR day >= %s)
                                       AND (%s::date IS NULL OR day <= %s) ORDER BY day""", (first, first, last, last))]
    changed = []
    for day in days:
        with c.transaction():
            c.execute("SET LOCAL max_parallel_workers_per_gather = 0")
            rows = {cid: (cur, filed, copy_of) for cid, cur, filed, copy_of in
                    c.execute("SELECT chain_id, currency, filed, copy_of FROM pazar.chain_day WHERE day = %s", (day,))}
            own = [cid for cid, (_, filed, copy_of) in rows.items() if filed and copy_of is None]
            for cid, (cur, matched, share, _) in currencies(c, day, sorted(rows), own).items():
                c.execute("UPDATE pazar.chain_day SET currency = %s, matched = %s, switch_share = %s WHERE day = %s AND chain_id = %s",
                          (cur, matched, share, day, cid))
                if cur != rows[cid][0]:
                    pipeline.log_change(c, r, "kolkostruva", f"{day}/{cid}", "currency", rows[cid][0], cur, "rewritten")
                    changed.append((str(day), cid, rows[cid][0], cur))
    return dict(days=len(days), changed=len(changed), first=changed[0][0] if changed else None, problems=[])


CLOSED = "CREATE TEMP TABLE IF NOT EXISTS pz_closed (store_id integer NOT NULL, product_id integer NOT NULL, retail integer NOT NULL)"


def build_day(c, r, day, parsed, sha, zip_path, zip_bytes, load_id, note=None, replace=False):
    """Builds the day in the clean tables. `c` is in autocommit mode or inside the transaction of the day's load.
    Returns the report; raises Mismatch before committing."""
    t0 = time.monotonic()
    marks = {}

    def mark(name):
        marks[name] = round(time.monotonic() - t0 - sum(marks.values()), 1)
    ms = day.replace(day=1)
    prev = day - dt.timedelta(days=1)
    mask = IDENT_MASK
    with c.transaction():
        c.execute("SET LOCAL work_mem = '256MB'")
        c.execute("SET LOCAL max_parallel_workers_per_gather = 0")     # each worker would take its own work_mem
        c.execute("SET LOCAL synchronous_commit = off")
        if replace:
            for t in ("pazar.chain_day", "pazar.day"):
                c.execute(f"DELETE FROM {t} WHERE day = %s", (day,))
        elif c.execute("SELECT 1 FROM pazar.day WHERE day = %s", (day,)).fetchone():
            raise Mismatch("Денят вече е построен: " + str(day))
        later = c.execute("SELECT max(day) FROM pazar.day WHERE status = 'built' AND day > %s AND day < %s",
                          (day, (ms + dt.timedelta(days=32)).replace(day=1))).fetchone()[0]
        if later and not replace:
            raise Mismatch(f"Има по-нов построен ден в месеца ({later}): месецът се строи наново")
        c.execute("SELECT pazar.ensure_month(%s)", (day,))
        c.execute(CLOSED)
        c.execute("TRUNCATE pazar_src.day_row, pz_closed")
        chain_ids = _ensure_chains(c, parsed.files, day)
        filing = {f.eik: f for f in parsed.files if f.eik and f.rows and not f.error}
        expect = {}
        anomalies = collections.Counter()
        n_stores = 0
        for eik, f in filing.items():
            cid = chain_ids[eik]
            stores = _ensure_stores(c, cid, f.rows, day)
            products = _ensure_products(c, r, cid, f.rows, day)
            n_stores += len({(x.place_raw, x.store) for x in f.rows})
            tot_r = tot_p = 0
            with c.cursor() as cur, cur.copy("COPY pazar_src.day_row (load_id, chain_id, store_id, product_id, retail, promo, category, flags) FROM STDIN") as cp:
                for x in f.rows:
                    cp.write_row((load_id, cid, stores[(x.place_raw, x.store)], products[x.code], x.retail, x.promo, x.category, x.flags))
                    tot_r += x.retail
                    tot_p += x.promo or 0
                    for bit, name in parse.FLAG_NAMES.items():
                        if x.flags & bit:
                            anomalies[name] += 1
            expect[cid] = (len(f.rows), tot_r, tot_p)
        filing_ids = sorted(expect)
        mark("stage")
        c.execute("ANALYZE pazar_src.day_row")
        mark("analyze")
        p = dict(d=day, prev=prev, ms=ms, mask=mask, chains=filing_ids)
        # spans of the filing chains whose price is not in today's file end yesterday
        if day == ms:
            pms = (prev.replace(day=1))
            c.execute("""INSERT INTO pz_closed SELECT s.store_id, s.product_id, s.retail FROM pazar.price_span s
                         JOIN pazar.store st USING (store_id)
                         WHERE s.from_day >= %s AND s.from_day < %s AND coalesce(s.to_day, 'infinity') >= %s AND st.chain_id = ANY(%s)""",
                      (pms, ms, prev, filing_ids))
        closed = c.execute(f"""WITH closed AS (
              UPDATE pazar.price_span s SET to_day = %(prev)s FROM pazar.store st
              WHERE st.store_id = s.store_id AND st.chain_id = ANY(%(chains)s) AND s.to_day IS NULL
                AND s.from_day >= %(ms)s AND s.from_day < %(d)s
                AND NOT EXISTS (SELECT 1 FROM pazar_src.day_row n WHERE {MATCH})
              RETURNING s.store_id, s.product_id, s.retail)
            INSERT INTO pz_closed SELECT * FROM closed""", p).rowcount
        c.execute("ANALYZE pz_closed")
        mark("close")
        opened = c.execute(f"""WITH jumped AS (
              SELECT DISTINCT n.store_id, n.product_id FROM pazar_src.day_row n JOIN pz_closed k
                ON k.store_id = n.store_id AND k.product_id = n.product_id AND (n.retail >= 5 * k.retail OR 5 * n.retail <= k.retail))
            INSERT INTO pazar.price_span (store_id, product_id, from_day, to_day, retail, promo, category, flags)
            SELECT n.store_id, n.product_id, %(d)s, NULL, n.retail, n.promo, n.category,
                   (n.flags | CASE WHEN j.store_id IS NULL THEN 0 ELSE {parse.JUMP} END)::smallint
            FROM pazar_src.day_row n LEFT JOIN jumped j ON j.store_id = n.store_id AND j.product_id = n.product_id
            WHERE NOT EXISTS (SELECT 1 FROM pazar.price_span s WHERE s.to_day IS NULL AND s.from_day >= %(ms)s AND s.from_day < %(d)s
                              AND s.store_id = n.store_id AND s.product_id = n.product_id AND {MATCH})""", p).rowcount
        mark("open")
        # reconcile: what the spans return for the day is what the file holds
        got = {cid: (n, rt, pr) for cid, n, rt, pr in c.execute(
            """SELECT st.chain_id, count(*), sum(s.retail), coalesce(sum(s.promo), 0) FROM pazar.price_span s JOIN pazar.store st USING (store_id)
               WHERE s.from_day >= %s AND s.from_day <= %s AND coalesce(s.to_day, 'infinity') >= %s AND st.chain_id = ANY(%s) GROUP BY 1""",
            (ms, day, day, filing_ids))}
        for cid, want in expect.items():
            if got.get(cid) != want:
                raise Mismatch(f"Сверка {day}, верига {cid}: от интервалите {got.get(cid)}, във файла {want}")
        pipeline.record_check(c, r, "day_matches_file", sum(v[0] for v in expect.values()), sum(v[0] for v in got.values()), str(day))
        mark("reconcile")
        # chain_day, the day
        switched = []
        in_day = {chain_ids[f.eik]: f for f in parsed.files if f.eik}
        cur_of = currencies(c, day, sorted(in_day), [cid for cid, f in in_day.items() if f.rows and not f.error and not f.copy_of])
        mark("currency")
        with c.cursor() as cur:
            for f in parsed.files:
                if not f.eik:
                    continue
                cid = chain_ids[f.eik]
                now_cur, matched, share, before = cur_of[cid]
                if now_cur != before:
                    switched.append((f.chain_name, before, now_cur))
                filed = bool(f.rows) and not f.error
                cur.execute("""INSERT INTO pazar.chain_day (day, chain_id, file_name, delimiter, bom, encoding, truncated, records, valid, dups, bad, stores,
                               filed, error, copy_of, currency, matched, switch_share) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                            (day, cid, f.member, f.delimiter, f.bom, f.encoding, f.truncated, f.records, len(f.rows), f.dups, len(f.bad),
                             len({(x.place_raw, x.store) for x in f.rows}), filed, f.error, f.copy_of, now_cur, matched, share))
        reasons = collections.Counter(b[1] for f in parsed.files for b in f.bad)
        copies = [(f.chain_name, f.copy_of) for f in parsed.files if f.copy_of]
        report = dict(day=str(day), files=len(parsed.files), chains=len(filing), stores=n_stores, records=parsed.records,
                      valid=parsed.valid, dups=parsed.dups, bad=parsed.bad, blank=parsed.blank, spans_opened=opened,
                      spans_closed=closed, anomalies=dict(anomalies), bad_reasons=dict(reasons.most_common(12)),
                      copies=copies, currency_switch=switched, secs=round(time.monotonic() - t0, 1), timings=marks)
        c.execute("""INSERT INTO pazar.day (day, status, load_id, zip_sha256, zip_path, zip_bytes, files, chains, stores, records, valid, dups, bad, blank,
                     spans_opened, spans_closed, anomalies, note, build_secs) VALUES (%s,'built',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                  (day, load_id, sha, zip_path, zip_bytes, len(parsed.files), len(filing), n_stores, parsed.records, parsed.valid, parsed.dups,
                   parsed.bad, parsed.blank, opened, closed, json.dumps({"flags": dict(anomalies), "bad_reasons": dict(reasons), "copies": copies,
                                                                          "currency_switch": switched}, ensure_ascii=False),
                   note, report["secs"]))
        c.execute("TRUNCATE pazar_src.day_row, pz_closed")
    return report


def analyze(c, day):
    """The statistics the later joins (the daily observations) are planned with. Outside the transaction of the day."""
    c.execute(f"ANALYZE pazar.price_span_{day:%Y%m}")
