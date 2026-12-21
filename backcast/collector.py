"""Collect recently resolved binary questions and build a cumulative, local evaluation batch."""

from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone
import fcntl
import json
from pathlib import Path
import re
import sqlite3
import sys

from . import feeds, importer, net, packets, store, topics, venues

SOURCES = ("kalshi", "polymarket", "metaculus")
UTC = timezone.utc


def candidate(item, since, now, domains):
    """Keep the forecast time before the decision, even if trading stopped early."""
    m = item.market
    if m.outcome not in (0, 1) or not m.resolved or not m.opened or not any(m.rules):
        return None
    resolved = venues.timestamp(m.resolved)
    if not since <= resolved <= now:
        return None
    domain = topics.classify(f"{item.title} {m.title}", item.tags)
    if domain not in domains:
        return None
    opened = venues.timestamp(m.opened)
    end = min(venues.timestamp(t) for t in (m.closed, item.deadline, m.resolved) if t)
    cutoff = end - timedelta(days=7)
    if opened > cutoff:
        cutoff = opened + timedelta(days=1)
    if cutoff >= end - timedelta(hours=1):
        return None
    q, answer = venues.record(m, cutoff)
    q["domain"] = domain
    return q, answer, item.raw


def signature(q):
    return " ".join(re.findall(r"\w+", q["question"].lower()))


def select(options, previous, limit):
    """Balance topics and venues without ranking candidates on their outcomes."""
    prior = list(previous)
    events = {q["event"] for q in prior}
    seen = {signature(q) for q in prior}
    ids = {q["id"] for q in prior}
    options = [o for o in options if o[0]["id"] not in ids and o[0]["event"] not in events
               and signature(o[0]) not in seen]
    by_topic = Counter(q["domain"] for q in prior)
    by_venue = Counter()

    def priority(row):
        q = row[0]
        return (by_venue[q["venue"]], by_topic[q["domain"]],
                -venues.timestamp(q["asked_at"]).timestamp(), q["id"])

    chosen = []
    while options and len(chosen) < limit:
        pick = min(options, key=priority)
        chosen.append(pick)
        q = pick[0]
        by_topic[q["domain"]] += 1
        by_venue[q["venue"]] += 1
        options = [o for o in options if o[0]["event"] != q["event"] and signature(o[0]) != signature(q)]
    return chosen


def discover(now, days, domains, sources, pages):
    since = now - timedelta(days=days)
    options, errors = [], []
    for venue in sources:
        start = len(options)
        total = invalid = 0
        try:
            if venue == "metaculus" and not venues.metaculus_token():
                print("metaculus: skipped (no token configured)")
                continue
            for item in feeds.scan(venue, since, now, pages):
                total += 1
                try:
                    row = candidate(item, since, now, domains)
                except (ValueError, TypeError, OverflowError):
                    invalid += 1
                    continue
                if row:
                    options.append(row)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            errors.append(venue)
            print(f"{venue}: {exc}", file=sys.stderr)
        print(f"{venue}: {total} binary markets, {len(options) - start} eligible, {invalid} invalid")
    return options, errors


def price(q, raw):
    """Optional reference price. Ignore candles or trades after the forecast time."""
    ts = int(venues.timestamp(q["asked_at"]).timestamp())
    if q["venue"] == "polymarket":
        labels = [s.lower() for s in venues.array(raw.get("outcomes"))]
        tokens = venues.array(raw.get("clobTokenIds"))
        if not tokens or "yes" not in labels:
            return None
        token = tokens[labels.index("yes")]
        data = venues.get("https://data-api.polymarket.com/v2/prices-history", {
            "token_id": token, "start": ts - 21600, "end": ts})
        points = [(int(p["timestamp"]), float(p["price"])) for p in data.get("data", [])
                  if ts - 21600 <= int(p["timestamp"]) <= ts]
        return max(points)[1] if points else None
    if q["venue"] == "kalshi":
        ticker = raw["ticker"]
        series = ticker.split("-")[0]
        url = f"{venues.KALSHI}/series/{series}/markets/{ticker}/candlesticks"
        data = venues.get(url, {"start_ts": ts - 86400, "end_ts": ts, "period_interval": 60})
        candles = sorted((c for c in data.get("candlesticks", []) if ts - 86400 < c["end_period_ts"] <= ts),
                         key=lambda c: c["end_period_ts"], reverse=True)
        for c in candles:
            trade = (c.get("price") or {}).get("close_dollars")
            if trade is not None:
                return float(trade)
        if candles:
            b = (candles[0].get("yes_bid") or {}).get("close_dollars")
            a = (candles[0].get("yes_ask") or {}).get("close_dollars")
            if b and a and 0 <= float(a) - float(b) <= 0.10:
                return (float(b) + float(a)) / 2
    return None


def reuse_urls(con, since):
    """Reuse dated news listings collected for other questions, without copying private inputs."""
    path = Path(net.HOME) / "backcast.db"
    if not path.is_file():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as shared:
        rows = shared.execute("SELECT norm_url, ts, url, host FROM urls WHERE ts>=?",
                              (packets.ts14(since - timedelta(days=packets.LOOKBACK_DAYS)),))
        store.add_urls(con, rows)
        con.commit()


def publish(con, batch):
    """Expose only questions with passing evidence. Keep candidates and outcomes out of the index."""
    passed = con.execute("SELECT c.question, c.answer FROM candidates c JOIN reports r "
                         "ON r.question_id=c.id WHERE r.passed=1 ORDER BY c.rowid").fetchall()
    importer.export_packets(batch, con)
    importer.save(batch / "answers.jsonl", (json.loads(r["answer"]) for r in passed))
    importer.save(batch / "questions.jsonl", (json.loads(r["question"]) for r in passed))
    print(f"{batch}: {len(passed)} questions ready to score")


def collect(args):
    if min(args.days, args.limit, args.max_pages) < 1:
        sys.exit("--days, --limit and --max-pages must be positive")
    batch = Path(net.HOME) / "rolling"
    batch.mkdir(parents=True, exist_ok=True)
    with (batch / "collect.lock").open("a") as lock, closing(store.connect(batch / "archive.db")) as con:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("a collection is already running")
        if (batch / "questions.jsonl").exists() and not con.execute(
                "SELECT 1 FROM sqlite_master WHERE name='candidates'").fetchone():
            sys.exit("data/rolling already belongs to another batch")
        con.execute("CREATE TABLE IF NOT EXISTS candidates(id TEXT PRIMARY KEY, question TEXT, "
                    "answer TEXT, attempts INTEGER DEFAULT 0)")
        previous = [json.loads(r[0]) for r in con.execute("SELECT question FROM candidates")]
        now = datetime.now(UTC)
        print(f"{venues.iso(now)} scanning the last {args.days} days")
        options, errors = discover(now, args.days, args.topics, args.venues, args.max_pages)
        chosen = select(options, previous, args.limit)
        print(f"{len(chosen)} new events, {len(previous)} previously selected")
        for q, answer, raw in chosen:
            print(f"{q['domain']}  {q['venue']}  {q['asked_at'][:10]}  {q['question']}")
            if args.preview:
                continue
            try:
                p = price(q, raw)
                if p is not None and 0 <= p <= 1:
                    answer["market_price"] = p
            except (ValueError, KeyError, TypeError, IndexError, OSError):
                print(f"{q['id']}: no reference price available")
            con.execute("INSERT INTO candidates(id,question,answer) VALUES(?,?,?)",
                        (q["id"], json.dumps(q), json.dumps(answer)))
            con.commit()

        if not args.preview:
            errors.extend(build_pending(con, args))
            publish(con, batch)
        if errors:
            sys.exit("collection incomplete: " + ", ".join(errors))


def build_pending(con, args):
    """Retry failed packets once on a later run. Completed packets stay in place."""
    errors = []
    queue = con.execute("SELECT c.question FROM candidates c LEFT JOIN reports r ON r.question_id=c.id "
                        "WHERE c.attempts<2 AND COALESCE(r.passed,0)=0 ORDER BY c.attempts, c.rowid")
    pending = [json.loads(r[0]) for r in queue]
    pending = [q for q in pending if q["domain"] in args.topics and q["venue"] in args.venues]
    pending = pending[:args.limit + 2]
    if pending:
        reuse_urls(con, min(venues.timestamp(q["asked_at"]) for q in pending))
        for q in pending:
            q["spec"] = topics.search_spec(q["question"], q["domain"])
            store.put_question(con, q)
        con.commit()
        if not args.cached_listings:
            packets.ensure_listings(con, pending, log=print, quick=True)
    for q in pending:
        try:
            report = packets.build(con, q, extra_listings=not args.cached_listings, quick=True)
            print(f"{q['id']}: {report['pages']} pages from {report['hosts']} hosts, "
                  f"pass={report['passed']}")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            con.rollback()
            errors.append(q["id"])
            print(f"{q['id']}: {exc}", file=sys.stderr)
        con.execute("UPDATE candidates SET attempts=attempts+1 WHERE id=?", (q["id"],))
        con.commit()
    return errors
