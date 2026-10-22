"""Outbox delivery to the Orchestrator approval inbox (never straight to Telegram).

T-222 / F-05-5: one permanently rejected event must not block later events. Each event is tried in order:
- `accepted`  -> ACCEPTED (delivered), `skipped` (e.g. SHADOW) -> SKIPPED (delivered, reason kept);
- a rejection that names this event (4xx other than 408/429, a 200 with another status, an unreadable body)
  counts one attempt and delivery continues with the next event; after `TRACKER_OUTBOX_MAX_ATTEMPTS`
  attempts the event becomes FAILED with the reason and stays visible (`GET /api/tracker/outbox`);
- an outage (no response, timeout, 5xx, 408, 429) is not the event's fault: no attempt is counted and the
  round stops, so an Orchestrator outage never dead-letters the queue.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

import httpx
from market_observability.service_token import service_headers   # T-1190

_log = logging.getLogger(__name__)
_TRANSIENT_STATUS = {408, 429}


def max_attempts() -> int:
    """Attempts before a rejected event is marked FAILED (env `TRACKER_OUTBOX_MAX_ATTEMPTS`, default 5, min 1)."""
    try:
        return max(1, int(os.getenv("TRACKER_OUTBOX_MAX_ATTEMPTS", "5").strip()))
    except ValueError:
        return 5


def _reason(response: httpx.Response) -> str:
    try:
        detail = response.json()
        detail = detail.get("detail", detail) if isinstance(detail, dict) else detail
    except ValueError:
        detail = response.text
    return f"HTTP {response.status_code}: {str(detail)[:200]}"


async def deliver_pending(repo, client: httpx.AsyncClient, url: str, attempts_limit: int | None = None,
                          now: datetime | None = None) -> dict[str, int]:
    """One delivery round over the pending outbox. Returns counts per outcome for this round."""
    limit = attempts_limit or max_attempts()
    counts = {"accepted": 0, "skipped": 0, "rejected": 0, "failed": 0, "transient": 0}
    for event in repo.pending_notifications():
        event_id = event["event_id"]
        at = now or datetime.now(timezone.utc)
        try:
            response = await client.post(url, json=event, headers=service_headers())   # T-1190
        except httpx.HTTPError as error:  # no response: outage, retry the whole queue later
            counts["transient"] += 1
            _log.warning("tracker_outbox_unreachable", extra={"error_class": type(error).__name__})
            break
        if response.status_code >= 500 or response.status_code in _TRANSIENT_STATUS:
            counts["transient"] += 1
            break
        if response.is_success:
            try:
                body = response.json()
                status = body.get("status") if isinstance(body, dict) else None
            except ValueError:
                body, status = None, None
            if status == "accepted":
                repo.mark_notification_accepted(event_id)
                counts["accepted"] += 1
                continue
            if status == "skipped":
                repo.mark_notification_skipped(event_id, str(body.get("reason") or "skipped by inbox")[:200], at)
                counts["skipped"] += 1
                continue
            reason = f"unexpected inbox response status {status!r}" if body is not None else "unreadable inbox response"
        else:
            reason = _reason(response)
        failed = repo.record_notification_rejection(event_id, reason, limit, at)
        counts["failed" if failed else "rejected"] += 1
        if failed:
            _log.warning("tracker_outbox_event_failed", extra={"event_id": event_id, "reason": reason})
    return counts
