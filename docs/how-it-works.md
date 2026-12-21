# How Backcast builds and searches the archive

A packet is the set of archived pages selected for one question. In the
[November batch](../bench/2026-11-22/README.md), 148 of 158 packets passed the checks below.

## How a packet is built

1. **Index URLs.** Backcast lists Wayback Machine captures for the months and
   [news sections](../backcast/sources.py) relevant to the question. It keeps the earliest capture
   it finds for each URL.
2. **Select candidates.** Backcast matches keywords against URL paths first captured in the
   35 days before the forecast. It ranks candidates by keyword hits and recency.
3. **Extract text.** For each candidate, Backcast tries the latest eligible Common Crawl capture,
   then Wayback. It extracts up to 6,000 characters per article and adds up to three Wikipedia
   revisions available at the cutoff.
4. **Filter.** Backcast checks keywords, duplicate stories, market or odds text, and publication dates.
   It keeps up to three news articles per host. Standard news articles can be up to 75 days old.
5. **Check coverage.** A packet passes with at least eight pages from five hosts and no failed
   page checks. The report flags later dates in the text for review, including planned events.

## Search terms

`backcast spec` drafts a search specification from the question and rules. Review the names,
abbreviations, and spellings that news sites use in headlines and URLs.

| Field | Meaning |
|---|---|
| `tags` | Source groups such as `econ`, `uspol`, or `germany`. Each search includes `global`. |
| `k1` | Entity pattern, e.g. `merz\|friedrich-merz\|cdu`. |
| `k2` | Topic pattern, e.g. `chancellor\|coalition\|government`. |
| `wiki` | Wikipedia titles, e.g. `["Friedrich Merz", "Merz cabinet"]`. |
| `ap` | Slug prefixes for AP and selected regional sources. |
| `px`, `off` | Extra URL prefixes and a pattern for official pages that bypass the keyword check. |

For news articles, both keyword patterns must match the URL path and the page title or text.
Local races and smaller countries can have limited coverage. Broad keywords can return unrelated pages.

## What the forecasting model can search

In `--docs search` mode the model starts with the question and rules. It can use two tools
for up to eight rounds.

- `web_search(query)` returns up to six results from the selected archive.
  SQLite FTS5 matches query terms and ranks results with BM25, weighting titles more heavily than body text.
- `read_page(url, offset)` returns archived text in chunks of up to 7,000 characters.

Both tools check capture time and any known publication date against the question's forecast time.
They exclude failed captures and pages flagged for market text. The shared index combines
archived pages from the selected batch, `bench/*`, `data/*`, and `data/backcast.db`. It deduplicates
captures and excludes answer files, model responses, and saved prompts.

Use `--search-scope batch` to reproduce the older behavior with only that batch's packets.
In `pages` mode the model sees only its own packet.

A preview with `--docs search` builds the shared index. Inspect it from the command line with

```sh
BACKCAST_DB=data/cache/library.db backcast search --as-of 2026-10-25 "Merz coalition"
```

The date filter applies to archived documents. The venue may have edited the question wording
after the forecast date.

[Import questions](../backcast/README.md) · [Run an evaluation](../bench/README.md)
