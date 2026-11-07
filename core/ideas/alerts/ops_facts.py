"""T-2126 (owner 28 Oct: "service down = a critical alert"): the watchdog's service incidents as facts of the ONE alert
service.

The host watchdog (deploy/docker/watchdog.py service_incidents) publishes one incident per service problem in
``<MARKETMIND_STATE_DIR>/service-alerts.json`` (the read-only watchdog folder decisions already mounts for restarts.json):
a container unhealthy, down, restarted, whose restart failed or whose restart budget is used, and the collector's price
stream down or silent in session. On every monitor worker pass this producer reports each incident as ONE CRITICAL
``SERVICE_DOWN`` fact (producer ``watchdog``; subject = the incident, so one problem is one alert and a later problem is
a new one, quiet-until-new included), moves the open alert's title with the incident's stage ("Trades service down -
restarted 18:02" -> "... restart failed: tap Restart"; a stage that needs the user again alerts once more), and resolves
it when the watchdog no longer lists the incident (the service is healthy again). A watchdog file that is missing,
malformed or older than WATCHDOG_STALE_SECONDS changes nothing: no alert is raised or resolved on data that old.

The alert carries what failed, whether it was restarted and whether the owner's Restart button (T-1519 request path) is
offered: never for a capture service (the collector) inside the change freeze, never for a stream incident. Nothing
here restarts anything, and nothing here touches an order.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from pathlib import Path

from ideas.alerts import service
from ideas.alerts.model import NOTIFYING, REFRESH, RESOLVE, Fact, parse_time
from ideas.clock import ist_hhmm
from ideas.service_restart import WATCHDOG_STALE_SECONDS

_log = logging.getLogger(__name__)
WATCHDOG = "watchdog"
SERVICE_DOWN = "SERVICE_DOWN"
CATEGORY = "SERVICE"
ALERTS_FILE = "service-alerts.json"
SCHEMA = "mm.service_alerts.v1"
NEEDS_YOU = ("restart_failed", "budget_exhausted")   # stages that ask the user to act: they alert again
LABELS = {"web": "Web app", "broker": "Broker", "ideas": "Ideas", "trades": "Trades",
          "market-data": "Market data", "collector": "Live price collector", "jobs": "Jobs and recorder", "ai": "AI"}
# what the app shell's alert box reads (feed.service_only -> /monitor view=alerts `service`)
VIEW_KEYS = ("service", "label", "stage", "kind", "restarted", "restarted_at", "restarted_by", "since", "capture",
             "restart_offer", "what")


def _hm(raw) -> str:
    return ist_hhmm(parse_time(raw)) or ""


def title_of(inc: dict) -> str:
    """The alert's one line in plain words: what is down, whether it was restarted, what to do."""
    label = LABELS.get(str(inc.get("service")), str(inc.get("service") or "A"))
    stage, offer = inc.get("stage"), bool(inc.get("restart_offer"))
    act = "tap Restart" if offer else "restart it by hand after the session" if inc.get("capture") else "see its log"
    if stage == "stream_down":
        return "Live price stream down in session: ticks are not arriving"
    if stage == "unhealthy":
        return f"{label} service not healthy: the watchdog restarts it if it stays so"
    if stage == "restarted":
        by = " by Docker" if inc.get("restarted_by") == "docker" else ""
        return f"{label} service down - restarted{by} {_hm(inc.get('restarted_at'))}".rstrip()
    if stage == "restart_failed":
        return f"{label} service down - restart failed: {act}"
    if stage == "budget_exhausted":
        return f"{label} service still down after the watchdog's restarts: {act}"
    return f"{label} service down: {act}"


def detail_of(inc: dict) -> dict:
    return {"service": inc.get("service"), "label": LABELS.get(str(inc.get("service")), inc.get("service")),
            "stage": inc.get("stage"), "kind": inc.get("kind"), "restarted": bool(inc.get("restarted")),
            "restarted_at": inc.get("restarted_at"), "restarted_by": inc.get("restarted_by"), "since": inc.get("since"),
            "capture": bool(inc.get("capture")), "restart_offer": bool(inc.get("restart_offer")),
            "what": str(inc.get("reason") or "")[:300], "incident": inc.get("id")}


def subject_of(inc: dict) -> str:
    key = f"{inc.get('service')}:stream" if inc.get("kind") == "stream" else str(inc.get("service"))
    return f"service:{key}#{inc.get('id')}"


def fact_of(inc: dict, now: datetime) -> Fact:
    return Fact(kind=SERVICE_DOWN, subject=subject_of(inc), severity="critical", producer=WATCHDOG,
                producer_ref=f"{WATCHDOG}:{inc.get('id')}:{inc.get('stage')}", at=now, category=CATEGORY,
                title=title_of(inc), detail=detail_of(inc), data_as_of=parse_time(inc.get("updated_at")),
                data_source="watchdog")


def fresh_body(body, now: datetime) -> tuple[dict | None, str]:
    """(the watchdog body, '') when it can be trusted now, else (None, why)."""
    if not isinstance(body, dict) or body.get("schema") != SCHEMA or not isinstance(body.get("incidents"), list):
        return None, "no service-alerts.json from the watchdog"
    checked = parse_time(body.get("checked_at"))
    if checked is None or (now - checked).total_seconds() > WATCHDOG_STALE_SECONDS:
        return None, "the watchdog has not reported recently"
    return body, ""


def report_ops_in(conn, body, now: datetime, bus=None) -> dict:
    """Report the watchdog's incidents to the alert service inside the caller's transaction. Returns counts."""
    body, why = fresh_body(body, now)
    if body is None:
        return {"skipped": why}
    open_rows = {r["subject"]: r for r in service.read(conn, open_only=True, now=now, limit=5000)
                 if r.get("producer") == WATCHDOG}
    out = {"fired": 0, "restaged": 0, "resolved": 0}
    current = set()
    for inc in body["incidents"]:
        if not isinstance(inc, dict) or not inc.get("id") or not inc.get("service"):
            continue
        fact = fact_of(inc, now)
        current.add(fact.subject)
        res = service.report_in(conn, fact, now, bus)
        if res["decision"] in NOTIFYING:
            out["fired"] += 1
        elif res["decision"] == REFRESH:   # the same incident at a new stage
            before = (open_rows.get(fact.subject) or {}).get("detail") or {}
            again = fact.detail["stage"] in NEEDS_YOU and before.get("stage") not in NEEDS_YOU
            if service.restage(conn, res["alert_id"], fact.title, fact.detail, now, renotify=again, bus=bus):
                out["restaged"] += 1
    for subject, row in open_rows.items():   # gone from the watchdog's list: the service is healthy again
        if subject in current:
            continue
        cleared = Fact(kind=SERVICE_DOWN, subject=subject, severity="critical", producer=WATCHDOG, producer_ref="",
                       at=parse_time(row.get("first_fired_at")) or now, status="cleared")
        if service.report_in(conn, cleared, now, bus)["decision"] == RESOLVE:
            out["resolved"] += 1
    return out


# T-3186: a day's real capture loss (data_quality.reconcile_day, reconcile/capture-<session>.json) as one critical alert. It
# says what was lost; nothing restarts (restart_offer False: a lost minute is not brought back by a restart, and the collector
# is never restarted automatically). It stays until a newer session's check replaces it.
CAPTURE_CHECK = "capture_check"
CAPTURE_LOSS = "LOSS"


def read_capture(data_dir: Path | None) -> dict | None:
    """The newest session's capture check, or None."""
    return read_newest_report(data_dir, "capture-")


def read_newest_report(data_dir: Path | None, prefix: str) -> dict | None:
    """The newest session's ``reconcile/<prefix><session>.json``, or None."""
    if data_dir is None:
        return None
    try:
        newest = max((data_dir / "reconcile").glob(f"{prefix}*.json"), default=None)
        body = json.loads(newest.read_text(encoding="utf-8")) if newest else None
        return body if isinstance(body, dict) else None
    except (OSError, ValueError):
        return None


def report_capture_in(conn, body: dict | None, now: datetime, bus=None) -> dict:
    """One alert per session with a real loss; an older session's alert resolves once a newer check exists."""
    out = {"fired": 0, "resolved": 0}
    if not body or not body.get("session"):
        return out
    subject = f"capture:{body['session']}"
    # owner 7 Nov: filled from Kite history (backtest.tools.capture_recover) ends it; what cannot be recovered stays an alert
    loss = body.get("verdict") == CAPTURE_LOSS and (body.get("recovery") or {}).get("state") != "RECOVERED"
    if loss:
        detail = {"service": "collector", "label": LABELS["collector"], "stage": "capture_loss", "kind": "capture",
                  "restarted": False, "restart_offer": False, "capture": True, "what": str(body.get("plain") or "")[:300],
                  "session": body["session"]}
        fact = Fact(kind=SERVICE_DOWN, subject=subject, severity="critical", producer=CAPTURE_CHECK,
                    producer_ref=f"{CAPTURE_CHECK}:{body['session']}", at=now, category=CATEGORY,
                    title=str(body.get("plain") or "Data lost")[:200], detail=detail, data_source=CAPTURE_CHECK)
        if service.report_in(conn, fact, now, bus)["decision"] in NOTIFYING:
            out["fired"] += 1
    for row in service.read(conn, open_only=True, now=now, limit=5000):
        if row.get("producer") == CAPTURE_CHECK and row["subject"] != (subject if loss else None):
            cleared = Fact(kind=SERVICE_DOWN, subject=row["subject"], severity="critical", producer=CAPTURE_CHECK,
                           producer_ref="", at=parse_time(row.get("first_fired_at")) or now, status="cleared")
            if service.report_in(conn, cleared, now, bus)["decision"] == RESOLVE:
                out["resolved"] += 1
    return out


def read_body(state_dir: Path | None) -> dict | None:
    if state_dir is None:
        return None
    try:
        with open(state_dir / ALERTS_FILE, "rb") as handle:
            body = json.loads(handle.read(262144).decode("utf-8"))
        return body if isinstance(body, dict) else None
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def report_from_watchdog(store, now: datetime, state_dir: Path | None = None) -> dict:
    """The monitor worker pass's call (ideas/monitor._monitor_prepare, writes only). Never raises into the pass."""
    if state_dir is None:
        raw = os.getenv("MARKETMIND_STATE_DIR", "").strip()
        state_dir = Path(raw) if raw else None
    try:
        body = read_body(state_dir)
        with store.connect() as conn:
            if not service.has_tables(conn):
                return {"skipped": "no alert tables"}
            out = report_ops_in(conn, body, now, getattr(store, "change_bus", None))
            raw = os.getenv("MIA_BACKTEST_DATA_DIR", "").strip()
            out["capture"] = report_capture_in(conn, read_capture(Path(raw) if raw else None), now,
                                               getattr(store, "change_bus", None))
        if out.get("fired") or out.get("resolved"):
            _log.info("service_alerts fired=%s restaged=%s resolved=%s", out["fired"], out["restaged"], out["resolved"])
        return out
    except Exception:  # noqa: BLE001 - retried on the next pass; the watchdog keeps the incident until it is healthy
        _log.warning("service_alert_report_failed", exc_info=True)
        return {"skipped": "report failed"}


def feed_view(detail: dict) -> dict:
    """The compact ``service`` block of a feed row (the alert box's Restart button and wording)."""
    return {k: detail.get(k) for k in VIEW_KEYS}
