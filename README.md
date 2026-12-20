# backcast

Archived documents for forecasting questions, all from before the question was asked, and evals that use them.
Retrieval is local and free: Wayback Machine, Common Crawl, Wikipedia revisions and SQLite search.

## Setup

```sh
uv venv .venv --python 3.12 && uv pip install --python .venv/bin/python -e '.[dev]'
source .venv/bin/activate && pytest -q
```

## Run an eval

`bench/nov2026` holds 148 resolved questions, their documents and the answers of 16 models.

```sh
backcast bench score bench/nov2026                                      # Brier scores against the market
backcast bench run bench/nov2026 --model MODEL --docs search            # plan only, sends nothing
export BACKCAST_LLM_KEY=...                                             # OpenRouter, or set BACKCAST_LLM_URL
backcast bench run bench/nov2026 --model MODEL --docs search --go       # paid
backcast bench score bench/nov2026 --compare MODEL.search.hidden MODEL.facts.hidden
```

`--docs` is `search` (the model searches), `pages` (full pages in the prompt), `facts` (short facts) or `none`.
`--price` shows the model the market price. In run names, `/` in a model ID becomes `_`.

## Get documents for new questions

```sh
backcast spec questions.jsonl -o specs.jsonl    # one {"id", "question", "asked_at"} per line; check the drafted specs
backcast run specs.jsonl                        # resumable
backcast report runs/NAME specs.jsonl           # packets, and the dates to check by hand
backcast search --as-of 2026-10-25 "Merz coalition crisis"
```

More: [how it works and its limits](docs/how-it-works.md), [instructions for agents](AGENTS.md).
