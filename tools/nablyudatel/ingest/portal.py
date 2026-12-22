"""data.egov.bg: the catalogue of every data set and organisation, read and checked strictly (stdlib only).

The portal answers carry the names and e-mail addresses of authors and contact persons; none of them is kept, not even in
the raw file (`slim_*` keep an allowlist of fields). A field the portal did not have before stops the step, so that a new
field of persons is never stored by accident."""
import datetime as dt
import json
import time
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

from .pipeline import ShapeError

API = "https://data.egov.bg/api/"
UA = "Prozrachnost/1.0 (+https://github.com/DenislavDenev/prozrachnost)"
PAUSE = 8.0          # the portal cuts off after about 17 requests 3 s apart
SOFIA = ZoneInfo("Europe/Sofia")   # the portal's application time zone (config/app.php of governmentbg/data-gov-bg)
PER_PAGE = 100
ORGS_PER_PAGE = 50   # the portal gives 50 organisations whatever is asked

DATASET_KEYS = set("""id uri org_id name descript locale category_id terms_of_use_id visibility source version author_name
    author_email support_name support_email sla status forum_link followers_count reported created_at updated_at created_by
    updated_by formats tags resource""".split())
RESOURCE_KEYS = set("""id data_set_id name descript uri version resource_type file_format resource_url http_rq_type
    authentication post_data http_headers schema_descript schema_url is_reported created_at updated_at updated_by created_by
    deleted_by deleted_at upl_freq upl_freq_type is_migrated""".split())
ORG_KEYS = set("""id name description locale uri type logo parent_org_id approved active custom_fields datasets_count
    followers_count created_at updated_at created_by updated_by activity_info contacts""".split())


class Refused(Exception):
    """403, or 429 without Retry-After: the portal does not want us today."""


def when(text):
    """'2026-12-22 16:23:26' in Sofia time -> an aware datetime (ISO text in the raw file); None stays None."""
    if text in (None, ""):
        return None
    try:
        return dt.datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=SOFIA).isoformat()
    except (TypeError, ValueError):
        raise ShapeError(f"непозната дата: {text!r}") from None


def _keys(obj, known, required, what):
    if not isinstance(obj, dict):
        raise ShapeError(f"{what}: не е обект")
    new, missing = obj.keys() - known, set(required) - obj.keys()
    if new or missing:
        raise ShapeError(f"{what}: непознати полета {sorted(new)}, липсващи {sorted(missing)}")


def _int(v, what, optional=False):
    if v is None and optional:
        return None
    if isinstance(v, bool) or not isinstance(v, int):
        raise ShapeError(f"{what}: не е цяло число: {v!r}")
    return v


def _text(v, what):
    if not isinstance(v, str) or not v.strip():
        raise ShapeError(f"{what}: няма текст")
    return " ".join(v.split())


def slim_resource(r):
    _keys(r, RESOURCE_KEYS, ("uri", "name", "version", "created_at", "updated_at", "deleted_at"), "ресурс")
    return {"uri": _text(r["uri"], "uri"), "name": " ".join((r["name"] or "").split()),
            "version": None if r["version"] is None else str(r["version"]), "created": when(r["created_at"]),
            "updated": when(r["updated_at"])}


def slim_dataset(d):
    _keys(d, DATASET_KEYS, ("uri", "org_id", "name", "created_at", "updated_at", "status", "visibility"), "набор")
    res = d.get("resource")   # a data set without files has no such field
    if res is None or isinstance(res, list) and not res:   # PHP gives an empty array where there is nothing
        res = {}
    if not isinstance(res, dict):
        raise ShapeError("набор: resource не е речник")
    for uri, r in res.items():
        if r.get("uri") != uri:
            raise ShapeError(f"набор {d['uri']}: ресурс под чужд ключ")
    return {"uri": _text(d["uri"], "uri"), "org_id": _int(d["org_id"], "org_id"), "name": _text(d["name"], "name"),
            "category_id": _int(d.get("category_id"), "category_id", True),
            "terms_id": _int(d.get("terms_of_use_id"), "terms_of_use_id", True),
            "version": None if d.get("version") is None else str(d["version"]), "reported": bool(d.get("reported")),
            "created": when(d["created_at"]), "updated": when(d["updated_at"]),
            "resources": sorted((slim_resource(r) for r in res.values() if not r.get("deleted_at")),
                                key=lambda r: r["uri"])}


def slim_org(o):
    _keys(o, ORG_KEYS, ("id", "uri", "name", "active", "datasets_count"), "организация")
    return {"org_id": _int(o["id"], "id"), "uri": _text(o["uri"], "uri"), "name": _text(o["name"], "name"),
            "active": bool(o["active"]), "datasets_count": _int(o["datasets_count"], "datasets_count", True)}


def page(raw, list_key, slim):
    """(total_records, the slimmed rows of one page)."""
    try:
        d = json.loads(raw)
    except ValueError:
        raise ShapeError(f"отговорът не е JSON: {raw[:80]!r}") from None
    if not isinstance(d, dict) or d.get("success") is not True:
        raise ShapeError("порталът не отговори с success")
    total, rows = d.get("total_records"), d.get(list_key)
    if not isinstance(total, int) or total <= 0 or not isinstance(rows, list):
        raise ShapeError(f"{list_key}: няма брой или списък")
    return total, [slim(x) for x in rows]


class Http:
    """One connection: at most one request per PAUSE, Retry-After on 429 and 5xx, a 403 is final."""

    def __init__(self, pause=PAUSE, tries=3, sleep=time.sleep):
        self.pause, self.tries, self.sleep, self.last = pause, tries, sleep, 0.0

    def post(self, method, body):
        for attempt in range(self.tries):
            self.sleep(max(0.0, self.last + self.pause - time.monotonic()))
            req = urllib.request.Request(API + method, json.dumps(body).encode(),
                                         {"User-Agent": UA, "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=300) as r:
                    return r.read()
            except urllib.error.HTTPError as e:
                retry = e.headers.get("Retry-After") if e.headers else None
                if e.code == 403 or (e.code == 429 and not retry):
                    raise Refused(f"{e.code} {method}") from e
                if e.code != 429 and e.code < 500 or attempt == self.tries - 1:
                    raise
                self.sleep(min(int(retry) if retry and retry.isdigit() else 60 * (attempt + 1), 600))
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if attempt == self.tries - 1:
                    raise Refused(f"{method}: {e}") from e
                self.sleep(60 * (attempt + 1))
            finally:
                self.last = time.monotonic()
        raise AssertionError("unreachable")


def pages(http, method, list_key, slim, per_page, body=None, log=None):
    """Every page of a list. Rows are kept once by their key; the portal's own counter must cover them: a set added at
    the top during the crawl shifts the pages (a repeat), one deleted skips one (the two-read rule of the store covers
    that), so the number of distinct rows must lie between the smallest and the largest counter seen."""
    rows, totals, number = {}, [], 1
    while True:
        total, found = page(http.post(method, {**(body or {}), "records_per_page": per_page, "page_number": number}),
                            list_key, slim)
        totals.append(total)
        for x in found:
            rows[x.get("uri")] = x
        if log:
            log(number, total, len(rows))
        if not found or number * per_page >= total:
            break
        number += 1
    if not min(totals) <= len(rows) <= max(totals):
        raise ShapeError(f"{method}: прочетени {len(rows)}, а порталът брои {min(totals)} до {max(totals)}")
    return max(totals), rows


def sweep(http, log=None):
    """The whole catalogue: {"total_records": n, "orgs": [...], "datasets": [...]}, ordered so that the same content
    gives the same bytes."""
    org_total, orgs = pages(http, "listOrganisations", "organisations", slim_org, ORGS_PER_PAGE, log=log)
    total, datasets = pages(http, "listDatasets", "datasets", slim_dataset, PER_PAGE, log=log)
    return {"total_records": total, "org_records": org_total,
            "orgs": [orgs[k] for k in sorted(orgs)], "datasets": [datasets[k] for k in sorted(datasets)]}


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
