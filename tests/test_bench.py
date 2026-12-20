"""Offline tests of the evals: no leak into prompts, the tool loop, and scoring."""
import json
import os

import pytest

from backcast import bench, net, store

BATCH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bench", "2026-11-22")


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    old, net.HOME = net.HOME, str(tmp_path_factory.mktemp("home"))
    yield store.connect(bench.database(BATCH))
    net.HOME = old


def test_every_page_of_the_batch_predates_its_question(con):
    late = con.execute("SELECT COUNT(*) FROM packet k JOIN pages p ON p.id = k.page_id JOIN questions q ON q.id = k.question_id "
                       "WHERE p.capture_time > q.asked_at").fetchone()[0]
    assert late == 0
    assert con.execute("SELECT COUNT(DISTINCT question_id) FROM packet").fetchone()[0] == 148


def test_question_file_holds_no_outcome_or_price():
    for q in bench.rows(os.path.join(BATCH, "questions.jsonl")):
        assert not {"outcome", "market_price", "odds_range", "resolved_at"} & set(q)


def test_price_is_in_the_prompt_only_when_asked(con):
    q = bench.rows(os.path.join(BATCH, "questions.jsonl"))[0]
    for docs in ("pages", "search", "none"):
        assert "CURRENT YES PRICE" not in bench.messages(q, docs, con=con)[1]["content"]
        assert "CURRENT YES PRICE\n0.160" in bench.messages(q, docs, price=0.16, con=con)[1]["content"]


def test_search_loop_runs_tools_as_of_the_ask(con):
    q = bench.rows(os.path.join(BATCH, "questions.jsonl"))[0]
    sent = []

    def fake(body, key):
        sent.append(json.loads(json.dumps(body)))
        if len(sent) == 1:
            m = {"role": "assistant", "content": None, "tool_calls": [
                {"id": "1", "type": "function", "function": {"name": "web_search", "arguments": '{"query": "AfD Saxony-Anhalt majority"}'}}]}
        else:
            m = {"role": "assistant", "content": "Short of a majority.\nP(YES)=0.2"}
        return {"choices": [{"message": m}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}

    out = bench.forecast(con, q, bench.messages(q, "search", con=con), "m", "search", "k", send=fake)
    hits = json.loads(sent[1]["messages"][-1]["content"])
    assert hits and all(h["date"] <= q["asked_at"][:10] for h in hits)
    assert out["probability"] == 0.2 and out["tokens_in"] == 20 and out["tool_calls"][0][0] == "web_search"


def test_brier_gap():
    ans = {"a": {"outcome": 1}, "b": {"outcome": 0}}
    gap, lo, hi, n = bench.brier_gap({"a": 1.0, "b": 0.0}, {"a": 0.5, "b": 0.5}, ans, {"a": "x", "b": "y"})
    assert (gap, lo, hi, n) == (-0.25, -0.25, -0.25, 2)
