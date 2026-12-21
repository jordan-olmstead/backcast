from contextlib import closing
from pathlib import Path

import pytest

from backcast import bench, cli, importer, library, net, store

AS_OF = "2024-02-01T00:00:00Z"


def page(name, captured="2024-01-02T00:00:00Z", published=None, text="marigold harvest"):
    return dict(url=f"https://news.example/{name}", text=text, title=name, method="dom",
                capture_time=captured, published=published, source="wayback")


def batch(root, name, pages):
    folder = root / name
    folder.mkdir(parents=True)
    importer.save(folder / "questions.jsonl", [dict(id="q", question="Will GDP rise?", asked_at=AS_OF)])
    importer.save(folder / "answers.jsonl", [dict(id="q", outcome=1, market_price=0.2)])
    if pages:
        importer.save(folder / "packets.jsonl.gz", [dict(id="q", pages=pages)])
    return str(folder)


def test_across_batches_and_date_filters(tmp_path, monkeypatch):
    monkeypatch.setattr(net, "HOME", str(tmp_path))
    selected = batch(tmp_path, "selected", [page("local")])
    other = batch(tmp_path, "elsewhere", [page("foreign"), page("local"),
                                         page("late", captured="2024-02-01T00:00:01Z"),
                                         page("revised", published="2024-02-03T00:00:00Z"),
                                         page("odds", text="Kalshi odds for marigold harvest")])
    with closing(store.connect(tmp_path / "backcast.db")) as db:
        for status in ("failed", "ok"):
            store.add_page(db, fetch_key=status, norm_url=status, host="news.example", status=status, **page(status))
        db.commit()
    with closing(store.connect(library.database(selected))) as db:
        hits = bench.tool(db, "web_search", {"query": "marigold"}, AS_OF)
        assert sorted(h["title"] for h in hits) == ["foreign", "local", "ok"]
        for name in ("late", "revised", "odds", "failed"):
            assert "error" in bench.tool(db, "read_page", {"url": page(name)["url"]}, AS_OF)
        assert "marigold" in bench.tool(db, "read_page", {"url": page("foreign")["url"]}, AS_OF)["text"]
        assert not db.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    with closing(store.connect(bench.database(selected))) as db:
        assert "error" in bench.tool(db, "read_page", {"url": page("foreign")["url"]}, AS_OF)
        assert len(bench.tool(db, "web_search", {"query": "marigold"}, AS_OF)) == 1
    importer.save(Path(other) / "packets.jsonl.gz", [dict(id="q", pages=[page("replacement")])])
    with closing(store.connect(library.database(selected))) as db:
        assert "error" in bench.tool(db, "read_page", {"url": page("foreign")["url"]}, AS_OF)
        assert bench.tool(db, "read_page", {"url": page("replacement")["url"]}, AS_OF)["text"]


def test_shared_search_works_before_build_and_scopes_have_distinct_runs(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(net, "HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    batch(tmp_path, "older", [page("older")])
    target = batch(tmp_path, "fresh", [])
    cmd = ["bench", "run", target, "--model", "demo", "--docs", "search"]
    cli.main(cmd)
    assert "demo.search-all.hidden: 1 questions" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="build evidence"):
        cli.main(cmd + ["--search-scope", "batch"])
    importer.save(Path(target) / "packets.jsonl.gz", [dict(id="q", pages=[page("local")])])
    cli.main(cmd + ["--search-scope", "batch"])
    assert "demo.search.hidden: 1 questions" in capsys.readouterr().out
