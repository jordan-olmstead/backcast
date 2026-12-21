"""Offline topic selection and retrieval terms for recurring collection."""
import pytest

from backcast import topics


@pytest.mark.parametrize("headline, expected", [
    ("Will the two governments sign a ceasefire?", "geopolitics"),
    ("Will the Unity Party win a majority of seats in parliament?", "elections"),
    ("Will the prime minister resign?", "politics"),
    ("Will the central bank hold its policy rate unchanged?", "economy"),
    ("Will payrolls rise by more than 50,000?", "economy"),
    ("Will Acme report positive earnings?", "business"),
    ("Will Lumina release its new AI model?", "tech"),
    ("Will the grid suffer a major cyberattack?", "tech"),
    ("Will the FDA approve the vaccine?", "science_health"),
    ("Will the Supreme Court rule on the law?", "law_policy"),
    ("Will Horizon win Best Picture at the Oscars?", "culture"),
    ("Will a hurricane make landfall?", "climate_disaster"),
])
def test_topics(headline, expected):
    assert topics.classify(headline, []) == expected


@pytest.mark.parametrize("headline, tags", [
    ("What will the president say?", ["Politics"]),
    ("Will the CEO mention earnings?", ["Mentions"]),
    ("Will the AI stock close above $100?", ["Tech"]),
    ("Will the Bitcoin price rise after the Fed decision?", ["Economy"]),
    ("Will oil prices rise after sanctions?", ["Economy"]),
    ("Will the highest temperature in Paris exceed 35 C?", ["Climate and Weather"]),
    ("Will the coach resign?", ["Sports"]),
    ("Will the election winner share 50 tweets?", ["Politics"]),
    ("Who will win Love Island?", ["Entertainment"]),
    ("Will a county executive win the special election?", ["Elections"]),
    ("Will the mayoral election go to a runoff?", ["Elections"]),
    ("Will two presidents hug at the G20 summit?", ["Politics"]),
    ("Will there be ≤6 earthquakes worldwide?", ["Climate and Weather"]),
    ("Will a new season begin?", ["Entertainment"]),
])
def test_exclusions(headline, tags):
    assert topics.classify(headline, tags) is None


def test_use_event_taxonomy_for_ambiguous_title():
    assert topics.classify("Will Liberty win?", ["Elections"]) == "elections"
    assert topics.classify("Will the legislature enact a tax cut?", ["Politics"]) == "law_policy"


def test_search_terms_keep_leading_names_and_expand_headline_forms(monkeypatch):
    def lookup(names):
        assert "Atlas" in names
        return ["Atlas"]

    monkeypatch.setattr(topics.spec, "wiki_titles", lookup)
    sp = topics.search_spec("Will Atlas merge with Acme Corp?", "business")
    assert sp["wiki"] == ["Atlas"]
    assert {"atlas", "acme"} <= set(sp["k1"].split("|"))
    assert "corp" not in sp["k1"].split("|")
    assert "merger" in sp["k2"].split("|")

    sp = topics.search_spec("Will the Federal Reserve cut rates in July?", "economy", wiki=False)
    keys = set(sp["k1"].split("|"))
    assert {"fed", "fomc", "federal-reserve"} <= keys
    assert not {"july", "reserve", "will"} & keys
    assert "econ" in sp["tags"]
    assert sp["query"].startswith("Will the Federal Reserve")


def test_bill_retrieval_targets_the_subject():
    q = "Will the farm bill receive above 87 Yea votes in the Senate?"
    sp = topics.search_spec(q, "law_policy", wiki=False)
    assert "farm" in sp["k1"].split("|")
    assert "bill" in sp["k2"].split("|")
    assert not {"yea", "senate"} & set(sp["k1"].split("|"))


def test_distinct_topic_terms():
    sp = topics.search_spec("Will the UN Secretary-General be confirmed?", "geopolitics", wiki=False)
    assert "general" not in sp["k1"].split("|")
    assert "un" in sp["k1"].split("|")
    sp = topics.search_spec("Will China decrease tariffs?", "economy", wiki=False)
    assert "tariff" in sp["k2"] and "china" not in sp["k2"]
