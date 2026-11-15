"""The one-time copy of MIA's stored headlines into AIAD's news store, and its verification (T-1257).

Input: the server's export stream (`python -m src.services.news_history_export` in the server container: one JSON
row per news_history row, then a manifest with the row count, rows per capture_date and the stream's SHA-256). The
server reads its own store; AIAD only writes its own (`news.sqlite3`).

Each source row is one capture of a story on one day (UNIQUE item_id, capture_date). The copy keeps:
  news_archive           one story per aiad.news.v1 dedup key (NewsEvidence), the newest capture's text, the union
                         of every capture's sources, first / last capture time; never pruned by the news retention
  news_archive_captures  one row per source row (item_id, capture_date) -> dedup key + SHA-256 of its payload
  news_aliases           every old raw-* item_id -> its dedup key (the store's one alias table)

Idempotent: a capture already copied is skipped, so a rerun (or a rerun after a cut stream) adds only what is
missing and changes nothing else. `verify=True` alone writes nothing and checks the store against a fresh stream:
  1. the stream is whole (row count, per-date counts and SHA-256 equal the manifest),
  2. copied rows per capture_date equal the source's,
  3. every old item_id resolves to exactly one dedup key that has a story,
  4. sampled payload parity (every SAMPLE_EVERY-th row by payload hash): title, publishedAt, sources.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from collections.abc import Iterable
from datetime import UTC, datetime

from aiad.news import store
from aiad.news.contracts import NewsEvidence, dedup_key

SOURCE_SCHEMA = "mia.news_history.export.v1"
SOURCE_ID = "mia.server.news_history"
COLLECTOR = "mia.server.market_feed"
BATCH_ROWS = 2000
SAMPLE_EVERY = 50
MAX_LISTED = 20


def _clean(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _norm_title(value: object) -> str:
    return _clean(value).lower()


def row_sha(row: dict) -> str:
    return hashlib.sha256(str(row["payload_json"]).encode("utf-8")).hexdigest()


def _sampled(sha: str) -> bool:
    return int(sha[:8], 16) % SAMPLE_EVERY == 0


def _publisher(payload: dict) -> str:
    """The representative report's publisher, as the AIAD collector keys a story without a link: the cluster's first
    counted source is the representative's own publisher (or its feed's name)."""
    counted = (payload.get("verification") or {}).get("sources") or []
    return _clean(counted[0]) if counted else _clean(str(payload.get("source") or "").split(" | ")[0])


def _url(payload: dict) -> str | None:
    url = _clean(payload.get("url") or payload.get("link"))
    return url if url.startswith(("http://", "https://")) else None


def computed_key(row: dict, payload: dict) -> str:
    return dedup_key(_url(payload), _clean(payload.get("title") or row["title"]), _publisher(payload))


def _number(value: object) -> float:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def to_evidence(row: dict, payload: dict, key: str) -> dict:
    """One source row as an aiad.news.v1 story under `key` (ValueError / ValidationError when it cannot be one)."""
    title = _clean(payload.get("title") or row["title"])[:400]
    if not title:
        raise ValueError("row has no title")
    verification = payload.get("verification") or {}
    counted = [s for s in (_clean(v) for v in verification.get("sources") or []) if s]
    shown = [s for s in (_clean(v) for v in str(payload.get("source") or "").split(" | ")) if s]
    stamp = str(row["captured_at"])
    return NewsEvidence.model_validate({
        "dedup_key": key, "source_id": SOURCE_ID, "url": _url(payload), "title": title, "publisher": _publisher(payload),
        "published_at": str(payload.get("publishedAt") or "") or None, "ingested_at": stamp, "last_seen_at": stamp,
        "region": str(payload.get("region") or "GLOBAL"),
        "symbols": [_clean(t).upper() for t in payload.get("tickers") or [] if _clean(t)],
        "summary": _clean(payload.get("description")),
        "provenance": {"collector": COLLECTOR, "feed_ids": [], "sources": list(dict.fromkeys(counted)),
                       "display_sources": list(dict.fromkeys(shown or counted)), "source_count": len(set(counted)),
                       "cluster_size": max(1, int(_number(verification.get("clusterSize")) or 1))},
        "macro_factors": [str(f) for f in payload.get("macroFactors") or []],
        "market_cap_bucket": str(payload.get("marketCapBucket") or "LARGE"),
        "india_impact": [{str(k): str(v) for k, v in c.items()} for c in payload.get("indiaImpact") or [] if isinstance(c, dict)],
        "rank_score": _number(payload.get("rankScore")),
    }).model_dump(mode="json")


def _store_capture(conn: sqlite3.Connection, row: dict, payload: dict, sha: str) -> bool:
    """Copy one source row. False when it was copied before (idempotent)."""
    item_id, captured_at = str(row["item_id"]), str(row["captured_at"])
    if conn.execute("SELECT 1 FROM news_archive_captures WHERE item_id = ? AND capture_date = ?",
                    (item_id, row["capture_date"])).fetchone():
        return False
    computed = computed_key(row, payload)
    hit = conn.execute("SELECT dedup_key FROM news_aliases WHERE alias_key IN (?, ?) ORDER BY alias_key = ? DESC LIMIT 1",
                       (item_id, computed, item_id)).fetchone()
    key = hit[0] if hit else computed
    fresh = to_evidence(row, payload, key)
    old = conn.execute("SELECT payload_json, rep_captured_at, rep_item_id FROM news_archive WHERE dedup_key = ?",
                       (key,)).fetchone()
    rep = (captured_at, item_id)
    if old:
        previous = json.loads(old[0])
        newer = rep >= (old[1], old[2])
        story = (store.merge_stories(previous, fresh, keep_first=False) if newer
                 else store.merge_stories(fresh, previous, keep_first=False))
        story = {**story, "dedup_key": key, "ingested_at": min(previous["ingested_at"], captured_at),
                 "last_seen_at": max(previous["last_seen_at"], captured_at)}
        rep = rep if newer else (old[1], old[2])
    else:
        story = fresh
    conn.execute(
        "INSERT INTO news_archive (dedup_key, published_at, first_captured_at, last_captured_at, rep_captured_at, "
        "rep_item_id, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(dedup_key) DO UPDATE SET "
        "published_at = excluded.published_at, first_captured_at = excluded.first_captured_at, "
        "last_captured_at = excluded.last_captured_at, rep_captured_at = excluded.rep_captured_at, "
        "rep_item_id = excluded.rep_item_id, payload_json = excluded.payload_json",
        (key, story["published_at"], story["ingested_at"], story["last_seen_at"], rep[0], rep[1],
         json.dumps(story, sort_keys=True)))
    conn.execute("INSERT INTO news_archive_captures VALUES (?, ?, ?, ?, ?)",
                 (item_id, row["capture_date"], captured_at, key, sha))
    conn.executemany("INSERT OR IGNORE INTO news_aliases VALUES (?, ?)", [(item_id, key), (key, key)])
    return True


def _resolve(conn: sqlite3.Connection, alias: str) -> tuple[str | None, dict | None, tuple[str, str] | None]:
    hit = conn.execute("SELECT dedup_key FROM news_aliases WHERE alias_key = ?", (alias,)).fetchone()
    if not hit:
        return None, None, None
    row = conn.execute("SELECT payload_json, rep_captured_at, rep_item_id FROM news_archive WHERE dedup_key = ?",
                       (hit[0],)).fetchone()
    if row:
        return hit[0], json.loads(row[0]), (row[1], row[2])
    return hit[0], store.get(conn, hit[0]), None


def run(conn: sqlite3.Connection, lines: Iterable[str], *, verify_only: bool = False, holder: str = "archive-import",
        now: datetime | None = None) -> dict:
    """Copy (unless verify_only) and verify. Returns the report; report["status"] is PASSED, FAILED or BUSY."""
    now = now or datetime.now(UTC)
    if not verify_only and not store.acquire_lease(conn, holder, now):
        return {"status": "BUSY", "reason": "another AI process holds the news writer lease; run again shortly"}
    digest, rows, per_date, manifest = hashlib.sha256(), 0, {}, None
    copied, rejected, item_ids, samples, bad_lines, pending = 0, [], set(), [], 0, 0
    try:
        for raw in lines:
            text = raw.rstrip("\r\n")
            if not text:
                continue
            try:
                obj = json.loads(text)
            except ValueError:
                bad_lines += 1
                continue
            if "manifest" in obj:
                manifest = obj["manifest"]
                continue
            digest.update(text.encode("utf-8") + b"\n")
            rows += 1
            per_date[obj["capture_date"]] = per_date.get(obj["capture_date"], 0) + 1
            item_ids.add(str(obj["item_id"]))
            sha = row_sha(obj)
            if _sampled(sha):
                samples.append(obj)
            if verify_only:
                continue
            if pending == 0:
                conn.execute("BEGIN IMMEDIATE")
            pending += 1
            try:   # a row is checked in full (to_evidence) before _store_capture writes anything for it
                payload = json.loads(obj["payload_json"])
                if not isinstance(payload, dict):
                    raise ValueError("payload is not an object")
                copied += _store_capture(conn, obj, payload, sha)
            except (ValueError, TypeError, KeyError) as exc:   # pydantic's ValidationError is a ValueError
                rejected.append({"item_id": obj.get("item_id"), "capture_date": obj.get("capture_date"),
                                 "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
            if pending >= BATCH_ROWS:
                conn.execute("COMMIT")
                pending = 0
                store.acquire_lease(conn, holder, datetime.now(UTC))   # renew: a long copy keeps its lease
        if pending:
            conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        if not verify_only:
            store.release_lease(conn, holder, datetime.now(UTC))
    return _report(conn, verify_only=verify_only, rows=rows, per_date=per_date, digest=digest.hexdigest(),
                   manifest=manifest, copied=copied, rejected=rejected, item_ids=item_ids, samples=samples,
                   bad_lines=bad_lines)


def _parity(conn: sqlite3.Connection, samples: list[dict]) -> dict:
    problems: list[dict] = []
    for row in samples:
        key, story, rep = _resolve(conn, str(row["item_id"]))
        payload = json.loads(row["payload_json"])
        if story is None:
            problems.append({"item_id": row["item_id"], "problem": "no story"})
            continue
        counted = {_clean(s) for s in (payload.get("verification") or {}).get("sources") or [] if _clean(s)}
        found = []
        if _norm_title(story.get("title")) != _norm_title(payload.get("title") or row["title"]):
            found.append("title")
        if not counted <= set((story.get("provenance") or {}).get("sources") or []):
            found.append("sources")
        is_rep = rep == (str(row["captured_at"]), str(row["item_id"]))
        if is_rep and (story.get("published_at") or None) != (payload.get("publishedAt") or None):
            found.append("publishedAt")
        if is_rep and story.get("title") != _clean(payload.get("title") or row["title"])[:400]:
            found.append("title_exact")
        if found:
            problems.append({"item_id": row["item_id"], "dedup_key": key, "problem": ",".join(found)})
    return {"sampled": len(samples), "every": SAMPLE_EVERY, "mismatches": len(problems), "examples": problems[:MAX_LISTED]}


def _archive_digest(conn: sqlite3.Connection) -> str:
    digest = hashlib.sha256()
    for key, payload in conn.execute("SELECT dedup_key, payload_json FROM news_archive ORDER BY dedup_key"):
        digest.update(f"{key}\t{payload}\n".encode("utf-8"))
    return digest.hexdigest()


def _report(conn: sqlite3.Connection, *, verify_only: bool, rows: int, per_date: dict, digest: str, manifest: dict | None,
            copied: int, rejected: list, item_ids: set, samples: list, bad_lines: int) -> dict:
    per_date = dict(sorted(per_date.items()))
    stream_ok = (manifest is not None and manifest.get("schema") == SOURCE_SCHEMA and bad_lines == 0
                 and manifest.get("rows") == rows and manifest.get("per_date") == per_date and manifest.get("sha256") == digest)
    stored = dict(conn.execute("SELECT capture_date, COUNT(*) FROM news_archive_captures GROUP BY capture_date").fetchall())
    date_diff = {d: {"source": n, "copied": stored.get(d, 0)} for d, n in per_date.items() if stored.get(d, 0) != n}
    aliases = dict(conn.execute("SELECT a.alias_key, a.dedup_key FROM news_aliases a JOIN news_archive_captures c "
                                "ON c.item_id = a.alias_key GROUP BY a.alias_key").fetchall())
    keys = {k for (k,) in conn.execute("SELECT dedup_key FROM news_archive")} | \
           {k for (k,) in conn.execute("SELECT dedup_key FROM news_items")}
    unresolved = sorted(i for i in item_ids if aliases.get(i) not in keys)
    split = [i for (i,) in conn.execute("SELECT item_id FROM news_archive_captures GROUP BY item_id "
                                        "HAVING COUNT(DISTINCT dedup_key) > 1 LIMIT ?", (MAX_LISTED,))]
    parity = _parity(conn, samples)
    passed = (stream_ok and not date_diff and not unresolved and not split and not rejected and parity["mismatches"] == 0)
    return {
        "status": "PASSED" if passed else "FAILED", "mode": "verify" if verify_only else "import",
        "source": {"rows": rows, "item_ids": len(item_ids), "capture_dates": len(per_date), "sha256": digest,
                   "manifest_matches": stream_ok, "unreadable_lines": bad_lines},
        "copied_now": copied, "rejected": {"count": len(rejected), "examples": rejected[:MAX_LISTED]},
        "store": {"captures": sum(stored.values()), "stories": conn.execute("SELECT COUNT(*) FROM news_archive").fetchone()[0],
                  "archive_sha256": _archive_digest(conn)},
        "per_date": {d: {"source": n, "copied": stored.get(d, 0)} for d, n in per_date.items()},
        "per_date_mismatches": date_diff,
        "item_ids": {"resolved": len(item_ids) - len(unresolved), "unresolved": len(unresolved),
                     "examples": unresolved[:MAX_LISTED], "split_across_keys": split},
        "parity": parity,
    }
