# Working in backcast

See `README.md` for the commands and `docs/how-it-works.md` for the pipeline. Keep machine names, personal paths, credentials and question data from private
sources out of git. Run data stays in `data/` and `runs/`, which git ignores.

## Task: documents for a list of questions

1. Write `runs/<name>/questions.jsonl` with `id`, `question`, `asked_at` (ISO UTC) and `rules` for each question.
2. Run `backcast spec runs/<name>/questions.jsonl -o runs/<name>/specs.jsonl`.
3. Read each drafted spec and correct it. Add the names, abbreviations and slug forms that headlines use (`fed`,
   `federal-reserve`, `powell`), the topic words, the regional `tags`, and 2–4 Wikipedia titles that existed
   before the ask. Remove `drafted`.
4. Run `backcast run runs/<name>/specs.jsonl > runs/<name>/run.log 2>&1` in the background. Expect about one minute
   per question, plus the first listings of each new month.
5. For each failing question, widen `k1`/`k2` or add `tags` or `ap`, then run again with `--rebuild` on those
   questions only.
6. Run `backcast report runs/<name> runs/<name>/specs.jsonl`. Read the "unclear" late dates in `reports.jsonl`, and
   report the pass count, the questions that failed and any page that states the outcome.

Never put a question's outcome, resolution date or market price into its spec: the spec selects documents.

## Task: run an eval

1. Run `backcast bench run BATCH --model M [--docs D]` without `--go` and report the plan and its cost.
2. Add `--go` only after the user approves the spend. Start with `--limit 5`.
3. Run `backcast bench score BATCH`. Compare two runs with `--compare`, and report the interval with the gap.

Never show `answers.jsonl` or `baselines.jsonl` to a model that forecasts.
