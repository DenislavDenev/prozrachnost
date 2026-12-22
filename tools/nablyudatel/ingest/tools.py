"""The freshness of the sources of the other tools: the hub's /tools.json, then each tool's /sources.json.

The agreed shape is a list of {source, label, last_ok, rows, status, last_change, url}. Some tools answer with their own
object; of those only what they say is taken (a list under `data`, or their list of problems), and nothing is guessed."""
import datetime as dt
import json
import time
import urllib.request

from .pipeline import ShapeError
from .portal import UA


def get(url, pause=1.0):
    """Certificates are checked (the urllib default)."""
    time.sleep(pause)
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60) as r:
        return r.read()


def tool_urls(raw):
    """{slug: address} of the tools of the hub that work (not `soon`)."""
    reg = json.loads(raw)
    out = {t["slug"]: (t.get("url") or t["url_default"]).rstrip("/") for t in reg["tools"]
           if t["status"] != "soon" and t["slug"] != "nablyudatel"}
    if not out:
        raise ShapeError("tools.json: няма нито един работещ инструмент")
    return out


def _time(v):
    if v in (None, ""):
        return None
    t = dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def _row(x, source):
    status = x.get("status")
    rows = x.get("rows")
    if not isinstance(status, str) or not source or not (rows is None or isinstance(rows, int)):
        raise ShapeError(f"sources.json: ред без източник или състояние: {str(x)[:200]}")
    try:
        last_ok = _time(x.get("last_ok"))
    except ValueError:
        raise ShapeError(f"sources.json: непознат час {x.get('last_ok')!r}") from None
    return {"source": str(source), "label": str(x.get("label") or x.get("name") or source), "status": status,
            "last_ok": last_ok, "rows": rows, "url": x.get("url"), "error": x.get("error")}


def parse(raw, slug):
    try:
        d = json.loads(raw)
    except ValueError:
        raise ShapeError("sources.json: не е JSON") from None
    if isinstance(d, list):
        out = [_row(x, x.get("source")) for x in d]
    elif isinstance(d, dict) and isinstance(d.get("data"), list):
        out = [_row(x, x.get("source") or x.get("resource") or x.get("name")) for x in d["data"]]
    elif isinstance(d, dict) and isinstance(d.get("problems"), list):
        problems = [str(p) for p in d["problems"]]
        out = [{"source": slug, "label": "Общо за инструмента", "status": "error" if problems else "ok", "last_ok": None,
                "rows": None, "url": None, "error": "; ".join(problems)[:800] or None}]
    else:
        raise ShapeError("sources.json: непознат вид")
    if not out or len({r["source"] for r in out}) != len(out):
        raise ShapeError("sources.json: празен или с повторени източници")
    return out
