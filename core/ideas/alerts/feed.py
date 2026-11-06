"""T-911: the monitor's alerts feed read through the one alert service (additive fields; the old fields stay).

Each feed row is an inbox row (a producer's evidence). ``annotate`` adds the alert the service made of it and keeps ONE
row per alert (the newest evidence, with ``reports`` = how many reports it folded):

* ``alert_id`` / ``alert_key`` (the id every reader keys on: desk groups, alerts-fx effects, the app shell, acks),
  ``alert_state``, ``fire_no``, ``fired_at``, ``data_as_of`` / ``data_age_s`` / ``data_source``, ``expires_at``,
  ``acked`` (the current firing), ``reports``.
* A row whose alert expired, resolved or was suppressed is history: it leaves the feed (still in the inbox, the alert
  history and GET /api/ideas/alerts?day=).
* A row the service never saw (stored before T-911 and older than the backfill) is kept as it was, without an id.
"""
from __future__ import annotations

from datetime import datetime

from ideas.alerts import service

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
        row = {**alert, **{k: view.get(k) for k in FEED_FIELDS}, "alert_state": view["state"],
               "kind": view["kind"], "alert_detail": view.get("detail") or {}}
        seen[view["alert_id"]] = row
        out.append(row)
    out.extend(service_only(conn, now, skip=set(seen)))
    return out


# T-1270: alert kinds the service raises with no inbox row behind them, listed in the feed so the Desk shows them
# (MONITORING_FAILED: the monitor pass, subject monitor:desk; T-1335 LIQUIDITY_WORSENED / LIQUIDITY_IMPROVED: the
# liquidity watch, on the position or the idea card; T-1041 ENTRY_DETECTED: a link entered; T-2126 SERVICE_DOWN: the
# watchdog's service incidents, alerts/ops_facts.py, with their compact ``service`` block). Read-only; firing is unchanged.
# T-3092: an idea's notification has its row here too: its inbox card (pending or held) is a queue row, not a feed row.
SERVICE_ONLY_PRODUCERS = (service.MONITOR, "LIQUIDITY_WATCH", service.LINKS, "watchdog")
SERVICE_ONLY_KINDS = (service.READY_TO_TAKE, *service.ENTRY_KINDS)
SERVICE_ONLY_READ = 500   # T-3092: every open alert of a busy day, not capped to hide ideas (the service's own bound)


def service_only(conn, now: datetime, skip: set[str] | None = None) -> list[dict]:
    rows = []
    for view in service.read(conn, open_only=True, now=now, limit=SERVICE_ONLY_READ):
        idea_row = view["kind"] in SERVICE_ONLY_KINDS and not view.get("test")
        if not (idea_row or view.get("producer") in SERVICE_ONLY_PRODUCERS) or view["alert_id"] in (skip or set()):
            continue
        rows.append({"event_id": view["event_id"] or view["alert_id"], "category": view.get("category") or view["producer"],
                     "status": "ALERT_ONLY", "event_at": view.get("fired_at"), "title": view.get("title"),
                     "symbol": view.get("symbol"), "segment": None, "event_type": view["kind"],
                     "position_id": view.get("position_id"), "idea_id": view.get("idea_id"),
                     "tradingsymbol": view.get("tradingsymbol"), "name": (view.get("detail") or {}).get("label"),
                     **{k: view.get(k) for k in FEED_FIELDS}, "alert_state": view["state"], "kind": view["kind"],
                     "alert_detail": view.get("detail") or {}})
        if view.get("producer") == "watchdog":   # T-2126: what failed, restarted or not, the Restart button offer
            from ideas.alerts import ops_facts
            rows[-1]["service"] = ops_facts.feed_view(view.get("detail") or {})
    return rows


def derived(conn, active: list[dict] | None, now: datetime) -> list[dict]:
    """The Desk checks that hold now (QUOTE_STALE / STOP_APPROACHING / TARGET_APPROACHING), as the service shows them."""
    # compact and clock-free (the monitor's version hash must not change on every poll; detail.quote_age_seconds is a
    # volatile key of monitor.version_of)
    return [{k: item.get(k) for k in DERIVED_FIELDS} for item in service.derived_view(conn, active, now)]


DERIVED_FIELDS = ("alert_id", "alert_key", "kind", "event_type", "severity", "tier", "state", "acked", "fire_no",
                  "position_id", "tradingsymbol", "title", "symbol", "detail", "pending_write")
