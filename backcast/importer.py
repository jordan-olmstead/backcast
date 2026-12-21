"""Create or extend a local evaluation batch from venue references."""

import gzip
import json
import os
from pathlib import Path
import re
import sys

from . import bench, net, venues


def save(path, rows):
    write = gzip.open if path.suffix == ".gz" else open
    tmp = path.with_name(path.name + ".tmp")
    with write(tmp, "wt", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def collect(name, refs, as_of):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", name) or name in ("cache", "backcast"):
        sys.exit("choose a batch name with letters, digits, hyphens or underscores")
    if name == "rolling":
        sys.exit("rolling is reserved for backcast collect")
    batch = Path(net.HOME) / name
    qfile, afile = batch / "questions.jsonl", batch / "answers.jsonl"
    if (Path("bench") / name).exists() or (batch.exists() and not (qfile.is_file() and afile.is_file())):
        sys.exit(f"choose a new batch name or an existing import, {name} is in use")
    qs = bench.by_id(str(qfile)) if qfile.exists() else {}
    answers = bench.by_id(str(afile)) if afile.exists() else {}
    try:
        cutoff = venues.timestamp(as_of) if as_of else None
    except ValueError:
        sys.exit("--as-of needs an ISO date or timestamp")
    failed = False
    for ref in dict.fromkeys(refs):
        try:
            markets = list(venues.fetch(ref))
            if not markets:
                raise ValueError("no binary questions found")
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            print(f"{ref.split('?')[0]}: {exc}", file=sys.stderr)
            failed = True
            continue
        count = 0
        for market in markets:
            try:
                q, a = venues.record(market, cutoff)
                key = q["id"]
                if key in qs and cutoff and q["asked_at"] != qs[key]["asked_at"]:
                    raise ValueError(f"{key} already has another cutoff, use a new batch name")
            except (ValueError, TypeError) as exc:
                print(f"{market.venue} {market.key}: {exc}", file=sys.stderr)
                failed = True
                continue
            # Keep the original forecast prompt and any reviewed search terms on refresh.
            qs.setdefault(key, q)
            if key not in answers or a["outcome"] is not None:
                answers[key] = a
            count += 1
        print(f"{ref.split('?')[0]}: {count} of {len(markets)} imported")
    if not qs:
        sys.exit("no questions imported")
    batch.mkdir(parents=True, exist_ok=True)
    save(qfile, qs.values())
    save(afile, answers.values())
    resolved = sum(a.get("outcome") is not None for a in answers.values())
    print(f"{batch}: {len(qs)} total, {resolved} resolved, {len(qs) - resolved} without a binary outcome")
    if any(not q.get("rules") for q in qs.values()):
        print("Some rules are missing. Check venue access and review questions.jsonl.", file=sys.stderr)
    return batch, failed


def export_packets(batch, con):
    """Only passing packets enter the searchable batch."""
    packs = []
    for r in con.execute("SELECT question_id FROM reports WHERE passed = 1 ORDER BY question_id"):
        pages = con.execute("SELECT p.url, p.title, p.source, p.capture_time, p.published, p.text, p.method "
                            "FROM packet k JOIN pages p ON p.id=k.page_id WHERE k.question_id=? ORDER BY k.rank",
                            (r["question_id"],))
        packs.append(dict(id=r["question_id"], pages=[dict(p) for p in pages]))
    save(batch / "packets.jsonl.gz", packs)
    print(f"{len(packs)} passing packets available for pages and search")
