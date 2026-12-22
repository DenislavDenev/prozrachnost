"""The only write of the API: `python -m ingest.run --step views` makes the views of db/views in the schema api_v1.

It runs as the owner of the database, after the tools have migrated. A view whose tables are not there yet is left
out and said. The licence guard of the foundation (core.api_licence_violation) runs in the same transaction: one view
over a set that may not be handed out, and nothing changes."""
import argparse
import os
import sys

import psycopg

from app import registry

DSN = os.environ.get('API_DSN', 'dbname=prozrachnost')


class Refused(Exception):
    pass


def views(conn):
    """(made, left out). One transaction: all of it, or nothing."""
    made, missing = [], []
    with conn.transaction():
        for r in registry.load().values():
            try:
                with conn.transaction():   # a savepoint: a missing table leaves out this view only
                    conn.execute(f'CREATE OR REPLACE VIEW api_v1.{r.name} AS\n{r.sql}')
                    conn.execute(psycopg.sql.SQL('COMMENT ON VIEW api_v1.{} IS {}').format(
                        psycopg.sql.Identifier(r.name), psycopg.sql.Literal(f'{r.title} ({r.dataset})')))
                made.append(r.name)
            except (psycopg.errors.UndefinedTable, psycopg.errors.InvalidSchemaName):
                missing.append(r.name)
        bad = conn.execute('SELECT api_view, table_name, reason FROM core.api_licence_violation ORDER BY 1, 2').fetchall()
        if bad:
            raise Refused('; '.join(f'{v}: {t}: {why}' for v, t, why in bad))
    return made, missing


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--step', choices=['views'], required=True)
    ap.parse_args(argv)
    with psycopg.connect(DSN, autocommit=True) as conn:
        try:
            made, missing = views(conn)
        except Refused as e:
            print(f'refused: {e}', file=sys.stderr)
            return 1
    print(f'views: {len(made)} made, {len(missing)} left out' + (': ' + ', '.join(missing) if missing else ''))
    return 0


if __name__ == '__main__':
    sys.exit(main())
