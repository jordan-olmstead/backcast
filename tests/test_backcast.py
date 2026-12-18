"""Offline tests: the as-of cutoff of search and read, the earliest-capture rule of the URL index, and date handling."""
import datetime as dt

import pytest

from backcast import extract, packets, search, spec, store


@pytest.fixture
def con(tmp_path):
    c = store.connect(str(tmp_path / "t.db"))
    page = dict(host="example.com", source="wayback", status="ok", title="Fed raises rates", method="dom")
    store.add_page(c, fetch_key="a", url="https://example.com/a", norm_url="example.com/a", capture_time="2026-09-01T10:00:00Z",
                   published="2026-09-01T09:00:00Z", text="The Fed raised interest rates by 25 basis points.", **page)
    store.add_page(c, fetch_key="b", url="https://example.com/b", norm_url="example.com/b", capture_time="2026-09-20T10:00:00Z",
                   text="After the Fed decision, interest rates stayed high.", **page)
    store.add_page(c, fetch_key="c", url="https://example.com/c", norm_url="example.com/c", capture_time="2026-09-01T10:00:00Z",
                   published="2026-09-25T00:00:00Z", text="Interest rates outlook, updated later.", **page)
    store.add_page(c, fetch_key="d", url="https://example.com/d", norm_url="example.com/d", capture_time="2026-09-01T10:00:00Z",
                   text="Polymarket odds on interest rates.", market_text="polymarket", **page)
    return c


def test_search_hides_pages_after_the_ask(con):
    urls = [r["url"] for r in search.search(con, "interest rates", "2026-09-10T00:00:00Z")]
    assert urls == ["https://example.com/a"]
    assert len(search.search(con, "interest rates", "2026-09-30")) == 3   # the market page never shows


def test_read_refuses_a_later_page(con):
    assert "error" in search.read(con, "https://example.com/b", "2026-09-10T00:00:00Z")
    assert search.read(con, "https://example.com/a", "2026-09-10T00:00:00Z")["text"].startswith("The Fed")


def test_url_index_keeps_the_earliest_capture(con):
    store.add_urls(con, [("x.com/p", "20260905000000", "https://x.com/p", "x.com")])
    store.add_urls(con, [("x.com/p", "20260910000000", "https://x.com/p", "x.com")])
    store.add_urls(con, [("x.com/p", "20260901000000", "https://x.com/p", "x.com")])
    assert con.execute("SELECT ts FROM urls").fetchone()[0] == "20260901000000"


def test_late_dates_use_the_year_of_the_ask():
    late = extract.late_dates("The vote is set for 20 December. It was held on 3 March 2025.", dt.date(2027, 12, 1))
    assert [x["date"] for x in late] == ["2027-12-20"]
    assert late[0]["kind"] == "scheduled"


def test_plan_templates_the_month():
    lo = dt.datetime(2026, 12, 20, tzinfo=dt.timezone.utc)
    hi = dt.datetime(2027, 1, 5, tzinfo=dt.timezone.utc)
    jobs = [j for j in packets.plan({"global"}, lo, hi) if j[0] == "cnbc"]
    assert [(p, frm) for _, p, frm, _ in jobs] == [("cnbc.com/2026/12/*", "20261201"), ("cnbc.com/2027/01/*", "20270101")]


def test_draft_spec_names_and_tags():
    sp = spec.draft("Will Friedrich Merz cease to be Chancellor of Germany before 31 October 2026?", wiki=False)
    assert "merz" in sp["k1"].split("|") and "germany" in sp["tags"] and sp["tags"][0] == "global"
