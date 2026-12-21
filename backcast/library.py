"""One full-text index for research across local Backcast archives."""
from contextlib import closing
import gzip
import json
from pathlib import Path
import sqlite3

from . import extract, net, packets, store


def sources(batch):
    """Discover archived pages only. Skip prompts, answers and derived search indexes."""
    home = Path(net.HOME)
    roots = {Path(__file__).resolve().parents[1] / "bench", Path("bench").resolve(), home}
    paths = {Path(batch).resolve() / "packets.jsonl.gz"}
    for root in roots:
        paths.update(root.glob("*/packets.jsonl.gz"))
    paths.update(home.glob("*/archive.db"))
    paths.add(home / "backcast.db")
    return sorted({p.resolve() for p in paths if p.is_file()})


def _pages(path):
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    yield from json.loads(line)["pages"]
    else:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=60)) as source:
            source.row_factory = sqlite3.Row
            for row in source.execute("SELECT url,title,text,capture_time,published,source,method FROM pages "
                                      "WHERE status='ok' AND market_text IS NULL AND capture_time IS NOT NULL"):
                yield dict(row)


def database(batch):
    """Refresh the derived index in one transaction when an input changes."""
    paths = sources(batch)
    files = paths + [p.with_name(p.name + "-wal") for p in paths if p.suffix == ".db"]
    stats = []
    for path in files:
        try:
            stat = path.stat()
        except FileNotFoundError:
            # SQLite can checkpoint and remove a WAL between directory and stat calls.
            if path.name.endswith("-wal"):
                continue
            raise
        stats.append((str(path), stat.st_mtime_ns, stat.st_size))
    version = json.dumps(stats)
    target = Path(net.HOME) / "cache" / "library.db"
    with closing(store.connect(target)) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS inputs(version TEXT)")
        if con.execute("SELECT 1 FROM inputs WHERE version=?", (version,)).fetchone():
            return target
        con.execute("DELETE FROM inputs")
        con.execute("DELETE FROM pages")
        con.execute("INSERT INTO pages_fts(pages_fts) VALUES ('rebuild')")
        for path in paths:
            for page in _pages(path):
                url, text = page["url"], page["text"]
                title = page.get("title") or ""
                host = packets.host_of(url)
                if not text or not page["capture_time"] or extract.MARKET_HOSTS.search(host):
                    continue
                if extract.has_forecast_text(title + "\n" + text):
                    continue
                key = url if page["source"] == "wikipedia_revision" else packets.norm_url(url)
                store.add_page(con, fetch_key=f"{page['capture_time']}:{key}", norm_url=key, host=host,
                               status="ok", title=title, url=url, text=text, published=page.get("published"),
                               capture_time=page["capture_time"], source=page["source"], method=page.get("method"))
        con.execute("INSERT INTO inputs VALUES (?)", (version,))
    return target
