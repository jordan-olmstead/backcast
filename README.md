# Backcast

Backcast tests how well a model can forecast past events. Pick a forecast date, give the model
evidence available by that date, and score its probabilities against the outcomes.

Start with the included benchmark or import binary questions from **Metaculus, Kalshi, and Polymarket**.
You choose the questions. Backcast can collect archived news and Wikipedia revisions for each one.

## Quick start

From the repository root, install with `uv` and score the saved forecasts offline.

```sh
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -e '.[dev]'
source .venv/bin/activate
backcast bench score bench/2026-11-22
```

The [November benchmark](bench/2026-11-22/README.md) covers 92 Polymarket and 56 Kalshi questions,
mostly about economics, geopolitics, and elections. It includes results from 16 models using saved facts.
Lower Brier scores mean better forecasts.

## Import questions

Put one link or venue ID per line in `links.txt`. You can also pass links and IDs directly.

```sh
backcast import demo --file links.txt
backcast import demo polymarket:2244513 KXKOSOVOPRES-27JAN01-RHAR
backcast import demo --build
```

Backcast saves questions and rules in `data/demo/questions.jsonl` and available outcomes in
`data/demo/answers.jsonl`. The forecast date defaults to each market's opening time.
Use `--as-of` to set a different cutoff. The optional `--build` step retrieves historical evidence.

Metaculus requires `METACULUS_TOKEN`. See [input formats and access](backcast/README.md) for examples.

## Run an evaluation

| `--docs` | Evidence the model receives | November questions |
|---|---|---:|
| `facts` (default) | Saved summaries of the archived pages | 136 |
| `pages` | Archived text for each question | 148 |
| `search` | Tools to search and read the batch archive up to the forecast date | 148 |
| `none` | Question and rules only | 148 |

```sh
backcast bench run bench/2026-11-22 --model openai/gpt-4o-mini --limit 5
backcast bench run data/demo --model openai/gpt-4o-mini --docs search --limit 5
```

Both commands preview the run. Set `BACKCAST_LLM_KEY` and add `--go` to make paid model calls.
The forecast date limits the evidence. A model may know later events from training.

See [models, prices, and comparisons](bench/README.md) and [archive methodology](docs/how-it-works.md).
Run `pytest -q` for the offline tests.
