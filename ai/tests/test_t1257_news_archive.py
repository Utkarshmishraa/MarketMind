"""T-1257: the one-time copy of MIA's stored headlines (server news_history export) into AIAD's news store."""
import hashlib
import json
from datetime import UTC, datetime, timedelta

import pytest

from aiad.news import archive, store
from aiad.news.contracts import dedup_key


def _payload(item_id, title, published, sources, shown, tickers=("RELIANCE",)):
    return {"id": item_id, "title": title, "description": f"{title} (summary)", "source": " | ".join(shown), "url": "",
            "publishedAt": published, "signal": "INFORMATION", "confidence": None, "tickers": list(tickers),
            "region": "IN", "marketCapBucket": "LARGE", "sectors": ["Macro"], "macroFactors": ["earnings"],
            "indiaImpact": [], "verification": {"verified": False, "sources": list(sources), "sourceCount": len(sources),
                                                "clusterSize": len(shown)}, "rankScore": 12.0}


def _row(rid, item_id, captured_at, payload):
    return {"id": rid, "item_id": item_id, "captured_at": captured_at, "capture_date": captured_at[:10],
            "title": payload["title"], "payload_json": json.dumps(payload, ensure_ascii=True)}


def export(rows, *, manifest=True):
    """The server's export format (core/broker/src/services/news_history_export.py)."""
    lines, digest, per_date = [], hashlib.sha256(), {}
    for row in rows:
        line = json.dumps(row, ensure_ascii=True, sort_keys=True)
        digest.update(line.encode("ascii") + b"\n")
        per_date[row["capture_date"]] = per_date.get(row["capture_date"], 0) + 1
        lines.append(line + "\n")
    if manifest:
        lines.append(json.dumps({"manifest": {"schema": archive.SOURCE_SCHEMA, "rows": len(rows),
                                              "per_date": dict(sorted(per_date.items())), "sha256": digest.hexdigest()}}) + "\n")
    return lines


RELIANCE = "Reliance Industries shares rise after results"
ROWS = [
    # the same story captured on two days (one item_id), its headline edited on the second day
    _row(1, "raw-aaaaaaaaaaaaaaaa", "2026-10-14T05:00:00+00:00",
         _payload("raw-aaaaaaaaaaaaaaaa", RELIANCE, "2026-10-14T04:00:00+00:00", ["Mint"], ["Google India Feed 001", "Mint"])),
    _row(2, "raw-aaaaaaaaaaaaaaaa", "2026-10-15T05:00:00+00:00",
         _payload("raw-aaaaaaaaaaaaaaaa", RELIANCE + "  ", "2026-10-14T04:30:00+00:00", ["Mint", "CNBC TV18"],
                  ["Google India Feed 001", "Mint", "CNBC TV18"])),
    # a second raw id for the same story (another feed index), same title + publisher -> the same dedup key
    _row(3, "raw-bbbbbbbbbbbbbbbb", "2026-10-15T06:00:00+00:00",
         _payload("raw-bbbbbbbbbbbbbbbb", RELIANCE, "2026-10-14T04:30:00+00:00", ["Mint"], ["Google India Feed 002", "Mint"])),
    _row(4, "raw-cccccccccccccccc", "2026-10-15T06:00:00+00:00",
         _payload("raw-cccccccccccccccc", "RBI keeps repo rate unchanged", None, ["Economic Times Markets"],
                  ["Economic Times Markets"], tickers=())),
]


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    monkeypatch.setattr(archive, "SAMPLE_EVERY", 1)   # every row is a parity sample in these fixtures
    c = store.connect()
    yield c
    c.close()


def test_copy_keeps_every_capture_under_one_dedup_key_and_verifies(conn):
    report = archive.run(conn, export(ROWS))
    assert report["status"] == "PASSED", report
    assert report["copied_now"] == 4 and report["source"]["manifest_matches"]
    assert report["per_date"] == {"2026-10-14": {"source": 1, "copied": 1}, "2026-10-15": {"source": 3, "copied": 3}}
    assert report["store"] == {**report["store"], "captures": 4, "stories": 2}
    assert report["item_ids"] == {"resolved": 3, "unresolved": 0, "examples": [], "split_across_keys": []}
    assert report["parity"]["sampled"] == 4 and report["parity"]["mismatches"] == 0

    key = dedup_key(None, RELIANCE, "Mint")
    aliases = dict(conn.execute("SELECT alias_key, dedup_key FROM news_aliases").fetchall())
    assert aliases["raw-aaaaaaaaaaaaaaaa"] == aliases["raw-bbbbbbbbbbbbbbbb"] == key
    story = store.get(conn, key)
    assert story["schema_version"] == "aiad.news.v1" and story["source_id"] == archive.SOURCE_ID
    # the newest capture (row 3) is the representative; the sources of every capture are kept
    assert story["title"] == RELIANCE and story["published_at"] == "2026-10-14T04:30:00+00:00"
    assert story["provenance"]["sources"] == ["Mint", "CNBC TV18"] and story["provenance"]["source_count"] == 2
    assert story["ingested_at"] == "2026-10-14T05:00:00+00:00" and story["last_seen_at"] == "2026-10-15T06:00:00+00:00"
    assert store.get(conn, dedup_key(None, "RBI keeps repo rate unchanged", "Economic Times Markets"))["published_at"] is None


def test_rerun_is_idempotent_and_changes_nothing(conn):
    first = archive.run(conn, export(ROWS))
    again = archive.run(conn, export(ROWS))
    assert again["status"] == "PASSED" and again["copied_now"] == 0
    assert again["store"] == first["store"]   # same counts, same archive hash


def test_a_cut_stream_fails_and_a_full_rerun_completes_it(conn):
    cut = archive.run(conn, export(ROWS[:2], manifest=False))
    assert cut["status"] == "FAILED" and not cut["source"]["manifest_matches"]
    full = archive.run(conn, export(ROWS))
    assert full["status"] == "PASSED" and full["copied_now"] == 2


def test_verify_only_writes_nothing_and_finds_a_missing_copy(conn):
    report = archive.run(conn, export(ROWS), verify_only=True)
    assert report["status"] == "FAILED" and report["mode"] == "verify"
    assert report["item_ids"]["unresolved"] == 3
    assert report["per_date_mismatches"]["2026-10-15"] == {"source": 3, "copied": 0}
    assert conn.execute("SELECT COUNT(*) FROM news_archive_captures").fetchone()[0] == 0


def test_verify_catches_a_changed_payload(conn):
    archive.run(conn, export(ROWS))
    key = dedup_key(None, RELIANCE, "Mint")
    story = store.get(conn, key)
    with conn:
        conn.execute("UPDATE news_archive SET payload_json = ? WHERE dedup_key = ?",
                     (json.dumps({**story, "title": "Something else", "published_at": None}), key))
    report = archive.run(conn, export(ROWS), verify_only=True)
    assert report["status"] == "FAILED" and report["parity"]["mismatches"] == 3
    assert {e["problem"] for e in report["parity"]["examples"]} >= {"title,publishedAt,title_exact", "title"}


def test_a_row_that_cannot_be_a_story_is_reported_not_skipped_silently(conn):
    bad = _row(5, "raw-dddddddddddddddd", "2026-10-15T07:00:00+00:00",
               {**_payload("raw-dddddddddddddddd", "x", None, [], []), "title": "   "})
    bad["title"] = ""
    report = archive.run(conn, export([*ROWS, bad]))
    assert report["status"] == "FAILED" and report["rejected"]["count"] == 1
    assert report["item_ids"]["examples"] == ["raw-dddddddddddddddd"]


def test_the_retention_prune_keeps_the_copy_and_its_aliases(conn):
    archive.run(conn, export(ROWS))
    store.prune(conn, datetime(2027, 6, 1, tzinfo=UTC))
    assert conn.execute("SELECT COUNT(*) FROM news_archive").fetchone()[0] == 2
    assert conn.execute("SELECT dedup_key FROM news_aliases WHERE alias_key = 'raw-aaaaaaaaaaaaaaaa'").fetchone()


def test_the_command_reads_the_stream_from_stdin_and_exits_by_status(conn):
    from typer.testing import CliRunner

    from aiad.cli import main as cli

    stream = "".join(export(ROWS))
    copied = CliRunner().invoke(cli.app, ["news", "archive-import", "-"], input=stream)
    assert copied.exit_code == 0 and json.loads(copied.output)["copied_now"] == 4
    checked = CliRunner().invoke(cli.app, ["news", "archive-import", "--verify-only", "-"], input=stream)
    assert checked.exit_code == 0 and json.loads(checked.output)["mode"] == "verify"
    cut = CliRunner().invoke(cli.app, ["news", "archive-import", "--verify-only", "-"], input="".join(export(ROWS, manifest=False)))
    assert cut.exit_code == 2 and json.loads(cut.output)["status"] == "FAILED"


def test_the_copy_waits_for_the_news_writer_lease(conn):
    assert store.acquire_lease(conn, "aiad-news-run", datetime.now(UTC))
    assert archive.run(conn, export(ROWS))["status"] == "BUSY"
    store.release_lease(conn, "aiad-news-run", datetime.now(UTC) - timedelta(seconds=5))
    assert archive.run(conn, export(ROWS))["status"] == "PASSED"
