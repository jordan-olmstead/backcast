# Backcast

Backcast tests how well models forecast past events using evidence available at the time.
It collects resolved binary questions from Kalshi, Polymarket, and Metaculus, retrieves
archived news and Wikipedia revisions, and scores predictions against the outcomes.

## Quick start

From the repository root, install with `uv` and score the saved forecasts offline.

```sh
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -e '.[dev]'
source .venv/bin/activate
backcast bench score bench/2026-11-22
```

The [November benchmark](bench/2026-11-22/README.md) covers 92 Polymarket and 56 Kalshi questions.
It includes results from 16 models using saved facts. Lower Brier scores mean better forecasts.

## Collect recent events

```sh
backcast collect --preview
backcast collect
python scripts/schedule.py install  # daily on macOS
```

Each run looks back 14 days across [ten topics](docs/collection.md), selects up to eight new events,
and adds questions with enough archived evidence to `data/rolling`. Metaculus joins the scan
when you configure its token. Collection runs without model calls.

## Import specific questions

Pass links or IDs directly or put one per line in `links.txt`.

```sh
backcast import demo polymarket:2244513 KXKOSOVOPRES-27JAN01-RHAR
backcast import demo --file links.txt --build
```

Backcast stores questions and outcomes separately. Imports use each market's opening time
unless you specify `--as-of`. Add `--build` to retrieve [evidence for those questions](backcast/README.md).

## Run an evaluation

| `--docs` | Evidence the model receives | November questions |
|---|---|---:|
| `facts` (default) | Saved facts for the question | 136 |
| `pages` | The question's archived pages | 148 |
| `search` | Tools to search and read pages across local archives | 148 |
| `none` | Question and rules only | 148 |

```sh
backcast bench run data/rolling --model openai/gpt-4o-mini --docs search --limit 5
```

This previews a run. Set `BACKCAST_LLM_KEY` and add `--go` for paid calls.
Use `--search-scope batch` to limit research to the selected batch.
The forecast date limits the evidence. A model may know later events from training.

See [models and comparisons](bench/README.md) and [archive methodology](docs/how-it-works.md).
Run `pytest -q` for offline tests.
