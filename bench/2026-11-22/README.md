# November 22, 2026 benchmark

The batch contains 148 resolved binary questions across 147 events. Forecast dates range
from September 1 to November 13, 2026. Each question has 8–16 archived pages.

| Venue | Archived questions | With saved facts |
|---|---:|---:|
| Polymarket | 92 | 86 |
| Kalshi | 56 | 50 |
| Total | 148 | 136 |

Topics include economics (60), geopolitics (33), elections (27), politics (10), business (7),
law and policy (6), technology (2), science and health (2), and culture (1).

## Files

Join the records by `id`.

| File | Contents |
|---|---|
| `questions.jsonl` | Question, rules, venue, URL, forecast time, event, and search terms |
| `answers.jsonl` | Outcome, resolution time, historical YES price, and odds range |
| `packets.jsonl.gz` | Archived text, source URLs, publication dates, and capture times |
| `prompts.jsonl.gz` | Prompts with facts extracted by Inkling 2 Small, with prices hidden or shown |
| `baselines.jsonl` | Probabilities from 16 models using those prompts |

The saved runs cover 136 questions each, except the Muse Glimmer 30B run with prices shown (135).
The [evaluation guide](../README.md) explains how to score these runs or try other evidence modes.
