"""T-1257: the server's read-only export of its stored headlines (news_history) for AIAD's one-time copy."""
import hashlib
import io
import json
import subprocess
import sys

import pytest

from src.services import market_feed, news_history_export


def _item(item_id: str, title: str) -> dict:
    return {"id": item_id, "title": title, "description": "d", "source": "Mint", "url": "", "publishedAt": "",
            "signal": "INFORMATION", "confidence": None, "tickers": [], "region": "IN", "marketCapBucket": "LARGE",
            "verification": {"verified": False, "sources": ["Mint"], "sourceCount": 1, "clusterSize": 1}, "rankScore": 1.0}


@pytest.fixture
def store(monkeypatch, tmp_path):
    path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(path))
    monkeypatch.setattr(market_feed, "_ensure_db_done", False)
    market_feed._persist_snapshot([_item("raw-1", "First story")], [], [])   # setup
    # a second row left in the write-ahead log, as on the live server (a writer that exits without closing):
    # a plain reader's last close would checkpoint it into the store and change the store's bytes
    late = json.dumps(_item("raw-2", "Second story"))
    subprocess.run([sys.executable, "-c", (
        "import os, sqlite3, sys; c = sqlite3.connect(sys.argv[1]); c.execute('PRAGMA journal_mode=WAL'); "
        "c.execute(\"INSERT INTO news_history (item_id, captured_at, capture_date, title, region, signal, confidence, "
        "rank_score, source_count, payload_json) SELECT 'raw-2', captured_at, capture_date, 'Second story', region, "
        "signal, confidence, rank_score, source_count, ? FROM news_history\", (sys.argv[2],)); c.commit(); os._exit(0)"),
        str(path), late], check=True)
    assert path.with_name("news.db-wal").stat().st_size > 0
    return path


def _file_digest(path) -> str:
    """The store and its write-ahead log: a write would change one of them."""
    wal = path.with_name(path.name + "-wal")
    return hashlib.sha256(path.read_bytes() + (wal.read_bytes() if wal.exists() else b"")).hexdigest()


def test_export_streams_every_row_then_a_manifest_and_writes_nothing(store):
    before = _file_digest(store)
    out = io.StringIO()
    news_history_export.write_export(out)
    lines = out.getvalue().splitlines()
    rows, manifest = [json.loads(line) for line in lines[:-1]], json.loads(lines[-1])["manifest"]
    assert [r["item_id"] for r in rows] == ["raw-1", "raw-2"]
    assert set(rows[0]) == {"id", "item_id", "captured_at", "capture_date", "title", "payload_json"}
    assert json.loads(rows[0]["payload_json"])["title"] == "First story"
    digest = hashlib.sha256("".join(line + "\n" for line in lines[:-1]).encode("ascii")).hexdigest()
    assert manifest == {"schema": news_history_export.SCHEMA, "rows": 2, "per_date": {rows[0]["capture_date"]: 2},
                        "sha256": digest}
    assert _file_digest(store) == before   # the source store is read only


def test_export_never_creates_a_missing_store(tmp_path):
    missing = tmp_path / "absent" / "news.db"
    with pytest.raises(FileNotFoundError):
        list(news_history_export.export_lines(str(missing)))
    assert not missing.exists()


def test_a_read_only_connection_cannot_write(store):
    from src.services.wealth_db import connect_db

    conn = connect_db(str(store), read_only=True)
    try:
        with pytest.raises(Exception, match="readonly"):
            conn.execute("DELETE FROM news_history")
    finally:
        conn.close()
