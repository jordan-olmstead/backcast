from datetime import datetime, timedelta, timezone
from pathlib import Path
from contextlib import closing

import pytest

from backcast import bench, cli, collector, feeds, net, packets, store, topics, venues

NOW = datetime(2024, 3, 1, tzinfo=timezone.utc)
EARLY = NOW - timedelta(days=14)


def item(venue="kalshi", key="demo", title="Will GDP grow?", event="growth", **fields):
    m = venues.Market(venue, key, event, "https://example.com", title, ["Official release"],
                      "2024-01-01", "2024-02-27", 0, "2024-02-28")
    return feeds.Listing(m._replace(**fields), title, [], None, {})


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(net, "HOME", str(tmp_path / "data"))
    monkeypatch.setattr(net, "get_json", lambda *a, **kw: pytest.fail("unexpected request"))
    monkeypatch.setattr(venues, "metaculus_token", lambda: "")


def test_eligibility_and_ask_dates():
    valid = item()._replace(deadline="2024-02-26")
    q, a, _ = collector.candidate(valid, EARLY, NOW, topics.TOPICS)
    assert q["asked_at"] == "2024-02-19T00:00:00Z"
    assert not ({"outcome", "resolved_at", "market_price"} & q.keys())
    assert a["outcome"] == 0
    assert collector.candidate(item(opened="2024-02-23"), EARLY, NOW, topics.TOPICS)[0]["asked_at"] == "2024-02-24T00:00:00Z"
    for invalid in [item(opened="2024-02-26"), item(outcome=None), item(resolved="2023-12-12"),
                    item(rules=[None]), item(resolved="2024-03-02"), item(title="Will BTC rise?")]:
        assert collector.candidate(invalid, EARLY, NOW, topics.TOPICS) is None
    assert collector.candidate(valid, EARLY, NOW, ["culture"]) is None


def test_balance_events_and_duplicates():
    listings = [item(), item(key="duplicate", title="Will GDP fall?"),
                item("polymarket", "trade", "Will tariffs increase?", "trade"),
                item("metaculus", "32", "Will the Senate pass a bill?", "32"),
                item("kalshi", "second", "Will the Senate pass a bill!", "second")]
    opts = [collector.candidate(x, EARLY, NOW, topics.TOPICS) for x in listings]
    picked = collector.select(opts, [], 8)
    assert len(picked) == 3
    assert len({q["venue"] for q, a, raw in picked}) == 3
    assert not collector.select(opts, [q for q, a, raw in picked], 8)


def test_discovery_without_credentials_and_with_a_failed_feed(monkeypatch):
    def scan(venue, *args):
        if venue == "kalshi":
            raise ValueError("unavailable")
        assert venue == "polymarket"
        yield item(venue)

    monkeypatch.setattr(feeds, "scan", scan)
    found, errors = collector.discover(NOW, 14, topics.TOPICS, collector.SOURCES, 2)
    assert errors == ["kalshi"] and len(found) == 1


def test_reference_prices_ignore_future_and_stale_points(monkeypatch):
    ts = int(NOW.timestamp())
    q = {"asked_at": venues.iso(NOW), "venue": "polymarket"}
    raw = {"outcomes": ["No", "Yes"], "clobTokenIds": ["no", "yes"]}
    points = [{"timestamp": ts - 3, "price": 0.3}, {"timestamp": ts + 1, "price": 0.99}]
    monkeypatch.setattr(venues, "get", lambda url, params: {"data": points} if params["token_id"] == "yes" else {})
    assert collector.price(q, raw) == 0.3
    points[0]["timestamp"] = ts - 22000
    assert collector.price(q, raw) is None
    q["venue"] = "kalshi"
    candles = [{"end_period_ts": ts + 60, "price": {"close_dollars": "1.00"}},
               {"end_period_ts": ts, "price": {"close_dollars": "0.23"}}]
    monkeypatch.setattr(venues, "get", lambda *args: {"candlesticks": candles})
    assert collector.price(q, {"ticker": "KXDEMO-24-A"}) == 0.23


def test_rolling_batch_retries_only_failed_packets(monkeypatch):
    now = datetime.now(timezone.utc)
    count = {}
    def scan(venue, *args):
        for key, title in [("one", "Will GDP rise?"), ("two", "Will inflation rise?")]:
            yield item(key=key, event=key, title=title, opened=venues.iso(now - timedelta(days=13)),
                       closed=venues.iso(now - timedelta(days=2)), resolved=venues.iso(now - timedelta(days=1)))

    def build(con, q, **kwargs):
        key = q["id"]
        count[key] = count.get(key, 0) + 1
        passed = key.endswith("one") or count[key] > 1
        con.execute("INSERT OR REPLACE INTO reports VALUES (?,?,?,?)", (key, passed, "{}", ""))
        if passed:
            for i in range(8):
                url = f"https://{i}.example/{key}"
                pg = store.add_page(con, fetch_key=url, url=url, norm_url=url, source="wayback",
                                    capture_time=q["asked_at"], title="GDP", text="historical data",
                                    host=f"{i}.example", status="ok", method="dom")
                con.execute("INSERT INTO packet VALUES (?,?,?)", (key, pg["id"], i))
        con.commit()
        return {"pages": 8, "hosts": 8, "passed": passed}

    monkeypatch.setattr(feeds, "scan", scan)
    monkeypatch.setattr(collector, "price", lambda q, raw: 0.3)
    monkeypatch.setattr(topics, "search_spec", lambda q, d: {"tags": ["global"]})
    monkeypatch.setattr(packets, "build", build)
    cmd = ["collect", "--venues", "kalshi", "--cached-listings"]
    cli.main(cmd + ["--preview"])
    assert not count and not Path("data/rolling/questions.jsonl").exists()
    cli.main(cmd)
    assert list(bench.by_id("data/rolling/questions.jsonl")) == ["kalshi-one"]
    cli.main(cmd)
    cli.main(cmd)
    assert count == {"kalshi-one": 1, "kalshi-two": 2}
    for file in ("questions.jsonl", "answers.jsonl", "packets.jsonl.gz"):
        assert set(bench.by_id("data/rolling/" + file)) == {"kalshi-one", "kalshi-two"}
    with closing(store.connect(bench.database("data/rolling"))) as db:
        assert db.execute("SELECT count(*) FROM packet").fetchone()[0] == 16
