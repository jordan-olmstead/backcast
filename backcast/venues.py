"""Convert venue links and IDs to binary questions and separate answer records."""

import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import NamedTuple
from urllib.parse import parse_qs, urlsplit

from dateutil.parser import isoparse

from . import net

GAMMA = "https://gamma-api.polymarket.com"
KALSHI = "https://external-api.kalshi.com/trade-api/v2"
METACULUS = "https://www.metaculus.com/api/posts"
UTC = dt.timezone.utc


def reference(value):
    """Parse locally. Only the fixed API endpoints below receive requests."""
    ref = urlsplit(value)
    if ref.scheme in ("http", "https"):
        host = (ref.hostname or "").removeprefix("www.")
        parts = ref.path.strip("/").split("/")
        if host == "metaculus.com" and len(parts) >= 2 and parts[0] in ("questions", "posts"):
            venue, key = "metaculus", parts[1]
        elif host == "kalshi.com" and len(parts) >= 2 and parts[0] in ("markets", "events"):
            venue = "kalshi"
            key = parse_qs(ref.query).get("marketTicker", [parts[-1]])[0]
        elif host == "polymarket.com" and len(parts) in (2, 3) and parts[0] in ("event", "market"):
            venue = "event" if parts[0] == "event" and len(parts) == 2 else "polymarket"
            key = parts[-1]
        else:
            raise ValueError("expected a Metaculus, Kalshi or Polymarket question or event URL")
    else:
        venue, sep, key = value.partition(":")
        if not sep and value.upper().startswith("KX"):
            venue, key = "kalshi", value
        venue = venue.lower()

    if venue == "metaculus" and re.fullmatch(r"[0-9]+", key):
        return venue, key
    if venue == "kalshi" and re.fullmatch(r"[A-Za-z0-9_.-]+", key) and key[0].isalnum():
        return venue, key.upper()
    if venue in ("polymarket", "event") and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", key):
        return venue, key
    raise ValueError("use a link, metaculus:POST_ID, kalshi:TICKER or polymarket:MARKET_ID")


def metaculus_token():
    """Scheduled runs can read a token file without exporting a login shell environment."""
    token = os.environ.get("METACULUS_TOKEN") or os.environ.get("METACULUS_API_TOKEN")
    if token:
        return token.strip()
    try:
        return (Path(net.HOME) / "metaculus.token").read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""


def get(url, params=None, *, optional=False):
    headers = {}
    if url.startswith(METACULUS + "/"):
        token = metaculus_token()
        if not token:
            raise ValueError("set METACULUS_TOKEN to import Metaculus posts")
        headers["Authorization"] = f"Token {token}"
    status, data = net.get_json(url, params=params, headers=headers, cache=False)
    if optional and status == 404:
        return None
    if status != 200 or not isinstance(data, dict):
        hint = " (check account access)" if status in (401, 403) else ""
        raise ValueError(f"{urlsplit(url).hostname} returned {status}{hint} for {urlsplit(url).path}")
    return data


def timestamp(value):
    t = isoparse(value)
    if not t.tzinfo:
        t = t.replace(tzinfo=UTC)
    return t.astimezone(UTC).replace(microsecond=0)


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


class Market(NamedTuple):
    venue: str
    key: str | int
    event: str
    url: str
    title: str
    rules: list[str | None]
    opened: str | None
    closed: str | None
    outcome: int | None
    resolved: str | None


def record(market, as_of):
    venue, key, event, url, title, rules, opened, closed, outcome, resolved = market
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+", str(key)) or not key or not title:
        raise ValueError("missing or invalid market ID or title")
    if not opened and not as_of:
        raise ValueError(f"{key} has no opening date, supply --as-of")
    when = as_of or timestamp(opened)
    if when > dt.datetime.now(UTC) or (opened and when < timestamp(opened)):
        raise ValueError(f"{key} needs a past cutoff at or after opening")
    if any(t and when >= timestamp(t) for t in (closed, resolved)):
        raise ValueError(f"{key} needs a cutoff before closure and resolution")
    qid = f"{venue}-{key}"
    question = dict(id=qid, question=title.strip(), rules="\n\n".join(s.strip() for s in rules if s),
                    asked_at=iso(when), event=f"{venue}-{event or key}", venue=venue, url=url)
    answer = dict(id=qid, outcome=outcome, resolved_at=iso(timestamp(resolved)) if resolved else None,
                  market_price=None)
    return question, answer


def metaculus(key):
    for market, _ in metaculus_questions(key, get(f"{METACULUS}/{key}/")):
        yield market


def metaculus_questions(key, post):
    group = post.get("group_of_questions") or {}
    items = [post["question"]] if post.get("question") else group.get("questions", [])
    for q in items:
        if q.get("type") != "binary":
            continue
        rules = [q.get(k) or group.get(k) for k in ("resolution_criteria", "fine_print")]
        market = Market("metaculus", q["id"], key, f"https://www.metaculus.com/questions/{key}/",
                        q.get("title") or post.get("title"), rules, q.get("open_time") or post.get("open_time"),
                        q.get("actual_close_time"), {"yes": 1, "no": 0}.get(q.get("resolution")),
                        q.get("actual_resolve_time") or q.get("resolution_set_time"))
        yield market, q


def kalshi_markets(key):
    # Settled markets migrate from the live endpoint to the historical one.
    for path in ("markets", "historical/markets"):
        obj = get(f"{KALSHI}/{path}/{key}", optional=True)
        if obj:
            yield obj["market"]
            return
    for path in ("markets", "historical/markets"):
        params = {"event_ticker": key, "limit": 100}
        while True:
            page = get(f"{KALSHI}/{path}", params)
            for m in page["markets"]:
                if m["event_ticker"] == key:
                    yield m
            if not page.get("cursor"):
                break
            params["cursor"] = page["cursor"]


def kalshi(key):
    for m in kalshi_markets(key):
        market = kalshi_market(m)
        if market:
            yield market


def kalshi_market(m):
    if m.get("market_type") != "binary":
        return None
    event = m["event_ticker"]
    url = f"https://kalshi.com/markets/{event.split('-')[0].lower()}/{event.lower()}?marketTicker={m['ticker']}"
    title = m.get("title") or event
    yes = m.get("yes_sub_title")
    if yes and yes.lower() not in title.lower():
        title += f" (YES = {yes})"
    outcome = {"yes": 1, "no": 0}.get(m.get("result")) if m.get("status") == "finalized" else None
    return Market("kalshi", m["ticker"], event, url, title, [m.get("rules_primary"), m.get("rules_secondary")],
                  m.get("open_time"), m.get("close_time"), outcome, m.get("settlement_ts"))


def array(value):
    return json.loads(value) if isinstance(value, str) else value or []


def polymarket(key, event=False):
    if event:
        items = get(f"{GAMMA}/events/slug/{key}")["markets"]
    else:
        path = key if key.isdigit() else f"slug/{key}"
        items = [get(f"{GAMMA}/markets/{path}")]
    for m in items:
        market = polymarket_market(m, key if event else None)
        if market:
            yield market


def polymarket_market(m, parent=None):
    labels = [x.lower() for x in array(m.get("outcomes"))]
    if sorted(labels) != ["no", "yes"]:
        return None
    parent = parent or (m.get("events") or [{}])[0].get("slug") or m["slug"]
    url = f"https://polymarket.com/event/{parent}"
    if parent != m["slug"]:
        url += "/" + m["slug"]
    outcome = None
    # Current and legacy Gamma records use different resolution status fields.
    statuses = {m[k] for k in ("resolutionStatus", "umaResolutionStatus") if m.get(k)}
    settled = statuses == {"resolved"} or (not statuses and m.get("automaticallyResolved") is True)
    closed = m.get("closedTime") if m.get("closed") else None
    if closed and settled:
        prices = [float(x) for x in array(m.get("outcomePrices"))]
        if sorted(prices) == [0, 1]:
            outcome = int(prices[labels.index("yes")])
    return Market("polymarket", m["id"], parent, url, m["question"], [m.get("description")],
                  m.get("startDate") or m.get("acceptingOrdersTimestamp"), closed, outcome,
                  closed if outcome is not None else None)


def fetch(value):
    venue, key = reference(value)
    if venue == "event":
        return polymarket(key, event=True)
    return {"kalshi": kalshi, "metaculus": metaculus, "polymarket": polymarket}[venue](key)
