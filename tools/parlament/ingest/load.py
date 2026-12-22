"""The import: the roster, then every sitting of the months asked for, each checked before it is written.

Every sitting is kept with its stenogram (speech by speech), its video and, before 1992, its scanned stenogram.
Its votes are written only when its roll call, counted by group, is the file by group for every item and group
(parse.check). Its raw files are kept by sha256; the same files again change nothing. New files with fewer items or
votes than we hold, or a stenogram with fewer speeches, are `held`: they replace ours only when a read at least a
day later gives the same. A sitting that leaves the list of its month is never deleted here.
"""
import datetime as dt
import hashlib
import urllib.parse

from . import db, http, parse, pipeline, stats
from .config import API, RAW, SITE, TOOL

SOURCE = "parliament"
CONFIRM_AFTER = dt.timedelta(days=1)


def save_raw(conn, ref, name, raw):
    """Keep an answer under raw/<sha256[:2]>/<sha256>-<name> (once for the same content) and record the read in
    ops.raw_file and ops.fetch. -> its sha256."""
    return pipeline.save_raw(conn, db.current(), SOURCE, ref, raw, RAW, name=name).sha256


def state(conn, ref, **kw):
    """Upsert parlament_src.read_state; `now` in a value means the current time."""
    cols = ["last_read", *kw]
    vals = ["now()", *("now()" if v == "now" else "%s" for v in kw.values())]
    conn.execute(f"""INSERT INTO parlament_src.read_state (source, ref, {', '.join(cols)}) VALUES (%s, %s, {', '.join(vals)})
                     ON CONFLICT (source, ref) DO UPDATE SET {', '.join(f'{c} = EXCLUDED.{c}' for c in cols)}""",
                 (SOURCE, ref, *(v for v in kw.values() if v != "now")))


# ---------- the roster ----------

def roster(conn, stats_, get=None):
    """The current assembly's MPs: profile, group, constituency. Rows are added and updated, never removed (an MP
    who leaves stays in the assembly's history)."""
    get = get or http.get
    raw = get(f"{API}/coll-list-ns/bg")
    got = parse.roster(raw)
    with conn.transaction():
        save_raw(conn, "roster", "coll-list-ns.json", raw)
        old = {r[0]: r[1:] for r in conn.execute(
            "SELECT profile, name, grp_name, district, since FROM parlament.roster WHERE assembly = %s", (got["assembly"],))}
        for m in got["mps"]:
            new = (m["name"], m["group"], m["district"], m["since"])
            if old.get(m["profile"]) == new:
                continue
            if m["profile"] in old:
                for f, a, b in zip(("name", "grp_name", "district", "since"), old[m["profile"]], new):
                    if a != b:
                        db.log_change(conn, SOURCE, f"roster/{got['assembly']}/{m['profile']}", f, a, b, "rewritten")
            elif old:
                db.log_change(conn, SOURCE, f"roster/{got['assembly']}/{m['profile']}", None, None, m["name"], "new-record")
            conn.execute("""INSERT INTO parlament.roster VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (assembly, profile)
                            DO UPDATE SET name = EXCLUDED.name, grp_name = EXCLUDED.grp_name, district = EXCLUDED.district,
                            since = EXCLUDED.since""", (got["assembly"], m["profile"], *new))
        state(conn, "roster", status="ok", error=None, last_ok="now", rows=len(got["mps"]))
    stats_.update(assembly=got["assembly"], mps=len(got["mps"]))
    return stats_


# ---------- the sittings ----------

def hold(conn, ref, sha, rows, old, new):
    """The smaller answer waits in ops.hold: True while it must (first seen, or seen less than CONFIRM_AFTER ago), False
    when a later read gave the same (then it replaces ours, logged as confirmed)."""
    held = conn.execute("SELECT content_sha256, first_at <= now() - %s FROM ops.hold WHERE tool = %s AND source = %s AND ref = %s",
                        (CONFIRM_AFTER, TOOL, SOURCE, ref)).fetchone()
    if not held or held[0] != sha:
        conn.execute("""INSERT INTO ops.hold (tool, source, ref, content_sha256, rows, reason, first_at) VALUES (%s,%s,%s,%s,%s,%s,now())
                        ON CONFLICT (tool, source, ref) DO UPDATE SET content_sha256 = EXCLUDED.content_sha256, rows = EXCLUDED.rows,
                        reason = EXCLUDED.reason, first_at = now()""",
                     (TOOL, SOURCE, ref, sha, rows, f"новото четене има {new}, пазеното {old}"))
        db.log_change(conn, SOURCE, ref, "rows", old, new, "held")
        return True
    if not held[1]:
        return True
    db.log_change(conn, SOURCE, ref, "rows", old, new, "confirmed")
    conn.execute("DELETE FROM ops.hold WHERE tool = %s AND source = %s AND ref = %s", (TOOL, SOURCE, ref))
    return False


def months(first, last):
    y, m = first
    while (y, m) <= last:
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def load(conn, stats_, first=None, get=None, today=None):
    """Every sitting of the months from `first` (year, month) to this one. Without `first`: from the month before the
    last sitting we hold, so a late file or a correction is read again. -> stats with `problems`."""
    get = get or http.get
    today = today or dt.date.today()
    if first is None:
        last = conn.execute("SELECT max(date) FROM parlament.sitting WHERE iv_sha IS NOT NULL").fetchone()[0]
        last = last or today
        first = (last.year - (last.month == 1), 12 if last.month == 1 else last.month - 1)
    out, problems, touched = {}, [], set()
    stats_["since"] = dt.date(*first, 1)   # the sittings of these months are the only ones this run can change
    for y, m in months(first, (today.year, today.month)):
        ref = f"month/{y}-{m:02d}"
        try:
            listed = parse.sittings(get(f"{API}/archive-period/bg/Pl_StenV/{y}/{m}/0/0"))
        except (http.Gone, parse.ShapeError) as e:
            state(conn, ref, status="invalid", error=str(e)[:2000])
            problems.append(f"Парламент: списъкът на заседанията за {m:02d}.{y}: {e}")
            continue
        state(conn, ref, status="ok", error=None, last_ok="now", rows=len(listed))
        for sid, day in listed:
            try:
                got, assembly = sitting(conn, sid, get)
            except http.Failed as e:                # the source cannot answer for this sitting (500 every time)
                got, assembly = "no-answer", None
                state(conn, f"sten/{sid}", status="no-answer", error=str(e)[:2000])
            except (http.Gone, parse.ShapeError) as e:
                got, assembly = "invalid", None
                state(conn, f"sten/{sid}", status="invalid", error=str(e)[:2000])
            out[got] = out.get(got, 0) + 1
            if got == "stored":
                touched.add(assembly)
            # a sitting the source cannot answer is a problem while it is recent; the old ones are known (/sources)
            if got == "invalid" or got == "no-answer" and day >= today - dt.timedelta(days=60):
                err = conn.execute("SELECT error FROM parlament_src.read_state WHERE source = %s AND ref = %s", (SOURCE, f"sten/{sid}")).fetchone()
                problems.append(f"Парламент: заседание {sid}: {err[0]}")
    if touched:
        stats.rebuild(conn, sorted(touched))
    stats_.update(sittings=out, rebuilt=sorted(touched), problems=problems)
    return stats_


def recheck(conn, stats_, get=None):
    """Read again every sitting that was refused or had no files (after the parser learns a new layout), then give
    every assembly its groups' one code and rebuild what the pages read."""
    get = get or http.get
    out, problems, touched = {}, [], set()
    for sid, in conn.execute("""SELECT substr(ref, 6)::int FROM parlament_src.read_state WHERE source = %s AND ref ~ '^sten/[0-9]+$'
                                AND status IN ('invalid', 'no-files') ORDER BY 1""", (SOURCE,)).fetchall():
        try:
            got, assembly = sitting(conn, sid, get)
        except http.Failed as e:
            got, assembly = "no-answer", None
            state(conn, f"sten/{sid}", status="no-answer", error=str(e)[:2000])
        except (http.Gone, parse.ShapeError) as e:
            got, assembly = "invalid", None
            state(conn, f"sten/{sid}", status="invalid", error=str(e)[:2000])
        out[got] = out.get(got, 0) + 1
        if got == "invalid":
            problems.append(f"Парламент: заседание {sid}: " + conn.execute(
                "SELECT error FROM parlament_src.read_state WHERE source = %s AND ref = %s", (SOURCE, f"sten/{sid}")).fetchone()[0])
    everyone = [a for a, in conn.execute("SELECT DISTINCT assembly FROM parlament.sitting ORDER BY 1")]
    stats.rebuild(conn, everyone)
    stats_.update(sittings=out, rebuilt=everyone, problems=problems)
    return stats_


def sitting(conn, sid, get):
    """Read one sitting, its stenogram and its vote files. -> (outcome of the votes, assembly): stored | unchanged |
    no-votes (the sitting has no vote file: before 07.2009, or none published) | no-files (vote files, none readable) |
    held | invalid (the files do not add up; the reason is in parlament_src.read_state). The stenogram is written apart
    (steno()), whatever the votes are.

    Every CSV of the sitting is read and told apart by its content (parse.kind), not its name. The day is the
    content's too: the items of the file by group carry their date and must be of the sitting's day (a name can be
    wrong: 17.09.2026 has "gv170626"); a roll call has no date, one of another day does not add up with the file by
    group (12.2023: the roll call of 1.12 under 11.12), and the name of such a file is said in the reason. The same
    file twice is one file. When a kind has two different files, the first pair that adds up is taken."""
    ref = f"sten/{sid}"
    raw = get(f"{API}/pl-sten/{sid}")
    s = parse.sitting(raw)
    if s["id"] != sid:
        raise parse.ShapeError(f"asked for sitting {sid}, got {s['id']}")
    with conn.transaction():
        save_raw(conn, ref, "pl-sten.json", raw)
        conn.execute("""INSERT INTO parlament.sitting (id, date, assembly, heading, video, pdf) VALUES (%s,%s,%s,%s,%s,%s)
                        ON CONFLICT (id) DO UPDATE SET date = EXCLUDED.date, assembly = coalesce(EXCLUDED.assembly, parlament.sitting.assembly),
                        heading = EXCLUDED.heading, video = EXCLUDED.video, pdf = EXCLUDED.pdf""",
                     (sid, s["date"], s["assembly"], s["heading"], s["video"] or None, s["pdf"]))
        if s["assembly"] is None:
            date_sittings(conn)
        assembly = conn.execute("SELECT assembly FROM parlament.sitting WHERE id = %s", (sid,)).fetchone()[0]
    why = []
    try:
        with conn.transaction():
            steno(conn, sid, assembly, s["body"])
    except parse.ShapeError as e:      # the votes do not wait for a stenogram we cannot read; it is said
        why.append(f"стенограмата: {e}")
    if not s["files"]:
        state(conn, ref, status="no-votes", error="; ".join(why) or None, last_ok="now", rows=0)
        return "no-votes", assembly
    s["assembly"] = assembly
    found, unread = {"gv": {}, "iv": {}}, []
    for path in sorted(s["files"], reverse=True):              # the newest upload first (the name starts with its time)
        named = parse.file_date(path)
        if named not in (None, s["date"]):
            why.append(f"{path.rsplit('/', 1)[-1]}: името е за {named:%d.%m.%Y}")
        try:
            body = parse.sheet(get(SITE + urllib.parse.quote(path)))
            k = parse.kind(body) if body.strip() else None
        except parse.ShapeError as e:
            k, reason = None, str(e)
        else:
            reason = "празен" if not body.strip() else "непознат вид файл"
        if k is None:
            why.append(f"{path.rsplit('/', 1)[-1]}: {reason}")
            continue
        if k == "gv":
            try:
                days = {it["at"].date() for it in parse.groups(body).values()}
            except parse.ShapeError as e:      # another file by group of the sitting may read (03.04.2020)
                unread.append(f"{path.rsplit('/', 1)[-1]}: {e}")
                continue
            if days != {s["date"]}:
                why.append(f"{path.rsplit('/', 1)[-1]}: гласуванията в него са от {', '.join(f'{d:%d.%m.%Y}' for d in sorted(days))}")
                continue
        found[k].setdefault(hashlib.sha256(body).hexdigest(), (path, body))
    if unread and not found["gv"]:      # none reads: refused and reported, not a sitting without files
        raise parse.ShapeError("; ".join(unread + why))
    why += unread
    if not (found["gv"] and found["iv"]):
        missing = " и ".join(x for x, k in (("по групи", "gv"), ("поименно", "iv")) if not found[k])
        state(conn, ref, status="no-files", error="; ".join([f"няма четим файл {missing}", *why])[:2000], last_ok="now", rows=0)
        return "no-files", s["assembly"]
    tried = []
    for gsha, (gpath, gv) in found["gv"].items():
        for isha, (ipath, iv) in found["iv"].items():
            if conn.execute("SELECT 1 FROM parlament.sitting WHERE id = %s AND gv_sha = %s AND iv_sha = %s", (sid, gsha, isha)).fetchone():
                state(conn, ref, status="ok", error=None, last_ok="now")
                return "unchanged", s["assembly"]
            try:
                items = parse.groups(gv)
                votes, aside = parse.split_shifted(items, parse.rollcall(iv))
                bad, notes = parse.check(items, votes, {mp: g for mp, (_, g) in aside.items()})
            except parse.ShapeError as e:      # a file of this pair cannot be read: the next pair
                bad = [str(e)]
            tried.append(bad)
            if not bad:
                break
        if not tried[-1]:
            break
    if tried[-1]:
        state(conn, ref, status="invalid", error="; ".join([*tried[0][:5], *why])[:2000])
        return "invalid", s["assembly"]
    held_sha = f"{gsha}:{isha}"
    s["gv"], s["iv"] = gpath, ipath
    note = (f"Знаците на {', '.join(n for n, _ in aside.values())} в поименното гласуване на Народното събрание са "
            f"разместени; гласовете {'му' if len(aside) == 1 else 'им'} от този ден не са показани, а резултатите са от "
            f"гласуването по групи." if aside else None)
    with conn.transaction():
        save_raw(conn, f"{ref}/gv", s["gv"].rsplit("/", 1)[-1], gv)
        save_raw(conn, f"{ref}/iv", s["iv"].rsplit("/", 1)[-1], iv)
        n_items, n_votes = conn.execute("""SELECT (SELECT count(*) FROM parlament.item WHERE sitting = %s),
                                                  (SELECT count(*) FROM parlament.vote WHERE sitting = %s)""", (sid, sid)).fetchone()
        if (len(items) < n_items or len(votes) < n_votes) and hold(conn, ref, held_sha, len(votes), n_votes, len(votes)):
            state(conn, ref, status="held", error=f"новите файлове имат {len(items)} точки и {len(votes)} гласа, "
                                                   f"пазените {n_items} и {n_votes}")
            return "held", s["assembly"]
        conn.execute("DELETE FROM ops.hold WHERE tool = %s AND source = %s AND ref = %s", (TOOL, SOURCE, ref))
        write(conn, sid, s["assembly"], items, votes, notes, logged=n_votes > 0)
        conn.execute("UPDATE parlament.sitting SET gv = %s, iv = %s, gv_sha = %s, iv_sha = %s, note = %s WHERE id = %s",
                     (gpath, ipath, gsha, isha, note, sid))
        state(conn, ref, status="ok", error=None, last_ok="now", last_change="now", rows=len(votes))
    return "stored", s["assembly"]


def write(conn, sid, assembly, items, votes, notes, logged):
    """Replace the sitting's items and votes; when we held it before, every changed vote is a line in the log.
    `notes` {item: text}: where the roll call differs a little from the file by group (parse.check)."""
    old = {}
    if logged:
        old = {(i, mp): c for i, mp, c in conn.execute("SELECT item, mp, code FROM parlament.vote WHERE sitting = %s", (sid,))}
        new = {(item, no): code for no, _, _, item, code in votes}
        for k in sorted(old.keys() | new.keys()):
            if old.get(k) != new.get(k):
                db.log_change(conn, SOURCE, f"sten/{sid}/{k[0]}/{k[1]}", "code", old.get(k), new.get(k),
                              "rewritten" if k in old and k in new else "new-record" if k in new else "removed")
    conn.execute("DELETE FROM parlament.item WHERE sitting = %s", (sid,))
    with conn.cursor().copy("COPY parlament.item (sitting, no, kind, at, topic, yes, no_, abstain, voted, present, listed, mismatch) FROM STDIN") as cp:
        for no, it in sorted(items.items()):
            counts = (*it["total"], None, None) if it["kind"] == "vote" else (None, None, None, None, *it["total"])
            cp.write_row((sid, no, it["kind"], it["at"], it["topic"], *counts, notes.get(no)))
    with conn.cursor().copy("COPY parlament.item_group (sitting, no, grp, yes, no_, abstain, voted, present, listed) FROM STDIN") as cp:
        for no, it in sorted(items.items()):
            for g, c in it["groups"].items():
                c = c or (None,) * (4 if it["kind"] == "vote" else 2)   # an empty row in the file by group: no numbers
                cp.write_row((sid, no, g, *((*c, None, None) if it["kind"] == "vote" else (None, None, None, None, *c))))
    names = {no: name for no, name, *_ in votes}
    was = dict(conn.execute("SELECT no, name FROM parlament.mp WHERE assembly = %s AND no = ANY(%s)", (assembly, list(names))))
    for no, name in names.items():
        if was.get(no) == name:
            continue
        if no in was:
            db.log_change(conn, SOURCE, f"mp/{assembly}/{no}", "name", was[no], name, "rewritten")
        conn.execute("""INSERT INTO parlament.mp VALUES (%s,%s,%s) ON CONFLICT (assembly, no) DO UPDATE SET name = EXCLUDED.name""",
                     (assembly, no, name))
    with conn.cursor().copy("COPY parlament.vote (sitting, item, mp, grp, code) FROM STDIN") as cp:
        for no, _, g, item, code in votes:
            cp.write_row((sid, item, no, g, code))


def date_sittings(conn):
    """The assembly of a sitting whose heading does not name it (before 2009): the last one begun by its day."""
    conn.execute("""UPDATE parlament.sitting s SET assembly = (SELECT a.no FROM parlament.assembly a WHERE a.start <= s.date
                                                           ORDER BY a.start DESC LIMIT 1)
                    WHERE s.assembly IS NULL""")


def steno(conn, sid, assembly, body):
    """The stenogram speech by speech (parse.speeches), replaced when its text changes; one with fewer speeches than
    ours waits for a second read. Not published yet (a notice instead): nothing. -> stored | unchanged | held | None."""
    sp = parse.speeches(body)
    if not sp:
        return None
    sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
    old_sha, old_n = conn.execute("""SELECT steno_sha, (SELECT count(*) FROM parlament.speech WHERE sitting = %s)
                                     FROM parlament.sitting WHERE id = %s""", (sid, sid)).fetchone()
    if old_sha == sha:
        return "unchanged"
    ref = f"sten/{sid}/text"
    if old_sha and len(sp) < old_n and hold(conn, ref, sha, len(sp), old_n, len(sp)):
        return "held"
    if old_sha:
        db.log_change(conn, SOURCE, ref, "speeches", old_n, len(sp), "rewritten")
    conn.execute("DELETE FROM parlament.speech WHERE sitting = %s", (sid,))
    with conn.cursor().copy("COPY parlament.speech (sitting, no, role, name, note, grp, text) FROM STDIN") as cp:
        for x in sp:
            cp.write_row((sid, x["no"], x["role"], x["name"], x["note"], x["grp"], x["text"]))
    conn.execute("UPDATE parlament.sitting SET steno_sha = %s WHERE id = %s", (sha, sid))
    stats.link_speakers(conn, sitting=sid)
    return "stored"


def pdfs(conn, stats_, get=None, limit=0):
    """Archive the scanned stenograms (before 1992) we have not archived: they are the only record of those sittings."""
    get = get or http.get
    todo = conn.execute("""SELECT s.id, s.pdf FROM parlament.sitting s WHERE s.pdf IS NOT NULL AND NOT EXISTS
                             (SELECT 1 FROM ops.fetch f WHERE f.tool = 'parlament' AND f.source = %s AND f.ref = 'sten/' || s.id || '/pdf')
                           ORDER BY s.date""" + (" LIMIT %s" % int(limit) if limit else ""), (SOURCE,)).fetchall()
    n, size, problems = 0, 0, []
    for sid, path in todo:
        try:
            raw = get(SITE + urllib.parse.quote(path))
        except http.Gone as e:
            problems.append(f"Парламент: сканираната стенограма на {sid}: {e}")
            continue
        if raw[:4] != b"%PDF":
            problems.append(f"Парламент: сканираната стенограма на {sid} не е PDF")
            continue
        with conn.transaction():
            save_raw(conn, f"sten/{sid}/pdf", path.rsplit("/", 1)[-1], raw)
        n, size = n + 1, size + len(raw)
    stats_.update(archived=n, bytes=size, left=len(todo) - n, problems=problems)
    return stats_
