"""Search the archived pages as of a date: SQLite FTS5 with BM25 ranking, no search server.

Only pages captured at or before `as_of` are visible, and pages whose publisher date is after `as_of`, pages with
prediction-market text and failed captures are never returned. The cutoff is applied in SQL, on every call."""
import re

from . import store

SNIPPET_TOKENS = 40
PAGE_CHARS = 7000


def _match(query):
    """Any of the query's words, as quoted FTS5 terms; BM25 ranks pages that hold more of them first."""
    words = [w for w in re.findall(r"[\w'’-]+", query.lower()) if len(w) > 1]
    return " OR ".join('"' + w.replace('"', "") + '"' for w in words)


def _as_of(as_of):
    return as_of if "T" in as_of else as_of + "T23:59:59Z"


def search(con, query, as_of, k=8, question_id=None):
    """[{id, url, title, capture_time, published, source, snippet}] for pages visible at `as_of`.
    With question_id, only that question's packet."""
    m = _match(query)
    if not m:
        return []
    t = _as_of(as_of)
    sql = ("SELECT p.id, p.url, p.title, p.capture_time, p.published, p.source, "
           f"snippet(pages_fts, 1, '', '', ' … ', {SNIPPET_TOKENS}) AS snippet "
           "FROM pages_fts JOIN pages p ON p.id = pages_fts.rowid "
           + ("JOIN packet k ON k.page_id = p.id AND k.question_id = :qid " if question_id else "")
           + "WHERE pages_fts MATCH :m AND p.status = 'ok' AND p.capture_time <= :t "
           "AND (p.published IS NULL OR p.published <= :t) AND p.market_text IS NULL "
           "ORDER BY bm25(pages_fts, 3.0, 1.0) LIMIT :k")
    return [dict(r) for r in con.execute(sql, dict(m=m, t=t, k=int(k), qid=question_id))]


def read(con, ref, as_of, offset=0):
    """Text of one page (by id or URL) from `offset`, in windows of PAGE_CHARS. Refuses a page not visible at `as_of`."""
    t = _as_of(as_of)
    col = "id" if str(ref).isdigit() else "url"
    row = con.execute(f"SELECT * FROM pages WHERE {col} = ? AND status = 'ok' AND capture_time <= ? "
                      "AND (published IS NULL OR published <= ?) AND market_text IS NULL ORDER BY capture_time DESC LIMIT 1",
                      (int(ref) if col == "id" else ref, t, t)).fetchone()
    if row is None:
        return {"ref": ref, "text": "", "error": "no archived copy of this page at or before " + t}
    start = max(0, int(offset or 0))
    out = {"id": row["id"], "url": row["url"], "title": row["title"], "capture_time": row["capture_time"],
           "published": row["published"], "offset": start, "total_chars": len(row["text"]), "text": row["text"][start:start + PAGE_CHARS]}
    if start + PAGE_CHARS < len(row["text"]):
        out["next_offset"] = start + PAGE_CHARS
    return out


def connect():
    return store.connect()
