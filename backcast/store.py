"""One SQLite file: questions, the shared URL index from Wayback listings, archived pages with full-text search, and
the pages of each question's packet. Every page carries the capture time that proves when it existed."""
import json
import os
import sqlite3

from . import net

DB = os.environ.get("BACKCAST_DB") or os.path.join(net.HOME, "backcast.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS questions (
    id TEXT PRIMARY KEY, question TEXT NOT NULL, asked_at TEXT NOT NULL, rules TEXT, spec TEXT, extra TEXT);
CREATE TABLE IF NOT EXISTS listings (
    prefix TEXT, frm TEXT, "to" TEXT, status TEXT, n INTEGER, PRIMARY KEY (prefix, frm, "to"));
CREATE TABLE IF NOT EXISTS urls (
    norm_url TEXT PRIMARY KEY, ts TEXT NOT NULL, url TEXT NOT NULL, host TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS urls_ts ON urls (ts);
CREATE TABLE IF NOT EXISTS pages (
    id INTEGER PRIMARY KEY, fetch_key TEXT UNIQUE NOT NULL, url TEXT NOT NULL, norm_url TEXT NOT NULL, host TEXT NOT NULL,
    source TEXT NOT NULL, capture_time TEXT, published TEXT, title TEXT, text TEXT, method TEXT, status TEXT NOT NULL,
    market_text TEXT);
CREATE INDEX IF NOT EXISTS pages_norm ON pages (norm_url);
CREATE VIRTUAL TABLE IF NOT EXISTS pages_fts USING fts5 (title, text, content='pages', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS pages_ai AFTER INSERT ON pages WHEN new.status = 'ok' BEGIN
    INSERT INTO pages_fts (rowid, title, text) VALUES (new.id, new.title, new.text); END;
CREATE TABLE IF NOT EXISTS packet (
    question_id TEXT, page_id INTEGER, rank INTEGER, PRIMARY KEY (question_id, page_id));
CREATE TABLE IF NOT EXISTS reports (
    question_id TEXT PRIMARY KEY, passed INTEGER, report TEXT, built_at TEXT);
"""


def connect(path=None):
    os.makedirs(os.path.dirname(os.path.abspath(path or DB)), exist_ok=True)
    con = sqlite3.connect(path or DB, timeout=60)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    return con


def put_question(con, q):
    known = {"id", "question", "asked_at", "rules", "spec"}
    con.execute("INSERT OR REPLACE INTO questions VALUES (?,?,?,?,?,?)",
                (q["id"], q["question"], q["asked_at"], q.get("rules"), json.dumps(q.get("spec")) if q.get("spec") else None,
                 json.dumps({k: v for k, v in q.items() if k not in known}) or None))


def add_urls(con, rows):
    """rows: [(norm_url, ts, url, host)]. Keeps the earliest capture of each URL."""
    con.executemany("INSERT INTO urls VALUES (?,?,?,?) ON CONFLICT (norm_url) DO UPDATE SET ts = excluded.ts, url = excluded.url "
                    "WHERE excluded.ts < urls.ts", rows)


def page_by_key(con, key):
    return con.execute("SELECT * FROM pages WHERE fetch_key = ?", (key,)).fetchone()


def add_page(con, **p):
    cols = ["fetch_key", "url", "norm_url", "host", "source", "capture_time", "published", "title", "text", "method", "status", "market_text"]
    con.execute(f"INSERT OR IGNORE INTO pages ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [p.get(c) for c in cols])
    return page_by_key(con, p["fetch_key"])
