# backcast

Backcast collects archived web pages for forecasting questions and keeps only pages that existed before each
question's ask time. Search runs from local scripts and needs no server and no paid API. Wayback Machine section
listings, Common Crawl and Wikipedia revisions supply the pages, and SQLite full-text search makes them searchable.

The code comes from the November 2026 archive batch of the model benchmark, where 148 of 158 packets passed.

## Setup

```sh
uv venv .venv --python 3.12 && uv pip install --python .venv/bin/python -e '.[dev]'
.venv/bin/python -m pytest -q
```

Data goes to `data/` (or `$BACKCAST_HOME`): the database `backcast.db` and a cache of small API answers.

## Run

1. Write `questions.jsonl`: one object per line with `id`, `question`, `asked_at` (ISO UTC) and optional `rules`.
2. Optional: run `backcast spec questions.jsonl -o specs.jsonl`, then check or edit each `spec` (see below).
3. Run `backcast run specs.jsonl`. The command can be stopped and run again; it skips built questions.
4. Run `backcast status specs.jsonl` to see which questions pass.
5. Run `backcast report runs/<name> specs.jsonl` to write the packets, `reports.jsonl` and `summary.md`.
6. Read every "unclear" late date that `summary.md` counts before you use a packet.

## How a packet is built

1. **URL index.** For each month the questions need, backcast lists the URLs that the Wayback Machine first captured
   in about 200 news-site sections (`backcast/sources.py`). The `urls` table stores the earliest capture of each URL.
   News URLs usually hold the headline words.
2. **Candidates.** The question's keywords are matched against the URL paths first captured in the 35 days before
   the ask. Candidates are ranked by keyword hits and recency, with at most 3 per site.
3. **Text.** For each candidate, backcast takes the latest Common Crawl capture at or before the ask, or the Wayback
   capture, and extracts the main text (at most 6,000 characters). It adds the last revision before the ask of up
   to 3 Wikipedia pages.
4. **Filters.** Backcast drops off-topic pages, pages with prediction-market or odds text, duplicate wire copies,
   pages published after the ask and pages published more than 75 days before it.
5. **Checks.** Every packet page is checked again for its capture time, publisher date and market text, and the
   dates after the ask in its text are listed. A packet passes with at least 8 pages from at least 5 sites and no
   failed check.

Every fetched page is stored, including pages that one question rejected, so later questions and the search reuse them.

## Spec

The spec decides recall. `backcast spec` drafts one from the question text; an agent that knows the question writes a
better one.

| Field | Meaning |
|---|---|
| `tags` | Source tags from `sources.py` (`econ`, `uspol`, `germany`, `mideast`, ...). `global` is always added. |
| `k1` | Entity words, a regex on URL slugs: `merz\|friedrich-merz\|cdu`. One must be in the URL and the text. |
| `k2` | Topic words, a regex: `chancellor\|coalition\|resign\|government`. One must be in the URL and the text. |
| `wiki` | Wikipedia titles: `["Friedrich Merz", "Merz cabinet"]`. |
| `ap` | URL slug prefixes listed on apnews.com/article/: `["merz", "germany"]`. |
| `px`, `off` | Optional: an official site prefix to list (`federalreserve.gov/newsevents/pressreleases/*`) and a regex for its pages. |

## Search

```sh
backcast search --as-of 2026-10-25T03:59:00Z "Merz coalition crisis"
backcast read --as-of 2026-10-25T03:59:00Z 1234
```

Search applies the cutoff in SQL on every call: it shows no page captured or published after `--as-of`, and no page
with market text. `--question ID` limits search to one packet.

For an agent harness, `backcast.agent_tools` provides `web_search` and `read_page` with the result shapes of the
automated-forecasting research tools. The cutoff comes from `BACKCAST_AS_OF`, so the model cannot change it.

## Limits

- Coverage is limited to the listed sections. Local races and small countries can fail, as 9 local elections did
  in the November batch.
- URL keyword matching lets in some off-topic pages: in the weaker November packets, about 1 news page in 4.
- The Wayback Machine limits request rates, so backcast spaces its requests 1.25 seconds apart and caps each run at
  5,000 (`BACKCAST_WAYBACK_MAX`).
- The cutoff covers documents only, so a model whose training data runs past the ask can still know the outcome.
