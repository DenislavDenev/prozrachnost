"""Writing a sweep of the catalogue (and the freshness of the tools) into nablyudatel_src and nablyudatel.

A disappearance is believed only on the second read: a data set, resource or organisation that is missing gets
missing_since, and gone_at only when a sweep at least CONFIRM later still does not have it. A sweep in which more than
DROP of the data sets are missing is held whole until a second sweep at least CONFIRM later says the same."""
import datetime as dt

CONFIRM = dt.timedelta(hours=20)   # the lane is daily; a second run of the same day confirms nothing
DROP = 0.01

# (temporary table, its columns)
IN = {"in_org": "org_id integer, uri text, name text, active boolean, declared integer",
      "in_ds": "uri text PRIMARY KEY, org_id integer, name text, category_id integer, terms_id integer, version text, "
               "reported boolean, created_at timestamptz, updated_at timestamptz, n_resources integer",
      "in_res": "uri text PRIMARY KEY, dataset_uri text, name text, version text, created_at timestamptz, updated_at timestamptz"}

DS_FIELDS = ["org_id", "name", "category_id", "terms_id", "version", "reported", "created_at", "updated_at", "n_resources"]
RES_FIELDS = ["dataset_uri", "name", "version", "created_at", "updated_at"]


def judge(conn, datasets, now):
    """'loaded', 'confirmed' or ('held', reason) for a sweep with this many data sets."""
    last = conn.execute("""SELECT sweep_id, datasets FROM nablyudatel.sweep WHERE status <> 'held'
        ORDER BY sweep_id DESC LIMIT 1""").fetchone()
    if not last or datasets >= (1 - DROP) * last[1]:
        return "loaded", None
    first = conn.execute("""SELECT read_at, datasets FROM nablyudatel.sweep WHERE status = 'held' AND sweep_id > %s
        ORDER BY sweep_id LIMIT 1""", (last[0],)).fetchone()
    if first and now - first[0] >= CONFIRM and abs(datasets - first[1]) <= DROP * first[1]:
        return "confirmed", None
    return "held", f"наборите паднаха от {last[1]} на {datasets}: чака се второ четене"


def record_sweep(conn, data, now, status, reason=None, load_id=None):
    conn.execute("""INSERT INTO nablyudatel.sweep (read_at, status, orgs, datasets, resources, total_records, reason, load_id)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", (now, status, len(data["orgs"]), len(data["datasets"]),
        sum(len(d["resources"]) for d in data["datasets"]), data["total_records"], reason, load_id))


def _fill(conn, data):
    for table, columns in IN.items():
        conn.execute(f"DROP TABLE IF EXISTS pg_temp.{table}")
        conn.execute(f"CREATE TEMP TABLE {table} ({columns}) ON COMMIT DROP")
    orgs = {o["org_id"]: (o["org_id"], o["uri"], o["name"], o["active"], o["datasets_count"]) for o in data["orgs"]}
    for d in data["datasets"]:   # a data set of an organisation the list does not give: kept under its number
        orgs.setdefault(d["org_id"], (d["org_id"], None, f"Организация {d['org_id']} (не е в списъка на портала)", False, None))
    with conn.cursor() as cur:
        with cur.copy("COPY in_org FROM STDIN") as copy:
            for row in orgs.values():
                copy.write_row(row)
        with cur.copy("COPY in_ds FROM STDIN") as copy:
            for d in data["datasets"]:
                copy.write_row((d["uri"], d["org_id"], d["name"], d["category_id"], d["terms_id"], d["version"], d["reported"],
                                d["created"], d["updated"], len(d["resources"])))
        with cur.copy("COPY in_res FROM STDIN") as copy:
            for d in data["datasets"]:
                for r in d["resources"]:
                    copy.write_row((r["uri"], d["uri"], r["name"], r["version"], r["created"], r["updated"]))


def _changed(fields):
    return "(" + ", ".join(f"c.{f}" for f in fields) + ") IS DISTINCT FROM (" + ", ".join(f"i.{f}" for f in fields) + ")"


def _upsert(table, temp, key, fields):
    cols = [key, *fields]
    return (f"INSERT INTO nablyudatel.{table} ({', '.join(cols)}, first_seen_at, last_seen_at) "
            f"SELECT {', '.join(cols)}, %(now)s, %(now)s FROM {temp} ON CONFLICT ({key}) DO UPDATE SET "
            + ", ".join(f"{f} = EXCLUDED.{f}" for f in fields)
            + ", last_seen_at = EXCLUDED.last_seen_at, missing_since = NULL, gone_at = NULL")


def write_sweep(data, now, status):
    def write(conn, load_id, rows):
        _fill(conn, data)
        p = {"now": now, "load": load_id, "before": now - CONFIRM}
        first = not conn.execute("SELECT EXISTS (SELECT FROM nablyudatel.dataset)").fetchone()[0]
        # what this sweep brought that was not known: into the landing zone
        conn.execute(f"""INSERT INTO nablyudatel_src.portal_dataset (load_id, uri, {', '.join(DS_FIELDS)})
            SELECT %(load)s, i.uri, {', '.join('i.' + f for f in DS_FIELDS)} FROM in_ds i
            LEFT JOIN nablyudatel.dataset c USING (uri) WHERE c.uri IS NULL OR {_changed(DS_FIELDS)}""", p)
        conn.execute(f"""INSERT INTO nablyudatel_src.portal_resource (load_id, uri, {', '.join(RES_FIELDS)})
            SELECT %(load)s, i.uri, {', '.join('i.' + f for f in RES_FIELDS)} FROM in_res i
            LEFT JOIN nablyudatel.resource c USING (uri) WHERE c.uri IS NULL OR {_changed(RES_FIELDS)}""", p)
        if not first:
            conn.execute("""INSERT INTO nablyudatel.event (at, kind, dataset_uri) SELECT %(now)s, 'new', i.uri FROM in_ds i
                WHERE NOT EXISTS (SELECT FROM nablyudatel.dataset c WHERE c.uri = i.uri)""", p)
            conn.execute("""INSERT INTO nablyudatel.event (at, kind, dataset_uri) SELECT %(now)s, 'back', i.uri FROM in_ds i
                JOIN nablyudatel.dataset c USING (uri) WHERE c.gone_at IS NOT NULL""", p)
            conn.execute("""INSERT INTO nablyudatel.event (at, kind, dataset_uri, resource_uri, was, now)
                SELECT %(now)s, 'rewritten', i.dataset_uri, i.uri,
                  concat_ws(' · ', 'версия ' || c.version, to_char(c.updated_at AT TIME ZONE 'Europe/Sofia', 'DD.MM.YYYY HH24:MI')),
                  concat_ws(' · ', 'версия ' || i.version, to_char(i.updated_at AT TIME ZONE 'Europe/Sofia', 'DD.MM.YYYY HH24:MI'))
                FROM in_res i JOIN nablyudatel.resource c USING (uri)
                WHERE (c.version, c.updated_at) IS DISTINCT FROM (i.version, i.updated_at)""", p)
        conn.execute(_upsert("org", "in_org", "org_id", ["uri", "name", "active", "declared"]), p)
        conn.execute(_upsert("dataset", "in_ds", "uri", DS_FIELDS), p)
        conn.execute(_upsert("resource", "in_res", "uri", RES_FIELDS), p)
        # the second read without it: gone. Events first, while gone_at is still empty.
        conn.execute("""INSERT INTO nablyudatel.event (at, kind, dataset_uri) SELECT %(now)s, 'gone', c.uri FROM nablyudatel.dataset c
            WHERE c.gone_at IS NULL AND c.missing_since <= %(before)s AND NOT EXISTS (SELECT FROM in_ds i WHERE i.uri = c.uri)""", p)
        conn.execute("""INSERT INTO nablyudatel.event (at, kind, dataset_uri, resource_uri, was)
            SELECT %(now)s, 'resource-gone', c.dataset_uri, c.uri, c.name FROM nablyudatel.resource c
            WHERE c.gone_at IS NULL AND c.missing_since <= %(before)s AND NOT EXISTS (SELECT FROM in_res i WHERE i.uri = c.uri)
              AND EXISTS (SELECT FROM in_ds d WHERE d.uri = c.dataset_uri)""", p)
        for table, temp, key, only in (("org", "in_org", "org_id", ""), ("dataset", "in_ds", "uri", ""),
                                       # the resources of a data set that is itself missing go with it, not one by one
                                       ("resource", "in_res", "uri", " AND EXISTS (SELECT FROM in_ds d WHERE d.uri = c.dataset_uri)")):
            absent = f"c.gone_at IS NULL AND NOT EXISTS (SELECT FROM {temp} i WHERE i.{key} = c.{key}){only}"
            conn.execute(f"UPDATE nablyudatel.{table} c SET gone_at = %(now)s WHERE {absent} AND c.missing_since <= %(before)s", p)
            conn.execute(f"UPDATE nablyudatel.{table} c SET missing_since = %(now)s WHERE {absent} AND c.missing_since IS NULL", p)
        record_sweep(conn, data, now, status, load_id=load_id)
    return write


def write_used(conn, used):
    """{dataset uri: label} of the data sets our tools read."""
    conn.execute("DELETE FROM nablyudatel.used")
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO nablyudatel.used (dataset_uri, label) VALUES (%s, %s)", sorted(used.items()))


def write_copies(conn, copies):
    """{resource uri: (versions, last time)} from the index of the archive."""
    with conn.cursor() as cur:
        cur.executemany("""INSERT INTO nablyudatel.copy (resource_uri, versions, last_at) VALUES (%s, %s, %s)
            ON CONFLICT (resource_uri) DO UPDATE SET versions = EXCLUDED.versions, last_at = EXCLUDED.last_at""",
                        [(uri, n, at) for uri, (n, at) in sorted(copies.items())])


def write_tool(conn, slug, rows, now, error=None):
    """The answer of one tool. An answer that could not be read keeps what was known, marked unreachable."""
    if error is not None:
        hit = conn.execute("""UPDATE nablyudatel.tool_source SET status = 'unreachable', error = %s, fetched_at = %s
            WHERE slug = %s AND gone_at IS NULL""", (error, now, slug)).rowcount
        if not hit:
            rows = [{"source": slug, "label": slug, "status": "unreachable", "last_ok": None, "rows": None, "url": None,
                     "error": error}]
        else:
            return
    for row in rows:
        conn.execute("""INSERT INTO nablyudatel.tool_source (slug, source, label, status, last_ok, row_count, url, error, fetched_at)
            VALUES (%(slug)s, %(source)s, %(label)s, %(status)s, %(last_ok)s, %(rows)s, %(url)s, %(error)s, %(now)s)
            ON CONFLICT (slug, source) DO UPDATE SET label = EXCLUDED.label, status = EXCLUDED.status,
              last_ok = EXCLUDED.last_ok, row_count = EXCLUDED.row_count, url = EXCLUDED.url, error = EXCLUDED.error,
              fetched_at = EXCLUDED.fetched_at, gone_at = NULL""", {**row, "slug": slug, "now": now})
    conn.execute("""UPDATE nablyudatel.tool_source SET gone_at = %s WHERE slug = %s AND gone_at IS NULL
        AND NOT (source = ANY(%s))""", (now, slug, [r["source"] for r in rows]))
