"""backcast: archived documents for forecasting questions, dated before each question's ask.

  backcast collect [--days N] [--limit N] [--preview]
  backcast import NAME [LINK_OR_ID ...] [--file PATH] [--as-of TIME] [--build]
  backcast spec QUESTIONS.jsonl [-o OUT.jsonl]   draft a search spec for every question without one
  backcast run QUESTIONS.jsonl [--rebuild]       build the packets (resumable; built questions are skipped)
  backcast status [QUESTIONS.jsonl]              one line per question
  backcast report OUT_DIR [QUESTIONS.jsonl]      packet files, reports.jsonl and summary.md
  backcast search --as-of TIME [--question ID] [-k N] QUERY
  backcast read --as-of TIME REF [--offset N]
  backcast bench run BATCH --model M [--docs facts|pages|search|none] [--search-scope all|batch] [--price] [--limit N] [--go]
  backcast bench score BATCH [--price hidden|shown] [--compare A B]

QUESTIONS.jsonl: one JSON object per line with id, question, asked_at (ISO UTC), and optional rules and spec.
Other fields (outcome, url, venue...) are kept but never used for retrieval."""
import argparse
import datetime as dt
import json
import os
import sys

from . import bench, collector, importer, net, packets, search, spec, store, topics


def load(path):
    qs = []
    for n, line in enumerate(open(path), 1):
        if not line.strip():
            continue
        q = json.loads(line)
        for f in ("id", "question", "asked_at"):
            if not q.get(f):
                sys.exit(f"{path}:{n}: missing {f}")
        if packets.P(q["asked_at"]) > dt.datetime.now(dt.timezone.utc):
            sys.exit(f"{path}:{n}: asked_at {q['asked_at']} is in the future")
        q["id"] = str(q["id"])
        qs.append(q)
    return qs


def with_specs(qs):
    for q in qs:
        if not q.get("spec"):
            q["spec"] = spec.draft(q["question"], q.get("rules"))
        q["spec"].setdefault("tags", [])
        if "global" not in q["spec"]["tags"]:
            q["spec"]["tags"] = ["global"] + q["spec"]["tags"]
    return qs


def cmd_spec(a):
    qs = with_specs(load(a.questions))
    out = open(a.o, "w") if a.o else sys.stdout
    for q in qs:
        out.write(json.dumps(q, ensure_ascii=False) + "\n")


def cmd_run(a):
    build_questions(with_specs(load(a.questions)), store.connect(), a.rebuild)


def build_questions(qs, con, rebuild=False):
    for q in qs:
        store.put_question(con, q)
    con.commit()
    done = {r["question_id"] for r in con.execute("SELECT question_id FROM reports")}
    todo = [q for q in qs if rebuild or q["id"] not in done]
    print(f"{len(qs)} questions, {len(todo)} to build; database {con.execute('PRAGMA database_list').fetchone()[2]}", flush=True)
    if not todo:
        return
    packets.ensure_listings(con, todo, log=lambda s: print(s, flush=True))
    for i, q in enumerate(todo, 1):
        rep = packets.build(con, q)
        print(f"[{i}/{len(todo)}] {q['id'][:36]:36s} found {rep['urls_found']:4d} tried {rep['urls_tried']:2d} pages {rep['pages']:2d} "
              f"hosts {rep['hosts']:2d} {'PASS' if rep['passed'] else 'fail'} late {rep['n_late']}/{rep['n_late_unclear']} "
              f"{rep['by_source']} {rep['seconds']}s wayback {net.count('web.archive.org')}", flush=True)
    n = con.execute("SELECT COUNT(*) FROM reports WHERE passed = 1 AND question_id IN (%s)" % ",".join("?" * len(qs)), [q["id"] for q in qs]).fetchone()[0]
    print(f"DONE {n}/{len(qs)} questions pass", flush=True)


def cmd_import(a):
    refs = list(a.refs)
    if a.file:
        refs.extend(s for line in a.file if (s := line.strip()) and not s.startswith("#"))
    if not refs and not (a.build or a.rebuild):
        sys.exit("provide market links or IDs, or --file PATH")
    batch, failed = importer.collect(a.name, refs, a.as_of)
    if a.build or a.rebuild:
        qfile = batch / "questions.jsonl"
        qs = with_specs(load(qfile))
        importer.save(qfile, qs)
        con = store.connect(batch / "archive.db")
        try:
            build_questions(qs, con, a.rebuild)
            importer.export_packets(batch, con)
        finally:
            con.close()
    if failed:
        sys.exit("some inputs failed, successful imports were saved")


def _reports(con, qs=None):
    rows = con.execute("SELECT q.id, q.question, q.asked_at, r.passed, r.report FROM questions q LEFT JOIN reports r ON r.question_id = q.id ORDER BY q.asked_at").fetchall()
    ids = {q["id"] for q in qs} if qs else None
    return [r for r in rows if ids is None or r["id"] in ids]


def cmd_status(a):
    con = store.connect()
    rows = _reports(con, load(a.questions) if a.questions else None)
    for r in rows:
        rep = json.loads(r["report"]) if r["report"] else None
        state = "not built" if rep is None else ("PASS" if r["passed"] else "fail")
        extra = f"pages {rep['pages']:2d} hosts {rep['hosts']:2d} late-unclear {rep['n_late_unclear']}" if rep else ""
        print(f"{state:9s} {r['asked_at'][:16]} {r['id'][:36]:36s} {extra}")
    print(f"{sum(1 for r in rows if r['passed'])} pass, {sum(1 for r in rows if r['report'] and not r['passed'])} fail, "
          f"{sum(1 for r in rows if not r['report'])} not built")


def cmd_report(a):
    con = store.connect()
    rows = _reports(con, load(a.questions) if a.questions else None)
    os.makedirs(os.path.join(a.out, "packets"), exist_ok=True)
    reps = []
    for r in rows:
        if not r["report"]:
            continue
        rep = json.loads(r["report"])
        reps.append(rep)
        pages = con.execute("SELECT p.url, p.title, p.source, p.capture_time, p.published, p.text FROM packet k JOIN pages p ON p.id = k.page_id "
                            "WHERE k.question_id = ? ORDER BY k.rank", (r["id"],)).fetchall()
        json.dump(dict(id=r["id"], question=r["question"], asked_at=r["asked_at"], passed=bool(r["passed"]), pages=[dict(p) for p in pages]),
                  open(os.path.join(a.out, "packets", f"{r['id']}.json"), "w"), ensure_ascii=False, indent=1)
    with open(os.path.join(a.out, "reports.jsonl"), "w") as f:
        for rep in reps:
            f.write(json.dumps(rep, ensure_ascii=False) + "\n")
    n = len(reps)
    lines = [f"# Backcast report", "", f"Questions built: {n}. Pass (at least {packets.PASS_PAGES} pages from {packets.PASS_HOSTS} hosts, no failed page check): "
             f"{sum(r['passed'] for r in reps)}.", "",
             f"Pages with a capture or publisher date after the ask, or market text: {sum(len(r['page_check_failures']) for r in reps)}.",
             f"Dates after the ask found in page text: {sum(r['n_late'] for r in reps)}, of which unclear (read these): {sum(r['n_late_unclear'] for r in reps)}.",
             "", "| Question | Asked | Pages | Hosts | Pass | Unclear late dates |", "|---|---|---:|---:|---|---:|"]
    for r in reps:
        lines.append(f"| {r['id']} | {r['asked_at'][:16]} | {r['pages']} | {r['hosts']} | {'yes' if r['passed'] else 'no'} | {r['n_late_unclear']} |")
    open(os.path.join(a.out, "summary.md"), "w").write("\n".join(lines) + "\n")
    print(f"wrote {n} packets to {a.out}")


def cmd_search(a):
    for r in search.search(store.connect(), " ".join(a.query), a.as_of, k=a.k, question_id=a.question):
        print(f"[{r['id']}] {r['capture_time'][:10]} {r['source']:18s} {r['title'][:90]}\n    {r['url']}\n    {r['snippet'][:300]}\n")


def cmd_read(a):
    print(json.dumps(search.read(store.connect(), a.ref, a.as_of, a.offset), ensure_ascii=False, indent=1))


def main(argv=None):
    p = argparse.ArgumentParser(prog="backcast", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("collect", help="discover resolved events and expand the rolling archive")
    s.add_argument("--days", type=int, default=14, help="look back this many days (default 14)")
    s.add_argument("--limit", type=int, default=8, help="maximum new events (default 8)")
    s.add_argument("--max-pages", type=int, default=4, help="listing pages per venue (default 4)")
    s.add_argument("--venues", nargs="+", choices=collector.SOURCES, default=collector.SOURCES)
    s.add_argument("--topics", nargs="+", choices=topics.TOPICS, default=list(topics.TOPICS))
    s.add_argument("--preview", action="store_true", help="list proposed additions without building evidence")
    s.add_argument("--cached-listings", action="store_true", help="reuse existing URL lists and fetch article text")
    s.set_defaults(f=collector.collect)
    s = sub.add_parser("import", help="pull binary questions from Kalshi, Metaculus and Polymarket")
    s.add_argument("name", help="local batch name under data/")
    s.add_argument("refs", nargs="*", help="links or venue:ID values")
    s.add_argument("-f", "--file", type=argparse.FileType("r"), help="one reference per line, - for stdin")
    s.add_argument("--as-of", help="forecast cutoff in UTC (default: each market's opening time)")
    s.add_argument("--build", action="store_true", help="also retrieve archived evidence")
    s.add_argument("--rebuild", action="store_true", help="refresh the archive after editing specs")
    s.set_defaults(f=cmd_import)
    s = sub.add_parser("spec"); s.add_argument("questions"); s.add_argument("-o"); s.set_defaults(f=cmd_spec)
    s = sub.add_parser("run"); s.add_argument("questions"); s.add_argument("--rebuild", action="store_true"); s.set_defaults(f=cmd_run)
    s = sub.add_parser("status"); s.add_argument("questions", nargs="?"); s.set_defaults(f=cmd_status)
    s = sub.add_parser("report"); s.add_argument("out"); s.add_argument("questions", nargs="?"); s.set_defaults(f=cmd_report)
    s = sub.add_parser("search"); s.add_argument("--as-of", required=True); s.add_argument("--question"); s.add_argument("-k", type=int, default=8)
    s.add_argument("query", nargs="+"); s.set_defaults(f=cmd_search)
    s = sub.add_parser("read"); s.add_argument("--as-of", required=True); s.add_argument("ref"); s.add_argument("--offset", type=int, default=0)
    s.set_defaults(f=cmd_read)
    b = sub.add_parser("bench").add_subparsers(dest="bench_cmd", required=True)
    s = b.add_parser("run"); s.add_argument("batch"); s.add_argument("--model", required=True); s.add_argument("--docs", choices=bench.DOCS, default="facts")
    s.add_argument("--price", action="store_true", help="show the market price"); s.add_argument("--limit", type=int)
    s.add_argument("--workers", type=int, default=4); s.add_argument("--go", action="store_true", help="make the paid calls")
    s.add_argument("--search-scope", choices=("all", "batch"), default="all",
                   help="search all local archives (default) or only the selected batch")
    s.set_defaults(f=lambda a: bench.run(a.batch, a.model, a.docs, a.price, a.limit, a.go, a.workers, a.search_scope))
    s = b.add_parser("score"); s.add_argument("batch"); s.add_argument("--price", choices=("hidden", "shown"))
    s.add_argument("--compare", nargs=2, metavar=("A", "B")); s.set_defaults(f=lambda a: bench.score(a.batch, a.price, a.compare))
    a = p.parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    main()
