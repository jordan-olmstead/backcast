"""web_search and read_page over the archive, with the result shapes of the automated-forecasting research tools
(fri_forecaster exa_tools: {query, results: [{title, url, content, published}]} and {url, offset, total_chars, text}).

The environment sets the cutoff, so the model cannot move it:
  BACKCAST_AS_OF     required: ISO time of the ask; nothing captured or published later is visible
  BACKCAST_QUESTION  optional: only this question's packet is searchable
  BACKCAST_DB        optional: the database file (default $BACKCAST_HOME/backcast.db)"""
import os

from . import search as S
from . import store


def _as_of():
    t = os.environ.get("BACKCAST_AS_OF")
    if not t:
        raise LookupError("BACKCAST_AS_OF is not set")
    return t


def web_search(query, max_results=5, recent_days=None, cause=None):
    tag = {"cause": cause} if cause is not None else {}
    try:
        as_of = _as_of()
    except LookupError as e:
        return {"query": query, **tag, "results": [], "error": str(e)}
    con = store.connect()
    rows = S.search(con, query, as_of, k=max(1, min(int(max_results or 5), 10)), question_id=os.environ.get("BACKCAST_QUESTION") or None)
    return {"query": query, **tag, "answer": None,
            "results": [{"title": r["title"], "url": r["url"], "content": r["snippet"],
                         "published": r["published"] or r["capture_time"]} for r in rows]}


def read_page(url, offset=0):
    try:
        as_of = _as_of()
    except LookupError as e:
        return {"url": url, "text": "", "error": str(e)}
    out = S.read(store.connect(), url, as_of, offset)
    out["url"] = out.get("url", url)
    return out
