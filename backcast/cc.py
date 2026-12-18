"""Common Crawl lookups without the (overloaded) index server:
cluster.idx (downloaded once per crawl, about 100 MB) -> byte range of one cdx-NNNNN.gz block on data.commoncrawl.org
-> capture lines; then the WARC record by byte range from data.commoncrawl.org.
Index blocks are cached by net.py; WARC records are not (their text goes into the database)."""
import gzip
import json
import mmap
import os
import time
from urllib.parse import urlparse

import requests

from . import net

IDX_DIR = os.path.join(net.CACHE, "cc_index")
DATA = "https://data.commoncrawl.org/"
COLLINFO = "https://index.commoncrawl.org/collinfo.json"
_mm = {}
_blocks = {}
_crawls = None


def crawls():
    """[(crawl id, first capture YYYYMMDD, last capture YYYYMMDD)] from collinfo.json, refreshed once a day."""
    global _crawls
    if _crawls is None:
        os.makedirs(IDX_DIR, exist_ok=True)
        fn = os.path.join(IDX_DIR, "collinfo.json")
        if not os.path.exists(fn) or time.time() - os.path.getmtime(fn) > 86400:
            r = requests.get(COLLINFO, timeout=60, headers={"User-Agent": net.UA})
            r.raise_for_status()
            open(fn, "w").write(r.text)
        _crawls = [(c["id"], c["from"][:10].replace("-", ""), c["to"][:10].replace("-", ""))
                   for c in json.load(open(fn)) if c.get("from") and c.get("to")]
    return _crawls


def overlapping(lo_ts, hi_ts):
    """Crawls whose capture window overlaps [lo_ts, hi_ts] (YYYYMMDDhhmmss)."""
    return [cid for cid, d0, d1 in crawls() if d0 + "000000" <= hi_ts and d1 + "235959" >= lo_ts]


def _idx_file(crawl):
    fn = os.path.join(IDX_DIR, crawl + ".cluster.idx")
    if not os.path.exists(fn):
        tmp = fn + ".part"
        with requests.get(f"{DATA}cc-index/collections/{crawl}/indexes/cluster.idx", stream=True, timeout=120,
                          headers={"User-Agent": net.UA}) as r:
            r.raise_for_status()
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        os.replace(tmp, fn)
    return fn


def surt(url):
    u = urlparse(url if "://" in url else "http://" + url)
    host = u.netloc.lower().split("@")[-1].split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    rev = ",".join(reversed(host.split(".")))
    path = u.path.lower() or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path[:-1]
    q = ""
    if u.query:
        q = "?" + "&".join(sorted(u.query.lower().split("&")))
    return rev + ")" + path + q


def _open(crawl):
    if crawl not in _mm:
        f = open(_idx_file(crawl), "rb")
        _mm[crawl] = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
    return _mm[crawl]


def _line_at(mm, pos):
    """Line that starts at or after pos (pos = 0 or just after a newline is found). Returns (start, line bytes)."""
    if pos > 0:
        nl = mm.find(b"\n", pos - 1)
        if nl == -1:
            return None, None
        pos = nl + 1
    end = mm.find(b"\n", pos)
    if end == -1:
        end = len(mm)
    if pos >= len(mm):
        return None, None
    return pos, mm[pos:end]


def _block_refs(crawl, key_lo, key_hi, max_blocks=6):
    """cluster.idx entries whose block can hold keys in [key_lo, key_hi]."""
    mm = _open(crawl)
    lo, hi = 0, len(mm)
    klo = key_lo.encode()
    # binary search for the last line with key <= klo
    while hi - lo > 4096:
        mid = (lo + hi) // 2
        st, line = _line_at(mm, mid)
        if st is None:
            hi = mid
            continue
        k = line.split(b"\t", 1)[0]
        if k <= klo:
            lo = st
        else:
            hi = mid
    # step back a little, then scan forward
    start = max(0, lo - 2048)
    st, line = _line_at(mm, start)
    prev = None
    out = []
    khi = key_hi.encode()
    while st is not None and len(out) < max_blocks:
        parts = line.split(b"\t")
        k = parts[0]
        if k > khi:
            break
        if k <= klo:
            prev = parts
        else:
            if prev is not None and not out:
                out.append(prev)
            out.append(parts)
        st, line = _line_at(mm, st + len(line) + 1)
    if not out and prev is not None:
        out.append(prev)
    return [(p[1].decode(), int(p[2]), int(p[3])) for p in out[:max_blocks]]


def _block(crawl, fn, off, ln):
    key = (crawl, fn, off)
    if key in _blocks:
        return _blocks[key]
    url = f"{DATA}cc-index/collections/{crawl}/indexes/{fn}"
    rec = net.get(url, headers={"Range": f"bytes={off}-{off + ln - 1}"}, binary=True, tries=3, timeout=90)
    st, body = rec["status"], rec["body"]
    lines = []
    if st in (200, 206) and body:
        try:
            txt = gzip.decompress(body).decode("utf-8", "replace")
            lines = txt.split("\n")
        except Exception:
            lines = []
    if len(_blocks) > 60:
        _blocks.pop(next(iter(_blocks)))
    _blocks[key] = lines
    return lines


def lookup(url, crawls):
    """Captures of one URL (status 200, text/html) in the given crawls. Returns [dict(crawl, timestamp, filename, offset, length, url)]."""
    key = surt(url)
    out = []
    for crawl in crawls:
        for fn, off, ln in _block_refs(crawl, key + " ", key + " ~", max_blocks=2):
            for l in _block(crawl, fn, off, ln):
                if not l.startswith(key + " "):
                    continue
                try:
                    k, ts, js = l.split(" ", 2)
                    d = json.loads(js)
                except Exception:
                    continue
                if d.get("status") != "200":
                    continue
                if "html" not in (d.get("mime-detected") or d.get("mime") or ""):
                    continue
                out.append(dict(crawl=crawl, timestamp=ts, filename=d["filename"], offset=int(d["offset"]), length=int(d["length"]), url=d.get("url")))
    return out


def fetch(rec):
    """HTTP body bytes of one capture (WARC record by byte range). Returns bytes or None."""
    r = net.get(DATA + rec["filename"], headers={"Range": f"bytes={rec['offset']}-{rec['offset'] + rec['length'] - 1}"},
                binary=True, tries=3, timeout=120, cache=False)
    st, body = r["status"], r["body"]
    if st not in (200, 206) or not body:
        return None
    try:
        raw = gzip.decompress(body)
    except Exception:
        return None
    # WARC headers, HTTP headers, payload
    i = raw.find(b"\r\n\r\n")
    if i == -1:
        return None
    j = raw.find(b"\r\n\r\n", i + 4)
    if j == -1:
        return None
    return raw[j + 4:]
