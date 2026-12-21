"""Internet Archive helpers: CDX prefix listings (first capture per URL in a date window) and raw captures."""
import json
import re
import time

from . import net

CDX = "https://web.archive.org/cdx/search/cdx"
HOST = "web.archive.org"


def budget_left():
    return net.left(HOST)


def cdx_list(prefix, frm, to, limit=40000, *, quick=False):
    """First capture (status 200) of every URL under `prefix` with a capture in [frm, to] (YYYYMMDD).
    Returns (rows, status): rows = [(timestamp, original, mimetype)], status = 'ok' | 'truncated' | 'http <code>' | 'budget'."""
    if budget_left() <= 0:
        return [], "budget"
    params = {"url": prefix, "from": frm, "to": to, "filter": "statuscode:200", "collapse": "urlkey",
              "fl": "timestamp,original,mimetype", "output": "json", "limit": str(limit)}
    rec = None
    # Scheduled collection retries failed sections on the next run.
    for attempt in range(1 if quick else 3):
        rec = net.get(CDX, params=params, tries=1, timeout=15 if quick else 80, cache=False)
        if rec["status"] == 429 or (not quick and rec["status"] == -1):
            time.sleep(60 + 60 * attempt)
            continue
        break
    if rec["status"] == -2:
        return [], "budget"
    if rec["status"] != 200 or rec["body"] is None:
        return [], f"http {rec['status']}"
    try:
        d = json.loads(rec["body"]) if rec["body"].strip() else []
    except Exception:
        return [], "parse error"
    rows = [tuple(x) for x in d[1:]]
    return rows, ("truncated" if len(rows) >= limit else "ok")


def fetch_capture(ts, url):
    """Raw archived bytes of the capture at `ts`. Returns (bytes or None, actual_timestamp or None, status).
    The Wayback Machine can redirect to another capture: the caller must check the returned timestamp."""
    if budget_left() <= 0:
        return None, None, "budget"
    rec = net.get(f"https://web.archive.org/web/{ts}id_/{url}", binary=True, tries=2, timeout=90, cache=False)
    if rec["status"] != 200 or not rec["body"]:
        return None, None, f"http {rec['status']}"
    m = re.search(r"/web/(\d{14})(?:id_)?/", rec.get("final_url") or "")
    return rec["body"], (m.group(1) if m else None), "ok"
