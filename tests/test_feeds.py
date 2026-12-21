"""Offline venue feed contracts."""

import datetime as dt

import pytest

from backcast import feeds, net, venues

SINCE = dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc)
NOW = dt.datetime(2024, 1, 20, tzinfo=dt.timezone.utc)
CLOSE = "2024-01-18T00:00:00Z"


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(net, "HOME", str(tmp_path))
    monkeypatch.setattr(net, "get_json", lambda *a, **kw: pytest.fail("unexpected network request"))
    monkeypatch.delenv("METACULUS_TOKEN", raising=False)
    monkeypatch.delenv("METACULUS_API_TOKEN", raising=False)


def test_kalshi_nested_events_and_pagination(monkeypatch):
    calls = []

    def get(url, params):
        assert url == venues.KALSHI + "/events"
        assert params["status"] == "settled" and params["with_nested_markets"] == "true"
        assert params["min_updated_ts"] == int(SINCE.timestamp())
        calls.append(params.get("cursor"))
        contract = dict(market_type="binary", ticker="KXDEMO-24-B", event_ticker="KXDEMO-24",
                        title="Will GDP grow?", status="finalized", result="no", settlement_ts=CLOSE,
                        occurrence_datetime="2024-01-17T00:00:00Z")
        if len(calls) == 1:
            return {"events": [{"title": "No markets"}], "cursor": "page2"}
        event = dict(title="GDP", category="Economics", markets=[contract, dict(contract, market_type="scalar")])
        return {"events": [event], "cursor": "page3"}

    monkeypatch.setattr(venues, "get", get)
    row, = feeds.scan("kalshi", SINCE, NOW, 2)
    assert calls == [None, "page2"]
    assert row.market.key == "KXDEMO-24-B" and row.market.outcome == 0
    assert row.market.resolved == CLOSE and row.deadline == row.raw["occurrence_datetime"]
    assert row.tags == ["Economics"] and row.title == "GDP"


def test_polymarket_keyset_and_status_fields(monkeypatch):
    calls = []

    def get(url, params):
        assert url == venues.GAMMA + "/events/keyset"
        assert params["end_date_min"] == venues.iso(SINCE) and params["end_date_max"] == venues.iso(NOW)
        assert params["closed"] == "true" and 1 in params["exclude_tag_id"]
        calls.append(params.get("after_cursor"))
        if len(calls) == 1:
            return {"events": [], "next_cursor": "more"}
        m = dict(slug="bank-cut", id=4, question="Will the bank cut rates?", outcomes='["No","Yes"]',
                 outcomePrices=["0", "1"], closed=True, closedTime=CLOSE, automaticallyResolved=True)
        event = dict(slug="rates", title="Interest rates", endDate=CLOSE, tags=[{"slug": "macro"}],
                     markets=[m, dict(m, id=5, resolutionStatus="resolved"),
                              dict(m, id=6, resolutionStatus="resolved", umaResolutionStatus="disputed"),
                              dict(m, id=7, outcomePrices=["0.5", "0.5"]), dict(m, id=8, closed=False)])
        return {"events": [event]}

    monkeypatch.setattr(venues, "get", get)
    rows = list(feeds.scan("polymarket", SINCE, NOW, 3))
    assert calls == [None, "more"]
    assert [row.market.outcome for row in rows] == [1, 1, None, None, None]
    assert rows[0].market.resolved == rows[0].deadline == CLOSE
    assert rows[0].tags == ["macro"] and rows[0].market.event == "rates"


def test_metaculus_token_and_paging(monkeypatch, tmp_path):
    with pytest.raises(ValueError, match="METACULUS_TOKEN"):
        list(feeds.scan("metaculus", SINCE, NOW, 1))
    (tmp_path / "metaculus.token").write_text("demo\n")
    calls = []

    def request(url, params, headers, cache):
        assert url == venues.METACULUS + "/" and headers == {"Authorization": "Token demo"}
        assert cache is False and params["statuses"] == "resolved"
        calls.append(params["offset"])
        q = dict(id=3, type="binary", title="Will the mission launch?", resolution="yes",
                 actual_resolve_time=CLOSE, scheduled_close_time=CLOSE)
        post = dict(id=9, title="Mission", projects={"category": [{"slug": "science"}]})
        if not params["offset"]:
            return 200, {"results": [dict(post, question=q)], "next": "https://other.example/?offset=1"}
        group = {"questions": [dict(q, id=4, resolution=None), dict(q, id=5, type="numeric")]}
        return 200, {"results": [dict(post, id=10, group_of_questions=group)]}

    monkeypatch.setattr(net, "get_json", request)
    first, second = feeds.scan("metaculus", SINCE, NOW, 3)
    assert calls == [0, 1]
    assert first.tags == ["science"] and first.market.outcome == 1 and first.deadline == CLOSE
    assert second.market.outcome is None and second.market.event == "10"
    monkeypatch.setenv("METACULUS_TOKEN", "preferred")
    assert venues.metaculus_token() == "preferred"
