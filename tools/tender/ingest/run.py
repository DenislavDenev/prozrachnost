"""CLI for n8n and humans: python -m ingest.run --step <name> [--budget SECONDS]

The data is in the shared database (schemas tender_src, tender, pub_tender); the runs, the change log and the
rules are the shared module (ingest/pipeline.py). The pages read only pub_tender, which the step `publish` brings
up to the clean tables when every rule holds.

Steps (lane):  migrate | eop, fx, normalize, derive, publish, build (all five) (build) |
               serve (the rules and the serving layer again, without a build) (build) |
               adopt [--what eop,sebra,ecb,tr,offers] [--part i/n] (loads for what was read before 10.11.2026,
               ingest/adopt.py) (build) |
               tr-seed, tr-read (reads, then name searches while idle), tr-changes, tr-names, tr-prune (tr) | enrich (enrich) |
               eop-check (validity check of the offers reader; exit 1 = repair needed), eop-offers,
               eop-reparse (rebuild the offers from the raw answers after a parsing rule change) (offers) |
               sebra [--verify] (budget payments from data.egov.bg) (sebra) |
               daily [--final] (the D-1 chain, ingest/daily.py) | freshness | eop-audit [--full] (build) |
               eop-enqueue [--periodic] (offers-queue) | tr-rotate (seed)
Prints one JSON line with the stats; exit code 77 for refused access to offers, 1 for other failures.
"""
import argparse
import json
import os
import sys

from . import adopt, build, daily, db, enrich, eop_offers, sebra, tr_worker

BUILD = {"eop": build.step_eop, "fx": build.step_fx, "normalize": build.step_normalize,
         "derive": build.step_derive, "publish": build.step_publish}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--step", required=True)
    ap.add_argument("--budget", type=int, default=3000, help="seconds, for tr-read / tr-names")
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--final", action="store_true", help="daily: the last call of the morning")
    ap.add_argument("--full", action="store_true", help="eop-audit: every day, not the last 90")
    ap.add_argument("--periodic", action="store_true", help="eop-enqueue: also the weekly re-reads")
    ap.add_argument("--verify", action="store_true", help="sebra: download every file and compare")
    ap.add_argument("--what", default="eop,sebra,ecb,tr,offers", help="adopt: which sources")
    ap.add_argument("--part", help="adopt: i/n, share i of n of the partidas and the procedures")
    a = ap.parse_args()
    exit_code = 0
    out = {"step": a.step}
    try:
        if a.step == "migrate":
            with db.connect() as conn:
                out["applied"] = db.migrate(conn)
        elif a.step in BUILD:
            with db.job(a.step) as (conn, stats):
                if a.step == "eop":
                    build.step_eop(conn, stats, a.start, a.end)
                else:
                    BUILD[a.step](conn, stats)
                out.update(stats)
        elif a.step == "serve":
            with db.job(a.step) as (conn, stats):
                build.serve(conn, stats)
                out.update(stats)
        elif a.step == "adopt":
            what = a.what.split(",")
            part = tuple(int(x) for x in a.part.split("/")) if a.part else None
            # the files of the open data and the payments are read by the build, so they are adopted in its lane;
            # the partidas and the procedures are taken one by one beside their readers, and several parts run at once
            if set(what) & {"eop", "sebra", "ecb"}:
                with db.job(a.step) as (conn, stats):
                    adopt.run(conn, stats, what, part)
                    out.update(stats)
            else:
                with db.connect(autocommit=True) as conn:
                    adopt.run(conn, stats := {}, what, part)
                    out.update(stats)
        elif a.step == "build":
            daily.build_all(out)
        elif a.step == "daily":
            try:
                out.update(daily.run(final=a.final))
            except daily.Problems as e:
                out.update(e.out)
                raise
        elif a.step == "freshness":
            with db.connect(autocommit=True) as conn:
                out["problems"], out["changes"] = daily.freshness(conn), daily.changes(conn)
            if out["problems"]:
                raise RuntimeError("; ".join(out["problems"]))
        elif a.step == "eop-audit":
            with db.job(a.step) as (conn, stats):
                build.step_eop_audit(conn, stats, full=a.full)
                out.update(stats)
        elif a.step == "eop-enqueue":
            with db.job(a.step, lane="offers-queue") as (conn, stats):
                stats.update(eop_offers.enqueue(conn, periodic=a.periodic))
                out.update(stats)
        elif a.step == "tr-rotate":
            with db.job(a.step, lane="seed") as (conn, stats):
                stats["queued"] = tr_worker.rotate(conn)
                out.update(stats)
        elif a.step == "eop-check":  # own lane: it must run even while a long read holds the 'offers' lane
            out.update(eop_offers.checked_run())
            if not out["ok"]:
                raise RuntimeError("the offers reader failed its check: repair needed")
        elif a.step == "eop-offers":
            with db.job(a.step, lane="offers") as (conn, stats):
                stats["queued"] = eop_offers.enqueue(conn)
                eop_offers.work(conn, a.budget, stats)
                out.update(stats)
        elif a.step == "eop-reparse":
            with db.job(a.step, lane="offers") as (conn, stats):
                eop_offers.reparse(conn, stats)
                out.update(stats)
        elif a.step == "sebra":
            with db.job(a.step, lane="sebra") as (conn, stats):
                sebra.load(conn, stats, verify=a.verify)
                out.update(stats)
        elif a.step == "tr-seed":
            with db.job(a.step, lane="seed") as (conn, stats):
                stats["queued"] = tr_worker.seed_from_contracts(conn)
                out.update(stats)
        elif a.step == "tr-read":
            with db.job(a.step, lane="tr") as (conn, stats):
                tr_worker.work(conn, a.budget, stats)
                out.update(stats)
        elif a.step == "tr-prune":
            with db.job(a.step, lane="tr") as (conn, stats):
                stats.update(tr_worker.prune(conn))
                out.update(stats)
        elif a.step == "tr-changes":   # own lane: it only marks partidas in the queue, beside the read that takes them
            with db.job(a.step, lane="tr-changes") as (conn, stats):
                tr_worker.read_changes(conn, a.budget, stats)
                out.update(stats)
        elif a.step == "enrich":
            with db.job(a.step, lane="enrich") as (conn, stats):
                enrich.public_figure_candidates(conn, stats)
                enrich.commons_license(conn, stats)
                enrich.articles(conn, stats, budget_s=a.budget)
                out.update(stats)
        elif a.step == "tr-names":
            with db.job(a.step, lane="tr") as (conn, stats):
                tr_worker.search_names(conn, a.budget, stats)
                out.update(stats)
        else:
            ap.error(f"unknown step {a.step}")
        out["ok"] = True
    except db.Busy as e:
        out.update(ok=True, skipped=str(e))
    except Exception as e:  # noqa: BLE001 - reported to n8n as JSON, non-zero exit
        exit_code = 1
        if a.step == "eop-offers" and isinstance(e, eop_offers.HTTPStatus) and e.status in (401, 403):
            exit_code = os.EX_NOPERM
        out.update(ok=False, error=repr(e)[:2000])
    print(json.dumps(out, default=str, ensure_ascii=False))
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
