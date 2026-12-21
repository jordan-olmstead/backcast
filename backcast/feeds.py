"""Read recent event listings from fixed venue APIs. Selection happens after normalization."""

from typing import NamedTuple

from . import venues


class Listing(NamedTuple):
    market: venues.Market
    title: str
    tags: list[str]
    deadline: str | None
    raw: dict


# Sports, esports, crypto, short-term prices, daily temperatures and stock thresholds.
EXCLUDED_TAGS = (1, 64, 21, 1312, 102127, 103040, 102134, 104152, 102831, 102676)


def _events(url, params, cursor_in, cursor_out, max_pages):
    for _ in range(max_pages):
        page = venues.get(url, params)
        yield from page["events"]
        cursor = page.get(cursor_out)
        if not cursor or cursor == params.get(cursor_in):
            break
        params = {**params, cursor_in: cursor}


def _kalshi(since, max_pages):
    params = dict(status="settled", min_updated_ts=int(since.timestamp()),
                  with_nested_markets="true", limit=200)
    for event in _events(venues.KALSHI + "/events", params, "cursor", "cursor", max_pages):
        tags = [event["category"]] if event.get("category") else []
        for raw in event.get("markets") or []:
            market = venues.kalshi_market(raw)
            if market:
                yield Listing(market, event.get("title") or market.title, tags,
                              raw.get("occurrence_datetime") or event.get("strike_date"), raw)


def _polymarket(since, now, max_pages):
    params = dict(closed="true", end_date_min=venues.iso(since), end_date_max=venues.iso(now),
                  order="endDate", ascending="false", limit=100, exclude_tag_id=EXCLUDED_TAGS)
    for event in _events(venues.GAMMA + "/events/keyset", params, "after_cursor", "next_cursor", max_pages):
        tags = [t.get("slug") or t.get("label") for t in event.get("tags") or [] if t.get("slug") or t.get("label")]
        for raw in event.get("markets") or []:
            market = venues.polymarket_market(raw, event["slug"])
            if market:
                yield Listing(market, event.get("title") or market.title, tags,
                              raw.get("endDate") or event.get("endDate"), raw)


def _metaculus(since, max_pages):
    params = dict(statuses="resolved", forecast_type=["binary", "group_of_questions"],
                  include_descriptions="true", with_cp="false", scheduled_resolve_time__gte=venues.iso(since),
                  order_by="-scheduled_resolve_time", limit=100, offset=0)
    for _ in range(max_pages):
        page = venues.get(venues.METACULUS + "/", params)
        posts = page["results"]
        for post in posts:
            projects = post.get("projects") or {}
            tags = [item["slug"] for group in ("category", "tag") for item in projects.get(group) or []
                    if item.get("slug")]
            for market, raw in venues.metaculus_questions(str(post["id"]), post):
                yield Listing(market, post.get("title") or market.title, tags, raw.get("scheduled_close_time"), raw)
        # Keep the token on the known API host, regardless of the next link.
        if not posts or not page.get("next"):
            break
        params = {**params, "offset": params["offset"] + len(posts)}


def scan(venue, since, now, max_pages):
    """Yield binary listings for subsequent resolution, date and topic checks."""
    if venue == "kalshi":
        yield from _kalshi(since, max_pages)
    elif venue == "polymarket":
        yield from _polymarket(since, now, max_pages)
    elif venue == "metaculus":
        yield from _metaculus(since, max_pages)
    else:
        raise ValueError(f"unknown venue {venue!r}")
