"""Import venue data, build evidence, and score locally. No network or LLM calls."""

import json
from pathlib import Path

import pytest

from backcast import bench, cli, net, packets, search, store, venues

OPEN = "2022-01-01T00:00:00Z"
CLOSE = "2022-02-01T00:00:00Z"
POLY = dict(id="17", slug="alpha", question="Will output rise?", description="Use the index.",
            outcomes='["No", "Yes"]', outcomePrices='["1", "0"]', startDate=OPEN,
            closed=True, closedTime="2022-02-01 00:00:00+00", umaResolutionStatus="resolved",
            events=[{"slug": "growth"}])
KAL = dict(ticker="KXDEMO-22-A", event_ticker="KXDEMO-22", market_type="binary",
           title="Which region?", yes_sub_title="East", rules_primary="Highest total",
           open_time=OPEN, close_time=CLOSE, result="yes", status="finalized", settlement_ts=CLOSE)
MET = dict(id=33, title="Will output double?", type="binary", open_time=OPEN,
           resolution_criteria="Use official data", fine_print="Exclude revisions", resolution="yes",
           actual_resolve_time=CLOSE)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(net, "HOME", str(tmp_path / "data"))
    monkeypatch.setattr(net, "get_json", lambda *a, **kw: pytest.fail("unexpected request"))
    monkeypatch.delenv("METACULUS_TOKEN", raising=False)
    monkeypatch.delenv("METACULUS_API_TOKEN", raising=False)


@pytest.mark.parametrize("link, expected", [
    ("https://www.metaculus.com/questions/42/demo/?ref=abc", ("metaculus", "42")),
    ("https://kalshi.com/markets/kxdemo/topic/kxdemo-22", ("kalshi", "KXDEMO-22")),
    ("https://kalshi.com/markets/kxdemo/kxdemo-22?marketTicker=kxdemo-22-a", ("kalshi", "KXDEMO-22-A")),
    ("KXDEMO-22-A", ("kalshi", "KXDEMO-22-A")),
    ("https://polymarket.com/event/growth", ("event", "growth")),
    ("https://polymarket.com/event/growth/alpha?tid=1", ("polymarket", "alpha")),
    ("polymarket:17", ("polymarket", "17")),
])
def test_links(link, expected):
    assert venues.reference(link) == expected


def test_mixed_file_refresh_and_deduplication(monkeypatch):
    def request(url, params, headers, cache):
        assert cache is False
        if url == venues.METACULUS + "/42/":
            assert headers == {"Authorization": "Token sample"}
            return 200, {"question": MET}
        assert not headers
        if url == venues.KALSHI + "/markets/KXDEMO-22-A":
            return 404, None
        if url == venues.KALSHI + "/historical/markets/KXDEMO-22-A":
            return 200, {"market": KAL}
        if url == venues.GAMMA + "/events/slug/growth":
            return 200, {"markets": [POLY, dict(POLY, id="18", closed=False, outcomePrices='["0", "1"]')]}
        assert url == venues.GAMMA + "/markets/17"
        return 200, POLY

    monkeypatch.setenv("METACULUS_TOKEN", "sample")
    monkeypatch.setattr(net, "get_json", request)
    Path("links.txt").write_text("# test\nhttps://polymarket.com/event/growth\nKXDEMO-22-A\nmetaculus:42\n")
    cli.main(["import", "demo", "--file", "links.txt", "--as-of", "2022-01-15"])
    cli.main(["import", "demo", "polymarket:17"])
    qs = bench.by_id("data/demo/questions.jsonl")
    ans = bench.by_id("data/demo/answers.jsonl")
    assert len(qs) == len(ans) == 4
    assert all(q["asked_at"] == "2022-01-15T00:00:00Z" for q in qs.values())
    assert all(not {"outcome", "resolved_at", "market_price"} & q.keys() for q in qs.values())
    assert all(a["market_price"] is None for a in ans.values())
    assert ans["polymarket-17"]["outcome"] == 0 and ans["polymarket-18"]["outcome"] is None
    assert ans["kalshi-KXDEMO-22-A"]["outcome"] == 1
    assert "YES = East" in qs["kalshi-KXDEMO-22-A"]["question"]
    assert qs["metaculus-33"]["rules"] == "Use official data\n\nExclude revisions"
    assert ans["metaculus-33"]["outcome"] == 1
    assert "sample" not in Path("data/demo/questions.jsonl").read_text()


def test_kalshi_event_pagination(monkeypatch):
    def get(url, params=None, **kw):
        if kw.get("optional"):
            return None
        assert params["event_ticker"] == "KXDEMO-22"
        if "historical/" in url:
            return {"markets": [KAL]}
        if "cursor" not in params:
            return {"markets": [dict(KAL, ticker="B", status="active")], "cursor": "more"}
        assert params["cursor"] == "more"
        return {"markets": [dict(KAL, ticker="C", result="no")]}

    monkeypatch.setattr(venues, "get", get)
    pairs = [venues.record(m, None) for m in venues.fetch("https://kalshi.com/markets/kxdemo/topic/kxdemo-22")]
    assert [a["outcome"] for q, a in pairs] == [None, 0, 1]
    assert len({q["event"] for q, a in pairs}) == 1


def test_metaculus_missing_access_group_and_redactions(monkeypatch):
    with pytest.raises(ValueError, match="METACULUS_TOKEN"):
        list(venues.fetch("metaculus:42"))
    group = {"questions": [dict(MET, resolution=None, resolution_criteria=None), dict(MET, type="numeric")],
             "resolution_criteria": "Shared rules"}
    monkeypatch.setattr(venues, "get", lambda url: {"group_of_questions": group})
    market, = venues.fetch("https://www.metaculus.com/questions/42/demo/")
    q, answer = venues.record(market, None)
    assert q["rules"].startswith("Shared rules")
    assert answer["outcome"] is None


def test_invalid_refs_and_late_cutoffs(monkeypatch, capsys):
    for bad in ["https://example.com/questions/42", "https://metaculus.com.evil.example/questions/42/",
                "polymarket:../x", "42", "kalshi:../../etc"]:
        with pytest.raises(ValueError):
            venues.reference(bad)
    monkeypatch.setattr(venues, "get", lambda url: POLY)
    with pytest.raises(SystemExit, match="no questions"):
        cli.main(["import", "demo", "polymarket:17", "--as-of", CLOSE])
    with pytest.raises(SystemExit, match="some inputs failed"):
        cli.main(["import", "demo", "bad", "polymarket:17"])
    assert len(bench.rows("data/demo/questions.jsonl")) == 1
    assert "cutoff" in capsys.readouterr().err


def test_rescore_after_resolution(monkeypatch, capsys):
    market = dict(POLY, closed=False)
    monkeypatch.setattr(venues, "get", lambda url: market)
    cli.main(["import", "demo", "polymarket:17"])
    run = ["bench", "run", "data/demo", "--model", "demo"]
    cli.main(run + ["--docs", "none"])
    assert "1 to ask" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="historical YES price"):
        cli.main(run + ["--docs", "none", "--price"])
    with pytest.raises(SystemExit, match="build evidence"):
        cli.main(run + ["--docs", "pages"])
    with pytest.raises(SystemExit, match="no saved facts"):
        cli.main(run)
    Path("runs/demo").mkdir(parents=True)
    Path("runs/demo/demo.none.hidden.jsonl").write_text('{"id":"polymarket-17","probability":0.2}\n')
    with pytest.raises(SystemExit, match="no binary outcomes"):
        cli.main(["bench", "score", "data/demo"])
    market["closed"] = True
    cli.main(["import", "demo", "polymarket:17"])
    cli.main(["bench", "score", "data/demo"])
    result = capsys.readouterr().out
    assert "0.0400" in result and "n/a" in result


def test_build_and_search_import(monkeypatch, capsys):
    monkeypatch.setattr(venues, "get", lambda url: POLY)
    monkeypatch.setattr(packets, "ensure_listings", lambda *a, **kw: None)
    monkeypatch.setattr(cli.spec, "wiki_titles", lambda names: [])
    marker = "growth"

    def capture(con, q):
        con.execute("DELETE FROM packet WHERE question_id=?", (q["id"],))
        for i in range(8):
            url = f"https://news{i}.example/{marker}"
            page = store.add_page(con, url=url, fetch_key=url, norm_url=url, host=f"news{i}.example",
                                  source="wayback", title="Test", capture_time=OPEN, text=marker, status="ok")
            con.execute("INSERT INTO packet VALUES (?,?,?)", (q["id"], page["id"], i))
        con.execute("INSERT OR REPLACE INTO reports VALUES (?,1,'{}',?)", (q["id"], OPEN))
        con.commit()
        return dict(urls_found=8, urls_tried=8, pages=8, hosts=8, passed=True, n_late=0,
                    n_late_unclear=0, by_source={}, seconds=0)

    monkeypatch.setattr(packets, "build", capture)
    cli.main(["import", "demo", "polymarket:17", "--build"])
    for mode in ("pages", "search"):
        cli.main(["bench", "run", "data/demo", "--model", "sample", "--docs", mode])
        assert "1 to ask" in capsys.readouterr().out
    with store.connect(bench.database("data/demo")) as con:
        assert search.search(con, "growth", OPEN)
        assert not search.search(con, "growth", "2021-01-01")
    marker = "revised"
    cli.main(["import", "demo", "--rebuild"])
    with store.connect(bench.database("data/demo")) as con:
        assert search.search(con, "revised", OPEN)
        assert not search.search(con, "growth", OPEN)


def test_event_includes_only_eligible_markets(monkeypatch):
    event = {"markets": [POLY, dict(POLY, id="18", startDate="2022-01-23T00:00:00Z")]}
    monkeypatch.setattr(venues, "get", lambda url: event)
    with pytest.raises(SystemExit, match="some inputs failed"):
        cli.main(["import", "demo", "https://polymarket.com/event/growth", "--as-of", "2022-01-15"])
    assert list(bench.by_id("data/demo/questions.jsonl")) == ["polymarket-17"]
