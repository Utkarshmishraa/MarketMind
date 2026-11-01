"""The server's news-derived market events, fed from AIAD news (T-1259).

Before T-1159 every server news refresh published MarketIngested and the knowledge sink projected the snapshot into
market_events / stock_objects. With AIAD as the news writer the server no longer refreshes, so that projection
stopped. Owner (docs/architecture/owners.yaml): AIAD owns news; the server owns its own market_events table. So the
server projects AIAD's stories itself, through its one news read adapter (`news_reader.list_news`): no second
collector and no clock of its own.

A market_events reader calls `refresh()`: when the last projection is older than REFRESH_SECONDS it starts ONE
background projection and returns at once (MIA never waits on AIAD), and `freshness()` labels what the reader serves:
  OK     the last projection used an AIAD page that AIAD itself calls OK, younger than STALE_AFTER_SECONDS
  STALE  not projected since the server started, AIAD gave no page (off / refused), AIAD's page is STALE, or the
         last good projection is older than STALE_AFTER_SECONDS; `reason` says which
With MARKETMIND_NEWS_WRITER=server (the rollback) the old MarketIngested path projects and this module does nothing.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from typing import Any

from src.core.logging_config import get_logger
from src.services import ai_gateway, knowledge_repository, news_reader, sentiment_collector
from src.services.news_writer import server_writes

_log = get_logger("broker.news_events", component="NEWS")   # shared.observability transport

REFRESH_SECONDS = 5 * 60           # AIAD ingests every 15 min; a reader sees a new batch within 5 min of its page
STALE_AFTER_SECONDS = 45 * 60      # AIAD's own STALE rule (aiad.news.contracts.STALE_AFTER_SECONDS)
PAGE_PARAMS = dict(region="IN", large_only=False, include_us_macro=True, min_sources=1, offset=0, limit=200,
                   force=False)    # the page the old MarketIngested publisher projected

_lock = threading.Lock()
_state: dict[str, Any] = {}        # attempted (monotonic), projected_at, as_of, status, reason, events


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def project_now() -> dict:
    """Read AIAD's current page through the adapter and project it into market_events. Returns the attempt."""
    page = news_reader.list_news(**PAGE_PARAMS)
    fresh = page.get("freshness") or {}
    if fresh.get("source") != "aiad":   # the adapter fell back to this server's old stored headlines: nothing new
        result = {"status": "STALE", "reason": str(fresh.get("reason") or "AI news is not available"),
                  "as_of": _state.get("as_of"), "events": 0}
    else:
        snapshot = {"items": page.get("items") or [], "fetched_at": fresh.get("asOf")}
        # AIAD indexes its own stories into its knowledge store; publishing them back would index them twice
        out = knowledge_repository.project_market_knowledge_from_snapshot(snapshot, index_knowledge=False)
        # T-1259 (live 26 Oct: /wealth/sentiment/latest answered {"items": []}): the sentiment feed reads
        # sentiment_events, which nothing ever wrote (POST /wealth/sentiment/analyse has no caller). Each projection
        # scores the projected headlines it has not scored before, so the feed follows the AI app's stories.
        sentiment_collector.score_recent_headlines()
        stale = fresh.get("status") != "OK"
        result = {"status": "STALE" if stale else "OK",
                  "reason": f"AI news is stale: {fresh.get('reason')}" if stale else None,
                  "as_of": fresh.get("asOf"), "events": int(out.get("eventsUpserted") or 0), "projected_at": _now_iso()}
    _state.update(result)
    return result


def _run() -> None:
    try:
        project_now()
    except Exception as exc:  # noqa: BLE001 - logged, and shown as STALE with its reason; the next reader tries again
        _log.exception_event("news_events_projection_failed", error=type(exc).__name__)
        _state.update(status="STALE", reason=f"news events projection failed ({type(exc).__name__})", events=0)
    finally:
        _lock.release()


def refresh(now: float | None = None) -> bool:
    """Start one background projection when due. Never blocks; True when one started."""
    if server_writes():
        return False
    if not ai_gateway.configured():   # no AIAD on this machine: nothing to project, and the label says so
        _state.update(status="STALE", reason="The AI service is not configured on this machine (no client token)", events=0)
        return False
    now = time.monotonic() if now is None else now
    last = _state.get("attempted")
    if last is not None and now - last < REFRESH_SECONDS:
        return False
    if not _lock.acquire(blocking=False):
        return False
    _state["attempted"] = now
    try:
        threading.Thread(target=_run, daemon=True, name="news-events-projection").start()
    except Exception:
        _lock.release()
        raise
    return True


def freshness(now: datetime | None = None) -> dict:
    """How current the news-derived events are: {status, source, asOf, reason}."""
    if server_writes():
        return {"status": "OK", "source": "server", "asOf": None, "reason": None}
    status, reason, as_of = _state.get("status"), _state.get("reason"), _state.get("as_of")
    if status is None:
        return {"status": "STALE", "source": "aiad", "asOf": None,
                "reason": "news events not yet refreshed from the AI service since the server started"}
    if status == "OK":
        try:
            age = ((now or datetime.now(timezone.utc)) - datetime.fromisoformat(str(as_of).replace("Z", "+00:00"))).total_seconds()
        except (TypeError, ValueError):
            age = None
        if age is None or age > STALE_AFTER_SECONDS:
            status, reason = "STALE", "the last AI news used for events is older than 45 minutes"
    return {"status": status, "source": "aiad", "asOf": as_of, "reason": reason}


def current() -> dict:
    """What a market_events reader calls: start a projection when due, then label what it serves."""
    refresh()
    return freshness()


def label_news_layer(coverage: list[dict]) -> list[dict]:
    """Give the News layer of a decision-coverage list the freshness as of NOW (T-1259). A stored analysis snapshot is
    served for hours off-market (live 31 Oct: RELIANCE's 28 h old snapshot still said OK as of 30 Oct 10:34), so the
    label it was stored with is replaced on every read; an empty News layer gets one too."""
    fresh = current()
    return [{**layer, "freshness": fresh} if layer.get("layer") == "News" else layer for layer in coverage or []]
