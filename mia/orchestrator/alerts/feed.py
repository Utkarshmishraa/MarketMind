"""T-911: the monitor's alerts feed read through the one alert service (additive fields; the old fields stay).

Each feed row is an inbox row (a producer's evidence). ``annotate`` adds the alert the service made of it and keeps ONE
row per alert (the newest evidence, with ``reports`` = how many reports it folded):

* ``alert_id`` / ``alert_key`` (the id every reader keys on: desk groups, alerts-fx effects, the app shell, acks),
  ``alert_state``, ``fire_no``, ``fired_at``, ``data_as_of`` / ``data_age_s`` / ``data_source``, ``expires_at``,
  ``acked`` (the current firing), ``reports``.
* A row whose alert expired, resolved or was suppressed is history: it leaves the feed (still in the inbox, the alert
  history and GET /api/orchestrator/alerts?day=).
* A row the service never saw (stored before T-911 and older than the backfill) is kept as it was, without an id.
"""
from __future__ import annotations

from datetime import datetime

from orchestrator.alerts import service

FEED_FIELDS = ("alert_id", "alert_key", "fire_no", "fired_at", "data_as_of", "data_age_s", "data_source", "expires_at",
               "acked", "reports", "severity")


def annotate(conn, alerts: list[dict], now: datetime) -> list[dict]:
    found = service.by_refs(conn, (a.get("event_id") for a in alerts), now)
    out, seen = [], {}
    for alert in alerts:
        hit = found.get(str(alert.get("event_id")))
        if hit is None:
            out.append(alert)   # never reported to the service (pre-T-911 history): unchanged
            continue
        view = hit["alert"]
        if view is None or not view["open"]:
            continue            # not an alert, suppressed, expired or resolved: history only
        if view["alert_id"] in seen:
            continue            # one row per alert: the newest evidence is listed first
        row = {**alert, **{k: view.get(k) for k in FEED_FIELDS}, "alert_state": view["state"]}
        seen[view["alert_id"]] = row
        out.append(row)
    return out


def derived(conn, active: list[dict] | None, now: datetime) -> list[dict]:
    """The Desk checks that hold now (QUOTE_STALE / STOP_APPROACHING / TARGET_APPROACHING), as the service shows them."""
    # compact and clock-free (the monitor's version hash must not change on every poll; detail.quote_age_seconds is a
    # volatile key of monitor.version_of)
    return [{k: item.get(k) for k in DERIVED_FIELDS} for item in service.derived_view(conn, active, now)]


DERIVED_FIELDS = ("alert_id", "alert_key", "kind", "event_type", "severity", "tier", "state", "acked", "fire_no",
                  "position_id", "tradingsymbol", "title", "symbol", "detail", "pending_write")
