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
from shared.contracts.alert_types import BACKUP_DRIVE_MISSING, CAPTURE_LOSS, NEWS_SOURCE_SILENT, STRATEGY_PRODUCER

FEED_FIELDS = ("alert_id", "alert_key", "fire_no", "fired_at", "data_as_of", "data_age_s", "data_source", "expires_at",
               "acked", "reports", "severity")


def _life(view: dict) -> dict:
    """T-3549: the idea's lifecycle {state, words, since, sent_at} when it has one (desk_action.lifecycle_verification
    reads it before the feed is trimmed); nothing otherwise, so a row without one costs no bytes."""
    out = {"lifecycle": view["lifecycle"]} if view.get("lifecycle") else {}
    if view.get("news"):   # T-3611 step 5: the sent alert's news context, its small form (alert-box.js reads it)
        from ideas.alerts import news_context
        out["news"] = news_context.compact(view["news"])
    return out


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
               "kind": view["kind"], "alert_detail": view.get("detail") or {}, **_life(view)}
        seen[view["alert_id"]] = row
        out.append(row)
    out.extend(service_only(conn, now, skip=set(seen)))
    return out


# T-1270: alert kinds the service raises with no inbox row behind them, listed in the feed so the Desk shows them
# (MONITORING_FAILED: the monitor pass, subject monitor:desk; T-1335 LIQUIDITY_WORSENED: the
# liquidity watch, on the position; T-1041 ENTRY_DETECTED: a link entered; T-2126 SERVICE_DOWN: the
# watchdog's service incidents, alerts/ops_facts.py, with their compact ``service`` block; T-3190 CAPTURE_LOSS: a session's
# lost live data, producer capture_check, with its compact ``capture`` block and never a ``service`` one, so no Restart).
# Read-only; firing is unchanged.
# T-3092: an idea's notification has its row here too: its inbox card (pending or held) is a queue row, not a feed row.
# T-3612: a Strategy idea (producer strategy_ideas) has no inbox row either; its card rides in alert_detail
SERVICE_ONLY_PRODUCERS = (service.MONITOR, "LIQUIDITY_WATCH", service.LINKS, "watchdog", "capture_check", STRATEGY_PRODUCER,
                          "index_feed_check",   # T-4232: an index with no ticks since HH:MM, its CAPTURE_LOSS ``capture`` block
                          "backup_drive",   # T-3353: the external backup drive not attached, with its compact ``drive`` block
                          "news_sources")   # T-3738: an official news source silent in session, with its ``feed`` block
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
                     "alert_detail": view.get("detail") or {}, **_life(view)})
        if view.get("producer") == "watchdog":   # T-2126: what failed, restarted or not, the Restart button offer
            from ideas.alerts import ops_facts
            rows[-1]["service"] = ops_facts.feed_view(view.get("detail") or {})
        elif view["kind"] == CAPTURE_LOSS:   # T-3190: which symbols, how many minutes, repairable tonight
            from ideas.alerts import ops_facts
            rows[-1]["capture"] = ops_facts.capture_view(view.get("detail") or {})
        elif view["kind"] == BACKUP_DRIVE_MISSING:   # T-3353: which drive, since when
            from ideas.alerts import backup_drive
            rows[-1]["drive"] = backup_drive.drive_view(view.get("detail") or {})
        elif view["kind"] == NEWS_SOURCE_SILENT:   # T-3738: which official source, its last good read
            from ideas.alerts import news_sources
            rows[-1]["feed"] = news_sources.feed_view(view.get("detail") or {})
    return rows


# T-3115 (6 Nov, T-3092 put every open idea alert in the feed: 1.15 KB a row, 60 rows took /monitor over both budgets, a
# real day reaches ~184): the fields of an idea's feed row with a reader, kept once the monitor has stamped it. Readers:
# alerts-fx.js classify, desk-rows.js groupAlerts / attachAlerts, alert-box.js, personal-alert.js, trade-focus.js. No reader
# in core/web or core/ideas: alert_detail (only serviceAlertText reads it, for SERVICE_ALERT_KINDS, never an idea kind; the
# stamp reads it before this runs), alert_id, fire_no, data_as_of, data_age_s, data_source, expires_at, acked (the Desk's
# acks come from GET /alerts/acks), alert_state, status, kind, segment and position_id (always null here), title (only a
# fallback after name / tradingsymbol / symbol, which this row has). The alert keeps all of them in the service: GET
# /api/ideas/alerts and the alert history. category is only read to ask "is it your trade?", so it stays on such a row.
IDEA_ROW_KEYS = ("event_id", "event_type", "category", "event_at", "symbol", "idea_id", "tradingsymbol", "name",
                 "alert_key", "severity", "tier", "reports", "verification", "direction", "direction_exposure", "rank",
                 "order_note", "idea_cost", "card", "my_strategy", "signal_group", "news",   # T-3611: news context
                 "priority")   # owner 12 Nov 2026: {label, evidence} of a setup on the paper priority list (alerts-fx classify)   # T-3144: the setup's name, a short string; its group of one stock and side
OWN_TRADE_CATEGORIES = ("PERSONAL_TRADE", "TRADE")


def _is_idea_row(row: dict) -> bool:
    return row.get("status") == "ALERT_ONLY" and row.get("kind") in SERVICE_ONLY_KINDS


def _idea_row(row: dict) -> dict:
    """The row with its readers' fields; a value a reader takes from another field in the same way leaves out too:
    reports of 1 (groupAlerts counts 1), a name equal to the symbol (a.name || a.tradingsymbol), a severity equal to
    the tier. fired_at is event_at on this row (service_only; classify reads event_at without it)."""
    out = {k: row[k] for k in IDEA_ROW_KEYS if row.get(k) is not None}
    if (out.get("reports") or 0) <= 1:
        out.pop("reports", None)
    if out.get("category") not in OWN_TRADE_CATEGORIES:
        out.pop("category", None)
    if out.get("name") == out.get("tradingsymbol"):
        out.pop("name", None)
    if out.get("severity") == out.get("tier"):
        out.pop("severity", None)
    if isinstance(out.get("verification"), dict):   # its text already states its lines (desk_action._with_lines)
        # the lifecycle stage is in its text too ("Setting up, not ready yet", "No longer takeable since ...")
        out["verification"] = {k: v for k, v in out["verification"].items() if k not in ("lines", "lifecycle")}
    return out


def trim_idea_rows(alerts: list[dict]) -> list[dict]:
    """T-3115: the stamped feed with each idea row cut to IDEA_ROW_KEYS; every other row is unchanged."""
    return [_idea_row(a) if _is_idea_row(a) else a for a in alerts]


def derived(conn, active: list[dict] | None, now: datetime) -> list[dict]:
    """The Desk checks that hold now (QUOTE_STALE / STOP_APPROACHING / TARGET_APPROACHING), as the service shows them."""
    # compact and clock-free (the monitor's version hash must not change on every poll; detail.quote_age_seconds is a
    # volatile key of monitor_cards.version_of)
    return [{k: item.get(k) for k in DERIVED_FIELDS} for item in service.derived_view(conn, active, now)]


DERIVED_FIELDS = ("alert_id", "alert_key", "kind", "event_type", "severity", "tier", "state", "acked", "fire_no",
                  "position_id", "tradingsymbol", "title", "symbol", "detail", "pending_write")
