"""The steps of Моята община: python -m ingest.run --step <step>

    migrate    the tables, the registers and one source for each indicator (the foundation of danni must be there)
    refresh    read every indicator from the serving layer of its tool, check, publish
    check      every quality rule, then publish
    freshness  the list of problems, empty when all is well

The steps fill obshtina_src and obshtina; the pages read pub_obshtina, which changes only by a publication at the end
of a step whose rules all hold (db/publish/*.sql).
"""
import argparse

from . import pipeline, store
from .config import DSN, ROOT, TOOL
from .contract import INDICATORS


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--step', choices=['migrate', 'refresh', 'check', 'freshness'], required=True)
    a = p.parse_args(argv)
    with pipeline.connect(DSN) as conn:
        if a.step == 'migrate':
            pipeline.require_core(conn, '0009')
            result = {'migrations': pipeline.migrate(conn, TOOL, ROOT)}
            store.register(conn, INDICATORS)
        elif a.step == 'freshness':
            result = {'problems': pipeline.freshness(conn, TOOL)}
        else:
            try:
                with pipeline.run(conn, TOOL, a.step, sha=pipeline.code_sha(ROOT)) as r:
                    problems = store.refresh(conn, r, INDICATORS) if a.step == 'refresh' else []
                    failed = pipeline.run_checks(conn, r)
                    problems += failed or pipeline.publish(conn, r, ROOT).problems
                    result = {'step': a.step, 'stats': r.stats, 'problems': problems}
            except pipeline.Busy as e:
                result = {'step': a.step, 'status': 'skipped', 'note': str(e)}
    return pipeline.report(result)


if __name__ == '__main__':
    raise SystemExit(main())
