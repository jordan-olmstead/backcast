# Run and compare forecasts

Run these commands from the [repository root](../README.md). Start with the included
[November batch](2026-11-22/README.md) or use an [imported batch](../backcast/README.md).

## Preview a run

```sh
batch=bench/2026-11-22
backcast bench run "$batch" --model openai/gpt-4o-mini --docs pages --limit 5
```

The preview shows question counts and estimated input tokens. Search results add tokens during the run.
Set `BACKCAST_LLM_KEY` in your environment and repeat with `--go` to send requests.
The default provider is OpenRouter. For another provider, set `BACKCAST_LLM_URL` to the API base
that serves `/chat/completions`.

| Option | Effect |
|---|---|
| `--model ID` | Select one provider model per run. Search requires tool calling. |
| `--docs facts` | Use saved prompts from `prompts.jsonl.gz`. |
| `--docs pages` | Include the question's archived text in the prompt. |
| `--docs search` | Let the model search all local archives and open results. |
| `--search-scope batch` | Restrict search and page reads to this batch. The default scope is `all`. |
| `--docs none` | Run without research. This works immediately after import. |
| `--price` | Show the historical YES price when the batch supplies it. The default hides it. |
| `--limit N` | Select the first N eligible questions in file order. |
| `--workers N` | Run up to N questions concurrently. The default is 4. |

A five-question run can use archived pages from any event, including earlier batches.
A new import can search the existing archive before you build its own pages.
Shared search runs use `search-all` in their names. Batch-only runs keep the original `search` name.

Backcast saves results under `runs/<batch>/`. Repeat a command to retry missing forecasts.
Run names combine the model ID (with `/` replaced by `_`), evidence mode, and price setting.

## Score and compare

```sh
backcast bench score "$batch"
backcast bench score "$batch" --compare 'GPT-4o mini (Nov) facts.shown' 'GPT-4o mini (Nov) facts.hidden'
```

Use names from the first column. The comparison reports the first run's mean Brier score minus
the second's on shared resolved questions. A negative gap favors the first run. Backcast resamples
events to estimate a 95% interval. Two runs with the same limit can cover different questions.

Imported batches support Brier scores and pairwise comparisons as outcomes become available.
The importer leaves historical prices empty, so the market comparison shows `n/a`.
