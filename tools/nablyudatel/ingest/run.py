"""The steps of Наблюдател's catalogue: python -m ingest.run --step <step>

    migrate    the tables and the registers (also done by `archive.run migrate`)
    catalog    every organisation and data set of data.egov.bg, about 130 requests with 8 s between them
    tools      the freshness of the sources of the other tools (/sources.json)
    check      every quality rule and a publication
    freshness  the list of problems, empty when all is well

The archive of the sources (python -m archive.run) is apart and unchanged. The steps fill nablyudatel_src and
nablyudatel; the pages read pub_nablyudatel, which changes only by a publication whose rules all hold.
"""
import argparse
import gzip

from archive import register, sources

from . import pipeline, portal, store, tools
from .config import ARCHIVE, DSN, HUB_URL, RAW, ROOT, TOOL
from .pipeline import ShapeError

# data sets of ours and of the archive: a change of one of these is told, the rest is only shown
NOTICE = {"gone": "изчезна", "resource-gone": "загуби ресурс", "rewritten": "пренаписан"}


def archive_copies(root):
    """{resource uri: (different contents kept, last time)} of the resources the archive has read from data.egov.bg."""
    seen = {}
    for e in register.index_lines(root):
        if e["source"] == "egov" and "/" not in e["key"]:
            shas, _ = seen.get(e["key"], (set(), None))
            seen[e["key"]] = (shas | {e["sha256"]}, e["at"])
    return {k: (len(shas), at) for k, (shas, at) in seen.items()}


def used_sets(datasets):
    used = dict(sources.EGOV_SETS)
    for d in datasets:
        if d["org_id"] == sources.IAOS_ORG and d["name"].startswith(tuple(sources.IAOS_NAMES)):
            used[d["uri"]] = "ИАОС: въздух"
    return used


def notices(conn, read_at):
    """What changed in this sweep in a data set we use, and the data sets of ours that stopped today."""
    out = [f"Наблюдател: {org}/{name} {NOTICE[kind]}" for org, name, kind in conn.execute("""SELECT DISTINCT o.name, d.name, e.kind
        FROM nablyudatel.event e JOIN nablyudatel.used u ON u.dataset_uri = e.dataset_uri
        JOIN nablyudatel.dataset d ON d.uri = e.dataset_uri JOIN nablyudatel.org o USING (org_id)
        WHERE e.at = %s AND e.kind = ANY(%s) ORDER BY 1, 2, 3""", (read_at, list(NOTICE)))]
    out += [f"Наблюдател: {org}/{name} спря" for org, name in conn.execute("""SELECT o.name, d.name FROM nablyudatel.used u
        JOIN nablyudatel.dataset d ON d.uri = u.dataset_uri JOIN nablyudatel.org o USING (org_id)
        JOIN nablyudatel.cadence c ON c.dataset_uri = d.uri
        WHERE d.gone_at IS NULL AND c.updates >= 4 AND (%(day)s::date - c.last_update) > 3 * c.median_days
          AND (%(day)s::date - 1 - c.last_update) <= 3 * c.median_days ORDER BY 1, 2""",
        {"day": read_at.astimezone(portal.SOFIA).date()})]
    return out


def apply_catalog(conn, r, data, now, raw_file_id=None, copies=None):
    """One sweep: judged, written (or held), the sets we use and the copies of the archive noted. Returns the problems."""
    status, reason = store.judge(conn, len(data["datasets"]), now)
    if status == "held":
        with conn.transaction():
            store.record_sweep(conn, data, now, status, reason)
            pipeline.reject(conn, r, "catalog", "catalog", reason, raw_file_id, now=now)
        return [f"data.egov.bg: {reason}"]
    # the row carries the time, so that a sweep with the same content as the last still counts as a second read
    pipeline.load(conn, r, "catalog", "catalog", {"sweep": now.isoformat()}, store.write_sweep(data, now, status),
                  raw_file_id=raw_file_id, now=now)
    with conn.transaction():
        store.write_used(conn, used_sets(data["datasets"]))
        if copies:
            store.write_copies(conn, copies)
    r.stats.update(orgs=len(data["orgs"]), datasets=len(data["datasets"]), portal_count=data["total_records"])
    return notices(conn, now)


def read_catalog(conn, r, http=None, now=None, archive=None, raw_dir=None):
    now = now or pipeline.utcnow()
    try:
        data = portal.sweep(http or portal.Http())
    except (ShapeError, portal.Refused) as e:
        pipeline.reject(conn, r, "catalog", "catalog", e, now=now)
        return [f"data.egov.bg: {e}"]
    file = pipeline.save_raw(conn, r, "catalog", "catalog", gzip.compress(portal.encode(data), mtime=0), raw_dir or RAW,
                             name="catalog.json.gz", media_type="application/gzip", fetched_at=now)
    problems, copies = [], None
    try:
        copies = archive_copies(archive or ARCHIVE)
    except (OSError, register.BadIndex) as e:   # the catalogue is good without them
        problems.append(f"архивът не се чете: {e}")
    return apply_catalog(conn, r, data, now, file.raw_file_id, copies) + problems


def read_tools(conn, r, get=tools.get, now=None, hub=None):
    now = now or pipeline.utcnow()
    try:
        urls = tools.tool_urls(get(f"{hub or HUB_URL}/tools.json"))
    except Exception as e:
        pipeline.reject(conn, r, "tools", "tools", f"tools.json: {e}", now=now)
        return [f"tools.json на хъба: {e}"]
    answers, problems = {}, []
    for slug, url in urls.items():
        try:
            answers[slug] = (tools.parse(get(f"{url}/sources.json"), slug), None)
        except Exception as e:   # one tool down does not hide the others
            answers[slug] = ([], str(e)[:800])
            r.count("unreachable")
            problems.append(f"{slug}/sources.json: {e}"[:300])
    def write(conn, load_id, rows):
        for slug, (found, error) in answers.items():
            store.write_tool(conn, slug, found, now, error)
        # a tool that left the hub
        conn.execute("UPDATE nablyudatel.tool_source SET gone_at = %s WHERE gone_at IS NULL AND NOT (slug = ANY(%s))",
                     (now, list(answers)))
    pipeline.load(conn, r, "tools", "tools", {"read": now.isoformat()}, write, now=now)
    r.stats["tools"] = len(answers)
    # a tool that has never answered is a gap, shown on the page; it is not a reason to alert every hour
    known = {s for (s,) in conn.execute("SELECT DISTINCT slug FROM nablyudatel.tool_source WHERE last_ok IS NOT NULL")}
    return [p for p in problems if p.split("/", 1)[0] in known]


STEPS = {"catalog": read_catalog, "tools": read_tools}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--step", choices=["migrate", "check", "freshness", *STEPS], required=True)
    a = p.parse_args(argv)
    with pipeline.connect(DSN) as conn:
        if a.step == "migrate":
            pipeline.require_core(conn, "0008")
            result = {"migrations": pipeline.migrate(conn, TOOL, ROOT)}
        elif a.step == "freshness":
            result = {"problems": pipeline.freshness(conn, TOOL)}
        else:
            try:
                with pipeline.run(conn, TOOL, a.step, sha=pipeline.code_sha(ROOT)) as r:
                    problems = STEPS[a.step](conn, r) if a.step != "check" else []
                    failed = pipeline.run_checks(conn, r)
                    problems += failed or pipeline.publish(conn, r, ROOT).problems
                    result = {"step": a.step, "stats": r.stats, "problems": problems}
            except pipeline.Busy as e:
                result = {"step": a.step, "status": "skipped", "note": str(e)}
            except (ShapeError, pipeline.CorruptRaw) as e:
                result = {"step": a.step, "problems": [str(e)]}
    return pipeline.report(result)


if __name__ == "__main__":
    raise SystemExit(main())
