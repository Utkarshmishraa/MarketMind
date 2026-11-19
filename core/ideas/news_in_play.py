"""T-2778 (5 Nov 2026 news-impact study, local-data/reviews/2026-11-05-news-impact.txt): an ADVISORY "stock in play"
label on Desk cards whose stock had news in the last ``news_in_play.window_hours`` hours (config/ideas.yaml).

On our own data a stock with a fresh company story moved 1.3-1.8x its normal size afterwards (1.7x at the next open),
but headline sentiment did not tell the direction. So the label says "wider swings likely" and is marked RESEARCH. It
is information only: no gate, no score, no size and no approval reads it (D-006), and a card without the label means
only that the news store named no story on that stock (the tagger covers a part of the stocks we trade), never "quiet".
T-2779 (a shadow "news stance" stamp) is not built: the owner's no-shadow rule (5 Nov 2026 16:10) supersedes it.

The counts come from the AI service's news store (GET /v1/news/symbols, capability news/read), read at most once per
``refresh_seconds`` by one request at a time with a short timeout; an answer that cannot be read leaves the cards
without the label (the last answer is kept for one more refresh period, labelled with its time). Time comes from the
caller's ``now`` (ideas.clock)."""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime
from typing import Any

from ideas import clock as clk   # the one clock (the engine-path clock-seam guard)
from ideas.clock import ist_hhmm

log = logging.getLogger(__name__)   # routed through shared.observability by the service setup

KEY = "news_in_play"
SETTINGS_KEY = "news_in_play"
LABEL = "RESEARCH"
FETCH_TIMEOUT_S = 1.5   # technical: a Desk read never waits longer for the label
STUDY = ("moves after news ran 1.3-1.8x normal size (RESEARCH, 5 Nov 2026 study of our own data; the news did not tell "
         "the direction). Information only, never a reason to take or skip a trade.")

_cache: dict[str, Any] = {"body": None, "at": None, "hours": None, "tried": None}
_lock: asyncio.Lock | None = None


def settings(params: dict | None = None) -> dict | None:
    """{window_hours, refresh_seconds} from config/ideas.yaml ``news_in_play``; None when missing or out of range (no
    label: an advisory that cannot be read is simply not shown)."""
    try:
        if params is None:
            from shared.contracts.ideas_params import load_params
            params = load_params()
        block = params[SETTINGS_KEY]
        hours, refresh = int(block["window_hours"]), int(block["refresh_seconds"])
        if not (1 <= hours <= 72 and refresh >= 30):
            raise ValueError(f"news_in_play out of range: {block!r}")
        return {"window_hours": hours, "refresh_seconds": refresh}
    except Exception:  # noqa: BLE001 - advisory only: no settings, no label
        log.warning("news_in_play_settings_unreadable", exc_info=True)
        return None


async def fetch_counts(window_hours: int) -> dict | None:
    """The AI service's per-symbol story counts, or None (not set up, not answering, not 200)."""
    from shared.contracts.ai_client import client_token
    from ideas.loopback_url import service_client
    token = client_token()
    if not token:
        return None
    base = os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/")
    async with service_client(FETCH_TIMEOUT_S) as client:
        r = await client.get(f"{base}/v1/news/symbols", params={"window_hours": window_hours},
                             headers={"Authorization": f"Bearer {token}"})
    return r.json() if r.status_code == 200 else None


async def counts(cfg: dict, mono: float | None = None) -> dict | None:
    """The cached answer, refreshed when older than ``refresh_seconds`` (one fetch at a time); None when none is held."""
    global _lock
    mono = clk.monotonic() if mono is None else mono
    fresh = _cache["at"] is not None and _cache["hours"] == cfg["window_hours"] \
        and mono - _cache["at"] < cfg["refresh_seconds"]
    if fresh:
        return _cache["body"]
    tried = _cache["tried"]
    if tried is not None and mono - tried < cfg["refresh_seconds"]:   # a failed fetch is retried once per period
        return _held(cfg, mono)
    _lock = _lock or asyncio.Lock()
    if _lock.locked():   # another read is fetching: this one uses what is held (never waits)
        return _held(cfg, mono)
    async with _lock:
        _cache["tried"] = mono
        try:
            body = await asyncio.wait_for(fetch_counts(cfg["window_hours"]), FETCH_TIMEOUT_S + 0.5)
        except Exception as exc:  # noqa: BLE001 - advisory only: the cards go without the label
            log.warning("news_in_play_fetch_failed error=%s", type(exc).__name__)
            body = None
        if isinstance(body, dict) and isinstance(body.get("symbols"), dict):
            _cache.update(body=body, at=mono, hours=cfg["window_hours"])
            return body
    return _held(cfg, mono)


def _held(cfg: dict, mono: float) -> dict | None:
    """The last answer while it is younger than two refresh periods, else None."""
    if _cache["at"] is None or _cache["hours"] != cfg["window_hours"] or mono - _cache["at"] >= 2 * cfg["refresh_seconds"]:
        return None
    return _cache["body"]


def symbol_of(item: dict) -> str | None:
    """The stock a card is about: its payload's symbol, else its contract's underlying (upper case)."""
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    name = pay.get("symbol") or item.get("symbol") or contract.get("underlying")
    return str(name).strip().upper() if name else None


def fact(symbol: str, row: dict, hours: int, body: dict) -> dict | None:
    """The card's label {stories, latest_at, label, text} from one symbol's count; None for no story."""
    n = row.get("stories") if isinstance(row, dict) else None
    if not isinstance(n, int) or n < 1:
        return None
    latest = row.get("latest_at")
    try:
        when = ist_hhmm(datetime.fromisoformat(str(latest).replace("Z", "+00:00"))) if latest else None
    except ValueError:
        when = None
    stale = " · the news store was not refreshed lately" if body.get("status") == "STALE" else ""
    text = (f"Stock in play: {n} news {'story' if n == 1 else 'stories'} on {symbol} in the last {hours} h"
            f"{f' (newest {when})' if when else ''}{stale} · wider swings likely: {STUDY}")
    return {"stories": n, "latest_at": latest, "label": LABEL, "text": text}


def mark_with(items: list[dict], body: dict | None, hours: int) -> int:
    """Pure (tested): stamp item[KEY] on every card whose stock the answer names; clear it on the others. Returns how
    many cards got the label."""
    symbols = (body or {}).get("symbols") if isinstance(body, dict) else None
    marked = 0
    for item in items:
        item.pop(KEY, None)
        if not isinstance(symbols, dict) or item.get("test"):
            continue
        sym = symbol_of(item)
        got = fact(sym, symbols.get(sym), hours, body) if sym else None
        if got is not None:
            item[KEY] = got
            marked += 1
    return marked


async def mark(items: list[dict]) -> None:
    """Stamp the label on a live Desk read's cards (card_annotation.annotate_gate). Never raises."""
    try:
        cfg = settings()
        if cfg is None or not items:
            return
        mark_with(items, await counts(cfg), cfg["window_hours"])
    except Exception:  # noqa: BLE001 - advisory only
        log.warning("news_in_play_mark_failed", exc_info=True)
