# Import questions and build an archive

Run the [setup commands](../README.md) first. From the repository root, pass links or IDs
directly or put one per line in a text file.

```sh
backcast import demo 'https://polymarket.com/event/will-afd-win-an-absolute-majority-of-seats-in-sachsen-anhalt'
backcast import demo KXKOSOVOPRES-27JAN01-RHAR
backcast import demo --file links.txt
```

| Venue | Input |
|---|---|
| Metaculus | Question link or `metaculus:POST_ID` using the number in the link |
| Kalshi | Market link, `kalshi:TICKER`, or a ticker starting with `KX` |
| Polymarket | Event or market link, `polymarket:MARKET_ID` (Gamma ID), or `polymarket:MARKET_SLUG` |

An event link imports its binary markets. Use a market ID for one contract.
Metaculus groups expand to their binary questions. Use `--file -` to read from standard input.

Set `METACULUS_TOKEN` for Metaculus. Your account determines which rules and outcomes are visible.
Metaculus requires written permission for model evaluation. See https://www.metaculus.com/api/.

## Choose a forecast date

The default is each question's opening time. To evaluate several markets at the same instant,
use a UTC time when they were open.

```sh
backcast import september polymarket:2244513 --as-of 2026-09-01T00:00:00Z
```

Each batch lives in `data/<name>/`. Repeat an import to add questions or refresh outcomes.
Backcast keeps existing question text and cutoffs. Use a new batch name to change the cutoff.
If one input fails, Backcast reports it, saves the successful inputs, and exits with an error.
Missing or ambiguous outcomes stay unscored.

## Retrieve evidence

```sh
backcast import september --build
backcast bench run data/september --model openai/gpt-4o-mini --docs pages --limit 5
```

You can also add `--build` to the initial import. Backcast drafts search terms, retrieves archived
pages, and saves passing packets in `packets.jsonl.gz`. The `pages` mode and batch-only search use those packets. Shared search can also use existing archives.
For sparse results, edit the [search terms](../docs/how-it-works.md) in `questions.jsonl`
and run `backcast import september --rebuild`.

## Supply your own questions

For document retrieval alone, put one JSON object per line in `questions.jsonl`.
The `rules` field is optional.

```json
{"id":"growth","question":"Will GDP grow in Q3?","asked_at":"2026-09-01T00:00:00Z","rules":"Use the first official estimate."}
```

```sh
backcast spec questions.jsonl -o specs.jsonl
# Review the drafted terms in specs.jsonl.
backcast run specs.jsonl
backcast report runs/research specs.jsonl
backcast search --as-of 2026-09-01 --question growth "GDP growth"
```

These commands use `data/backcast.db`. Set `BACKCAST_DB` to query another archive.
See [how archive search works](../docs/how-it-works.md) or [run an evaluation](../bench/README.md).
