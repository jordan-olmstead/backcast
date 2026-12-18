"""Key-free GET with per-host spacing, a per-process request cap per host, and an optional disk cache.

Small API answers (CDX lists, Wikipedia, Common Crawl index blocks) are cached under $BACKCAST_HOME/cache.
Archived page bodies are not cached: their extracted text goes into the database, and the raw bytes are dropped.
No names, no emails, no secrets in any request."""
import base64
import fcntl
import hashlib
import json
import os
import threading
import time
import urllib.parse

import requests

HOME = os.path.abspath(os.environ.get("BACKCAST_HOME") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"))
CACHE = os.path.join(HOME, "cache")
os.makedirs(CACHE, exist_ok=True)

# seconds between requests, cap of live requests per process
HOST_RULES = {
    "web.archive.org": (1.25, int(os.environ.get("BACKCAST_WAYBACK_MAX", 5000))),
    "index.commoncrawl.org": (1.0, 6000),
    "data.commoncrawl.org": (0.35, 50000),
    "en.wikipedia.org": (0.35, 20000),
}
DEFAULT_RULE = (1.0, 2000)
UA = "backcast/0.1 (generic research client; python-requests)"
_count = {}
_lock = threading.Lock()
S = requests.Session()
S.headers.update({"User-Agent": UA})


def count(host):
    return _count.get(host, 0)


def left(host):
    return HOST_RULES.get(host, DEFAULT_RULE)[1] - count(host)


def _key(url, params, headers):
    items = []
    for k, v in sorted((params or {}).items()):
        for x in (v if isinstance(v, (list, tuple)) else [v]):
            items.append(f"{k}={x}")
    key = url + ("?" + "&".join(items) if items else "")
    if headers and headers.get("Range"):
        key += "#" + headers["Range"]
    return key


def cache_path(url, params=None, headers=None):
    key = _key(url, params, headers)
    d = os.path.join(CACHE, urllib.parse.urlparse(url).netloc)
    os.makedirs(d, exist_ok=True)
    return key, os.path.join(d, hashlib.sha1(key.encode()).hexdigest() + ".json")


def _space(host):
    """Wait for the per-host gap. One lock file per host, so parallel processes share the spacing."""
    gap = HOST_RULES.get(host, DEFAULT_RULE)[0]
    with _lock, open(os.path.join(CACHE, "_lock_" + host.replace(":", "_")), "a+") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        try:
            lf.seek(0)
            try:
                last = float(lf.read().strip() or 0)
            except ValueError:
                last = 0.0
            w = gap - (time.time() - last)
            if w > 0:
                time.sleep(w)
            _count[host] = _count.get(host, 0) + 1
            lf.seek(0)
            lf.truncate()
            lf.write(str(time.time()))
            lf.flush()
        finally:
            fcntl.flock(lf, fcntl.LOCK_UN)


def get(url, params=None, headers=None, binary=False, tries=4, timeout=60, cache=True):
    """Returns a record dict(status, body, final_url) or None after a network error.
    body is text, or bytes when binary=True. status -2 = request cap reached for the host."""
    key, fn = cache_path(url, params, headers)
    if cache and os.path.exists(fn):
        try:
            d = json.load(open(fn))
            if d.get("b64"):
                d["body"] = base64.b64decode(d["body"])
            elif binary and isinstance(d["body"], str):
                d["body"] = d["body"].encode("utf-8", "replace")
            return d
        except Exception:
            pass
    host = urllib.parse.urlparse(url).netloc
    status = None
    for a in range(tries):
        if left(host) <= 0:
            return dict(status=-2, body=None, final_url=None)
        _space(host)
        try:
            r = S.get(url, params=params, headers=headers, timeout=timeout)
        except Exception:
            time.sleep(3 + 4 * a)
            continue
        status = r.status_code
        if status == 429 or status >= 500:
            time.sleep(6 + 10 * a)
            continue
        rec = dict(status=status, final_url=r.url, body=r.content if binary else r.text)
        if cache and status < 400:
            out = dict(rec, url=key, fetched_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            if binary:
                out.update(b64=True, body=base64.b64encode(r.content).decode())
            tmp = fn + ".tmp." + str(os.getpid())
            json.dump(out, open(tmp, "w"))
            os.replace(tmp, fn)
        return rec
    return dict(status=status if status is not None else -1, body=None, final_url=None)


def get_json(url, params=None, **kw):
    rec = get(url, params=params, **kw)
    if rec["status"] != 200 or rec["body"] is None:
        return rec["status"], None
    try:
        return 200, json.loads(rec["body"])
    except Exception:
        return 200, None
