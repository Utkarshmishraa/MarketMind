from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone

from core.events import AthenaEvent
from src.services import market_feed
from src.services.knowledge_repository import project_market_knowledge_from_snapshot


def _event_log_path() -> str:
    env_path = os.environ.get("EVENT_LOG_PATH", "")
    if env_path:
        return env_path
    return "./data/events/market_ingested.jsonl"


async def persist_market_ingested_event(event: AthenaEvent) -> None:
    path = _event_log_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)

    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(event.model_dump(), ensure_ascii=True) + "\n")


async def update_market_ingested_metrics(app, event: AthenaEvent) -> None:
    metrics = app.state.market_ingestion_metrics
    metrics["count"] += 1
    metrics["lastEventAt"] = datetime.now(timezone.utc).isoformat()
    metrics["lastSourceCount"] = int(event.payload.get("sourceCount", 0))
    metrics["lastReturned"] = int(event.payload.get("returned", 0))
    metrics["lastTotal"] = int(event.payload.get("total", 0))
    metrics["lastDedupeMode"] = str(event.payload.get("dedupeMode", "unknown"))


async def project_market_knowledge(event: AthenaEvent) -> None:
    snapshot = event.payload.get("snapshot") if isinstance(event.payload, dict) else None
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("items"), list):
        snapshot = market_feed.get_snapshot()
    await asyncio.to_thread(project_market_knowledge_from_snapshot, snapshot)