"""Build one archive packet per question, from the Nov 2026 archive batch (a1_listings.py, a2_packets.py).

URLs: Wayback CDX listings of news-site sections (sources.py), stored in the `urls` table and matched on the URL path by
the question's keywords; plus Wikipedia titles. Content: the Common Crawl capture at or before the ask if one exists,
else the Wayback raw capture, else dropped. Wikipedia: the last revision before the ask.
Every fetched page goes into `pages`, so later questions and the search reuse it."""
import calendar
import collections
import datetime as dt
import json
import re
import time
from urllib.parse import quote, urlparse

from dateutil import parser as dparser

from . import cc, extract, net, sources, store, wb

UTC = dt.timezone.utc
LOOKBACK_DAYS = 35       # news URLs first captured this many days before the ask
OFF_DAYS = 110           # official pages (spec `off`)
PX_DAYS = 120            # extra prefixes (spec `px`)
STALE_DAYS = 75          # drop pages published earlier than this before the ask
MAX_PER_HOST = 3
MAX_SELECT = 22          # URLs tried per question
TARGET_PAGES = 10        # stop when this many news pages are kept
MAX_WB_FETCH = 12        # Wayback capture fetches per question
MAX_WIKI = 3
PASS_PAGES, PASS_HOSTS = 8, 5
SKIP_PATH = re.compile(r"/(tag|tags|topic|topics|author|authors|video|videos|gallery|galleries|photos|photo|podcast|podcasts|newsletter|newsletters|live-updates|category|search|rss|feed|amp)(/|$)|\.(jpg|jpeg|png|gif|pdf|mp4|mp3|xml|json|js|css)$|/page/\d+", re.I)
URLDATE = re.compile(r"(?:^|[/-])(20[12]\d)[/-]?(0[1-9]|1[0-2]|[1-9](?=/))[/-]?(0[1-9]|[12]\d|3[01]|[1-9](?=/))?(?:[/-]|$)")
PREFIX_HOSTS = [("apnews.com/article/{p}*", None),
                ("dw.com/en/{p}*", {"germany", "nordic", "russia", "balkans", "cee", "baltics", "ukraine", "mideast", "africa", "southafrica", "morocco", "france", "swiss", "greenland"}),
                ("politico.eu/article/{p}*", {"germany", "nordic", "balkans", "cee", "baltics", "france", "uk", "greenland", "swiss"})]
SKIP_HOSTS = {"washingtonpost.com", "tradingview.com"}   # paywall page / text not in the HTML


def P(s):
    d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def ts14(d):
    return d.strftime("%Y%m%d%H%M%S")


def iso(ts):
    return dt.datetime.strptime(ts, "%Y%m%d%H%M%S").strftime("%Y-%m-%dT%H:%M:%SZ")


def norm_url(u):
    p = urlparse(u)
    host = p.netloc.lower().split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    return host + p.path.rstrip("/").lower()


def host_of(u):
    h = urlparse(u).netloc.lower().split(":")[0]
    return h[4:] if h.startswith("www.") else h


def text_rx(k):
    return re.compile(r"(?<![A-Za-z0-9])(?:" + k.replace("-", "[- ]") + r")(?:s|'s|’s)?(?![A-Za-z0-9])", re.I)


def token_rx(k):
    return re.compile(r"(?<![a-z0-9])(?:" + k + r")s?(?![a-z0-9])")


def iso_pub(s, bound):
    """Publisher date as ISO UTC, or None when missing or implausible (before 2000, or a year after `bound`)."""
    if not s:
        return None
    try:
        d = dparser.parse(s)
    except Exception:
        return None
    d = (d if d.tzinfo else d.replace(tzinfo=UTC)).astimezone(UTC)
    if d.year < 2000 or d > bound + dt.timedelta(days=365):
        return None
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- listings

def _months(lo, hi):
    y, m = lo.year, lo.month
    while (y, m) <= (hi.year, hi.month):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def plan(tags, lo, hi):
    """[(source name, prefix, frm, to)]: one listing per source and month of [lo, hi]."""
    today = dt.datetime.now(UTC).strftime("%Y%m%d")
    out = []
    for name, prefix, mode, tag in sources.SOURCES:
        if tag not in tags:
            continue
        for y, m in _months(lo, hi):
            last = calendar.monthrange(y, m)[1]
            frm = f"{y}{m:02d}01"
            if mode == "m":
                ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
                to = f"{ny}{nm:02d}10"      # captures of the month's articles, up to 10 days into the next month
                p = prefix.format(Y=y, m=m, mm=f"{m:02d}")
            else:
                to = f"{y}{m:02d}{last:02d}"
                p = prefix
            out.append((name, p, frm, min(to, today)))
    return out


def listing(con, prefix, frm, to, limit=40000, *, quick=False):
    """List `prefix` on the Wayback Machine once; add its HTML URLs to the `urls` table. Returns the status."""
    row = con.execute('SELECT status FROM listings WHERE prefix=? AND frm=? AND "to"=?', (prefix, frm, to)).fetchone()
    if row and not row["status"].startswith("http") and row["status"] != "budget":
        return row["status"]
    rows, status = wb.cdx_list(prefix, frm, to, limit=limit, quick=quick)
    add = []
    for r in rows:
        ts, u = r[0], r[1].split("?", 1)[0]
        mt = r[2] if len(r) > 2 else ""
        if mt and "html" not in mt and mt not in ("unk", "warc/revisit"):
            continue
        add.append((norm_url(u), ts, u, host_of(u)))
    store.add_urls(con, add)
    con.execute("INSERT OR REPLACE INTO listings VALUES (?,?,?,?,?)", (prefix, frm, to, status, len(add)))
    con.commit()
    return status


def ensure_listings(con, questions, log=print, *, quick=False):
    """Shared listings for every (tag, month) the questions need, each fetched once."""
    need = {}
    for q in questions:
        asked = P(q["asked_at"])
        for t in q["spec"]["tags"]:
            lo, hi = need.get(t, (asked, asked))
            need[t] = (min(lo, asked - dt.timedelta(days=LOOKBACK_DAYS)), max(hi, asked))
    jobs = []
    for t, (lo, hi) in sorted(need.items()):
        jobs += plan({t}, lo, hi)
    failed = collections.Counter()   # a source that fails twice is skipped for this run; failed listings retry next run
    for i, (name, p, frm, to) in enumerate(jobs, 1):
        if failed[name] >= 2:
            continue
        t0 = time.time()
        st = listing(con, p, frm, to, quick=quick)
        if st.startswith("http") or st == "parse error":
            failed[name] += 1
        if st == "budget":
            log("listings: Wayback request cap reached")
            break
        if time.time() - t0 > 0.5:
            log(f"listing {i}/{len(jobs)} {name:22s} {frm}-{to} {st}")


# ---------------------------------------------------------------- pages

def _store_html(con, key, u, source, cap_ts, raw):
    ex = extract.extract_html(raw, u) if raw else None
    if not ex or len(ex["text"]) < 700:
        return store.add_page(con, fetch_key=key, url=u, norm_url=norm_url(u), host=host_of(u), source=source,
                              capture_time=iso(cap_ts) if cap_ts else None, status="no main text")
    full = (ex.get("title") or "") + "\n" + ex["text"]
    return store.add_page(con, fetch_key=key, url=u, norm_url=norm_url(u), host=host_of(u), source=source, capture_time=iso(cap_ts),
                          published=iso_pub(ex.get("published"), P(iso(cap_ts))), title=ex.get("title") or "", text=ex["text"],
                          method=ex["method"], status="ok", market_text=extract.has_forecast_text(full))


def fetch_page(con, u, ts, a_ts, budget):
    """The page of URL `u` (first listed at `ts`) as captured at or before a_ts. Common Crawl first, then Wayback.
    Returns (page row or None, reason). budget: dict with the Wayback fetches left for this question."""
    k = norm_url(u)
    try:
        crawls = cc.overlapping(ts, a_ts)
    except (OSError, ValueError):
        crawls = []
    recs = []
    if crawls:
        try:
            recs = [r for r in cc.lookup(u, crawls) if r["timestamp"] <= a_ts]
        except Exception:
            recs = []
    if recs:
        r = max(recs, key=lambda r: r["timestamp"])
        key = f"cc:{r['timestamp']}:{k}"
        pg = store.page_by_key(con, key)
        if pg is None:
            raw = cc.fetch(r)
            if raw:
                pg = _store_html(con, key, u, "commoncrawl", r["timestamp"], raw)
        if pg is not None:
            return pg, pg["status"]
    key = f"wb:{ts}:{k}"
    pg = store.page_by_key(con, key)
    if pg is None:
        if budget["wb"] <= 0 or wb.budget_left() <= 0:
            return None, "wayback budget"
        raw, actual, status = wb.fetch_capture(ts, u)
        budget["wb"] -= 1
        if raw is None:
            if status == "budget":
                return None, "wayback budget"
            pg = store.add_page(con, fetch_key=key, url=u, norm_url=k, host=host_of(u), source="wayback", status="capture fetch failed: " + status)
        elif actual is None:
            pg = store.add_page(con, fetch_key=key, url=u, norm_url=k, host=host_of(u), source="wayback", status="capture time unknown")
        else:
            pg = _store_html(con, key, u, "wayback", actual, raw)
    return pg, pg["status"]


def wiki_page(con, title, asked):
    st, d = net.get_json("https://en.wikipedia.org/w/api.php", params={
        "action": "query", "format": "json", "formatversion": "2", "prop": "revisions", "rvprop": "ids|timestamp|content", "rvslots": "main",
        "rvlimit": "1", "rvdir": "older", "rvstart": asked.strftime("%Y-%m-%dT%H:%M:%SZ"), "titles": title, "redirects": "1"})
    if st != 200 or not d:
        return None, f"http {st}"
    try:
        p = d["query"]["pages"][0]
    except Exception:
        return None, "no page"
    if p.get("missing") or not p.get("revisions"):
        return None, "no revision before the ask"
    r = p["revisions"][0]
    if P(r["timestamp"]) > asked:
        return None, "revision after the ask"
    key = f"wiki:{r['revid']}"
    pg = store.page_by_key(con, key)
    if pg is None:
        wt = r["slots"]["main"].get("content") or ""
        if wt.lstrip().upper().startswith("#REDIRECT"):
            return None, "redirect"
        txt = extract.wiki_select(extract.wikitext_to_text(wt))
        url = f"https://en.wikipedia.org/w/index.php?title={quote(p['title'].replace(' ', '_'))}&oldid={r['revid']}"
        pg = store.add_page(con, fetch_key=key, url=url, norm_url=norm_url(url) + f"?oldid={r['revid']}", host="en.wikipedia.org",
                            source="wikipedia_revision", capture_time=r["timestamp"], title=p["title"] + " - Wikipedia", text=txt,
                            method="wikitext", status="ok" if len(txt) >= 500 else "short", market_text=extract.has_forecast_text(txt))
    if pg["status"] != "ok":
        return None, pg["status"]
    return pg, "ok"


# ---------------------------------------------------------------- packet

def build(con, q, log=print, *, extra_listings=True, quick=False):
    t0 = time.time()
    sp = q["spec"]
    asked = P(q["asked_at"])
    a_ts = ts14(asked)
    lo_ts = ts14(asked - dt.timedelta(days=LOOKBACK_DAYS))
    k1 = token_rx(sp["k1"])
    k2 = token_rx(sp["k2"]) if sp.get("k2") else None
    t1, t2 = text_rx(sp["k1"]), (text_rx(sp["k2"]) if sp.get("k2") else None)
    off = re.compile(sp["off"]) if sp.get("off") else None
    rep = dict(id=q["id"], asked_at=q["asked_at"], drops=collections.Counter(), by_source=collections.Counter())
    # per-question prefix listings
    for tmpl, tags in (PREFIX_HOSTS if extra_listings else []):
        if tags is not None and not (tags & set(sp["tags"])):
            continue
        for pfx in sp.get("ap", []):
            listing(con, tmpl.format(p=pfx), ts14(asked - dt.timedelta(days=LOOKBACK_DAYS))[:8], a_ts[:8], limit=6000, quick=quick)
    for pfx in (sp.get("px", []) if extra_listings else []):
        listing(con, pfx, ts14(asked - dt.timedelta(days=PX_DAYS))[:8], a_ts[:8], limit=6000, quick=quick)
    # candidate URLs
    lo_off = ts14(asked - dt.timedelta(days=OFF_DAYS))
    cands = []
    for row in con.execute("SELECT norm_url, ts, url, host FROM urls WHERE ts <= ? AND ts >= ?", (a_ts, lo_off if off else lo_ts)):
        k, ts, u, host = row
        path = k.split("/", 1)[1] if "/" in k else ""
        age_days = (asked - P(iso(ts))).total_seconds() / 86400
        if off and off.search(k):
            cands.append((7, -age_days, host, ts, u))   # official page named by the spec: no keyword test
            continue
        if ts < lo_ts or len(path) < 15 or SKIP_PATH.search("/" + path):
            continue
        h1 = set(k1.findall(path))
        if not h1:
            continue
        h2 = set(k2.findall(path)) if k2 else {"x"}
        if not h2 or extract.MARKET_HOSTS.search(host) or host in SKIP_HOSTS:
            continue
        ud = URLDATE.search(path)
        if ud:
            try:
                d_url = dt.datetime(int(ud.group(1)), int(ud.group(2)), int(ud.group(3) or 15), tzinfo=UTC)
            except ValueError:
                d_url = None
            if d_url and (d_url > asked + dt.timedelta(days=1) or d_url < asked - dt.timedelta(days=80)):
                continue
        score = 2 * min(len(h1), 3) + min(len(h2), 3) + (2 if age_days <= 10 else 1 if age_days <= 21 else 0)
        cands.append((score, -age_days, host, ts, u))
    rep["urls_found"] = len(cands)
    by_host = collections.defaultdict(list)
    for x in sorted(cands, reverse=True):
        by_host[x[2]].append(x)
    sel = []
    for rnd in range(MAX_PER_HOST + 2):
        sel.extend(sorted([v[rnd] for v in by_host.values() if len(v) > rnd], reverse=True))
    # fetch
    kept, seen_text, seen_titles = [], set(), []
    per_host, host_fail = collections.Counter(), collections.Counter()
    budget = {"wb": MAX_WB_FETCH}
    tried = 0
    for score, nage, host, ts, u in sel:
        if tried >= MAX_SELECT or len(kept) >= TARGET_PAGES:
            break
        if per_host[host] >= MAX_PER_HOST or host_fail[host] >= 2:
            continue
        tried += 1
        pg, why = fetch_page(con, u, ts, a_ts, budget)
        con.commit()
        if pg is None or why != "ok":
            rep["drops"]["no main text (short, paywall or script page)" if why == "no main text" else why] += 1
            if why == "no main text":
                host_fail[host] += 1
            continue
        if pg["capture_time"] > iso(a_ts):
            rep["drops"]["capture after the ask"] += 1
            continue
        full = (pg["title"] or "") + "\n" + pg["text"]
        is_off = bool(off and off.search(pg["norm_url"]))
        if (not t1.search(full) or (t2 is not None and not t2.search(full))) and not is_off:
            rep["drops"]["off topic"] += 1
            host_fail[host] += 1
            continue
        if pg["market_text"]:
            rep["drops"]["market or odds text"] += 1
            continue
        letters = re.sub(r"[^a-z]+", "", re.sub(r"\(reuters\)|\(ap\)|\(afp\)", "", pg["text"].lower()))
        sigs = {letters[80:240]} if len(letters) > 300 else {letters[:160]}
        tl = re.sub(r"[^a-z]+", "", (pg["title"] or "").lower().split(" | ")[0].split(" - ")[0])
        if len(tl) > 28:
            sigs.add("t:" + tl[:60])
        words = set(re.findall(r"[a-z0-9]+", (pg["title"] or "").lower().split(" | ")[0])) - {"the", "a", "of", "to", "in", "as", "and", "on", "for", "by", "u", "s"}
        if sigs & seen_text or any(len(words & w) >= 0.6 * max(len(words | w), 1) for w in seen_titles if len(words) >= 5):
            rep["drops"]["duplicate wire text"] += 1
            continue
        seen_titles.append(words)
        pub = pg["published"]
        if pub and P(pub) > asked + dt.timedelta(hours=14):
            rep["drops"]["published date after the ask"] += 1
            continue
        if pub and P(pub) < asked - dt.timedelta(days=STALE_DAYS) and not is_off:
            rep["drops"][f"stale (published more than {STALE_DAYS} days before the ask)"] += 1
            host_fail[host] += 1
            continue
        seen_text |= sigs
        per_host[host] += 1
        kept.append(pg)
        rep["by_source"][pg["source"]] += 1
    rep["urls_tried"] = tried
    rep["wayback_fetches"] = MAX_WB_FETCH - budget["wb"]
    nw = 0
    for title in sp.get("wiki", []):
        if nw >= MAX_WIKI:
            break
        pg, why = wiki_page(con, title, asked)
        con.commit()
        if not pg:
            rep["drops"]["wikipedia: " + why] += 1
            continue
        if pg["market_text"]:
            rep["drops"]["market or odds text"] += 1
            continue
        kept.append(pg)
        rep["by_source"]["wikipedia_revision"] += 1
        nw += 1
    # checks: every packet page is re-read and checked for leakage
    late, bad = [], []
    for pg in kept:
        if P(pg["capture_time"]) > asked:
            bad.append(("capture after the ask", pg["url"]))
        if pg["published"] and P(pg["published"]) > asked + dt.timedelta(hours=14):
            bad.append(("published after the ask", pg["url"]))
        if extract.MARKET_HOSTS.search(pg["host"]) or pg["market_text"]:
            bad.append(("market host or text", pg["url"]))
        for ld in extract.late_dates((pg["title"] or "") + "\n" + pg["text"], asked.date()):
            late.append(dict(url=pg["url"], **ld))
    hosts = sorted({pg["host"] for pg in kept})
    rep.update(pages=len(kept), hosts=len(hosts), host_list=hosts, chars=sum(len(pg["text"]) for pg in kept),
               page_check_failures=bad, late_dates=late, n_late=len(late), n_late_unclear=sum(1 for x in late if x["kind"] == "unclear"),
               passed=bool(len(kept) >= PASS_PAGES and len(hosts) >= PASS_HOSTS and not bad),
               seconds=round(time.time() - t0, 1), drops=dict(rep["drops"]), by_source=dict(rep["by_source"]))
    con.execute("DELETE FROM packet WHERE question_id = ?", (q["id"],))
    con.executemany("INSERT INTO packet VALUES (?,?,?)", [(q["id"], pg["id"], i) for i, pg in enumerate(kept)])
    con.execute("INSERT OR REPLACE INTO reports VALUES (?,?,?,?)", (q["id"], int(rep["passed"]), json.dumps(rep, ensure_ascii=False),
                                                                   dt.datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")))
    con.commit()
    return rep
