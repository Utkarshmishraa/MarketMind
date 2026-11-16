"""T-3109 / T-2453 (owner 6 Nov 2026: "can we use rag and vectordb to build up details around each" story): meaning
search over the news store, with the local embedding model the owner chose (nomic-embed-text, on the GPU).

One vector per stored report (`news_items` row), in the news store's own file (`news_vectors`, written through the one
connect path, store.connect). The vectors are kept for KEEP_DAYS of publication and go with their story when the store
prunes it (store.prune), so the store's retention rules them too. Search is a plain scan over a blob column, with a
small pure-Python dot product: no new database server, no new package (the measurements and the comparison with
sqlite-vec are in docs/OPERATIONS.md, "News meaning search").

`embed_pending` runs inside the news job, after a run has released the writer lease: bounded by count and by seconds,
resumable (what has a vector is never asked again, the next run takes the rest), newest first. A failure is logged and
changes nothing: stories stay findable by keyword (`aiad.news.briefing.related`). With Ollama resting at night there is
simply nothing to do. Reads never call the model: a story's own stored vector is its question.

It never pushes Qwen off the GPU (measured 6 Nov: this PC's Ollama runs OLLAMA_MAX_LOADED_MODELS=1, so one embedding
request evicted Qwen and the next Ask's first word went from 0.03 s to 3.6-4.2 s). `embed_pending` therefore asks
/api/ps before every request and waits while another model is resident and in use (`other_model_resident`), unless the
machine allows two models and says so with AIAD_NEWS_EMBED_BESIDE_MODEL=1 (measured with two allowed: no eviction, 510 MiB
more GPU memory, Ask 1.3 s -> 2.2 s only while a request runs). `after_close=True` is the one exception: the after-close
chain, when Qwen has done its day's work.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import sqlite3
import time
from array import array
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta

import httpx

from aiad.providers.ollama_discovery import DEFAULT_ENDPOINT
from aiad.providers.ollama_provider import load_options

log = logging.getLogger(__name__)   # routed through shared logging by the service setup

KEEP_DAYS = 30            # the owner's search window ("meaning search over the last 30 days")
DIMENSIONS = 768          # nomic-embed-text's full size (measured: precision at 5 of 0.59, against 0.53 cut to 256)
BATCH = 32                # texts in one Ollama request, and BATCH_CHARS characters: this model's context is 2048 tokens
BATCH_CHARS = 4000        # and a request over it answers HTTP 400 (measured 6 Nov on real stories)
MAX_TEXT = 1200           # characters of one report sent to the model (feeds carry at most about 500)
RUN_LIMIT = 600           # reports embedded in one news run
RUN_SECONDS = 45.0        # and at most this long; the rest waits for the next run
KEEP_ALIVE = "2m"         # the embedding model leaves the GPU soon after a pass; it never touches Qwen's keep-alive
TIMEOUT_SECONDS = 30.0
IDLE_LEFT_SECONDS = 20 * 60   # off-session: a keep-alive of 30 minutes with less than this left: idle for 10 minutes or more

Embed = Callable[[list[str]], list[list[float]]]


class EmbedUnavailable(Exception):
    """The embedding model cannot answer now (Ollama resting or off, model not pulled, timeout, malformed answer)."""


def model_name() -> str:
    """AIAD_NEWS_EMBED_MODEL, default the owner's choice; empty switches meaning search off (keyword search stays)."""
    return os.environ.get("AIAD_NEWS_EMBED_MODEL", "nomic-embed-text").strip()


def beside_allowed() -> bool:
    """This machine's Ollama may hold two models (OLLAMA_MAX_LOADED_MODELS=2), and AIAD_NEWS_EMBED_BESIDE_MODEL says so."""
    return os.environ.get("AIAD_NEWS_EMBED_BESIDE_MODEL", "").strip() == "1"


def document_text(story: dict) -> str:
    from aiad.news.grouping import own_text

    return f"search_document: {story.get('title') or ''}. {own_text(story)}"[:MAX_TEXT]


def ollama_embed(texts: list[str], *, model: str | None = None, endpoint: str = DEFAULT_ENDPOINT,
                 transport: httpx.BaseTransport | None = None) -> list[list[float]]:
    """One bounded /api/embed request, on the GPU (load_options: the owner's all-layers rule)."""
    name = model or model_name()
    if not name:
        raise EmbedUnavailable("meaning search is switched off")
    body = {"model": name, "input": texts, "keep_alive": KEEP_ALIVE, "options": load_options(None)}
    try:
        with httpx.Client(transport=transport, timeout=TIMEOUT_SECONDS) as client:
            response = client.post(f"{endpoint.rstrip('/')}/api/embed", json=body)
    except (httpx.HTTPError, OSError) as exc:
        raise EmbedUnavailable(f"Ollama is not reachable ({type(exc).__name__})") from exc
    if response.status_code != 200:
        raise EmbedUnavailable(f"Ollama answered HTTP {response.status_code} for {name}")
    try:
        vectors = response.json()["embeddings"]
    except (ValueError, KeyError, TypeError) as exc:
        raise EmbedUnavailable("Ollama gave a malformed embedding answer") from exc
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise EmbedUnavailable("Ollama gave a different number of embeddings than texts")
    return vectors


def _keep_alive_left(row: dict, now: datetime) -> float | None:
    """Seconds until Ollama lets this model go; None when its answer cannot be read."""
    text = re.sub(r"(\.\d{6})\d+", r"\1", str(row.get("expires_at") or "")).replace("Z", "+00:00")
    try:
        return (datetime.fromisoformat(text) - now).total_seconds()
    except ValueError:
        return None


def other_model_resident(*, now: datetime | None = None, endpoint: str = DEFAULT_ENDPOINT,
                         transport: httpx.BaseTransport | None = None) -> str | None:
    """The name of a resident model the embedding must not push out, else None. Off-session a model idle for a while may
    go (its keep-alive, 30 minutes from its last use, has less than IDLE_LEFT_SECONDS left): without this, a day of Asks
    and briefings would leave no moment to embed. In a told session (warm.session_end) no model may go. Ollama not
    answering: raises EmbedUnavailable (resting: nothing to do)."""
    from aiad.core.warm import session_end

    now = now or datetime.now(UTC)
    try:
        with httpx.Client(transport=transport, timeout=3.0) as client:
            models = client.get(f"{endpoint.rstrip('/')}/api/ps").json().get("models") or []
    except (httpx.HTTPError, OSError, ValueError, AttributeError) as exc:
        raise EmbedUnavailable(f"Ollama is not reachable ({type(exc).__name__})") from exc
    mine = model_name().split(":")[0]
    in_session = session_end(now) is not None
    for row in models:
        name = str(row.get("name") or "")
        if name.split(":")[0] == mine:
            continue
        left = _keep_alive_left(row, now)
        if in_session or left is None or left >= IDLE_LEFT_SECONDS:
            return name
    return None


def batches(stories: list[dict]) -> list[list[dict]]:
    out: list[list[dict]] = []
    part: list[dict] = []
    size = 0
    for story in stories:
        length = len(document_text(story))
        if part and (len(part) >= BATCH or size + length > BATCH_CHARS):
            out.append(part)
            part, size = [], 0
        part.append(story)
        size += length
    return out + ([part] if part else [])


def to_blob(vector: Iterable[float]) -> bytes:
    """The vector at length 1 (so a dot product is the cosine), as 32-bit floats."""
    values = list(vector)
    size = math.sqrt(sum(x * x for x in values))
    if len(values) != DIMENSIONS or not size:
        raise ValueError("an embedding of the wrong size")
    return array("f", [x / size for x in values]).tobytes()


def from_blob(blob: bytes) -> list[float]:
    values = array("f")
    values.frombytes(blob)
    return values.tolist()


def _ts(value: str | None) -> float | None:
    from aiad.news.store import epoch_of as parse

    return parse(value)


def pending(conn: sqlite3.Connection, now: datetime, limit: int) -> list[dict]:
    """Stored reports of the last KEEP_DAYS without a vector, newest first (undated ones count by their first capture)."""
    since = (now - timedelta(days=KEEP_DAYS)).astimezone(UTC).isoformat()
    rows = conn.execute(
        "SELECT i.payload_json FROM news_items i LEFT JOIN news_vectors v ON v.dedup_key = i.dedup_key "
        "WHERE v.dedup_key IS NULL AND COALESCE(i.published_at, i.ingested_at) >= ? "
        "ORDER BY COALESCE(i.published_at, i.ingested_at) DESC LIMIT ?", (since, max(1, int(limit)))).fetchall()
    return [json.loads(r[0]) for r in rows]


def save(conn: sqlite3.Connection, stories: list[dict], vectors: list[list[float]], model: str, now: datetime) -> int:
    rows = []
    for story, vector in zip(stories, vectors):
        when = _ts(story.get("published_at")) or _ts(story.get("ingested_at")) or now.timestamp()
        rows.append((story["dedup_key"], when, model, to_blob(vector), now.astimezone(UTC).isoformat()))
    with conn:
        conn.executemany("INSERT OR REPLACE INTO news_vectors VALUES (?, ?, ?, ?, ?)", rows)
    return len(rows)


def embed_pending(conn: sqlite3.Connection, *, embed: Embed | None = None, resident: Callable[[], str | None] | None = None,
                  now: datetime | None = None, limit: int = RUN_LIMIT, seconds: float = RUN_SECONDS, after_close: bool = False,
                  clock: Callable[[], float] = time.monotonic) -> dict:
    """One bounded pass. Never raises on a model failure: logged, and the next run takes it up. status WAITING: another
    model is resident and this pass will not evict it (asked again before every request, as an Ask can load Qwen)."""
    now = now or datetime.now(UTC)
    model = model_name()
    if not model:
        return {"status": "OFF", "embedded": 0, "reason": "meaning search is switched off"}
    embed = embed or ollama_embed
    resident = resident or other_model_resident
    deadline = clock() + seconds
    done = 0
    for part in batches(pending(conn, now, limit)):
        if clock() >= deadline:
            return {"status": "PARTIAL", "embedded": done, "reason": "the run's time ran out; the next run goes on"}
        try:
            other = None if after_close or beside_allowed() else resident()
            if other:
                return {"status": "WAITING", "embedded": done, "reason": f"{other} is on the GPU; the embedding waits for it"}
            done += save(conn, part, embed([document_text(s) for s in part]), model, now)
        except (EmbedUnavailable, ValueError) as exc:
            log.warning("news_embed_failed reason=%s embedded=%d", exc, done)
            return {"status": "UNAVAILABLE", "embedded": done, "reason": str(exc)}
    return {"status": "OK", "embedded": done, "reason": None}


def stored(conn: sqlite3.Connection, keys: list[str]) -> list[list[float]]:
    found: list[list[float]] = []
    for i in range(0, len(keys), 500):
        part = keys[i:i + 500]
        found += [from_blob(r[0]) for r in conn.execute(
            f"SELECT vector FROM news_vectors WHERE dedup_key IN ({','.join('?' * len(part))})", part)]
    return found


def mean_vector(vectors: list[list[float]]) -> list[float] | None:
    """The middle of a story's reports, length 1; None when it has none."""
    if not vectors:
        return None
    middle = [sum(values) for values in zip(*vectors)]
    size = math.sqrt(sum(x * x for x in middle))
    return [x / size for x in middle] if size else None


def search(conn: sqlite3.Connection, vector: list[float], *, now: datetime, before_ts: float | None = None,
           limit: int = 30) -> list[tuple[str, float]]:
    """(dedup key, cosine), best first, over the vectors of the last KEEP_DAYS published before `before_ts`. A plain
    scan (measured: 0.47 s over 27,000 vectors, one core), read row by row, so only the best `limit` stay in memory."""
    cutoff = now.timestamp() - KEEP_DAYS * 86400
    top = before_ts if before_ts is not None else now.timestamp()
    best: list[tuple[float, str]] = []
    worst = -1.0
    for key, blob in conn.execute("SELECT dedup_key, vector FROM news_vectors WHERE published_ts >= ? AND published_ts < ?",
                                  (cutoff, top)):
        values = array("f")
        values.frombytes(blob)
        score = sum(map(float.__mul__, vector, values))
        if score > worst or len(best) < limit:
            best.append((score, key))
            if len(best) >= limit * 2:   # kept sorted only now and then: a sort per row would cost more than the scan
                best.sort(reverse=True)
                del best[limit:]
                worst = best[-1][0]
    best.sort(reverse=True)
    return [(key, score) for score, key in best[:limit]]


def counts(conn: sqlite3.Connection, now: datetime) -> dict:
    """How far the embedding has come: vectors kept, reports still waiting."""
    since = (now - timedelta(days=KEEP_DAYS)).astimezone(UTC).isoformat()
    kept = conn.execute("SELECT COUNT(1) FROM news_vectors").fetchone()[0]
    waiting = conn.execute(
        "SELECT COUNT(1) FROM news_items i LEFT JOIN news_vectors v ON v.dedup_key = i.dedup_key "
        "WHERE v.dedup_key IS NULL AND COALESCE(i.published_at, i.ingested_at) >= ?", (since,)).fetchone()[0]
    return {"vectors": kept, "waiting": waiting, "model": model_name() or None, "keep_days": KEEP_DAYS}
