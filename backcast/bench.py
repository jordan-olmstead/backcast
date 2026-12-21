"""Evals on a saved batch of resolved questions (bench/<name>/).

A model forecasts each question with one kind of documents:
  facts    dated facts that a small model wrote from the packet (prompts.jsonl.gz, the prompts of the November run)
  pages    the packet's pages in the prompt
  search   no documents in the prompt; the model calls web_search and read_page over the archive, as of the ask
  none     the question only

Outcomes and prices are in answers.jsonl. Only scoring reads outcomes; a prompt holds the price only with --price."""
import collections
from contextlib import closing
import concurrent.futures as cf
import gzip
import json
import os
import random
import re
import sys
import threading
import time

import requests

from . import extract, library, net, packets, search, store

DOCS = ("facts", "pages", "search", "none")
MAX_TOOL_ROUNDS = 8
MAX_TOKENS = 8000
URL = os.environ.get("BACKCAST_LLM_URL", "https://openrouter.ai/api/v1").rstrip("/")
P_YES = re.compile(r"P\s*\(\s*YES\s*\)\s*[=:]\s*(1(?:\.0+)?|0?\.\d+|0)(?![\d.%])")
END = "Then end your reply with one final line of the form P(YES)=0.xx"
TOOLS = [
    {"type": "function", "function": {"name": "web_search", "description": "Search archived news and reference pages from before the question date.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "read_page", "description": "Read the text of one page from the search results.",
     "parameters": {"type": "object", "properties": {"url": {"type": "string"}, "offset": {"type": "integer"}}, "required": ["url"]}}}]


def rows(path):
    f = gzip.open(path, "rt", encoding="utf-8") if path.endswith(".gz") else open(path, encoding="utf-8")
    with f:
        return [json.loads(x) for x in f if x.strip()]


def by_id(path):
    return {r["id"]: r for r in rows(path)}


def database(batch):
    """Build the batch search index from passing packets and return its path."""
    path = os.path.join(net.HOME, os.path.basename(os.path.normpath(batch)) + ".db")
    packet_path = os.path.join(batch, "packets.jsonl.gz")
    imported = os.path.isfile(os.path.join(batch, "archive.db"))
    if imported:
        path = os.path.join(batch, "search.db")
    con = store.connect(path)
    packs = by_id(packet_path)
    if imported:
        # An edited spec can change the pages even when the question count is unchanged.
        con.execute("CREATE TABLE IF NOT EXISTS indexed (version INTEGER)")
        version = os.stat(packet_path).st_mtime_ns
        if not con.execute("SELECT 1 FROM indexed WHERE version=?", (version,)).fetchone():
            con.execute("DELETE FROM indexed")
            con.execute("INSERT INTO indexed VALUES (?)", (version,))
            con.execute("DELETE FROM packet")
            con.execute("DELETE FROM pages")
            con.execute("INSERT INTO pages_fts(pages_fts) VALUES ('rebuild')")
    if con.execute("SELECT COUNT(DISTINCT question_id) FROM packet").fetchone()[0] != len(packs):
        for q in rows(os.path.join(batch, "questions.jsonl")):
            store.put_question(con, q)
        for qid, p in packs.items():
            for i, g in enumerate(p["pages"]):
                k = packets.norm_url(g["url"])
                if g["source"] == "wikipedia_revision":
                    k = g["url"]
                pg = store.add_page(con, fetch_key=f"{g['capture_time']}:{k}", url=g["url"], norm_url=k, host=packets.host_of(g["url"]),
                                    source=g["source"], capture_time=g["capture_time"], published=g["published"], title=g["title"] or "",
                                    text=g["text"], method=g["method"], status="ok",
                                    market_text=extract.has_forecast_text((g["title"] or "") + "\n" + g["text"]))
                con.execute("INSERT OR IGNORE INTO packet VALUES (?,?,?)", (qid, pg["id"], i))
    con.commit()
    con.close()
    return path


def messages(q, docs, price=None, prompt=None, con=None):
    """The chat messages for one question. `price` is the market price to show, or None."""
    what = {"facts": "research facts", "pages": "archived pages from before the question date", "none": "no research"}.get(docs)
    if docs == "search":
        what = "tools that search archived pages from before the question date. Search before you answer"
    head = "one market, its current YES price, and " if price is not None else "one market and "
    system = f"You are a calibrated forecaster for prediction markets. You will see {head}{what}. Reason briefly about the base rate and the evidence. {END}"
    if docs == "facts":
        system = ("You are a calibrated forecaster for prediction markets. You will see "
                  + ("one market, its current YES price, and research facts. Reason briefly about the base rate, the price, and the facts. "
                     if price is not None else "one market and research facts. Reason briefly about the base rate and the facts. ") + END)
        return [{"role": "system", "content": system}, {"role": "user", "content": prompt["hidden" if price is None else "shown"]}]
    user = f"TODAY\n{q['asked_at']}\n\nQUESTION\n{q['question']}\n\nRESOLUTION RULES\n{q.get('rules') or 'n/a'}\n"
    if price is not None:
        user += f"\nCURRENT YES PRICE\n{price:.3f}\n"
    if docs == "pages":
        pages = con.execute("SELECT p.* FROM packet k JOIN pages p ON p.id = k.page_id WHERE k.question_id = ? AND p.market_text IS NULL "
                            "AND p.capture_time <= ? AND (p.published IS NULL OR p.published <= ?) ORDER BY k.rank",
                            (q["id"], q["asked_at"], q["asked_at"])).fetchall()
        user += "\nPAGES\n" + "\n\n".join(f"[{i}] {p['title']} | {(p['published'] or p['capture_time'])[:10]} | {p['url']}\n{p['text']}"
                                          for i, p in enumerate(pages, 1)) + "\n"
    return [{"role": "system", "content": system}, {"role": "user", "content": user + "\nFinish with: P(YES)=0.xx"}]


def call(body, key):
    for n in range(5):
        try:
            r = requests.post(URL + "/chat/completions", json=body, headers={"Authorization": "Bearer " + key}, timeout=600)
        except requests.ConnectionError:
            r = None
        if r is not None and r.status_code == 200:
            return r.json()
        if r is not None and r.status_code not in (429, 500, 502, 503, 504, 529):
            raise RuntimeError(f"http {r.status_code}: {r.text[:300]}")
        time.sleep(min(60, 4 * 2 ** n))
    raise RuntimeError("no answer after 5 tries")


def tool(con, name, args, as_of):
    if name == "web_search":
        return [{"title": r["title"], "url": r["url"], "date": (r["published"] or r["capture_time"])[:10], "snippet": r["snippet"]}
                for r in search.search(con, str(args.get("query", "")), as_of, k=6)]
    if name == "read_page":
        return search.read(con, str(args.get("url", "")), as_of, args.get("offset") or 0)
    return {"error": f"no tool {name}"}


def forecast(con, q, msgs, model, docs, key, send=call):
    out = dict(id=q["id"], probability=None, tool_calls=[], tokens_in=0, tokens_out=0)
    for n in range(MAX_TOOL_ROUNDS + 1):
        body = dict(model=model, messages=msgs, max_tokens=MAX_TOKENS)
        if docs == "search":
            body.update(tools=TOOLS, tool_choice="auto" if n < MAX_TOOL_ROUNDS else "none")
        d = send(body, key)
        u = d.get("usage") or {}
        out["tokens_in"] += u.get("prompt_tokens") or 0
        out["tokens_out"] += u.get("completion_tokens") or 0
        m = d["choices"][0]["message"]
        if not m.get("tool_calls") or docs != "search":
            break
        msgs.append(m)
        for c in m["tool_calls"]:
            name = c["function"]["name"]
            try:
                args = json.loads(c["function"]["arguments"] or "{}")
                res = tool(con, name, args, q["asked_at"])
            except Exception as e:
                args, res = c["function"].get("arguments"), {"error": str(e)}
            out["tool_calls"].append([name, args])
            msgs.append({"role": "tool", "tool_call_id": c["id"], "content": json.dumps(res, ensure_ascii=False)})
    out["answer"] = m.get("content") or ""
    hit = P_YES.findall(out["answer"])
    out["probability"] = float(hit[-1]) if hit else None
    return out


def run(batch, model, docs, show_price=False, limit=None, go=False, workers=4, search_scope="all"):
    qs = rows(os.path.join(batch, "questions.jsonl"))
    prompt_path = os.path.join(batch, "prompts.jsonl.gz")
    packet_path = os.path.join(batch, "packets.jsonl.gz")
    if docs == "facts" and not os.path.isfile(prompt_path):
        sys.exit("no saved facts in this batch, use --docs pages, search or none")
    prompts = by_id(prompt_path) if docs == "facts" else {}
    if docs == "facts":
        qs = [q for q in qs if q["id"] in prompts]
    db = None
    shared = docs == "search" and search_scope == "all"
    if shared:
        db = library.database(batch)
        with closing(store.connect(db)) as conn:
            count = conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0]
        if not count:
            sys.exit("no archived pages available, run backcast collect or build a packet")
        print(f"Searching across batches: {count:,} archived pages before applying each question's cutoff")
    elif docs in ("pages", "search"):
        if not os.path.isfile(packet_path):
            sys.exit(f"build evidence first: backcast import {os.path.basename(os.path.normpath(batch))} --build")
        db = database(batch)
        with closing(store.connect(db)) as conn:
            available = {r[0] for r in conn.execute("SELECT DISTINCT question_id FROM packet")}
        if len(available) != len(qs):
            print(f"{len(available)} of {len(qs)} questions have passing packets")
        qs = [q for q in qs if q["id"] in available]
        if not qs:
            sys.exit("no passing packets in this batch")
    qs = qs[:limit]
    prices = {i: a.get("market_price") for i, a in by_id(os.path.join(batch, "answers.jsonl")).items()} if show_price else {}
    if show_price and any(prices.get(q["id"]) is None for q in qs):
        sys.exit("--price requires a historical YES price for each selected question")
    mode = "search-all" if shared else docs
    name = f"{model.replace('/', '_')}.{mode}.{'shown' if show_price else 'hidden'}"
    path = os.path.join("runs", os.path.basename(os.path.normpath(batch)), name + ".jsonl")
    done = {r["id"] for r in rows(path) if r["probability"] is not None} if os.path.exists(path) else set()
    todo = [q for q in qs if q["id"] not in done]
    con = store.connect(db) if db else None
    msgs = {q["id"]: messages(q, docs, prices.get(q["id"]), prompts.get(q["id"]), con) for q in todo}
    if con:
        con.close()
    chars = sum(len(m["content"]) for ms in msgs.values() for m in ms)
    print(f"{name}: {len(qs)} questions, {len(done)} done, {len(todo)} to ask; about {chars // 4:,} input tokens"
          + (" before tool results" if docs == "search" else "") + f", at most {MAX_TOKENS:,} output tokens per call")
    if not go or not todo:
        if todo:
            print("nothing sent; add --go to make the paid calls")
        return
    key = os.environ.get("BACKCAST_LLM_KEY") or sys.exit("set BACKCAST_LLM_KEY")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    lock = threading.Lock()

    def one(q):
        c = store.connect(db) if docs == "search" else None
        try:
            return forecast(c, q, msgs[q["id"]], model, docs, key)
        finally:
            if c:
                c.close()

    with cf.ThreadPoolExecutor(workers) as ex, open(path, "a", encoding="utf-8") as f:
        futures = {ex.submit(one, q): q["id"] for q in todo}
        for n, fu in enumerate(cf.as_completed(futures), 1):
            try:
                r = fu.result()
            except Exception as e:
                print(f"[{n}/{len(todo)}] {futures[fu]}: {e}", flush=True)
                continue
            with lock:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
                f.flush()
            print(f"[{n}/{len(todo)}] {r['id']}: {r['probability']} ({len(r['tool_calls'])} tool calls)", flush=True)
    print(f"wrote {path}; run the same command again to retry missing answers")


def forecasts(batch):
    """{name: {question id: probability}}: the saved November answers, then every run in runs/<batch>/."""
    out = collections.defaultdict(dict)
    baseline = os.path.join(batch, "baselines.jsonl")
    for r in rows(baseline) if os.path.isfile(baseline) else []:
        out[f"{r['model']} (Nov) facts.{r['price']}"][r["id"]] = r["probability"]
    d = os.path.join("runs", os.path.basename(os.path.normpath(batch)))
    for fn in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if fn.endswith(".jsonl"):
            for r in rows(os.path.join(d, fn)):
                if r.get("probability") is not None:
                    out[fn[:-6]][r["id"]] = r["probability"]
    return out


def brier_gap(a, b, answers, events, reps=2000, seed=0):
    """Mean Brier of a minus b on their shared questions, with a 95% bootstrap interval over events."""
    groups = collections.defaultdict(list)
    for i in a.keys() & b.keys():
        y = answers[i]["outcome"]
        groups[events[i]].append((a[i] - y) ** 2 - (b[i] - y) ** 2)
    g = [(sum(v), len(v)) for _, v in sorted(groups.items())]
    if not g:
        return None
    rng = random.Random(seed)
    sims = []
    for _ in range(reps):
        s = rng.choices(g, k=len(g))
        sims.append(sum(x for x, _ in s) / sum(n for _, n in s))
    sims.sort()
    return sum(x for x, _ in g) / sum(n for _, n in g), sims[int(reps * .025)], sims[int(reps * .975)], sum(n for _, n in g)


def score(batch, price=None, compare=None):
    ans = by_id(os.path.join(batch, "answers.jsonl"))
    events = {q["id"]: q["event"] for q in rows(os.path.join(batch, "questions.jsonl"))}
    ans = {i: a for i, a in ans.items() if a.get("outcome") in (0, 1)}
    if not ans:
        sys.exit("no binary outcomes available for scoring")
    market = {i: a["market_price"] for i, a in ans.items() if a.get("market_price") is not None}
    fs = {name: {i: p for i, p in f.items() if i in ans} for name, f in forecasts(batch).items()}
    if compare:
        missing = [n for n in compare if n not in fs]
        if missing:
            sys.exit(f"no forecasts named {missing}; names are in the first column of `backcast bench score`")
        result = brier_gap(fs[compare[0]], fs[compare[1]], ans, events)
        if not result:
            sys.exit("no shared resolved questions")
        gap, lo, hi, n = result
        print(f"Brier of A minus B on {n} shared questions: {gap:+.4f} (95% interval {lo:+.4f} to {hi:+.4f}); below 0 means A is better")
        return
    print(f"{'forecaster':48s} {'n':>4s} {'Brier':>7s} {'market':>7s} {'gap':>8s}  95% interval of the gap")
    table = []
    for name, f in fs.items():
        if not f or (price and not name.endswith("." + price)):
            continue
        b = sum((p - ans[i]["outcome"]) ** 2 for i, p in f.items()) / len(f)
        stats = "    n/a"
        if f.keys() <= market.keys():
            gap, lo, hi, _ = brier_gap(f, market, ans, events)
            stats = f"{b - gap:7.4f} {gap:+8.4f}  {lo:+.4f} to {hi:+.4f}"
        table.append((b, name, len(f), stats))
    for b, name, n, stats in sorted(table):
        print(f"{name:48s} {n:4d} {b:7.4f} {stats}")
    if not table:
        print("No forecasts with binary outcomes yet.")
