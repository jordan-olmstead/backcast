# Collect recent events

Run `backcast collect` after [setup](../README.md). It scans public Kalshi and Polymarket listings
and includes Metaculus when a token is available. The collector uses the same local archive on
each run. It leaves the November benchmark unchanged.

```sh
backcast collect --preview
backcast collect --topics elections economy geopolitics --days 10 --limit 5
backcast bench run data/rolling --model openai/gpt-4o-mini --docs search
```

## Topics

The [selection rules](../backcast/topics.py) match question and event titles and venue tags.

| `--topics` value | Examples |
|---|---|
| `geopolitics` | Conflicts, sanctions, ceasefires, summits |
| `elections` | Elections, referendums, control of legislatures |
| `politics` | Leadership changes, coalitions, government shutdowns |
| `economy` | Central banks, inflation, jobs, GDP |
| `business` | Earnings, acquisitions, bankruptcies, IPOs |
| `tech` | AI releases, semiconductors, cyberattacks |
| `science_health` | Drug approvals, outbreaks, spaceflight |
| `law_policy` | Court decisions, legislation, regulation |
| `culture` | Major awards and cultural events |
| `climate_disaster` | Climate trends, earthquakes, hurricane landfalls |

Filters exclude routine sports, daily weather, price bets, word mentions, and entertainment trivia.
The scan samples recent listings. By default, it checks up to four pages per venue for resolutions
in the last 14 days. Use `--max-pages`, `--days`, or `--venues kalshi polymarket` to change the scan.

## How the batch grows

1. Select up to eight new binary questions with rules and a known outcome. Balance venues and
   topics. Keep one contract per venue event and skip repeated question text.
2. Set the forecast time seven days before the earliest known close, event, or resolution.
   If the market opened later, use 24 hours after opening. Skip questions with an hour or less left.
3. Look up a historical YES price when available. A missing price still allows a Brier score.
4. Build [evidence packets](how-it-works.md). Questions with at least eight pages from five hosts
   and passing checks enter `data/rolling`. Failed packets get one retry on a later run.

The first archive build can take time. `--cached-listings` reuses indexed URLs while still
retrieving article text. The local database keeps candidates and reports for later runs.
The evaluation reads `questions.jsonl`, `answers.jsonl`, and `packets.jsonl.gz`.

## Daily schedule

```sh
.venv/bin/python scripts/schedule.py install
.venv/bin/python scripts/schedule.py status
.venv/bin/python scripts/schedule.py uninstall  # remove the schedule
```

The macOS LaunchAgent runs at 06:15 local time in your login session. Keep the checkout and
virtual environment in place. Logs go to `data/collect.log` and `data/collect.err`.
For other systems, schedule `backcast collect` from the repository root.

For scheduled Metaculus access, save only the token in `data/metaculus.token` and restrict
the file to your account with `chmod 600 data/metaculus.token`. The next run reads it.
Interactive commands also accept `METACULUS_TOKEN`. See [access and input formats](../backcast/README.md).
