"""T-229 (R-074) monitoring focus: approval-queue lapse, idea <-> position links and the /monitor read model.

Design: docs/designs/T-229-monitoring-focus.md (Batch 1). Every timing comes from config/ideas.yaml `monitoring:`.
Decision support only: lapsing a pending item, linking a position the user opened themselves, or skipping an approved
idea is bookkeeping. Nothing here places, modifies or cancels an order, approves anything, or calls Kite (contract
validity reads the cached instrument list only). Fail closed: an invalid config refuses the read and the approval;
an unreachable Tracker gives ``active: None`` with a reason, never an empty list that looks like "no positions".
"""
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import hashlib
import json
import logging
import sqlite3
import threading
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Awaitable, Callable

from ideas import alert_budget, pnl_contract, stage_timing
from ideas.ideas import early_exit
from shared.contracts.ideas_params import quote_stale_seconds
from ideas.ideas import trade_evidence_log
from ideas.ideas.trade_attribution import evidence_state, execution_comparison, link_association
from ideas.contract_validity import NOT_LIVE, UNVERIFIED, contract_check
from shared.session import IST
from ideas.inbox import ALERT_ONLY, HELD_BACKTEST, LAPSED, lifecycle_note
from ideas import clock as clk
from ideas.read_flights import ReadFlights
from ideas.ideas.display_errors import mark_display_error

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
PENDING = "PENDING_APPROVAL"
ACTIVATION_EVENTS = {"ACTIVATED", "NEW_IDEA"}
# T-262: the bookkeeping writers (lapse sweep, link lapse, auto-link, link close) run in worker threads now (the /monitor
# read, the early-exit worker and the 30 s lapse sweeper). One process-wide lock keeps them from interleaving, as they
# never did while they all ran on the single event-loop thread (transition_link reads then writes without a state guard).
_WRITES = threading.RLock()


class MonitoringConfigError(ValueError):
    """config/ideas.yaml `monitoring:` is missing or invalid: lapse, links and /monitor refuse to guess."""


def clock() -> datetime:
    """Current time (UTC). Tests replace it; production never does."""
    return clk.now()


# ── config ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _hhmm(value: Any, name: str) -> time:
    try:
        return time.fromisoformat(str(value))
    except ValueError as exc:
        raise MonitoringConfigError(f"monitoring {name} must be HH:MM, got {value!r}") from exc


def _schedule_time(value: Any, name: str, day: date, schedule=None) -> time:
    """T-873: a config time that is either 'HH:MM' (a labelled policy literal) or a session-schedule anchor such as
    'FO.close' (config/session_schedule.yaml, sourced NSE circulars), resolved for ``day``'s era."""
    import shared.session
    try:
        resolved = shared.session.resolve_time(value, day, schedule)
    except Exception as exc:  # noqa: BLE001 - a bad value is a config error, never a silent default
        raise MonitoringConfigError(f"monitoring {name} must be HH:MM or a schedule anchor, got {value!r}") from exc
    if resolved is None:
        raise MonitoringConfigError(f"monitoring {name}: the session schedule has no {value!r} for {day.isoformat()}")
    return resolved


def close_on(cfg: dict, day: date) -> time:
    """T-873: the session close used by the lapse rules on ``day`` (the anchor resolved in that day's era)."""
    spec = cfg.get("session_close_spec")
    if spec is None:
        return cfg["session_close"]
    try:   # T-927: the schedule load_monitoring read (once per config), not a file read per queue row
        return _schedule_time(spec, "approval_lapse.session_close", day, cfg.get("schedule"))
    except MonitoringConfigError:
        return cfg["session_close"]


def load_monitoring(params: dict | None = None) -> dict:
    """The validated `monitoring:` block plus the option idea cut-off (approval_lapse.idea_expiry). Raises MonitoringConfigError."""
    if params is None:
        from shared.contracts.ideas_params import load_params
        try:
            params = load_params()
        except Exception as exc:  # noqa: BLE001 - T-1890: unreadable config fails closed with its reason
            raise MonitoringConfigError(f"config/ideas.yaml unreadable: {type(exc).__name__}: {exc}") from exc
    block = params.get("monitoring")
    if not isinstance(block, dict):
        raise MonitoringConfigError("config/ideas.yaml has no monitoring: block")
    import shared.session
    schedule = shared.session.load()
    try:
        lapse, link = dict(block["approval_lapse"]), dict(block["link"])
        cfg = {
            "lapse": lapse, "link": link,
            "session_close": _schedule_time(lapse["session_close"], "approval_lapse.session_close",
                                            clk.now(IST).date(), schedule),
            "session_close_spec": lapse["session_close"],   # T-873: resolved per day by close_on
            "schedule": schedule,   # T-927: the session schedule close_on resolves with (one read per config load)
            "idea_expiry": _schedule_time(lapse["idea_expiry"], "approval_lapse.idea_expiry",
                                          clk.now(IST).date(), schedule),   # T-2500: a schedule anchor, per day below
            "idea_expiry_spec": lapse["idea_expiry"],
            "after_activation": timedelta(minutes=float(lapse["after_activation_minutes"])),
            "stock_sessions": int(lapse["stock_idea_sessions"]),
            "entry_events": set(lapse["entry_events"]), "actionable": set(lapse["actionable_statuses"]),
            "queue_categories": tuple(lapse["categories"]),
            "link_categories": set(link["categories"]), "link_entry_events": set(link["entry_events"]),
            "auto_link": bool(link["auto_link"]),
            "link_window": timedelta(minutes=float(link["window_before_approval_minutes"])),
            "close_kind_grace": timedelta(minutes=float(link["close_kind_grace_minutes"])),
            "closed_linger_seconds": float(block["closed_linger_seconds"]),
            "alerts_feed_size": int(block["alerts_feed_size"]),
            "quote_stale_seconds": float(quote_stale_seconds(params)),   # T-2520: the one reader (ValueError below)
            "poll_seconds": float(block["poll_seconds"]), "sweep_seconds": float(block["sweep_seconds"]),
            "tracker_timeout_seconds": float(block["tracker_timeout_seconds"]),
        }
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, MonitoringConfigError):
            raise
        raise MonitoringConfigError(f"monitoring config incomplete or invalid: {exc}") from exc
    for key in ("option_idea", "index_plan", "watchlist", "other_events"):
        rule = lapse.get(key)
        if rule not in ("idea_expiry", "session_close"):
            _hhmm(rule, f"approval_lapse.{key}")
    if link.get("waiting_lapse") != "idea_invalidation_or_session_close":
        raise MonitoringConfigError("monitoring.link.waiting_lapse supports idea_invalidation_or_session_close only")
    if cfg["stock_sessions"] < 1 or cfg["sweep_seconds"] <= 0 or cfg["poll_seconds"] <= 0 \
            or cfg["closed_linger_seconds"] < 0 or cfg["alerts_feed_size"] < 1:
        raise MonitoringConfigError("monitoring values out of range")
    return cfg


def public_config(cfg: dict) -> dict:
    return {"poll_seconds": cfg["poll_seconds"], "closed_linger_seconds": cfg["closed_linger_seconds"],
            "quote_stale_seconds": cfg["quote_stale_seconds"], "alerts_feed_size": cfg["alerts_feed_size"]}


# ── time helpers ────────────────────────────────────────────────────────────────────────────────────────────────────

def _parse(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=IST)


def _at(day: date, clock_time: time) -> datetime:
    return datetime.combine(day, clock_time, IST)


def _rule_time(rule: str, cfg: dict, day: date | None = None) -> time:
    if rule == "idea_expiry":
        if day is None or cfg.get("idea_expiry_spec") is None:
            return cfg["idea_expiry"]
        try:   # T-2500: resolved in the day's era like the session close; the schedule load_monitoring read
            return _schedule_time(cfg["idea_expiry_spec"], "approval_lapse.idea_expiry", day, cfg.get("schedule"))
        except MonitoringConfigError:
            return cfg["idea_expiry"]
    if rule == "session_close":
        return close_on(cfg, day) if day is not None else cfg["session_close"]
    return time.fromisoformat(rule)


_HOLIDAYS: set[str] | None = None


def _trading_day(day: date) -> bool:
    global _HOLIDAYS
    if _HOLIDAYS is None:
        from ideas.session import MarketSessionEngine
        _HOLIDAYS = MarketSessionEngine().schedule.closed_days()   # T-1641: the reader's closed days, pending included
    import shared.session
    return shared.session.may_be_session(day, _HOLIDAYS)   # T-1613: the one counting rule (special sessions count)


def stock_cutoff(event_at: datetime, cfg: dict) -> datetime:
    """Close of the Nth session a stock idea can be acted on: the event's own session counts when the event came
    before that session's close on a trading day, otherwise the next trading day is the first."""
    local = event_at.astimezone(IST)
    day = local.date()
    if not (_trading_day(day) and local.time() < close_on(cfg, day)):
        day += timedelta(days=1)
    counted = 0
    for _ in range(40):   # bounded: never loops on a missing calendar
        if _trading_day(day):
            counted += 1
            if counted == cfg["stock_sessions"]:
                return _at(day, close_on(cfg, day))
        day += timedelta(days=1)
    return _at(day, close_on(cfg, day))


# ── lapse rules (§2.6) ──────────────────────────────────────────────────────────────────────────────────────────────

def _event_time(item: dict) -> datetime | None:
    return _parse(item.get("event_at")) or _parse(item.get("received_at"))


def _detected(bar: datetime, seen: Any) -> datetime:
    """User decision 9 Oct 2026: the approval window after ACTIVATED / NEW_IDEA counts from DETECTION (when core saw
    the event / it reached the inbox), not from the bar time, so a late detection never shortens the user's window.
    The later of the two on the same IST day; a detection on a later day (backfill / replay) keeps the bar time."""
    stamp = _parse(seen)
    if stamp is not None and stamp > bar and stamp.astimezone(IST).date() == bar.astimezone(IST).date():
        return stamp
    return bar


def cutoff_for(item: dict, idea: dict | None, cfg: dict, sent: bool = False) -> tuple[datetime | None, str]:
    """(when this pending item stops being actionable, the reason it lapses then). T-3687 (owner 16 Nov 2026): ``sent``
    (its alert went out to the owner, ``sent_ideas``): the approval age window no longer applies; it ends at its own
    exit (the idea ends, its contract stops trading) or at the end of the session."""
    at = _event_time(item)
    if at is None:
        return None, "no event time"
    category = item.get("category")
    payload = item.get("payload") or {}
    event_type = payload.get("event_type")
    lapse = cfg["lapse"]
    if category == "STOCK_IDEA":
        return stock_cutoff(at, cfg), f"end of session ({cfg['stock_sessions']} session(s) after the idea)"
    day = at.astimezone(IST).date()
    if category == "INDEX_PLAN":
        try:
            day = date.fromisoformat(str(payload.get("session") or day.isoformat()))
        except ValueError:
            pass
        return _at(day, _rule_time(lapse["index_plan"], cfg, day)), "end of session"
    if category == "WATCHLIST":
        return _at(day, _rule_time(lapse["watchlist"], cfg, day)), "end of session"
    close = _at(day, close_on(cfg, day))
    if category == "OPTION_IDEA":
        if event_type in ACTIVATION_EVENTS:
            if sent:
                return close, "end of session"
            seen = _detected(at, item.get("received_at"))
            aged = seen + cfg["after_activation"]
            minutes = int(cfg["after_activation"].total_seconds() // 60)
            name = event_type.lower().replace('_', ' ')
            why = (f"age ({minutes} min after {name})" if seen == at else
                   f"age ({minutes} min after the {name} alert reached the inbox at {seen.astimezone(IST):%H:%M} IST)")
            return (aged, why) if aged < close else (close, "end of session")
        if event_type in ("IDEA", "APPROACHING"):
            rule = lapse["option_idea"]
            cutoff = _at(day, _rule_time(rule, cfg, day))
            reason = (f"idea expired (entry did not trade by {cutoff:%H:%M} IST)" if rule == "idea_expiry"
                      else "end of session")
            activated = next((_detected(_parse(e.get("at")), e.get("detected_at")) for e in (idea or {}).get("events") or []
                              if e.get("type") in ACTIVATION_EVENTS and _parse(e.get("at"))), None)
            if not sent and activated is not None and activated + cfg["after_activation"] < cutoff:
                minutes = int(cfg["after_activation"].total_seconds() // 60)
                return activated + cfg["after_activation"], f"age ({minutes} min after activation)"
            return min(cutoff, close), reason
        return _at(day, _rule_time(lapse["other_events"], cfg, day)), "end of session"
    return close, "end of session"


def lapse_reason(item: dict, idea: dict | None, now: datetime, cfg: dict, contract: dict | None = None,
                 sent: bool = False) -> str | None:
    """Why a PENDING item has lapsed at ``now``, or None while it is still actionable. ``contract`` is the
    contract_check result for the item's contract (None = not checked)."""
    if item.get("status") != PENDING:
        return None
    return window_reason(item, idea, now, cfg, contract, sent)


def window_reason(item: dict, idea: dict | None, now: datetime, cfg: dict, contract: dict | None = None,
                  sent: bool = False) -> str | None:
    """The approval window rule of a queue item whatever its status: why its window has passed at ``now``, or None while
    it is inside it. ``lapse_reason`` applies it to PENDING rows (and the sweep stores the lapse); T-1731 applies it to
    HELD_BACKTEST rows at read / approve time only (``held_window_passed``), so a held card keeps its status."""
    if item.get("category") not in cfg["queue_categories"]:
        return None
    event_type = (item.get("payload") or {}).get("event_type")
    entry_like = item.get("category") == "WATCHLIST" or event_type in cfg["entry_events"]
    if idea is not None and entry_like and idea.get("status") not in cfg["actionable"]:
        status = idea.get("status")
        last = next((e["type"] for e in reversed(idea.get("events") or [])), None)
        if status == "EXPIRED":
            return "idea expired"
        return f"idea no longer valid ({last or status})"
    if contract is not None and contract["state"] in NOT_LIVE:
        return f"contract {contract['state']} ({contract['reason']})"
    cutoff, reason = cutoff_for(item, idea, cfg, sent)
    if cutoff is not None and now >= cutoff:
        return reason
    return None


def sent_ideas(store, today: date) -> set[str]:
    """T-3687: the ideas of ``today``'s session whose alert was SENT to the owner and has not ended (lifecycle state in
    SENT, ideas/alerts/lifecycle.py): their queue rows keep their window to their own exit or the end of the session.
    An unreadable store gives none (the approval window applies as before) and says so in the log."""
    from ideas.alerts import lifecycle, service as alert_service
    try:
        with store.connect() as conn:
            found = alert_service.tracks(conn, today.isoformat())
    except Exception:  # noqa: BLE001 - the 30-min approval window still applies; logged, never silent
        _log.warning("sent_ideas_unreadable", exc_info=True)
        return set()
    return {i for i, t in found.items() if t.get("sent_at") and t.get("state") in lifecycle.SENT}


def _sent(item: dict, sent: set[str]) -> bool:
    return str((item.get("payload") or {}).get("idea_id") or "") in sent


def _item_contract(item: dict, rows, today: date) -> dict | None:
    """Contract check for an inbox item: only today's items are judged against today's cached list."""
    contract = (item.get("payload") or {}).get("contract")
    if not isinstance(contract, dict) or not contract.get("tradingsymbol"):
        return None
    at = _event_time(item)
    if at is None or at.astimezone(IST).date() != today:
        rows = None
    check = contract_check(contract, rows, today)
    return check if check and check["state"] != UNVERIFIED else None   # unverified never lapses an item by itself


def sweep(store, now: datetime | None = None, catalogue_rows=None, cfg: dict | None = None,
          before: date | None = None, by: str = "lapse sweep", prefix: str = "") -> list[tuple[str, str]]:
    """Lapse every pending queue item whose window has passed (live store only; replay rows are history).
    Idempotent: decided rows are never touched. ``before`` limits the sweep to items of earlier IST days."""
    if getattr(store, "mode", "LIVE") != "LIVE":
        return []
    cfg = cfg or load_monitoring()
    now = now or clock()
    today = now.astimezone(IST).date()
    with _WRITES:
        return _sweep(store, now, today, catalogue_rows, cfg, before, by, prefix)


def _sweep(store, now: datetime, today: date, catalogue_rows, cfg: dict, before: date | None, by: str,
           prefix: str) -> list[tuple[str, str]]:
    items = store.inbox.select(statuses=[PENDING], categories=cfg["queue_categories"], limit=100000)
    if before is not None:
        items = [i for i in items if (_event_time(i) or now).astimezone(IST).date() < before]
    if not items:
        return []
    ideas = store.ideas_by_id((i.get("payload") or {}).get("idea_id") for i in items)
    # T-793 RECURRING root cause (16 Oct dumps 10:47 / 12:13): the contract check below WRITES (contract_validity memory ->
    # IdeaStore.remember_valid_contract, a NEW connection each call). Done inside the write transaction that lapsed an
    # earlier item, that second connection waited on its own thread's lock for the 30 s busy timeout, per contract, and
    # every other writer of the Orchestrator queued behind it ('database is locked', /health unanswered). Decide every
    # lapse first, with no transaction open; then apply them in one short transaction.
    due: list[tuple[str, str, bool]] = []
    sent = sent_ideas(store, today)
    for item in items:
        idea = ideas.get((item.get("payload") or {}).get("idea_id"))
        reason = lapse_reason(item, idea, now, cfg, _item_contract(item, catalogue_rows, today), _sent(item, sent))
        if reason:
            due.append((item["event_id"], reason, queue_kind(item, cfg) == "lifecycle"))
    lapsed: list[tuple[str, str]] = []
    if not due:
        return []
    with store.connect() as conn:
        for event_id, reason, lifecycle in due:   # T-3111: a target or trail row is an update, never a lapsed decision
            ended = store.inbox.close_notice if lifecycle else store.inbox.lapse
            if ended(event_id, f"{prefix}{reason}", by=by, conn=conn):
                lapsed.append((event_id, reason))
    if lapsed:
        _log.info("inbox_lapsed count=%d by=%s", len(lapsed), by)
    return lapsed


def project_lapses(store, items: list[dict], now: datetime | None = None, catalogue_rows=None,
                   cfg: dict | None = None) -> list[tuple[str, str]]:
    """T-442: the lapse sweep's verdict at read time, written nowhere. Every PENDING queue item in ``items`` whose window
    has passed is changed IN PLACE to exactly what the sweep would store (status LAPSED, decided_at, decision_note
    'lapsed: <reason>', one history entry), so a GET never shows an expired item as
    approvable while the database keeps it until the background sweep (monitoring.sweep_seconds) records the lapse.
    Same rule as ``sweep`` (lapse_reason); live store only. Returns [(event_id, reason)] of the projected rows."""
    if getattr(store, "mode", "LIVE") != "LIVE":
        return []
    candidates = [i for i in items if i.get("status") == PENDING]
    if not candidates:
        return []
    cfg = cfg or load_monitoring()
    now = now or clock()
    today = now.astimezone(IST).date()
    ideas = store.ideas_by_id((i.get("payload") or {}).get("idea_id") for i in candidates)
    out: list[tuple[str, str]] = []
    at = _iso(now)
    sent = sent_ideas(store, today)
    for item in candidates:
        reason = lapse_reason(item, ideas.get((item.get("payload") or {}).get("idea_id")), now, cfg,
                              _item_contract(item, catalogue_rows, today), _sent(item, sent))
        if not reason:
            continue
        lifecycle = queue_kind(item, cfg) == "lifecycle"   # T-3111: Inbox.close_notice's status and note
        status = ALERT_ONLY if lifecycle else LAPSED
        note = (lifecycle_note(reason) if lifecycle else reason if reason.startswith("lapsed: ")
                else f"lapsed: {reason}")[:500]   # Inbox.lapse's note
        item["history"] = [*(item.get("history") or []),
                           {"at": at, "from": PENDING, "to": status, "note": note, "by": "lapse sweep (due, not yet stored)"}]
        item.update(status=status, decided_at=at, decision_note=note)
        out.append((item["event_id"], reason))
    return out


def held_window_passed(store, items: list[dict], now: datetime | None = None, catalogue_rows=None,
                       cfg: dict | None = None) -> dict[str, str]:
    """T-1731 (lead decision, option C of docs/designs/T-1722-held-card-lapse.md): a HELD_BACKTEST card is a pending
    card without the sound, so it is approvable (with a written reason) only inside the pending card's window. Returns
    {event_id: plain reason} for every held row in ``items`` whose window has passed at ``now``. Read-only: the row
    keeps HELD_BACKTEST (the held paper track, day review and alert facts read that status). Live store only.
    Raises MonitoringConfigError when the rules cannot be read (the caller refuses: fail closed)."""
    if getattr(store, "mode", "LIVE") != "LIVE":
        return {}
    held = [i for i in items if i.get("status") == HELD_BACKTEST]
    if not held:
        return {}
    cfg = cfg or load_monitoring()
    now = now or clock()
    today = now.astimezone(IST).date()
    ideas = store.ideas_by_id((i.get("payload") or {}).get("idea_id") for i in held)
    out: dict[str, str] = {}
    sent = sent_ideas(store, today)
    for item in held:
        reason = window_reason(item, ideas.get((item.get("payload") or {}).get("idea_id")), now, cfg,
                               _item_contract(item, catalogue_rows, today), _sent(item, sent))
        if reason:
            out[item["event_id"]] = f"held card's window passed ({reason})"
    return out


def migrate_backlog(store, now: datetime | None = None) -> int:
    """T-229 migration 2 (D4, one-off and idempotent): the pre-today pending backlog lapses by the same rule as the
    sweep (a status change with reason; history kept; Inbox.restore undoes it). A stock idea still inside its N-session
    window stays pending."""
    if getattr(store, "mode", "LIVE") != "LIVE" or "t229_backlog_lapse" in store.inbox.migrations():
        return 0
    now = now or clock()
    lapsed = sweep(store, now, None, before=now.astimezone(IST).date(), by="T-229 migration",
                   prefix="T-229 migration: ")
    with store.connect() as conn:
        from ideas.inbox import Inbox
        Inbox.mark_migration(conn, "t229_backlog_lapse", len(lapsed))
    if lapsed:
        _log.warning("t229_backlog_lapse lapsed=%d", len(lapsed))
    return len(lapsed)


def check_before_approval(store, event_id: str, now: datetime | None = None, catalogue_rows=None) -> str | None:
    """Live approval guard: an item whose window has passed lapses now (with its reason) instead of being approved.
    Raises MonitoringConfigError when the rules cannot be read (the caller refuses the approval: fail closed)."""
    if getattr(store, "mode", "LIVE") != "LIVE":
        return None
    cfg = load_monitoring()
    item = store.inbox.get(event_id)
    if item is None or item.get("status") != PENDING:
        return None
    now = now or clock()
    idea = store.ideas_by_id([(item.get("payload") or {}).get("idea_id")]).get((item.get("payload") or {}).get("idea_id"))
    today = now.astimezone(IST).date()
    reason = lapse_reason(item, idea, now, cfg, _item_contract(item, catalogue_rows, today),
                          _sent(item, sent_ideas(store, today)))
    if reason:
        store.inbox.lapse(event_id, reason, by="approval check")
    return reason


# ── links (§2.1, auto-link pass) ────────────────────────────────────────────────────────────────────────────────────

def _iso(stamp: datetime) -> str:
    return stamp.astimezone(timezone.utc).isoformat()


def _entry_time(position: dict) -> datetime | None:
    return _parse(position.get("opened_at")) or _parse(position.get("first_seen"))


def lapse_waiting(store, now: datetime, cfg: dict, catalogue_rows=None) -> list[str]:
    """WAITING_ENTRY links lapse at their lapse_at (session close), when the idea stops being actionable, or when the
    contract is no longer listed."""
    with _WRITES:
        return _lapse_waiting(store, now, cfg, catalogue_rows)


def _lapse_waiting(store, now: datetime, cfg: dict, catalogue_rows) -> list[str]:
    out = []
    waiting = store.links(states=("WAITING_ENTRY",))
    if not waiting:
        return out
    ideas = store.ideas_by_id(link["idea_id"] for link in waiting)
    today = now.astimezone(IST).date()
    for link in waiting:
        reason = _waiting_lapse_reason(link, ideas.get(link["idea_id"]), now, today, cfg, catalogue_rows)
        if reason:
            try:
                store.transition_link(link["link_id"], "LAPSED", only_from=("WAITING_ENTRY",), reason=f"lapsed: {reason}",
                                      at=_iso(now), by="lapse sweep")
                out.append(link["link_id"])
            except (KeyError, ValueError):
                continue
    if out:
        _log.info("links_lapsed count=%d", len(out))
    return out


def _waiting_lapse_reason(link: dict, idea: dict | None, now: datetime, today: date, cfg: dict,
                          catalogue_rows) -> str | None:
    """Why a WAITING_ENTRY link has lapsed at ``now`` (one rule for the sweep and the T-442 read-time projection)."""
    if idea is not None and idea.get("status") not in cfg["actionable"]:
        last = next((e["type"] for e in reversed(idea.get("events") or [])), None)
        return "idea expired" if idea.get("status") == "EXPIRED" else f"idea no longer valid ({last or idea.get('status')})"
    if idea is not None and idea.get("contract"):
        check = contract_check(idea["contract"], catalogue_rows if link["session"] == today.isoformat() else None, today)
        if check and check["state"] in NOT_LIVE:
            return f"contract {check['state']} ({check['reason']})"
    lapse_at = _parse(link.get("lapse_at"))
    if lapse_at is not None and now >= lapse_at:
        return "end of session"
    return None


def project_link_lapses(store, links: list[dict], now: datetime, cfg: dict, catalogue_rows=None) -> set[str]:
    """T-442: the WAITING_ENTRY links ``lapse_waiting`` would lapse now, shown LAPSED in place (state, state_reason,
    closed_at, updated_at, one history entry) and written nowhere. Returns their link ids."""
    waiting = [link for link in links if link.get("state") == "WAITING_ENTRY"]
    if not waiting:
        return set()
    ideas = store.ideas_by_id(link["idea_id"] for link in waiting)
    today = now.astimezone(IST).date()
    at, out = _iso(now), set()
    for link in waiting:
        reason = _waiting_lapse_reason(link, ideas.get(link["idea_id"]), now, today, cfg, catalogue_rows)
        if not reason:
            continue
        note = f"lapsed: {reason}"[:300]
        link["history"] = [*(link.get("history") or []),
                           {"at": at, "from": "WAITING_ENTRY", "to": "LAPSED", "basis": None, "note": note,
                            "by": "lapse sweep (due, not yet stored)", "position_id": link.get("position_id")}]
        link.update(state="LAPSED", state_reason=note, closed_at=at, updated_at=at)
        out.add(link["link_id"])
    return out


def auto_link(store, positions: list[dict], now: datetime, cfg: dict) -> dict[str, list[str]]:
    """Exact-tradingsymbol auto-link of OPEN BUY positions to WAITING_ENTRY links of APPROVED ideas (D2): same symbol
    and exchange, same session, opened no earlier than approval - window. A unique pair links (AUTO_SYMBOL); more than
    one candidate on either side links nothing and is returned as {position_id: [link_ids]} for the chooser."""
    if not cfg["auto_link"]:
        return {}
    with _WRITES:
        return _auto_link(store, positions, now, cfg)


# 9 Oct 2026 (demo review): a WAITING link lapses when its idea closes / expires or at the session close, by the 60 s
# sweep or the /monitor read, neither of which waits for the Tracker. A buy the user made WHILE the link was waiting
# (3 s Tracker poll + 15 s desk poll later) is still the approved trade: it links to the lapsed link (LAPSED -> ENTERED,
# recorded). Contract lapses (EXPIRED / INVALID contract) and a user's SKIP are never revived.
_REVIVABLE_LAPSES = ("lapsed: idea ", "lapsed: end of session")


def _revivable(link: dict, entered: datetime) -> bool:
    lapsed_at = _parse(link.get("closed_at"))
    return (link["state"] == "LAPSED" and lapsed_at is not None and entered <= lapsed_at
            and str(link.get("state_reason") or "").startswith(_REVIVABLE_LAPSES))


def _auto_link(store, positions: list[dict], now: datetime, cfg: dict) -> dict[str, list[str]]:
    linked = {link["position_id"] for link in store.links() if link.get("position_id")}
    candidates = store.links(states=("WAITING_ENTRY",)) + store.links(
        states=("LAPSED",), session=now.astimezone(IST).date().isoformat())
    open_ideas = {link["idea_id"] for link in store.links(states=("WAITING_ENTRY", "ENTERED"))}
    pairs: dict[str, list[str]] = {}
    by_link: dict[str, list[str]] = {}
    for position in positions:
        if position.get("status") != "OPEN" or position.get("side") != "BUY" or position["id"] in linked:
            continue
        entered = _entry_time(position)
        if entered is None:
            continue
        for link in candidates:
            if link["state"] == "LAPSED" and (not _revivable(link, entered) or link["idea_id"] in open_ideas):
                continue
            approved = _parse(link["approved_at"])
            if (link.get("tradingsymbol") != position.get("tradingsymbol")
                    or (link.get("exchange") or "NFO") != (position.get("exchange") or "NFO")
                    or link["session"] != entered.astimezone(IST).date().isoformat()
                    or approved is None or entered < approved - cfg["link_window"]
                    or position["id"] in link["unlinked_positions"]):
                continue
            pairs.setdefault(position["id"], []).append(link["link_id"])
            by_link.setdefault(link["link_id"], []).append(position["id"])
    states = {link["link_id"]: link for link in candidates}
    ambiguous: dict[str, list[str]] = {}
    for position_id, link_ids in pairs.items():
        if len(link_ids) == 1 and len(by_link[link_ids[0]]) == 1:
            link = states[link_ids[0]]
            reason = "Kite position on the exact contract of the approved idea"
            if link["state"] == "LAPSED":
                reason += f" (opened before the link {link.get('state_reason') or 'lapsed'})"
            try:
                store.transition_link(link_ids[0], "ENTERED", only_from=(link["state"],), basis="AUTO_SYMBOL",
                                      position_id=position_id, at=_iso(now), by="auto-link",
                                      reason=reason)
                _log.info("link_auto_entered link_id=%s position_id=%s", link_ids[0], position_id)
            except (KeyError, ValueError):
                continue
        else:
            ambiguous[position_id] = sorted(set(link_ids))
    return ambiguous


ALERT_LINK_REASON = ("linked automatically: your buy on the exact contract of the idea alerted at {alert} today "
                     "(bought {entered}); you did not approve it in Ideas")


def alert_matches(store, positions: list[dict], now: datetime, cfg: dict) -> dict[str, dict]:
    """T-1338 (live 22 Oct: HDFCBANK / TMPV / RADICO bought on the exact contracts of alerted ideas minutes after the
    alerts, none approved, so nothing linked and the Tracker planned each fill from scratch). Read-only. For every OPEN
    BUY position with no link, the ideas whose entry card core put up today (inbox received_at; link.categories /
    link.entry_events; rejected and quarantined cards excluded) on the SAME tradingsymbol and exchange, at or before the
    position's first fill in the same IST session. Never a different strike or expiry (exact symbol only).
    {position_id: {"state": "MATCH", "card", "idea"} | {"state": "UNLINKED", "reason", "idea_ids"}}; a position with no
    such idea is absent. One idea and one position: MATCH. Two ideas on the contract, two open positions for one idea,
    or an idea that already has a link (approved, skipped, closed: its own flows decide): UNLINKED with the reason."""
    session = now.astimezone(IST).date()
    links = store.links()
    linked_positions = {link["position_id"] for link in links if link.get("position_id")}
    open_buys = []
    for position in positions:
        entered = _entry_time(position)
        if (position.get("status") == "OPEN" and position.get("side") == "BUY" and position.get("id")
                and position["id"] not in linked_positions and position.get("tradingsymbol")
                and entered is not None and entered.astimezone(IST).date() == session):
            open_buys.append((position, entered))
    if not open_buys:
        return {}
    start = datetime.combine(session, time(0, 0), IST)
    cards = store.alerted_entry_cards(_iso(start), _iso(start + timedelta(days=1)),
                                      {str(p["tradingsymbol"]) for p, _ in open_buys})
    first: dict[str, dict] = {}   # idea_id -> its first entry card today (core put it up: received_at)
    for card in cards:
        payload = card.get("payload") or {}
        if (card.get("category") in cfg["link_categories"] and payload.get("event_type") in cfg["link_entry_events"]
                and payload.get("idea_id") and payload["idea_id"] not in first):
            first[payload["idea_id"]] = card
    if not first:
        return {}
    ideas = store.ideas_by_id(first)
    linked_ideas = {link["idea_id"]: link["state"] for link in links}
    matches: dict[str, list[str]] = {}
    for position, entered in open_buys:
        for idea_id, card in first.items():
            contract = (card.get("payload") or {}).get("contract") or {}
            alerted = _parse(card.get("received_at"))
            if (contract.get("tradingsymbol") == position.get("tradingsymbol")
                    and (contract.get("exchange") or "NFO") == (position.get("exchange") or "NFO")
                    and alerted is not None and alerted <= entered
                    and str((ideas.get(idea_id) or {}).get("side") or "BUY").upper() == "BUY"):
                matches.setdefault(position["id"], []).append(idea_id)
    per_idea: dict[str, list[str]] = {}
    for position_id, idea_ids in matches.items():
        for idea_id in idea_ids:
            per_idea.setdefault(idea_id, []).append(position_id)
    by_id = {p["id"]: (p, entered) for p, entered in open_buys}
    out: dict[str, dict] = {}
    for position_id, idea_ids in matches.items():
        idea_ids = sorted(idea_ids)
        taken = [i for i in idea_ids if i in linked_ideas]
        if len(idea_ids) > 1:
            reason = (f"not linked: {len(idea_ids)} alerted ideas on this exact contract today "
                      f"({', '.join(idea_ids)}); which one you took cannot be told apart, link it in Ideas")
        elif taken:
            reason = (f"not linked automatically: idea {taken[0]} on this contract already has a "
                      f"{linked_ideas[taken[0]]} link")
        elif len(per_idea[idea_ids[0]]) > 1:
            reason = (f"not linked: {len(per_idea[idea_ids[0]])} open positions on this contract match idea "
                      f"{idea_ids[0]}; link the one you took in Ideas")
        elif ideas.get(idea_ids[0]) is None:
            reason = f"not linked: idea {idea_ids[0]} is not in the idea store"
        else:
            card = first[idea_ids[0]]
            out[position_id] = {"state": "MATCH", "idea_id": idea_ids[0], "card": card, "idea": ideas[idea_ids[0]],
                                "reason": ALERT_LINK_REASON.format(
                                    alert=clk.ist_hhmm(_parse(card["received_at"])),
                                    entered=clk.ist_hhmm(by_id[position_id][1]))}
            continue
        out[position_id] = {"state": "UNLINKED", "reason": reason, "idea_ids": idea_ids}
    return out


def auto_link_alerted(store, positions: list[dict], now: datetime, cfg: dict) -> dict[str, dict]:
    """T-1338: the worker pass's automatic links (AUTO_ALERT) for alert_matches' unique matches; returns alert_matches'
    answer (the UNLINKED reasons are shown on the position row). Never a GET (T-442)."""
    if not cfg["auto_link"]:
        return {}
    with _WRITES:
        found = alert_matches(store, positions, now, cfg)
        session = now.astimezone(IST).date().isoformat()
        for position_id, match in found.items():
            if match["state"] != "MATCH":
                continue
            link = store.insert_alert_link(match["card"], match["idea"], position_id=position_id, at=_iso(now),
                                           session=session, reason=match["reason"])
            if link is not None:
                _log.info("link_auto_alert link_id=%s idea_id=%s position_id=%s", link["link_id"], link["idea_id"],
                          position_id)
        return found


def link_positions(store, positions: list[dict], now: datetime, cfg: dict) -> tuple[dict[str, list[str]], dict]:
    """The one automatic link step (the early-exit worker pass and the Tracker's open event, T-2030): approved links
    first (auto_link, AUTO_SYMBOL), then a buy on the exact contract of an alerted, unapproved idea (T-1338,
    auto_link_alerted, AUTO_ALERT). Returns (ambiguous, alerted) as those two return them. Never a GET (T-442)."""
    ambiguous = auto_link(store, positions, now, cfg)
    alerted = auto_link_alerted(store, [p for p in positions if p.get("id") not in ambiguous], now, cfg)
    return ambiguous, alerted


LINK_ON_EVENTS = frozenset({"PERSONAL_OPENED", "POSITION_ADDED"})   # Tracker events that can make a new link


async def link_on_open(store, tracker_url: str | None, now: datetime | None = None) -> dict:
    """T-2030 (alert timeliness review 26 Oct, C5: ENTRY_DETECTED a median 16.6 s, max 29.3 s after the fill, while the
    same fill's PERSONAL_OPENED took 3-6 s): the link was made only by the 30 s early-exit worker pass. When the
    Tracker's PERSONAL_OPENED / POSITION_ADDED reaches the decisions service, this runs the same link step at once on
    one fresh Tracker read; the worker pass stays the safety net (an unreachable Tracker here only means it links
    then). Returns what was linked or why nothing ran."""
    cfg = await asyncio.to_thread(load_monitoring)
    if not cfg["auto_link"]:
        return {"skipped": "auto_link off"}
    body, reason = await tracker_positions(tracker_url, cfg["tracker_timeout_seconds"])
    if body is None:
        _log.warning("link_on_open_skipped reason=%s (the early-exit worker pass links it)", reason)
        return {"skipped": reason}
    ambiguous, alerted = await asyncio.to_thread(link_positions, store, list(body["items"]), now or clock(), cfg)
    return {"ambiguous": ambiguous, "alerted": alerted}


def close_links(store, positions_by_id: dict[str, dict], now: datetime, cfg: dict) -> list[str]:
    """ENTERED links whose position is CLOSED (or no longer listed by a successful Tracker read) move to CLOSED, with
    the close kind (T-1038)."""
    with _WRITES:
        return _close_links(store, positions_by_id, now, cfg)


# T-1035 slice 1 (owner 18 Oct: "Liquide sent a suggestion and I took the trade - how should we track it?"): a Kite
# position that matches no MarketMind idea or alert is the owner's own trade, still watched; it has no plan yet.
OWN_TRADE_LABEL = "Your own trade (no MarketMind alert)"
NO_PLAN_WORDS = "no plan set"

# T-1038 (approve-to-track AT-4): the idea events that end the plan, and the close kind each one gives
_PLAN_END_KIND = {"STOP_HIT": "PLAN_STOP", "TRAILING_STOP_HIT": "PLAN_STOP", "TIME_EXIT": "PLAN_TIME", "EXPIRY_EXIT": "PLAN_TIME",
                  "TARGET_HIT": "PLAN_TARGET"}


def _plan_end(idea: dict) -> tuple[str, datetime] | None:
    """(close kind, at) of the first event that ended the plan: stop, plan exit time / expiry, or the last target."""
    last_target = f"TARGET_{len(idea.get('targets') or [])}_HIT"
    for event in idea.get("events") or []:
        kind = _PLAN_END_KIND.get(event.get("type")) or ("PLAN_TARGET" if event.get("type") == last_target else None)
        at = _parse(event.get("at"))
        if kind and at is not None:
            return kind, at
    return None


def _own_plan_end(position: dict, now: datetime) -> tuple[str, datetime] | None:
    """T-1906: (close kind, at) when the owner's own plan on an own trade ended: the first of his stop or last target
    hit (the Tracker's events after he recorded the plan) and his plan exit time once it has passed. None without a
    plan or before it ends."""
    plan = position.get("user_plan") or {}
    since = _parse(plan.get("initial_set_at") or plan.get("set_at"))
    if plan.get("stop") is None or since is None:
        return None
    events = [e for e in position.get("events") or [] if (_parse(e.get("at")) or since) >= since]
    ends = [end for end in (_plan_end({"events": events, "targets": plan.get("targets")}),) if end is not None]
    exit_at = _parse(plan.get("exit_at"))
    if exit_at is not None and exit_at <= now:
        ends.append(("PLAN_TIME", exit_at))
    return min(ends, key=lambda end: end[1]) if ends else None


def close_kind(link: dict, idea: dict | None, position: dict | None, grace: timedelta) -> str:
    """How the tracked trade ended, from the idea's events against the position's closed_at: PLAN_STOP / PLAN_TARGET /
    PLAN_TIME (closed within ``grace`` after that plan event), AFTER_PLAN_END (closed later than that), EARLY_EXIT
    (closed while the plan was still running). UNKNOWN when the close time, the entry or the idea is missing, or the
    plan had ended before the entry: never guessed."""
    closed = _parse((position or {}).get("closed_at"))
    entered = _parse(link.get("entered_at"))
    if closed is None or entered is None or not (idea or {}).get("events"):
        return "UNKNOWN"
    end = _plan_end(idea)
    if end is None or end[1] > closed:
        return "EARLY_EXIT"
    if end[1] < entered:
        return "UNKNOWN"
    return end[0] if closed - end[1] <= grace else "AFTER_PLAN_END"


def _close_links(store, positions_by_id: dict[str, dict], now: datetime, cfg: dict) -> list[str]:
    out = []
    closing = []
    for link in store.links(states=("ENTERED",)):
        position = positions_by_id.get(link["position_id"])
        if position is not None and position.get("status") == "OPEN":
            continue
        closing.append((link, position))
    ideas = store.ideas_by_id(link["idea_id"] for link, _ in closing) if closing else {}
    for link, position in closing:
        reason = "position closed" if position is not None else "position no longer open in the Tracker"
        kind = close_kind(link, ideas.get(link["idea_id"]), position, cfg["close_kind_grace"])
        try:
            store.transition_link(link["link_id"], "CLOSED", only_from=("ENTERED",), reason=reason, at=_iso(now),
                                  by="monitor", close_kind=kind)
            out.append(link["link_id"])
        except (KeyError, ValueError):
            continue
    return out


def report_overdue(store, positions_by_id: dict[str, dict], now: datetime) -> int:
    """T-1040 (AT-6, worker pass only): each ENTERED link whose position is still OPEN and whose plan ended (``_plan_end``:
    stop, plan exit time / expiry, last target) after its entry is reported to the one alert service, which re-fires
    PLAN_EXIT_OVERDUE once when the configured minutes have passed. T-1906: an unlinked OPEN position counts only when
    the owner recorded his own plan on it (``_own_plan_end``); any other unlinked position is never looked at. Returns
    the alerts fired."""
    from ideas.alerts import service as alert_service
    entered_links = store.links(states=("ENTERED",))
    held = [link for link in entered_links
            if (positions_by_id.get(link["position_id"]) or {}).get("status") == "OPEN"]
    linked = {link["position_id"] for link in entered_links}
    # T-1906 (T-1035 slice 2): an own trade (no link) with the owner's plan gets the same one re-fire
    own = [(pid, pos) for pid, pos in positions_by_id.items()
           if pid not in linked and pos.get("status") == "OPEN" and _own_plan_end(pos, now) is not None]
    if not held and not own:
        return 0
    ideas = store.ideas_by_id(link["idea_id"] for link in held) if held else {}
    fired = 0
    try:
        with store.connect() as conn:
            if not alert_service.has_tables(conn):
                return 0
            ended = []
            for link in held:
                end, entered = _plan_end(ideas.get(link["idea_id"]) or {}), _parse(link.get("entered_at"))
                if end is None or entered is None or end[1] < entered:   # no plan end yet, or it ended before the buy
                    continue
                ended.append((link, end))
            for pid, pos in own:
                ended.append(({"position_id": pid, "tradingsymbol": pos.get("tradingsymbol"),
                               "underlying": pos.get("underlying"), "category": "PERSONAL_TRADE"},
                              _own_plan_end(pos, now)))
            for subject, end in ended:
                out = alert_service.report_plan_exit_overdue_in(conn, subject, end[0], end[1], now,
                                                                getattr(store, "change_bus", None))
                fired += bool(out and out["decision"] in alert_service.NOTIFYING)
    except Exception:  # noqa: BLE001 - bookkeeping on the worker pass: retried on the next pass, never into the build
        _log.warning("plan_exit_overdue_report_failed", exc_info=True)
    return fired


# ── Tracker read ────────────────────────────────────────────────────────────────────────────────────────────────────

# T-2263 (live 29 Oct: a Desk load sends /monitor, /monitor?view=alerts and /session-outcomes at once, and each read the
# Tracker's whole position list, ~170 KB, 90 ms alone): inside ``shared_tracker_read`` (the GET read models only) an
# identical Tracker read that is already in flight is joined instead of asked again (read_flights.ReadFlights: nothing is
# kept after it ends, so no answer is older than one read). Each caller parses its own copy, off the event loop. The
# worker pass, link-on-open and the user's link / adopt actions never enter the block: they always make their own read.
_TRACKER_FLIGHTS = ReadFlights()
_SHARED_TRACKER_READ: contextvars.ContextVar[bool] = contextvars.ContextVar("shared_tracker_read", default=False)


@contextlib.contextmanager
def shared_tracker_read():
    """A read-only GET build: a Tracker positions read joins an identical one in flight (T-2263)."""
    token = _SHARED_TRACKER_READ.set(True)
    try:
        yield
    finally:
        _SHARED_TRACKER_READ.reset(token)


async def tracker_positions(url: str | None, timeout: float) -> tuple[dict | None, str | None]:
    """All of today's personal positions from the Tracker (open and closed today), or (None, reason)."""
    import httpx
    if not url:
        return None, "Trade Tracker URL not configured"
    from ideas.loopback_url import service_client   # T-1568: shared TLS context (no CA-bundle load per read)
    target = f"{url.rstrip('/')}/api/trades/personal/positions"

    async def fetch() -> bytes:
        async with service_client(timeout) as client:
            response = await client.get(target, params={"status": "all"})
        response.raise_for_status()
        return response.content
    try:
        raw = await (_TRACKER_FLIGHTS.run((target, timeout), fetch) if _SHARED_TRACKER_READ.get() else fetch())
        body = await asyncio.to_thread(json.loads, raw)   # T-2263: the ~170 KB parse held the event loop
    except (httpx.HTTPError, ValueError) as exc:
        return None, f"Trade Tracker unreachable ({type(exc).__name__})"
    if not isinstance(body, dict) or not isinstance(body.get("items"), list):
        return None, "Trade Tracker returned no position list"
    return body, None


# ── read model ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _position_contract(position: dict, rows, today: date) -> dict | None:
    kind = position.get("kind")
    if kind == "OPTION":
        return contract_check({"tradingsymbol": position.get("tradingsymbol"),
                               "instrument_token": position.get("instrument_token"),
                               "expiry": position.get("expiry")}, rows, today)
    if kind == "FUTURE":
        check = contract_check({"tradingsymbol": position.get("tradingsymbol"), "expiry": position.get("expiry"),
                                "instrument_token": position.get("instrument_token")}, None, today)
        if check and check["state"] == UNVERIFIED:
            check["reason"] = "futures are not in the cached instrument list; contract not verified"
        return check
    return None


def _position_quote_contract(position: dict, catalogue_rows) -> dict:
    """Return the held option's quote identity, resolving a missing Tracker token from the cached catalogue.

    Old/manual Tracker rows can retain the tradingsymbol and expiry without its instrument token. The chain may also
    omit a far strike or same-day contract, so the quote reader needs the exact catalogue token to use the engine's
    subscribed tick feed for that contract.
    """
    symbol = str(position.get("tradingsymbol") or "").upper()
    match = next((row for row in catalogue_rows or []
                  if isinstance(row, dict)
                  and str(row.get("tradingsymbol") or row.get("symbol") or "").upper() == symbol), None)
    if not match:
        return {}
    return {
        "instrument_token": position.get("instrument_token") or match.get("instrument_token"),
        "lot_size": position.get("lot_size") or match.get("lot_size"),
        "strike": position.get("strike") if position.get("strike") is not None else match.get("strike"),
        "option_type": position.get("option_type") or match.get("instrument_type") or match.get("option_type"),
    }


def inherited_idea_stop(position: dict, link: dict | None, links: list[dict], ideas: dict) -> dict | None:
    """T-501 (T-389): an UNLINKED open fill on the contract of an idea the user approved, with no stop of its own,
    shows that idea's stop labelled "idea stop (not yours)". Information only: it is not the trade's stop, it is never
    used for R, risk or alerts, and a fill with its own stop (or a link) shows nothing here. None otherwise."""
    if link is not None or position.get("status") != "OPEN":
        return None
    if (position.get("risk_now") or {}).get("stop") is not None or (position.get("levels") or {}).get("stop") is not None:
        return None
    symbol = position.get("tradingsymbol")
    approved = sorted((ln for ln in links if ln.get("state") in ("WAITING_ENTRY", "ENTERED")
                       and ln.get("tradingsymbol") == symbol and ln.get("position_id") != position.get("id")),
                      key=lambda ln: ln.get("approved_at") or "", reverse=True)
    for ln in approved:
        idea = ideas.get(ln["idea_id"]) or {}
        stop = idea.get("stop")
        if isinstance(stop, (int, float)) and not isinstance(stop, bool) and stop > 0:
            return {"stop": stop, "idea_id": ln["idea_id"], "label": "idea stop (not yours)",
                    "basis": "the stop of the idea you approved on this contract; this fill is not linked to it, so "
                             "it is shown for reference only and never used for risk, R or alerts"}
    return None


def _chase_limits() -> dict:
    """T-1337: the gate's own chase / reward:risk thresholds (plain_facts.limits); unreadable = none (tone info)."""
    try:
        from ideas.ideas import plain_facts
        return plain_facts.limits()
    except Exception:  # noqa: BLE001 - a label's tone only; the fact itself still shows
        _log.warning("chase_limits_unreadable", exc_info=True)
        return {}


def _matched_idea(hint: dict | None, ideas: dict) -> dict | None:
    """The newest idea of today on this position's exact contract (the not-linked hint), else None."""
    found = [ideas[i] for i in (hint or {}).get("idea_ids") or [] if i in ideas and ideas[i].get("entry")]
    return max(found, key=lambda i: str(i.get("entry_at") or "")) if found else None


def position_chase(position: dict, idea: dict | None, lim: dict) -> dict | None:
    """T-1337: your own trade against the core idea it is linked or matched to: how far your average fill is past core's
    entry (rupees per lot, share of the way to T1, reward:risk from your fill with core's stop). Only on the idea's own
    contract and side; a label, never a gate (ideas/chase.py)."""
    if not idea or position.get("status") != "OPEN":
        return None
    contract = idea.get("contract") or {}
    if contract.get("tradingsymbol") and contract["tradingsymbol"] != position.get("tradingsymbol"):
        return None
    if str(idea.get("side") or "BUY").upper() != str(position.get("side") or "").upper():
        return None
    from ideas.ideas.chase import chase_fact
    lot = (position.get("lot_size") or contract.get("lot_size")) if position.get("kind") == "OPTION" else 1
    fact = chase_fact(entry=idea.get("entry"), stop=idea.get("stop"), targets=idea.get("targets") or [],
                      price=position.get("avg_price"), lot=lot, side=position.get("side") or "BUY",
                      basis="your average fill", chase_limit_pct=lim.get("chase_pct"), min_rr=lim.get("min_rr"))
    return {**fact, "idea_id": idea.get("idea_id")} if fact else None


def _idea_summary(idea: dict | None) -> dict | None:
    if not idea:
        return None
    contract = idea.get("contract") or {}
    return {"idea_id": idea["idea_id"], "symbol": idea.get("symbol"), "family": idea.get("family"),
            "status": idea.get("status"), "horizon": idea.get("horizon"), "entry": idea.get("entry"), "stop": idea.get("stop"),
            "targets": idea.get("targets") or [], "reasons": idea.get("reasons") or [],
            "underlying_invalidation": idea.get("underlying_invalidation"),
            "name": contract.get("display_name") or contract.get("label") or idea.get("symbol"),
            "tradingsymbol": contract.get("tradingsymbol"), "instrument_token": contract.get("instrument_token"),
            "contract": contract or None}


def _entry_condition(idea: dict | None) -> str | None:
    if not idea:
        return None
    first = next((e for e in idea.get("events") or [] if e.get("type") == "IDEA"), None)
    contract = idea.get("contract") or {}
    name = contract.get("display_name") or contract.get("label") or idea.get("symbol")
    if idea.get("entry"):
        return f"BUY {name} above {idea['entry']:.2f}" if first else f"BUY {name} at {idea['entry']:.2f}"
    return None


def _sort_key(position: dict) -> tuple:
    """T-254 (R-081, FT-19): latest entry on top; carried positions (no entry time of their own) below, by first-seen,
    newest first. The key is an immutable timestamp, never P&L, verdict or the last alert."""
    carried = position.get("opened_at_basis") == "CARRIED_FROM_EARLIER_SESSION" or not position.get("opened_at")
    entered = _entry_time(position)
    return (1 if carried else 0, -(entered.timestamp() if entered else 0.0), str(position.get("id")))


def queue_kind(item: dict, cfg: dict) -> str:
    """T-254 (FT-09, O-3/O-4): what a pending inbox row is. Only an ENTRY idea may be approved; a watch (index plan,
    watchlist) is information; a lifecycle notice (target, trail, stop, expiry) belongs to its idea and the alerts feed."""
    category = item.get("category")
    event_type = (item.get("payload") or {}).get("event_type")
    if category in ("INDEX_PLAN", "WATCHLIST") or event_type == "WATCHLIST":
        return "watch"
    if event_type and event_type not in cfg["entry_events"]:
        return "lifecycle"
    return "entry"


# T-1356 (live 22 Oct 14:55: 11 ideas listed in both watch and blocked; 19 of 24 "To decide" cards were APPROACHING
# notices): the queue lanes held one card per inbox EVENT, so one idea showed in several lanes at once. The stage each
# queue event stands for in an idea's own lifecycle (watch -> approaching -> entry -> activated); one card per idea is kept
# on its latest stage (a tie goes to the newer event) and the other events become that card's history. Ordering only.
EVENT_STAGE = {"WATCHLIST": 0, "APPROACHING": 1, "IDEA": 2, "NEW_IDEA": 3, "ACTIVATED": 3}
QUEUE_LANES = ("items", "blocked", "hard_to_exit", "held", "notices", "watch")
_NOTICES: dict = {"at": 0.0, "events": None}
NOTICE_DEFAULT = frozenset({"APPROACHING"})   # the risk.yaml value, used only while risk.yaml cannot be read


def _event_type(item: dict) -> str:
    return str((item.get("payload") or {}).get("event_type") or "").upper()


def _notice_events() -> frozenset:
    """risk.yaml idea_gate.not_approvable_events (the approve route's own refusal list), re-read at most every 30 s."""
    if _NOTICES["events"] is not None and clk.monotonic() - _NOTICES["at"] < QUALITY_TTL_SECONDS:
        return _NOTICES["events"]
    try:
        from shared.contracts import risk_rules
        raw = ((risk_rules.load_config()[0] or {}).get("idea_gate") or {}).get("not_approvable_events")
        events = frozenset(str(e).upper() for e in raw) if isinstance(raw, list) else NOTICE_DEFAULT
    except Exception:  # noqa: BLE001 - the approve route refuses these anyway; only the lane they are listed in depends on it
        _log.warning("notice_events_unreadable", exc_info=True)
        events = NOTICE_DEFAULT
    _NOTICES.update(at=clk.monotonic(), events=events)
    return events


def one_card_per_idea(lanes: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """T-1356: every idea id keeps ONE card across all queue lanes, the event of its latest stage (EVENT_STAGE; a tie
    goes to the newer event, then the larger event id). The idea's other queue events are listed oldest first on that
    card as ``earlier_events`` (event id, type, time, status, lane) and leave their lanes. Rows without an idea id (index
    plans) are kept as they are. Order within each lane is unchanged. Display only: no row's status changes."""
    def rank(item: dict) -> tuple:
        at = _event_time(item)
        return (EVENT_STAGE.get(_event_type(item), 2), at.timestamp() if at else 0.0, str(item.get("event_id")))
    best: dict[str, tuple[tuple, str, dict]] = {}
    seen: dict[str, list[tuple[str, dict]]] = {}
    for lane in QUEUE_LANES:
        for item in lanes.get(lane) or []:
            idea_id = (item.get("payload") or {}).get("idea_id")
            if not idea_id:
                continue
            seen.setdefault(idea_id, []).append((lane, item))
            key = rank(item)
            if idea_id not in best or key > best[idea_id][0]:
                best[idea_id] = (key, lane, item)
    out: dict[str, list[dict]] = {}
    for lane in QUEUE_LANES:
        keep = []
        for item in lanes.get(lane) or []:
            idea_id = (item.get("payload") or {}).get("idea_id")
            if idea_id and best[idea_id][2] is not item:
                continue
            if idea_id and len(seen[idea_id]) > 1:
                older = sorted((pair for pair in seen[idea_id] if pair[1] is not item), key=lambda p: rank(p[1])[1:])
                item["earlier_events"] = [{"event_id": o.get("event_id"), "event_type": _event_type(o) or None,
                                           "event_at": o.get("event_at") or o.get("received_at"),
                                           "status": o.get("status"), "lane": where} for where, o in older]
            keep.append(item)
        out[lane] = keep
    return out


def _alert(item: dict) -> dict:
    payload = item.get("payload") or {}
    return {"event_id": item["event_id"], "category": item["category"], "status": item["status"],
            "event_at": item.get("event_at") or item.get("received_at"), "title": item.get("title"),
            "symbol": item.get("symbol"), "segment": item.get("segment"),
            "event_type": payload.get("event_type") or payload.get("decision"),
            "position_id": payload.get("position_id"), "idea_id": payload.get("idea_id"),
            "tradingsymbol": payload.get("tradingsymbol")
            or (payload.get("contract") or {}).get("tradingsymbol"),
            # T-254 (FT-20): the Kite display name, so the feed never shows a truncated raw tradingsymbol
            "name": payload.get("display_name") or (payload.get("contract") or {}).get("display_name")}


def version_of(body: dict) -> str:
    """Hash of everything a UI would draw, minus the clock fields, so an unchanged poll costs no DOM work."""
    volatile = {"as_of", "version", "quote_age_seconds"}

    def strip(value):
        if isinstance(value, dict):
            return {k: strip(v) for k, v in value.items() if k not in volatile}
        if isinstance(value, list):
            return [strip(v) for v in value]
        return value
    raw = json.dumps(strip(body), sort_keys=True, separators=(",", ":"), default=str, allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


HELD_FEED_CATEGORIES = ("PERSONAL_TRADE", "TRADE")


def _idea_links(store, idea_ids, reads: "_FeedReads | None" = None) -> list[dict]:
    """T-502: the idea <-> position links of these ideas (any state); alert_budget.mark_held_ideas picks the ones the
    user had entered at each alert's event time."""
    ids = sorted({str(i) for i in idea_ids if i})
    if not ids:
        return []
    return reads.links(ids) if reads is not None else store.links(idea_ids=ids)


# T-1316 (live 22 Oct: build.finish 1.03 s p50 under load; it re-ran ~9 inbox selects per GET): the alerts feed and the
# alert statistics read the same inbox rows and idea links on every /monitor build. Those reads are kept until a change
# hint says the inbox, an alert or a link changed (the one change bus, T-586), and for at most FEED_REUSE_MAX_SECONDS (a
# write that announces nothing). Only the stored rows are reused: everything that depends on the clock (alert service
# expiry and data age, the rolling alert load, the quiet window) is still computed on every build, so each body is
# identical to one built from fresh reads. A store without a change bus (tests, replay) reads fresh every build.
FEED_REUSE_MAX_SECONDS = 30.0
_FEED_QUIET_HINTS = frozenset({"quote_freshness_changed", "alert_acked", "monitor_changed", "desk_view_changed"})   # never enter these rows (T-1380: monitor_changed is our own push)
_FEED_STATE: dict[str, Any] = {"version": 0, "memo": None}
_FEED_LOCK = threading.Lock()


class _FeedReads:
    """The inbox selects and idea-link reads of the alerts feed and the alert statistics, memoised by their arguments.
    The rows are shared by the builds that reuse them and are never mutated (each build makes its own alert dicts)."""

    def __init__(self, store, version: int | None) -> None:
        self.store, self.version, self.at = store, version, stage_timing.clock()
        self.data: dict = {}
        self.reads = 0   # store reads actually made (tests and the timing line)

    def select(self, **kwargs) -> list[dict]:
        key = ("select",) + tuple(sorted((k, tuple(v) if isinstance(v, (list, tuple)) else v)
                                         for k, v in kwargs.items()))
        hit = self.data.get(key)
        if hit is None:
            self.reads += 1
            hit = self.data[key] = self.store.inbox.select(**kwargs)
        return hit

    def links(self, ids: list[str]) -> list[dict]:
        key = ("links", tuple(ids))
        hit = self.data.get(key)
        if hit is None:
            self.reads += 1
            hit = self.data[key] = self.store.links(idea_ids=ids)
        return hit


def _feed_hint(body: dict) -> None:
    """Change-bus listener (writer thread): a hint that can name an inbox row, an alert or a link drops the reads."""
    if body.get("type") not in _FEED_QUIET_HINTS:
        drop_feed_reads()


def drop_feed_reads() -> None:
    """The next /monitor build reads the alerts feed and statistics rows fresh (a change hint, or a write through the
    ideas router, T-262)."""
    with _FEED_LOCK:
        _FEED_STATE["version"] += 1
        _FEED_STATE["memo"] = None


def _feed_reads(store) -> _FeedReads:
    """This build's feed / statistics reads: the shared memo while no change was announced, else fresh ones."""
    bus = getattr(store, "change_bus", None)
    if bus is None or not hasattr(bus, "add_listener"):
        return _FeedReads(store, None)
    with _FEED_LOCK:
        if not getattr(bus, "_feed_reads_listener", False):   # once per bus (an attribute: ids are reused)
            bus.add_listener(_feed_hint)
            bus._feed_reads_listener = True
        memo, version = _FEED_STATE["memo"], _FEED_STATE["version"]
        if (memo is not None and memo.store is store and memo.version == version
                and stage_timing.clock() - memo.at < FEED_REUSE_MAX_SECONDS):
            return memo
        memo = _FEED_STATE["memo"] = _FeedReads(store, version)
        return memo


def _feed_rows(store, cfg: dict, rows: list[dict], today: date, reads: _FeedReads | None = None) -> list[dict]:
    """The alerts feed rows, newest first. Alert-flow audit 9 Oct 2026: the feed used to be the newest
    ``alerts_feed_size`` rows of everything, so with no F&O count limit the lifecycle notices of ideas nobody holds
    (targets, trails, stops: hundreds a day) pushed a STOP_HIT on the user's own position off the desk within minutes.
    Now the size applies separately to rows about held positions and to all other rows, and every CRITICAL alert of
    today on a held position (alerts.yaml tiers.critical) is always kept. Presentation only; nothing is dropped from the
    inbox or the alert history."""
    size = cfg["alerts_feed_size"]
    key = lambda i: (i.get("event_at") or i.get("received_at") or "", i["event_id"])  # noqa: E731
    # T-502: an idea the user entered (linked fill) is a held position too, so its exits are not pushed off the feed
    entered = {link["idea_id"] for link in _idea_links(store, ((i.get("payload") or {}).get("idea_id") for i in rows),
                                                        reads) if link.get("entered_at")}
    select = reads.select if reads is not None else store.inbox.select
    held = lambda i: (i.get("category") in HELD_FEED_CATEGORIES or bool((i.get("payload") or {}).get("position_id"))  # noqa: E731
                      or (i.get("payload") or {}).get("idea_id") in entered)
    unique = {i["event_id"]: i for i in rows}
    ordered = sorted(unique.values(), key=key, reverse=True)
    keep = [i for i in ordered if held(i)][:size] + [i for i in ordered if not held(i)][:size]
    try:
        critical = set(alert_budget.load_config()["critical_events"])
    except Exception:  # noqa: BLE001 - an invalid alerts.yaml must never break the read; keep the split feed only
        critical = set()
    if critical:
        kept = {i["event_id"] for i in keep}
        extra = select(statuses=[ALERT_ONLY, PENDING, "APPROVED", "REJECTED", LAPSED],
                       categories=list(HELD_FEED_CATEGORIES), oldest_first=False, limit=500)
        for item in extra:
            event = str((item.get("payload") or {}).get("event_type") or (item.get("payload") or {}).get("decision")
                        or "").upper()
            at = _event_time(item)
            if item["event_id"] not in kept and event in critical and at and at.astimezone(IST).date() == today:
                keep.append(item)
                kept.add(item["event_id"])
    keep.sort(key=key, reverse=True)
    return keep


def _service_feed(store, alerts: list[dict], active: list[dict] | None, now: datetime) -> tuple[list[dict], list[dict] | None]:
    """T-911: the feed read through the alert service (ideas/alerts/feed.py). Unreadable: the feed as before and
    ``alerts_derived`` None (the Desk then derives its own checks, as before T-911), never an empty alert list."""
    from ideas.alerts import feed as alert_feed
    try:
        with store.connect() as conn:
            return alert_feed.annotate(conn, alerts, now), (alert_feed.derived(conn, active, now)
                                                            if active is not None else None)
    except Exception:  # noqa: BLE001 - the alerts feed must always load
        _log.warning("alert_service_feed_failed", exc_info=True)
        return alerts, None


def _stamp_idea_alerts(store, alerts: list[dict], lanes: dict[str, list[dict]], active: list[dict] | None, now: datetime) -> None:
    """T-3092 / T-3093: every idea alert states its verification status and direction exposure now and carries its rank."""
    from ideas.ideas import desk_action, direction_arbiter
    try:
        desk_action.stamp_alert_verification(alerts, lanes)
    except Exception:  # noqa: BLE001 - T-3114: a stamping failure never takes down the feed; no alert then says Ready
        _log.warning("idea_alert_verification_failed", exc_info=True)
        desk_action.stamp_unverified(alerts)
    try:
        flow = alert_budget.load_config()["idea_flow"]
    except alert_budget.AlertConfigError:   # the load control is off and says so (_alert_load): every idea rings
        flow = None
    try:
        live = store.live_ideas_today(now.astimezone(IST).date())
    except (sqlite3.Error, AttributeError):
        _log.warning("live_ideas_unreadable", exc_info=True)   # the exposure line is left out, never a wrong count
        live = []
    try:
        from ideas.ideas import priority_list   # owner 12 Nov 2026: the night's paper priority list
        desk_action.stamp_idea_flow(alerts, lanes, direction_arbiter.exposure_of(live, active), flow,
                                    priority_list.current(now.astimezone(IST).date().isoformat()))
    except Exception:  # noqa: BLE001 - T-3114: no rank, no exposure line; every alert stays in the feed
        _log.warning("idea_alert_flow_failed", exc_info=True)


def _alert_load(store, cfg: dict, alerts: list[dict], lifecycle: list[dict], now: datetime,
                reads: _FeedReads | None = None, active: list[dict] | None = None) -> tuple[dict, dict | None]:
    """R-090: stamp each feed alert with its tier and return the active load-control policy and today's statistics.
    Presentation only. An invalid config/alerts.yaml turns the control off (alerts stay untiered by the server so the
    dashboard falls back to its own tiering and shows everything) and says why; it never raises into the monitor read."""
    try:
        acfg = alert_budget.load_config()
    except alert_budget.AlertConfigError as exc:
        _log.warning("alert load control disabled: %s", exc)
        return {"enabled": False, "error": str(exc)}, None
    alert_budget.mark_held_ideas(alerts, _idea_links(store, (a.get("idea_id") for a in alerts), reads))   # T-502
    alert_budget.mark_held_contracts(alerts, active, acfg)   # T-2927: an exit on a contract you hold, linked or not
    for alert in alerts:
        alert["tier"] = alert_budget.tier_of(alert, acfg)
        if alert.get("held_contract"):   # the service fired it unheld (info): the feed says what the Desk does
            alert["severity"] = alert["tier"]
    select = reads.select if reads is not None else store.inbox.select
    scan, statuses = acfg["stats_scan_limit"], [PENDING, "APPROVED", "REJECTED", LAPSED]
    # T-2790 (live 4 Nov: build.finish.alert_stats 0.39 s mean): the statistics count today's alerts only, but each
    # build read the newest stats_scan_limit rows of EVERY day per source (3,877 rows on the 4 Nov copy, 541 of them
    # today's) and the inbox changes on nearly every build, so the reuse memo rarely held. The reads now start at
    # held_floor(today) (T-1736's one floor of an IST day's stored times): every row of today sorts at or after it, so
    # compute_stats (today's rows only) counts the same rows.
    since = held_floor(now.astimezone(IST).date())
    rows = select(statuses=[ALERT_ONLY], oldest_first=False, limit=scan, not_before=since)
    rows = rows + select(statuses=statuses, categories=["TRADE"], oldest_first=False, limit=scan, not_before=since)
    rows += [i for i in select(statuses=statuses, categories=cfg["queue_categories"],
                               oldest_first=False, limit=scan, not_before=since) if queue_kind(i, cfg) == "lifecycle"]
    seen: dict[str, dict] = {}
    for row in rows + lifecycle:
        if row.get("event_at") or row.get("received_at"):
            seen.setdefault(row["event_id"], _alert(row))
    for alert in alerts:   # T-3092: an idea notification's inbox card is a queue row, so today's count takes it from the feed
        if alert_budget.is_new_idea_alert(alert, acfg) and alert.get("event_id"):
            seen.setdefault(alert["event_id"], alert)
    for alert in alerts:   # a signal folded under its stock and side's one alert is not a second alert today
        if (alert.get("signal_group") or {}).get("joined") and alert.get("event_id"):
            seen.pop(alert["event_id"], None)
    alert_budget.mark_held_ideas(seen.values(), _idea_links(store, (a.get("idea_id") for a in seen.values()), reads))
    stats = alert_budget.compute_stats(seen.values(), now, acfg)
    try:
        stats["my_signals"] = store.my_signal_sides(now.astimezone(IST).date())
    except (sqlite3.Error, AttributeError):
        _log.warning("my_signal_sides_unreadable", exc_info=True)   # the Desk line is left out, never a wrong count
    return {"enabled": True, **alert_budget.public_policy(acfg, now)}, stats


def _market_open(now: datetime, kind: str | None) -> bool | None:
    """Whether the continuous session of this instrument's segment is open now (shared.session); None when unknown."""
    try:
        import shared.session
        sched = shared.session.load()
        state = sched.status(now.astimezone(IST).date()).state
        if state in ("HOLIDAY", "WEEKEND"):
            return False
        if state != "OPEN":   # UNVERIFIED day: unknown, never read as closed
            return None
        return sched.in_continuous(now, "FO" if kind == "OPTION" else "CM_CAS")
    except Exception:  # noqa: BLE001 - unknown stays unknown (stale logic unchanged)
        return None


def _seconds_since_open(now: datetime, kind: str | None) -> float | None:
    """Seconds since this instrument segment's first continuous window of today opened (shared.session); None when
    unknown or before it."""
    try:
        import shared.session
        local = now.astimezone(IST)
        windows = shared.session.load().continuous_windows(local.date(), "FO" if kind == "OPTION" else "CM_CAS")
        if not windows:
            return None
        since = (local - datetime.combine(local.date(), windows[0][0], IST)).total_seconds()
        return since if since >= 0 else None
    except Exception:  # noqa: BLE001 - unknown stays unknown (stale logic unchanged)
        return None


AWAITING_OPEN = "AWAITING_OPEN"


def _quote_state(position: dict, age, cfg: dict, now: datetime, cache: dict) -> dict:
    """``quote_stale`` + ``quote_state`` (FRESH | STALE | MARKET_CLOSED | AWAITING_OPEN) for one monitor row.
    T-3458 (live 13 Nov 09:15:12: six QUOTE_STALE alerts, 543 s old, 12 s after the open): a quote taken before today's
    continuous open (the 09:06 sync read: the previous session's price) was judged against the age limit as if the
    market had been open for 9 minutes. While the session has been open for less than the limit, a quote older than
    the open is AWAITING_OPEN: still never trusted (quote_stale stays True, no approach logic on it), but no stale
    alarm; once the session has been open longer than the limit without a newer quote it is STALE as before."""
    # code review 23 Oct #1: the Tracker's own price block says stale (a stored tick the stream no longer vouches for)
    old = age is None or age > cfg["quote_stale_seconds"] or (position.get("price") or {}).get("stale") is True
    tracker = str(((position.get("quote") or {}).get("state")) or "").upper()
    if tracker == "MARKET_CLOSED":
        closed = True
    else:
        kind = position.get("kind")
        if kind not in cache:
            cache[kind] = _market_open(now, kind)
        closed = cache[kind] is False
    if old and closed:
        return {"quote_stale": False, "quote_state": "MARKET_CLOSED"}
    if old and age is not None:
        key = ("since_open", position.get("kind"))
        if key not in cache:
            cache[key] = _seconds_since_open(now, position.get("kind"))
        since = cache[key]
        if since is not None and since <= cfg["quote_stale_seconds"] and age > since:
            return {"quote_stale": True, "quote_state": AWAITING_OPEN}
    return {"quote_stale": old, "quote_state": "STALE" if old else "FRESH"}


def _silenced(store, today) -> dict | None:
    """8 Oct 2026: today's entry ideas kept out of the inbox by the notification budget, with the rule (read-only;
    the budget itself is ideas.yaml, the user's setting). None when unknown; never raises into the monitor read."""
    summary = getattr(store, "notify_summary", None)
    if summary is None:
        return None
    try:
        return summary(today)
    except Exception:  # noqa: BLE001 - visibility aid only
        _log.warning("silenced_summary_failed", exc_info=True)
        return None


def _option_leg(row: dict) -> bool:
    symbol = str(row.get("tradingsymbol") or "").upper()
    return not row.get("closing") and (symbol.endswith("CE") or symbol.endswith("PE"))


_QUALITY: dict = {"at": 0.0, "limits": None}
QUALITY_TTL_SECONDS = 30.0


def option_quality() -> dict:
    """T-1335: risk.yaml option_quality (the gate's own spread / volume / OI limits), re-read at most every 30 s. The
    open legs' exit facts were judged with no limits ({}), so every leg read NO_QUOTE ("limit missing"); cards and
    positions now follow ONE rule. Unreadable: {} (the quote then says the limit is missing: fail closed, never OK)."""
    if _QUALITY["limits"] is not None and clk.monotonic() - _QUALITY["at"] < QUALITY_TTL_SECONDS:
        return _QUALITY["limits"]
    try:
        from shared.contracts import risk_rules
        limits = (risk_rules.load_config()[0] or {}).get("option_quality") or {}
    except Exception:  # noqa: BLE001 - judged as "limit missing" (NO_QUOTE), never as OK
        _log.warning("option_quality_unreadable", exc_info=True)
        limits = {}
    _QUALITY.update(at=clk.monotonic(), limits=limits if isinstance(limits, dict) else {})
    return _QUALITY["limits"]


def _leg_side(given, tradingsymbol) -> str | None:
    """CE / PE of an option leg: the given side, else its tradingsymbol's suffix (_option_leg's own rule). T-3111: a row
    read while the instrument list is not loaded (just after a restart) has no option_type."""
    side = str(given or "").upper()
    symbol = str(tradingsymbol or "").upper()
    return side if side in ("CE", "PE") else symbol[-2:] if symbol[-2:] in ("CE", "PE") else None


def _with_side(quote: dict, tradingsymbol) -> dict:
    """T-3111 (6 Nov 10:35:13: all 6 open legs "contract not found in the live option chain" for one pass after the ideas
    restart): chain_from_contract_quote files the leg under the quote's option_type. A quote without one made a chain the
    contract could not be found in, whatever the book said; the side comes from the tradingsymbol then."""
    side = _leg_side(quote.get("option_type"), tradingsymbol)
    return quote if side == quote.get("option_type") else {**quote, "option_type": side}


def _watch_subject(subject: str, answer, built: dict, now: datetime, **meta) -> dict:
    """T-1335: one liquidity-watch input (alerts.facts.liquidity_watch): the judged quote and whether its read is fresh."""
    from ideas.ideas import liquidity
    fresh, why, age = liquidity.read_state(answer, now)
    return {"subject": subject, "quote": built, "fresh": fresh, "why": why, "age_s": age, **meta}


async def _exit_values(state: dict, quotes, now: datetime, watch: bool = False) -> None:
    """T-976: ``exit_value`` (liquidity.exit_value) on every open option row, plus that quote's exit facts. ONE batched
    read (the option gate's own path: engine WebSocket first, then one Insight request, shared TTL cache) for the open
    legs AND the pending cards' contracts, so the annotation that follows finds the cards in the cache and this read
    still sends one request. Never raises: a failed read gives every row its labelled LTP fallback with the reason.

    T-1267: the GET passes the no-wait read (liquidity.read_without_waiting): a quote served from the cache says so in
    ``exit_value.quote_read`` (WEBSOCKET | CACHE | STALE_CACHE, cache age) and an expired one is ``stale``; its age
    from the exchange timestamp (``age_s``) and the LTP fallback past the limit are unchanged (never shown as live).

    T-1335 (owner 22 Oct 13:45: "kept under check and watch for liquidity"): the legs are judged with risk.yaml
    option_quality (was {}), and ``state["liquidity_watch"]`` lists every open option leg and pending option card judged
    from the SAME answers (no other quote request), for the worker pass's liquidity alerts. ``watch`` (the worker pass)
    also reads the cards when no leg is open: the annotation that follows then finds them in the cache."""
    from ideas.ideas import liquidity
    rows = [r for r in state.get("active") or [] if _option_leg(r)]
    cards = [(item, (item.get("payload") or {}).get("contract")) for item in state.get("pending") or []]
    cards = [(item, c) for item, c in cards if isinstance(c, dict) and c.get("tradingsymbol")
             and (item.get("payload") or {}).get("idea_id")]
    state["liquidity_watch"] = []
    if not rows and not (watch and cards):
        return
    contracts = [{"tradingsymbol": str(r["tradingsymbol"]).upper(), "instrument_token": r.get("instrument_token"),
                  "lot_size": r.get("lot_size"), "strike": r.get("strike"),
                  "option_type": _leg_side(r.get("option_type"), r["tradingsymbol"])} for r in rows]
    contracts += [c for _, c in cards]
    try:
        answers = await quotes(contracts)
        failed = None
    except Exception as exc:  # noqa: BLE001 - every row then says why (labelled LTP fallback)
        answers, failed = {}, f"option quote read failed ({type(exc).__name__})"
    limits = option_quality()
    from ideas.alerts import config as alert_config, facts as alert_facts
    hard_factor = float((alert_config.load().get("liquidity") or {}).get("hard_spread_factor") or 1.0)
    missing = failed or "no live quote came back for this contract in this read"
    for row in rows:
        answer = (answers or {}).get(str(row["tradingsymbol"]).upper())
        if answer is None:
            answer = (None, missing)
        row["exit_value"] = liquidity.exit_value(row, answer, now)
        quote = answer[0] if isinstance(answer, tuple) and isinstance(answer[0], dict) else None
        read = quote.get("cache_read") if quote else None
        if isinstance(read, dict) and isinstance(row["exit_value"], dict):
            row["exit_value"]["quote_read"] = read
            row["exit_value"]["stale"] = read.get("read") == "STALE_CACHE"
        built = liquidity.build_quote(liquidity.chain_from_contract_quote(_with_side(quote, row["tradingsymbol"]),
                                                                          row.get("underlying") or "")
                                      if quote else None,
                                      {"tradingsymbol": row["tradingsymbol"], "lot_size": row.get("lot_size")},
                                      limits, now)
        if quote is None:
            built["reasons"] = [answer[1] if isinstance(answer, tuple) and answer[1] else "no live quote"]
            built["facts"] = liquidity.quote_facts(built)
        row["exit_liquidity"] = {"facts": built["facts"], "as_of": built.get("as_of"), "source": built.get("source"),
                                 "verdict": built.get("verdict")}
        row["exit_read"] = alert_facts.exit_read(built if quote else None, hard_factor)   # T-3201: a field of the position's state line
        key = str(row.get("position_id") or row.get("key") or "")
        if key:
            state["liquidity_watch"].append(_watch_subject(
                f"pos:{key}", answer, built, now, position_id=key, tradingsymbol=row.get("tradingsymbol"),
                symbol=row.get("underlying"), title=row.get("name"), category="PERSONAL_TRADE"))
    for item, contract in cards:
        answer = (answers or {}).get(str(contract["tradingsymbol"]).upper()) or (None, missing)
        quote = answer[0] if isinstance(answer, tuple) and isinstance(answer[0], dict) else None
        pay = item.get("payload") or {}
        built = liquidity.build_quote(liquidity.chain_from_contract_quote(quote, pay.get("symbol") or "")
                                      if quote else None, contract, limits, now)
        state["liquidity_watch"].append(_watch_subject(
            f"idea:{pay['idea_id']}", answer, built, now, idea_id=pay["idea_id"],
            tradingsymbol=contract.get("tradingsymbol"), symbol=pay.get("symbol") or item.get("symbol"),
            title=item.get("title"), category=item.get("category")))


def record_shown_cards(store, state: dict, cfg: dict, now: datetime) -> int:
    """T-1345: the alert journal (idea_alert_snapshots, ideas/journal.record_first_shown) for every entry card of the
    queue: the first worker pass that sees a pending entry card (within early_exit.yaml worker_interval_seconds of core
    putting it up; the Desk shows the same queue) records when, the idea's price and the live quote this pass judged
    for the card's contract (the liquidity watch's build_quote with risk.yaml option_quality, the option gate's own
    rule). First write wins, so each alert is written once. Root cause: T-494 added the writer, documented as "called
    once per annotated pending entry card", but no production code ever called it, and T-442 (17 Oct) later made every
    GET read-only, so the inbox read it was meant for cannot write. Recording only: nothing reads it to decide. Returns
    rows written; never raises into the pass."""
    from ideas.ideas import journal
    quotes = {s["idea_id"]: s["quote"] for s in state.get("liquidity_watch") or []
              if str(s.get("subject") or "").startswith("idea:") and s.get("idea_id")}
    notices = _notice_events()
    written = 0
    for item in state.get("pending") or []:
        idea_id = (item.get("payload") or {}).get("idea_id")
        if not idea_id or queue_kind(item, cfg) != "entry" or _event_type(item) in notices:
            continue
        try:
            written += bool(journal.record_first_shown(store, {**item, "liquidity": quotes.get(idea_id)}, now))
        except Exception:  # noqa: BLE001 - recording only; retried on the next pass (first write wins)
            _log.warning("alert_snapshot_failed event_id=%s", item.get("event_id"), exc_info=True)
    return written


def _desk_actions(store, lanes: dict[str, list[dict]], now: datetime, writes: bool) -> dict:
    """_stamp_desk, then each row's read-time readiness facts (card_readiness.NOW_KEY, desk_action's input, rebuilt by
    the card annotation on every build) leave the served row: the Desk reads the stamped fields (5 Nov evening, T-566
    size budget: the NIFTY-day check rode on every row twice)."""
    from ideas.ideas.card_readiness import NOW_KEY
    try:
        return _stamp_desk(store, lanes, now, writes)
    finally:
        for rows in lanes.values():
            for item in rows or []:
                if isinstance(item, dict):
                    item.pop(NOW_KEY, None)


def _lane_setups(store, session: str) -> list[dict]:
    """T-3405: the session's options lane triggers for why_none (option_lane.record.session_setups); none when the lane
    log cannot be read (the count then covers the queue rows only, as before)."""
    try:
        from ideas.ideas.option_lane import record as lane_record
        return lane_record.session_setups(store, session)
    except Exception:  # noqa: BLE001 - a count only: the queue rows are still counted
        _log.warning("lane_setups_unreadable", exc_info=True)
        return []


def _stamp_desk(store, lanes: dict[str, list[dict]], now: datetime, writes: bool) -> dict:
    """T-2111: stamp every queue row with its desk_action (ideas/ideas/desk_action.py, the one rule). A TAKE row's
    ready_since is the first firing of its READY_TO_TAKE alert (read here on every build); the worker pass (``writes``,
    LIVE only, never a GET: T-442) reports new TAKE rows to the one alert service first, so the transition sounds once.
    An unreadable alert store leaves ready_since None and never changes a row's action. Returns queue.why_none
    (T-2431: today's setups counted by the step of that rule that stopped them, every segment)."""
    from ideas.alerts import service as alert_service
    from ideas.ideas import desk_action
    session = now.astimezone(IST).date().isoformat()

    def ready() -> dict:
        try:
            with store.connect() as conn:
                return alert_service.ready_alerts(conn, session) if alert_service.has_tables(conn) else {}
        except Exception:  # noqa: BLE001 - "Ready since" is unknown, the row's action is unchanged
            _log.warning("ready_alerts_unreadable", exc_info=True)
            return {}
    seen: list = []
    desk_action.stamp(lanes, ready(), seen=seen)
    live_pass = writes and getattr(store, "mode", "LIVE") == "LIVE"
    if live_pass:
        # T-3549: every row is one observation of the alert lifecycle (ideas/alerts/lifecycle.py): a TAKE row sounds only
        # after its confirmation step, and a sent alert's later change is an update row, never a removal
        try:
            with store.connect() as conn:
                moved = alert_service.lifecycle_in(conn, seen, now, getattr(store, "change_bus", None))
            _send_streak(store, bool(moved.get("SEND_FAILED")))
            if moved.get("READY"):
                seen.clear()
                desk_action.stamp(lanes, ready(), seen=seen)
        except Exception:  # noqa: BLE001 - retried on the next pass (one alert per idea and session)
            _log.warning("alert_lifecycle_pass_failed", exc_info=True)
            _send_streak(store, True)
        # T-3611 step 5: the sent alerts' news context in the background (never waits for the AI service)
        from ideas.alerts import news_context
        news_context.kick(store, now)
        # T-3651: the sent alerts' second opinion (fact log + ai score) in the background, after the alert is out
        from ideas.alerts import second_opinion
        second_opinion.kick(store, now)
    why = desk_action.why_none(seen, now, _lane_setups(store, session))
    if (ended := _stamp_lifecycle(store, lanes, session)):
        why["lifecycle_rows"] = ended
    if live_pass:   # T-3111: why_none lived only in this read; the verdict and failing check are kept when they change
        from ideas.ideas import quiet_log
        session = now.astimezone(IST).date()
        quiet_log.record_verdicts(store, [(i, g) for i, g in seen if desk_action._row_day(i) == session], why, now)
    return why


# review A F-19: a confirmed "ready" alert that could not be sent (lifecycle_in SEND_FAILED), or a lifecycle pass that
# failed, on this many worker passes in a row is a monitoring alert (READY_SEND_CAUSE), not only a log line. An
# engineering count (one pass may be a passing store lock), not a market value
SEND_FAILED_PASSES = 2
READY_SEND_CAUSE = "READY_ALERT_NOT_SENT"
# review A F-12: the options alert lane failed on this many one-minute closes in a row (option_lane.live.LiveLane sets
# store.option_lane_failed_closes; 0 after a close that finished): the monitoring alert, cleared by a finished close
LANE_FAILED_CLOSES = 2
LANE_FAILED_CAUSE = "OPTION_LANE_FAILED"
LANE_STALLED_CAUSE = "OPTION_LANE_STALLED"   # store.option_lane_stalled: a lane run past live.STALL_S


def _send_streak(store, failed: bool) -> None:
    """Worker passes in a row whose confirmed alert was not sent (store.ready_send_failures; 0 after a clean pass)."""
    streak = int(getattr(store, "ready_send_failures", 0) or 0) + 1 if failed else 0
    store.ready_send_failures = streak
    if failed:
        _log.warning("ready_alert_not_sent passes_in_a_row=%d", streak)


def _stamp_lifecycle(store, lanes: dict[str, list[dict]], session: str) -> list[dict]:
    """T-3549: each queue row of an idea with a lifecycle track carries ``lifecycle`` {state, words, since, sent_at}
    (the Desk says "Confirming", "No longer takeable since 10:08: ..." instead of a silent flip). Returns the session's
    ideas whose alert was sent and whose row has left the queue (queue.why_none.lifecycle_rows), so the Desk keeps them
    with their last state. Read only; an unreadable store leaves the rows as they are."""
    from ideas.alerts import lifecycle, service as alert_service
    from ideas.ideas import desk_action
    from ideas.alerts import news_context
    try:
        with store.connect() as conn:
            found = alert_service.tracks(conn, session)
            # T-3611 step 5: each sent alert's news context (a labelled warning, never the row's status)
            news = news_context.views(conn, [t["alert_id"] for t in found.values() if t.get("alert_id")])
            # T-3651: each sent alert's second-opinion badge, precomputed (no score yet: "measuring"; switch off: none)
            from ideas.alerts import second_opinion
            opinions = second_opinion.views(conn, [t["alert_id"] for t in found.values() if t.get("alert_id") and t.get("sent_at")])
    except Exception:  # noqa: BLE001 - the rows keep their own verdict; the next build reads it again
        _log.warning("alert_lifecycle_unreadable", exc_info=True)
        return []
    listed = set()
    for lane in desk_action.LANES:
        for item in lanes.get(lane) or []:
            idea_id = str(desk_action._pay(item).get("idea_id") or "") if isinstance(item, dict) else ""
            if idea_id in found:
                t = found[idea_id]
                item["lifecycle"] = {"state": t["state"], "words": t["words"], "since": t["since"], "sent_at": t["sent_at"],
                                     "episode": int(t.get("episode") or 1), "first_sent_at": t.get("first_sent_at")}
                if t.get("alert_id") in news:
                    item["news_context"] = news[t["alert_id"]]
                if t.get("alert_id") in opinions:
                    item["second_opinion"] = opinions[t["alert_id"]]
                listed.add(idea_id)
    return [
        {"idea_id": idea_id, "label": t["label"], "state": t["state"],
         "status": (lifecycle.READY_AGAIN if t["state"] == lifecycle.READY and int(t.get("episode") or 1) > 1
                    else lifecycle.STATUS_WORD[t["state"]]),
         "words": t["words"], "since": t["since"], "sent_at": t["sent_at"], "news_context": news.get(t.get("alert_id")),
         "second_opinion": opinions.get(t.get("alert_id"))}
        for idea_id, t in sorted(found.items(), key=lambda kv: str(kv[1].get("since") or ""), reverse=True)
        if idea_id not in listed and t["sent_at"]]


def _book(store, today) -> dict | None:
    """T-2689 (2 Nov 2026: 99 of 104 activations bullish, one NIFTY dip stopped half the book): today's triggered ideas
    by direction, {bullish, bearish, unknown, text "today: 99 bullish / 5 bearish"} (market_now.book_count over
    IdeaStore.triggered_today). None when the store cannot be read (the Desk then shows no count, never zero)."""
    from ideas.ideas import market_now
    try:
        return market_now.book_count(store.triggered_today(today))
    except (sqlite3.Error, AttributeError):
        _log.warning("book_count_unreadable", exc_info=True)
        return None


def _proven_types(store) -> dict:
    """T-2688 (owner 2 Nov night: idea types are watch only until proven): {proven, text} naming the idea types that
    card_readiness.type_proof proves (T-2878: the same verdict as every card; the one paper ledger and the backtest rows
    the page route kept). Unreadable rules or ledger: 'unknown', every card watch only (the card rule fails closed the
    same way)."""
    from ideas.ideas import card_readiness, type_lifecycle
    from shared.contracts.ideas_params import load_params
    try:
        cfg = card_readiness.settings(load_params())
    except Exception:  # noqa: BLE001 - unreadable rules: every entry card is held (card_annotation.mark_readiness)
        _log.warning("card_readiness_rules_unreadable", exc_info=True)
        cfg = None
    records = card_readiness.type_records(getattr(store, "database_path", None))
    out = card_readiness.proven_types(records, type_lifecycle.kept_families(), cfg)
    # T-2642 Part 8: every idea type's lifecycle stage for the card's evidence ("Paper testing: 23 of 30 ideas, ...")
    try:
        out["stages"] = type_lifecycle.desk_stages(records, cfg)
    except Exception:  # noqa: BLE001 - information only: no stage line, the proven line above is unchanged
        _log.warning("idea_type_stages_unreadable", exc_info=True)
        out["stages"] = {}
    return out


def _report_liquidity(store, subjects: list[dict] | None, now: datetime) -> None:
    """T-1335: the liquidity watch reported to the one alert service (worker pass only, never a GET)."""
    from ideas.alerts import service as alert_service
    try:
        with store.connect() as conn:
            alert_service.report_liquidity_in(conn, subjects or [], now, getattr(store, "change_bus", None))
    except Exception:  # noqa: BLE001 - retried on the next pass
        _log.warning("liquidity_watch_report_failed", exc_info=True)


async def build_monitor(store,tracker_url: str | None, catalogue: tuple, annotate: Callable[[list], Awaitable[None]],
                        segment: str | None = None, now: datetime | None = None,
                        persist_early_exit: bool = False, bookkeeping: bool | None = None,
                        quotes: Callable[[list], Awaitable[dict]] | None = None) -> dict:
    """GET /api/ideas/monitor body (§3).
    ``quotes`` (T-976): liquidity.prefetch_contract_quotes. With it every open option position carries ``exit_value``
    (the exit at the fresh best bid, LTP only as a labelled fallback); without it (tests) the rows are unchanged. T-1267:
    the browser GET passes the no-wait form (cache / WebSocket only, one background refresh); the worker pass passes the
    waiting form, so it refreshes the cache the GET reads. Timed as build.exit_values.
    ``persist_early_exit`` is True only for the server-side early-exit worker (early_exit.run_once, every
    worker_interval_seconds): that pass alone writes, running the lapse sweep, link lapses, auto-link and link closing
    first and filing early-exit warnings. T-442: the browser GET (False) never writes anything; it shows due lapses of
    queue items and waiting links as the sweep would store them (project_lapses / project_link_lapses) and leaves
    auto-link and link closing to that worker pass. ``bookkeeping`` (default: ``persist_early_exit``) runs those
    bookkeeping writes without filing early-exit warnings (tests of the link mechanics).

    T-262: every synchronous part (config read, SQLite reads and writes, early-exit evaluation, the version hash) runs
    in a worker thread, in the same order as before; only the Tracker read and ``annotate`` (both async) run on the
    event loop. The loop is never held for the whole read, so /health and other requests answer while it runs.

    T-1501 / T-1148: a GET build (no writes) annotates inside liquidity.build_read, so its card quote read takes the
    engine stream and the cache and starts at most one background REST batch; it never waits for Insight (23 Oct:
    522 of 755 slow builds spent the full 0.8 s cap there). The worker pass still makes the waiting read."""
    rows, loaded_at = catalogue if catalogue else (None, None)
    writes = persist_early_exit if bookkeeping is None else bookkeeping
    # T-262: the Tracker read (0.2-0.4 s live) runs while the lapse sweep runs in its thread; the sweep never uses the
    # positions, so the order of the bookkeeping is unchanged. The timeout comes from the same config, read first.
    # T-866: each step is timed (stage_timing; a no-op unless the caller started a build's stage dict)
    cfg = await asyncio.to_thread(stage_timing.timed, "build.config", load_monitoring)

    async def tracker():
        t = stage_timing.clock()
        try:   # T-2263: a GET build (no writes) joins an identical Tracker read in flight
            with shared_tracker_read() if not writes else contextlib.nullcontext():
                return await tracker_positions(tracker_url, cfg["tracker_timeout_seconds"])
        finally:
            stage_timing.lap("build.tracker", t)
    (cfg, now), (body, tracker_reason) = await asyncio.gather(
        asyncio.to_thread(stage_timing.timed, "build.prepare", _monitor_prepare, store, now, rows, cfg,
                          writes), tracker())
    state = await asyncio.to_thread(stage_timing.timed, "build.read", _monitor_read, store, cfg, now, rows, body,
                                    persist_early_exit, writes)
    if writes and getattr(store, "mode", "LIVE") == "LIVE":   # T-1187: the worker pass only, never a GET
        await asyncio.to_thread(report_monitoring, store, state, tracker_reason, now)
    if quotes is not None:
        t = stage_timing.clock()
        try:
            await _exit_values(state, quotes, now, watch=writes)
        finally:
            stage_timing.lap("build.exit_values", t)   # T-1267: the stage the 21 Oct log could not name
        if writes and getattr(store, "mode", "LIVE") == "LIVE":   # T-1335: the worker pass only, never a GET
            await asyncio.to_thread(stage_timing.timed, "build.liquidity_watch", _report_liquidity, store,
                                    state.get("liquidity_watch"), now)
    if writes and getattr(store, "mode", "LIVE") == "LIVE":   # T-1345: the worker pass only, never a GET (T-442)
        await asyncio.to_thread(stage_timing.timed, "build.alert_snapshots", record_shown_cards, store, state, cfg, now)
    state["writes"] = writes   # T-2111: only the worker pass reports a TAKE transition to the alert service
    if writes:
        await annotate(state["pending"])
        state["held_quotes"] = await held_display_quotes(store, cfg, now)
    else:   # T-1501 / T-1148: a Desk build's card quotes come from the stream and the cache, never a REST wait
        from ideas.ideas import liquidity
        with liquidity.build_read():
            await annotate(state["pending"])
            state["held_quotes"] = await held_display_quotes(store, cfg, now)
    return await asyncio.to_thread(stage_timing.timed, "build.finish", _monitor_finish, store, cfg, now, rows, loaded_at,
                                   segment, tracker_reason, state)


def _monitor_prepare(store, now: datetime | None, rows, cfg: dict | None = None,
                     writes: bool = False) -> tuple[dict, datetime]:
    """Config, clock, then (the worker pass only, T-442) the lapse sweep and link lapses."""
    cfg = cfg or load_monitoring()
    now = now or clock()
    if writes:
        stage_timing.timed("build.prepare.sweep", sweep, store, now, rows, cfg)
        stage_timing.timed("build.prepare.lapse_waiting", lapse_waiting, store, now, cfg, rows)
        stage_timing.timed("build.prepare.alert_expiry", _expire_alerts, store, now)   # T-911
        if getattr(store, "mode", "LIVE") == "LIVE":   # T-2126: the watchdog's service incidents -> critical alerts
            from ideas.alerts import ops_facts
            stage_timing.timed("build.prepare.service_alerts", ops_facts.report_from_watchdog, store, now)
    return cfg, now


def _expire_alerts(store, now: datetime) -> int:
    """T-911: open alerts past their TTL become history (the one alert service; worker pass only, never a GET)."""
    from ideas.alerts import service as alert_service
    try:
        with store.connect() as conn:
            return alert_service.expire_due(conn, now)
    except Exception:  # noqa: BLE001 - expiry is bookkeeping: the read side already treats a due alert as expired
        _log.warning("alert_expiry_failed", exc_info=True)
        return 0


def _report_desk_checks(store, active: list[dict] | None, now: datetime) -> None:
    """T-911: the Desk's stale-price / approaching checks are reported to the one alert service on the worker pass (the
    GET path only previews them, T-442). Never raises into the monitor build."""
    from ideas.alerts import service as alert_service
    try:
        with store.connect() as conn:
            alert_service.report_derived_in(conn, active, now, getattr(store, "change_bus", None))
    except Exception:  # noqa: BLE001 - a failed report is retried on the next pass; the GET preview still shows it
        _log.warning("desk_check_report_failed", exc_info=True)


def monitoring_causes(store, state: dict, tracker_reason: str | None) -> list[str]:
    """T-1187: why this pass could not watch approved trades (or, T-3111, could not read its rules). POSITIONS_UNREADABLE: the Tracker read failed while an
    approved idea is waiting or bought; APPROVED_DATA_STALE: every bought approved idea's price is stale (a single stale
    position is QUOTE_STALE, its own Desk check); READY_ALERT_NOT_SENT (review A F-19): a confirmed alert was not sent
    on SEND_FAILED_PASSES worker passes in a row; OPTION_LANE_FAILED (review A F-12): the options alert lane failed on
    LANE_FAILED_CLOSES closes in a row; OPTION_LANE_STALLED: one lane run still going past option_lane.live.STALL_S."""
    causes = []
    # T-3111: rules that could not be read inside the last save (IdeaStore.last_save.rules_unreadable): it saved with those
    # rules off. Named here, so it is an alert until a save reads them again, never only a line nobody reads.
    causes += [f"RULES_UNREADABLE: {name}" for name in (getattr(store, "last_save", None) or {}).get("rules_unreadable") or []]
    if tracker_reason and store.links(states=("WAITING_ENTRY", "ENTERED")):
        causes.append("POSITIONS_UNREADABLE")
    approved = [r for r in state.get("active") or [] if r.get("link") and not r.get("closing")]
    if approved and all(r.get("quote_stale") for r in approved):
        causes.append("APPROVED_DATA_STALE")
    if int(getattr(store, "ready_send_failures", 0) or 0) >= SEND_FAILED_PASSES:   # review A F-19
        causes.append(READY_SEND_CAUSE)
    if int(getattr(store, "option_lane_failed_closes", 0) or 0) >= LANE_FAILED_CLOSES:   # review A F-12
        causes.append(LANE_FAILED_CAUSE)
    if getattr(store, "option_lane_stalled", False) is True:   # review A F-12
        causes.append(LANE_STALLED_CAUSE)
    return causes


def report_monitoring(store, state: dict | None, tracker_reason: str | None, now: datetime,
                      causes: list[str] | None = None) -> None:
    """T-1187: report this pass's monitoring health (``causes`` given, else read from the pass) to the one alert
    service. Never raises into the monitor build or the worker loop."""
    from ideas.alerts import service as alert_service
    try:
        causes = monitoring_causes(store, state or {}, tracker_reason) if causes is None else causes
        with store.connect() as conn:
            if alert_service.has_tables(conn):
                alert_service.report_monitoring_in(conn, causes, now, getattr(store, "change_bus", None))
    except Exception:  # noqa: BLE001 - retried on the next pass
        _log.warning("monitoring_report_failed", exc_info=True)


def _monitor_read(store, cfg: dict, now: datetime, rows, body: dict | None, persist_early_exit: bool,
                  writes: bool | None = None) -> dict:
    """Auto-link, link closing and the active / closed / waiting rows, then the pending queue rows to annotate."""
    writes = persist_early_exit if writes is None else writes
    today = now.astimezone(IST).date()
    positions = list(body["items"]) if body else []
    by_id = {p["id"]: p for p in positions if p.get("id")}
    ambiguous: dict[str, list[str]] = {}
    alerted: dict[str, dict] = {}
    if body is not None and writes:   # T-442: link writes belong to the worker pass, never to a GET
        ambiguous, alerted = link_positions(store, positions, now, cfg)
        close_links(store, by_id, now, cfg)
        report_overdue(store, by_id, now)
    elif body is not None and cfg["auto_link"]:   # a GET only shows what the worker pass will do
        alerted = alert_matches(store, positions, now, cfg)

    t = stage_timing.clock()   # T-1316: sub-stage timers (build.read.*) name where the read time goes
    links = store.links()
    lapsed_links = set() if writes else project_link_lapses(store, links, now, cfg, rows)
    stage_timing.lap("build.read.links", t)
    t = stage_timing.clock()
    entered = {link["position_id"]: link for link in links if link["state"] == "ENTERED" and link.get("position_id")}
    waiting_links = [link for link in links if link["state"] == "WAITING_ENTRY"]
    # T-262: compact events (every event and its type kept; only message texts and heavy detail keys left out). This
    # read uses the idea's own fields, its contract and its event types only, so the body is unchanged.
    today_ideas = store.ideas(limit=5000, session=today.isoformat(), events="compact")
    ideas = {i["idea_id"]: i for i in today_ideas}
    ideas.update(store.ideas_by_id({link["idea_id"] for link in links if link["idea_id"] not in ideas}))
    approved_ideas = {link["idea_id"] for link in links if link["state"] in ("WAITING_ENTRY", "ENTERED")}
    stage_timing.lap("build.read.ideas", t)
    t = stage_timing.clock()

    active = None
    closed_today = None
    if body is not None:
        sync_at = _parse((body.get("sync") or {}).get("last_sync_at"))
        age = round((now - sync_at).total_seconds(), 1) if sync_at else None
        open_by_kind: dict = {}
        linger = timedelta(seconds=cfg["closed_linger_seconds"])
        chase_lim = _chase_limits()
        active = []
        for position in sorted(positions, key=_sort_key):
            closing = False
            if position.get("status") != "OPEN":
                closed_at = _parse(position.get("closed_at"))
                if not (linger and closed_at and now - closed_at <= linger):
                    continue
                closing = True
            link = entered.get(position["id"])
            idea = ideas.get(link["idea_id"]) if link else None
            hint = None
            if link is None:
                matches = sorted(i["idea_id"] for i in today_ideas
                                 if (i.get("contract") or {}).get("tradingsymbol") == position.get("tradingsymbol")
                                 and i["idea_id"] not in approved_ideas)
                if matches:
                    # 9 Oct (demo review): an idea the user approved whose link lapsed / was skipped is never called
                    # "not approved"; the note says what happened to the approval instead.
                    ended = [link for link in links if link["idea_id"] in matches
                             and link["state"] in ("LAPSED", "SKIPPED", "CLOSED")]
                    note = "matches an idea (not approved)"
                    if ended:
                        last = max(ended, key=lambda link: link.get("updated_at") or "")
                        what = ("you skipped it" if last["state"] == "SKIPPED" else
                                "its earlier trade is closed" if last["state"] == "CLOSED" else
                                f"link {last.get('state_reason') or 'lapsed'} before this buy")
                        note = f"matches an idea you approved ({what}); not linked"
                    hint = {"idea_ids": matches, "note": note}
                found = alerted.get(position["id"])
                if found is not None:   # T-1338: why an alerted idea's exact contract did (not yet) link
                    hint = {"idea_ids": found.get("idea_ids") or [found["idea_id"]],
                            "note": found["reason"] if found["state"] == "UNLINKED" else
                            "matches the idea alerted on this exact contract: it links automatically on the next "
                            "monitor pass (not approved)"}
            quote_contract = _position_quote_contract(position, rows) if position.get("kind") == "OPTION" else {}
            contract = _position_contract({**position, **quote_contract}, rows, today)
            levels = position.get("levels") or {}
            events = position.get("events") or []
            active.append({
                "key": position["id"], "position_id": position["id"],
                # T-3313: the Kite account the Tracker named (only when more than one is registered)
                **({"account": position["account"]} if isinstance(position.get("account"), dict) else {}),
                "source": "MIA_IDEA" if link else "PERSONAL",
                "source_label": ("Idea · adopted after entry" if link and any(
                    event.get("to") == "ENTERED" and "adopted after entry" in str(event.get("note") or "").lower()
                    for event in link.get("history") or []) else
                    "Idea · linked automatically (alerted, not approved)" if link["link_basis"] == "AUTO_ALERT" else
                    f"Idea · linked {'auto' if link['link_basis'] == 'AUTO_SYMBOL' else 'manual'}")
                if link else "Personal" if hint else OWN_TRADE_LABEL,
                # T-1035 slice 1: a position with no idea link has no plan behind it (adding one is the follow-up)
                "plan_state": "IDEA_PLAN" if link else "NO_PLAN", "plan_words": None if link else NO_PLAN_WORDS,
                "name": position.get("display_name") or position.get("tradingsymbol"),
                "tradingsymbol": position.get("tradingsymbol"), "exchange": position.get("exchange"),
                "instrument_token": quote_contract.get("instrument_token") or position.get("instrument_token"),
                "strike": quote_contract.get("strike"), "option_type": quote_contract.get("option_type"),
                "kind": position.get("kind"), "side": position.get("side"), "underlying": position.get("underlying"),
                "quantity": position.get("quantity"), "lots": position.get("lots"),
                "lot_size": quote_contract.get("lot_size") or position.get("lot_size"),
                "avg_price": position.get("avg_price"), "ltp": position.get("ltp"), "quote_age_seconds": age,
                # T-1327: the Tracker's one price block for this leg (source, its own time, age, label): the same
                # price and age the 1 s price feed (/personal/prices) serves; quote_age_seconds stays the sync's age
                "price": position.get("price"),
                # 8 Oct 2026: outside the session an old quote is the last price at the close, not STALE (the Tracker's
                # quote.state for personal legs when it says so; else the session schedule). Unknown session = as before.
                **_quote_state(position, age, cfg, now, open_by_kind),
                "pnl": position.get("pnl"), "pnl_pct": position.get("pnl_pct"),
                # T-253: fills-basis figures passed through from the Tracker (never recomputed here)
                "realised": position.get("realised"), "unrealised": position.get("unrealised"),
                "leg_pnl": position.get("leg_pnl"), "pnl_basis": position.get("pnl_basis"),
                "avg_basis": position.get("avg_basis"), "leg_no": position.get("leg_no"),
                "anchor_entry": position.get("anchor_entry"), "sizing": position.get("sizing"),
                # 8 Oct 2026: passed through (additive) so the desk can say NRML / carried overnight
                "product": position.get("product"), "time_facts": position.get("time_facts"),
                # T-2100: the contract expiry (the carried-plan facts and the early-exit time stop rule read it)
                "expiry": position.get("expiry"),
                "display_name": position.get("display_name"),
                "broker_gtt": position.get("broker_gtt"),
                "risk_now": position.get("risk_now"), "product_reconciliation": position.get("product_reconciliation"),
                # T-1311: SL is core's own stop (rule / adopted plan, trailed) on every view and every stop check; the
                # risk stop (the farther of core / your own / your GTT stop, for the money at risk) is its own field and
                # your GTT levels are in level_sources.yours. Before, current_stop WAS the risk stop, so a GTT stop could
                # show as SL and drive STOP_APPROACHING.
                "stop": levels.get("stop"), "current_stop": levels.get("current_stop"),
                "current_stop_source": "MIA_RULE" if levels.get("current_stop") is not None else None,
                "risk_stop": (position.get("risk_now") or {}).get("stop"),
                "risk_stop_source": (position.get("risk_now") or {}).get("stop_source"),
                "level_sources": position.get("level_sources"),
                "trailing_stop": levels.get("trailing_stop"), "targets": levels.get("targets") or [],
                "levels_status": levels.get("status"), "verdict": position.get("verdict"),
                # T-3356: the Tracker's protective-hedge mark (group, BASE / PROTECTION), passed through
                "hedge": position.get("hedge"),
                # 9 Oct rehearsal: ONE trade R for an open leg, the Tracker's (risk_now.r_multiple_now, from its anchor
                # entry and the stop recorded at entry); the desk never recomputes it from the average and rule stop.
                "r_multiple_now": (position.get("risk_now") or {}).get("r_multiple_now"),
                "r_multiple_basis": (position.get("risk_now") or {}).get("r_multiple_basis"),
                "last_alert": ({"type": events[-1].get("type"), "at": events[-1].get("at")} if events else None),
                "alerts": events,
                "contract_state": contract["state"] if contract else None,
                "contract_reason": contract["reason"] if contract else None,
                "opened_at": position.get("opened_at"), "first_seen": position.get("first_seen"),
                "opened_at_basis": position.get("opened_at_basis"), "status": position.get("status"),
                "closing": closing,
                "link": ({"link_id": link["link_id"], "idea_id": link["idea_id"], "basis": link["link_basis"],
                          "entered_at": link["entered_at"], "attribution": link["attribution"],
                          "adopted_after_entry": any(
                              event.get("to") == "ENTERED" and "adopted after entry" in str(event.get("note") or "").lower()
                              for event in link.get("history") or [])} if link else None),
                "idea": _idea_summary(idea), "execution_comparison": execution_comparison(idea, position),
                # T-1186 (spec 8.4): the deterministic evidence state of this trade against its linked idea
                "evidence": {**evidence_state(position, link_association(link), idea),
                             "record": trade_evidence_log.record_url(position["id"])},   # T-2591: its own record, read-only
                "hint": hint, "link_candidates": ambiguous.get(position["id"], []),
                "idea_stop": inherited_idea_stop(position, link, links, ideas),
                "chase": position_chase(position, idea if link else _matched_idea(hint, ideas), chase_lim)})
        # T-331 (R-096): additive `early_exit: {active, history}` per row; LIVE only, never raises into this read.
        stage_timing.lap("build.read.active", t)
        if getattr(store, "mode", "LIVE") == "LIVE":
            stage_timing.timed("build.read.early_exit", early_exit.annotate_positions, store, active, by_id, now,
                               persist=persist_early_exit)
            if writes:   # T-1471: positions unread (no Tracker body) = None, so no open check is called closed
                _report_desk_checks(store, active if body is not None else None, now)
                if body is not None:   # T-2591: each changed assessment into its own record (worker pass only)
                    trade_evidence_log.record(store, active, now)
        t = stage_timing.clock()
        # T-253 (FT-02): the Tracker's single day summary (fills basis); nothing is recomputed from averages here.
        day = body.get("day") or {}
        # an older Tracker without `day`: the count of closed rows, P&L unknown (never recomputed from averages)
        closed_count = day.get("trades") if "trades" in day else sum(1 for p in positions if p.get("status") == "CLOSED")
        closed_today = {"count": closed_count, "gross_pnl": day.get("realised"),
                        "basis": "gross, FIFO from fills (a trade is a completed leg); costs not included",
                        "day": day or None}
        # T-254: the closed rows themselves (newest close first) for the collapsed "Closed today" list.
        # T-620 (D-04): every P&L figure of a row is the Tracker's per-leg contract, copied through (gross, charges
        # and net since entry and today, each with its basis or reason); `pnl` / `net_pnl` / `charges` are aliases of
        # the contract's since-entry figures, so the desk and Personal trades show the same numbers. Nothing is
        # recomputed here.
        closed_today["items"] = sorted(
            ({"key": p["id"], "name": p.get("display_name") or p.get("tradingsymbol"),
              "tradingsymbol": p.get("tradingsymbol"), "side": p.get("side"), "quantity": p.get("quantity"),
              "lot_size": p.get("lot_size"),
              "avg_price": p.get("avg_price"), "exit_price": p.get("exit_price"), "closed_at": p.get("closed_at"),
              "opened_at": p.get("opened_at"), **pnl_contract.contract_of(p), **pnl_contract.closed_aliases(p),
              # T-1525: the Tracker's closed-trade rule review (KEPT / BROKEN checks), copied through, never rebuilt
              "review": p.get("review"),
              # an older Tracker without the contract: its own realised figure, as before (never recomputed)
              "pnl": pnl_contract.contract_of(p)["gross_since_entry"] if p.get("pnl_contract") else p.get("realised")}
             for p in positions if p.get("status") == "CLOSED"),
            key=lambda c: (c["closed_at"] or "", c["key"]), reverse=True)
        stage_timing.lap("build.read.active", t)
        t = stage_timing.clock()

    open_positions = [p for p in positions if p.get("status") == "OPEN"]
    waiting = []
    for link in waiting_links:
        idea = ideas.get(link["idea_id"])
        contract = contract_check((idea or {}).get("contract"), rows if link["session"] == today.isoformat() else None,
                                  today)
        same = [p["id"] for p in open_positions if p.get("tradingsymbol") == link.get("tradingsymbol")
                and p["id"] not in entered]
        related = [p["id"] for p in open_positions if p.get("underlying") == link.get("underlying")
                   and p["id"] not in same and p["id"] not in entered]
        waiting.append({"key": link["link_id"], "link_id": link["link_id"], "idea_id": link["idea_id"],
                        "inbox_event_id": link["inbox_event_id"], "tradingsymbol": link.get("tradingsymbol"),
                        "underlying": link.get("underlying"), "approved_at": link["approved_at"],
                        "lapse_at": link.get("lapse_at"), "entry_condition": _entry_condition(idea),
                        "idea": _idea_summary(idea),
                        "contract_state": contract["state"] if contract else None,
                        "contract_reason": contract["reason"] if contract else None,
                        "candidates": {"same_contract": same, "same_underlying": related},
                        "ambiguous": len(same) > 1})
    stage_timing.lap("build.read.waiting", t)

    pending = stage_timing.timed("build.read.pending", store.inbox.select, statuses=[PENDING],
                                 categories=cfg["queue_categories"], limit=100000)
    if not writes:   # T-442: a due lapse leaves the queue at once, as after the sweep; nothing is written
        due = {event_id for event_id, _ in stage_timing.timed("build.read.lapses", project_lapses, store, pending,
                                                               now, rows, cfg)}
        pending = [i for i in pending if i["event_id"] not in due]
    return {"active": active, "closed_today": closed_today, "waiting": waiting, "pending": pending,
            "lapsed_links": lapsed_links}


def held_rows(store, cfg: dict, now: datetime) -> list[dict]:
    """queue.held: today's HELD_BACKTEST entry rows, newest first. T-1703: held cards never lapse, so every build decoded
    every held row ever stored (639 on 24 Oct, growing each session) to keep today's. T-1736: the read starts at today's
    IST midnight (held_floor), not at the whole day before it; today's rows are still picked exactly by the IST-date
    test. The ONE held-lane read: _monitor_finish builds the lane from it and held_display_quotes quotes the same rows."""
    today = now.astimezone(IST).date()
    newest = lambda i: (_event_time(i).timestamp() if _event_time(i) else 0.0, i["event_id"])  # noqa: E731
    rows = [i for i in store.inbox.select(statuses=[HELD_BACKTEST], categories=cfg["queue_categories"],
                                          limit=100000, not_before=held_floor(today))
            if (_event_time(i) or now).astimezone(IST).date() == today and queue_kind(i, cfg) == "entry"]
    if rows:
        status = store.idea_statuses((i.get("payload") or {}).get("idea_id") for i in rows)
        kept = []
        for item in rows:
            state = held_card_state(item, status.get((item.get("payload") or {}).get("idea_id")), now, cfg)
            if state == HELD_PAPER_RUNNING:
                item["after_close"] = {"state": HELD_PAPER_RUNNING, "text": HELD_PAPER_RUNNING_TEXT}
            if state in (None, HELD_PAPER_RUNNING):
                kept.append(item)
        rows = kept
    return sorted(rows, key=newest, reverse=True)


HELD_ENDED, HELD_SESSION_OVER, HELD_PAPER_RUNNING = "ENDED", "SESSION_OVER", "PAPER_RUNNING"
HELD_PAPER_RUNNING_TEXT = "Running on paper, tracked to the next session"


def held_card_state(item: dict, status: str | None, now: datetime, cfg: dict) -> str | None:
    """T-2049 (live 26 Oct 15:50: the Desk still listed 85 WATCH ONLY option cards after the close, 45 of their ideas
    already EXPIRED): what a held card is now; None while it is an ordinary watch card. A held card never lapses
    (T-1703; its row keeps HELD_BACKTEST), but
    * ENDED: its idea ended (expired, closed, cancelled, withdrawn: not an actionable status): it leaves the held lane
      and the Desk shows the idea in Finished;
    * after the session of its day (the lapse rules' session close, resolved by shared.session for that day, never a
      fixed time) an idea that ENTERED and is still tracked on paper (ACTIVE) stays listed as PAPER_RUNNING ("Running
      on paper, tracked to the next session"); any other card is SESSION_OVER and leaves the lane.
    Display only: nothing is written and no approval rule changes (a held card is never approvable)."""
    if status is not None and status not in cfg["actionable"]:
        return HELD_ENDED
    at = _event_time(item)
    if at is None:
        return None   # no event time: kept (fail towards visibility, as before)
    day = at.astimezone(IST).date()
    if now >= _at(day, close_on(cfg, day)):
        return HELD_PAPER_RUNNING if status == "ACTIVE" else HELD_SESSION_OVER
    return None


def held_card_rr(rows: list[dict], risk: dict | None = None) -> None:
    """T-1522 (live 29 Oct 10:47, AXISBANK NOV 1230 CE): the held lane is read here, not through the router's
    annotation, so its cards never got the router's reward:risk fields and the plain answer "Is the possible gain bigger
    than the possible loss?" said "Unknown: levels missing" beside the card's own entry, stop, T1 and T2. Each held card
    gets the one helper's card fields (reward_risk.card_fields) from its own levels on the gate's basis (risk.yaml
    entry.rr_basis), as the router attaches them; plain_facts only reads them. Display only; never raises."""
    from ideas import reward_risk
    from ideas.ideas import risk_gate
    from shared.contracts import risk_rules
    try:
        basis = reward_risk.basis_of(((risk if risk is not None else risk_rules.load_config()[0]) or {}).get("entry"))
    except Exception:  # noqa: BLE001 - display only: the answer stays Unknown, never a guessed figure
        _log.warning("held_card_rr_config_unreadable", exc_info=True)
        return
    for item in rows:
        if "reward_risk" in item:
            continue
        try:
            subject = risk_gate.subject_from_item(item, None)
            item.update(reward_risk.card_fields(subject.get("entry"), subject.get("stop"), subject.get("targets"),
                                                basis))
        except Exception as exc:  # noqa: BLE001 - a malformed payload has no figure (the answer stays Unknown)
            mark_display_error(item, "reward_risk", exc, "held_card_rr_failed")   # T-3502: logged and marked


HELD_QUOTE_BUDGET_S = 0.8  # the held cards' display-quote read never holds a Desk build longer (the no-wait read is ms)


async def held_display_quotes(store, cfg: dict, now: datetime) -> dict[str, dict]:
    """T-2112 / T-1314 (redo of T-1972, reverted 29 Oct): {event_id: quote_display} for the held lane's option cards
    (Watch only in Ideas), from the SAME function the watch / notice cards use (liquidity.attach_display_quotes: one
    no-wait read of the stream and the cache, LIVE / STALE / LAST_TRADE with bid, ask and age, UNAVAILABLE with the
    reason; off-market MARKET_CLOSED with the last premium and its time, nothing fetched). Root cause of "no live quote"
    on every held card: the lane was read in _monitor_finish after the cards were quoted, so no held card ever reached a
    quote read. This reads the held rows with held_rows into its OWN copies and returns only the quote blocks;
    _monitor_finish still reads the lane itself and joins them by event id, so the quote step can never add, drop or
    move a lane row (T-1972 changed which rows the lane read and the Desk lanes emptied live). Display only (no gate,
    approval, alert or journal reads quote_display); bounded by HELD_QUOTE_BUDGET_S; never raises. Timed as
    build.held_quotes."""
    from ideas.ideas import liquidity
    t = stage_timing.clock()
    rows: list[dict] = []
    try:
        rows = await asyncio.to_thread(held_rows, store, cfg, now)
        if not rows:
            return {}
        await asyncio.wait_for(liquidity.attach_display_quotes(rows, {HELD_BACKTEST}, now), HELD_QUOTE_BUDGET_S)
    except asyncio.TimeoutError:
        why = f"the quote read did not answer within {HELD_QUOTE_BUDGET_S:g} s on this refresh"
        for item in rows:
            if not isinstance(item.get("quote_display"), dict) and liquidity._display_contract(item, liquidity.market_closed(now)) is not None:
                item["quote_display"] = liquidity.display_quote((None, why), now)
    except Exception:  # noqa: BLE001 - display only: the held cards then show no premium, the lanes are unchanged
        _log.warning("held_display_quotes_failed", exc_info=True)
    finally:
        stage_timing.lap("build.held_quotes", t)
    return {i["event_id"]: i["quote_display"] for i in rows if isinstance(i.get("quote_display"), dict)}


def held_floor(day: date) -> str:
    """T-1736: the lowest stored event / arrival time string of ``day`` (IST): its IST midnight as a UTC time without
    offset ('2026-10-23T18:30:00' for 24 Oct). Rows are stored with +05:30 (event_at) or +00:00 (received_at); a time of
    ``day`` in either form sorts at or after it, an earlier IST day's +05:30 time before 18:30 sorts before it."""
    midnight = datetime.combine(day, datetime.min.time(), IST).astimezone(timezone.utc)
    return midnight.strftime("%Y-%m-%dT%H:%M:%S")


def _monitor_finish(store, cfg: dict, now: datetime, rows, loaded_at, segment: str | None, tracker_reason: str | None,
                    state: dict) -> dict:
    """Queue split, alerts feed, alert load control and the version hash, after the queue rows were annotated."""
    today = now.astimezone(IST).date()
    active, closed_today, waiting, pending = state["active"], state["closed_today"], state["waiting"], state["pending"]
    t = stage_timing.clock()   # T-1316: sub-stage timers (build.finish.*) name where the finish time goes
    for item in pending:   # display: UNVERIFIED is shown as such, never as a valid contract
        contract = (item.get("payload") or {}).get("contract")
        at = _event_time(item)
        check = contract_check(contract if isinstance(contract, dict) and contract.get("tradingsymbol") else None,
                               rows if at and at.astimezone(IST).date() == today else None, today)
        item["contract_state"] = check["state"] if check else None
    stage_timing.lap("build.finish.contracts", t)
    t = stage_timing.clock()
    # T-254: the approval queue holds ENTRY ideas only, newest first (an immutable event time, never P&L or status).
    # Index plans / watchlist rows go to `watch` (information, no approve); lifecycle notices of an idea go to the alerts feed.
    kinds = {i["event_id"]: queue_kind(i, cfg) for i in pending}
    watch = [i for i in pending if kinds[i["event_id"]] == "watch"]
    lifecycle = [i for i in pending if kinds[i["event_id"]] == "lifecycle"]
    pending = [i for i in pending if kinds[i["event_id"]] == "entry"]
    # T-1356: a notice before the break (risk.yaml idea_gate.not_approvable_events: APPROACHING) is never approvable, so
    # it is listed under "Waiting for entry" (queue.notices), never in "To decide" (queue.items) or its counts
    notice_events = _notice_events()
    notices = [i for i in pending if _event_type(i) in notice_events]
    pending = [i for i in pending if _event_type(i) not in notice_events]
    # 9 Oct 2026 (demo review): a staged idea sends IDEA ("buy above X") and later ACTIVATED; both are entry rows. Once
    # the user approved one, the other is the SAME idea: it is marked (display only; its status is unchanged and it
    # lapses by the usual rule) so the desk never offers it as a second trade to approve.
    open_links = {link["idea_id"]: link for link in store.links(states=("WAITING_ENTRY", "ENTERED"))
                  if link["link_id"] not in state.get("lapsed_links", ())}
    for item in pending:
        link = open_links.get((item.get("payload") or {}).get("idea_id"))
        if link is not None and link["inbox_event_id"] != item["event_id"]:
            # T-1338: basis AUTO_ALERT = the user bought it without approving (approved_at None), said as such
            item["already_approved"] = {"link_id": link["link_id"], "state": link["state"],
                                        "approved_at": link["approved_at"], "inbox_event_id": link["inbox_event_id"],
                                        "basis": link.get("link_basis")}
    newest = lambda i: (_event_time(i).timestamp() if _event_time(i) else 0.0, i["event_id"])  # noqa: E731
    # Owner 22 Oct 2026 (docs/DECISIONS.md, replaces the T-976 watch-only lane): a THIN option entry is an entry card
    # like any other; its spread / volume / OI checks BLOCK in the gate (approvable with a written reason) and it keeps
    # its "hard to exit" line (router: liquidity.hard_to_exit).
    # T-1334 / T-1348: a card blocked ONLY by thin liquidity (liquidity.thin_only) is stamped hard_to_exit.entry_alert and
    # listed in its own queue.hard_to_exit. Owner 22 Oct ~15:15 (reverses T-1334's "flow into the main alerts"): "lets skip
    # hard to exit trades as those are risky, keep on left menu but folded at the footer bar": never in items or the
    # counts, so it never chimes; approving it still needs the written reason (approval OVERRIDE, server check).
    from ideas.ideas import liquidity
    for item in pending:
        if (item.get("risk_gate") or {}).get("verdict") == "BLOCK" and liquidity.thin_only(item):
            item["hard_to_exit"] = {**item["hard_to_exit"], "entry_alert": True}
    thin = lambda i: (i.get("hard_to_exit") or {}).get("entry_alert") is True  # noqa: E731
    in_items = lambda i: (i.get("risk_gate") or {}).get("verdict") != "BLOCK"  # noqa: E731
    hard_to_exit = sorted((i for i in pending if thin(i)), key=newest, reverse=True)
    blocked = sorted((i for i in pending if not in_items(i) and not thin(i)), key=newest, reverse=True)
    items = sorted((i for i in pending if in_items(i)), key=newest, reverse=True)
    stage_timing.lap("build.finish.queue", t)
    t = stage_timing.clock()
    # T-1703: held cards never lapse, so every build decoded every held row ever stored (639 on 24 Oct, growing each
    # session) to keep today's. T-1736: the read starts at today's IST midnight (held_floor), not at the whole day
    # before it: every build still decoded the previous session's held rows only to drop them (live copy, Sat 24 Oct:
    # build.finish.held 20-25 ms of a 35-40 ms warm build, 69-83 ms cold). Today's rows are still picked exactly by
    # the IST-date test below.
    held = held_rows(store, cfg, now)
    # T-2112 / T-1314: the display premium quoted for these same rows before this step (held_display_quotes), joined by
    # event id; the lane's rows are read here exactly as before (the T-1972 lesson: a quote never changes a lane)
    quoted = state.get("held_quotes") or {}
    for item in held:
        if isinstance(quoted.get(item.get("event_id")), dict):
            item["quote_display"] = quoted[item["event_id"]]
    held_card_rr(held)
    stage_timing.lap("build.finish.held", t)
    t = stage_timing.clock()
    watch.sort(key=newest, reverse=True)
    notices.sort(key=newest, reverse=True)
    # T-1356: one card per idea id across every lane, on its latest stage; its other events are the card's history
    lanes = one_card_per_idea({"items": items, "blocked": blocked, "hard_to_exit": hard_to_exit, "held": held,
                               "notices": notices, "watch": watch})
    items, blocked, hard_to_exit, held, notices, watch = (lanes[k] for k in QUEUE_LANES)
    # T-2111: the Desk's one take-or-watch rule on every queue row (desk_action.py); the worker pass reports TAKE rows
    why_none = stage_timing.timed("build.finish.desk_action", _desk_actions, store, lanes, now, bool(state.get("writes")))
    by_segment = {s: 0 for s in ("FNO", "STOCK")}
    for item in items:   # every segment (the filter below narrows the lists only)
        by_segment[item.get("segment") or "FNO"] = by_segment.get(item.get("segment") or "FNO", 0) + 1
    if segment:
        items = [i for i in items if i.get("segment") == segment]
        blocked = [i for i in blocked if i.get("segment") == segment]
        hard_to_exit = [i for i in hard_to_exit if i.get("segment") == segment]
        held = [i for i in held if i.get("segment") == segment]
        notices = [i for i in notices if i.get("segment") == segment]
        watch = [i for i in watch if i.get("segment") == segment]

    stage_timing.lap("build.finish.queue", t)

    t = stage_timing.clock()
    reads = _feed_reads(store)   # T-1316: the feed / statistics rows, reused until a change hint
    before = reads.reads
    alert_rows = reads.select(statuses=[ALERT_ONLY], oldest_first=False, limit=cfg["alerts_feed_size"]) + \
        reads.select(statuses=[ALERT_ONLY], categories=list(HELD_FEED_CATEGORIES), oldest_first=False,
                     limit=cfg["alerts_feed_size"]) + \
        reads.select(statuses=["PENDING_APPROVAL", "APPROVED", "REJECTED", LAPSED], categories=["TRADE"],
                     oldest_first=False, limit=cfg["alerts_feed_size"])
    alert_rows += [i for i in lifecycle if i.get("event_at") or i.get("received_at")]
    alerts = [_alert(i) for i in _feed_rows(store, cfg, alert_rows, today, reads)]
    stage_timing.lap("build.finish.feed_rows", t)
    # T-911: one row per alert of the one alert service (alert_id / alert_key, data age at fire time, expiry); an
    # expired, resolved or suppressed alert is history. The Desk checks (stale price, approaching) come from it too.
    alerts, alerts_derived = stage_timing.timed("build.finish.service_feed", _service_feed, store, alerts, active, now)
    stage_timing.timed("build.finish.stamp_ideas", _stamp_idea_alerts, store, alerts, lanes, active, now)
    alerts_policy, alert_stats = stage_timing.timed("build.finish.alert_stats", _alert_load, store, cfg, alerts,
                                                    lifecycle, now, reads, active)
    from ideas.alerts import feed as alert_feed
    alerts = alert_feed.trim_idea_rows(alerts)   # T-3115: stamped and tiered: only what a reader uses goes in the body
    stages = stage_timing.current()
    if stages is not None:   # how many feed / statistics store reads this build made (0: every row was reused)
        stages["build.finish.feed_reads"] = float(reads.reads - before)
    t = stage_timing.clock()

    result = {
        "mode": "LIVE", "as_of": _iso(now),
        "active": active, "active_reason": tracker_reason,
        "waiting": waiting,
        "queue": {"items": items, "blocked": blocked, "hard_to_exit": hard_to_exit, "held": held, "notices": notices,
                  "watch": watch, "why_none": why_none,   # T-2431: before the segment filter, every segment
                  "book": stage_timing.timed("build.finish.book", _book, store, today),   # T-2689
                  "proven_types": stage_timing.timed("build.finish.proven_types", _proven_types, store),   # T-2688
                  "counts": {"pending_by_segment": by_segment, "blocked": len(blocked), "hard_to_exit": len(hard_to_exit),
                             "held": len(held), "notices": len(notices), "watch": len(watch)}},
        "alerts": alerts, "alerts_derived": alerts_derived, "alerts_policy": alerts_policy, "alert_stats": alert_stats, "closed_today": closed_today,
        "silenced": stage_timing.timed("build.finish.silenced", _silenced, store, today),
        "catalogue": {"status": "LOADED" if rows else "UNAVAILABLE", "loaded_at": loaded_at},
        "counts": {"active": None if active is None else sum(1 for a in active if not a["closing"]),
                   "waiting": len(waiting), "queue": sum(by_segment.values()), "blocked": len(blocked),
                   "held": len(held), "alerts": len(alerts)},
        "config": public_config(cfg),
        "disclaimer": "Decision support only. Your positions are read from the Trade Tracker; nothing here places, "
                      "modifies or cancels an order.",
    }
    stage_timing.lap("build.finish.result", t)
    result["version"] = stage_timing.timed("build.finish.version", version_of, result)
    return result
