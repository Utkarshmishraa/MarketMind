"""T-229 (R-074) monitoring focus: approval-queue lapse, idea <-> position links and the /monitor read model.

Design: docs/designs/T-229-monitoring-focus.md (Batch 1). Every timing comes from config/ideas.yaml `monitoring:`.
Decision support only: lapsing a pending item, linking a position the user opened themselves, or skipping an approved
idea is bookkeeping. Nothing here places, modifies or cancels an order, approves anything, or calls Kite (contract
validity reads the cached instrument list only). Fail closed: an invalid config refuses the read and the approval;
an unreachable Tracker gives ``active: None`` with a reason, never an empty list that looks like "no positions".

This module holds the config, the clock (tests patch ``monitor.clock``), the approval-queue lapse sweep, the idea <->
position links and the Tracker read. The /monitor read model is split by role (17 Nov 2026): monitor_positions (the
held positions read), monitor_cards (the cards and the finished answer) and monitor_build (``build_monitor``).
"""
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import json
import logging
import threading
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from shared.contracts.ideas_params import quote_stale_seconds
from ideas.contract_validity import NOT_LIVE, UNVERIFIED, contract_check
from shared.session import IST
from ideas.inbox import ALERT_ONLY, HELD_BACKTEST, LAPSED, lifecycle_note
from ideas import clock as clk
from ideas.read_flights import LastGood, ReadFlights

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
    """All of today's personal positions from the Tracker (open and closed today), or (None, reason). Waits for the
    read (up to ``timeout``): the worker pass, link-on-open and the user's link / adopt actions use this form."""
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


# T-4077 (16-17 Nov: every Ideas refresh waited the full tracker_timeout_seconds, 5 s, whenever the trades service was
# slow): a GET build waits for the Tracker read at most TRACKER_WAIT_S. A read that does not answer by then goes on
# behind (one at a time per Tracker), and the build shows the last good positions labelled with their read time
# ("positions as of HH:MM, the trades service is slow"), or says the positions are not read yet: never an empty list as
# fact. Display only: the worker pass (alerts, links, the monitoring alert), link-on-open and the user's link actions
# always wait for their own fresh read (tracker_positions), so no gate or alert ever reads an old position list.
# Technical bound (live read 0.2-0.4 s, 16-17 Nov), no trading value.
TRACKER_WAIT_S = 0.5
POSITIONS_SLOW_WORDS = "the trades service is slow"
_TRACKER_KEPT: dict[str, LastGood] = {}


def _tracker_kept(url: str) -> LastGood:
    kept = _TRACKER_KEPT.get(url)
    if kept is None:
        kept = _TRACKER_KEPT[url] = LastGood(lambda: clock(), good=lambda answer: answer[0] is not None)
    return kept


async def tracker_positions_no_wait(url: str | None, timeout: float) -> tuple[dict | None, str | None, dict | None]:
    """(body, reason, read): the GET build's Tracker read (T-4077). A read that answered within TRACKER_WAIT_S gives
    (body, reason) exactly as tracker_positions and ``read`` None. Else the last good body with ``read`` = {state
    LAST_GOOD, read_at, words}, or (None, "positions not read yet: ...", None) when none is kept. The body is only
    read by the build (never changed), so builds may share it."""
    how, answer, at = await _tracker_kept(str(url)).read(lambda: tracker_positions(url, timeout), TRACKER_WAIT_S)
    if how == "fresh":
        return answer[0], answer[1], None
    if how == "none":
        return None, f"positions not read yet: {POSITIONS_SLOW_WORDS} to answer", None
    # read_at, not an age in seconds: the body's version moves when a newer read lands, never on every build
    return answer[0], None, {"state": "LAST_GOOD", "read_at": _iso(at),
                             "words": f"positions as of {clk.ist_hhmm(at)}, {POSITIONS_SLOW_WORDS}"}


# ── read model ──────────────────────────────────────────────────────────────────────────────────────────────────────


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


# ── the /monitor read model's registered settings (core/config/settings_registry.yaml names them in this file; the
# read model itself is monitor_positions, monitor_cards and monitor_build, which read them from here) ────────────────

# T-1356 (live 22 Oct 14:55: 11 ideas listed in both watch and blocked; 19 of 24 "To decide" cards were APPROACHING
# notices): the queue lanes held one card per inbox EVENT, so one idea showed in several lanes at once. The stage each
# queue event stands for in an idea's own lifecycle (watch -> approaching -> entry -> activated); one card per idea is kept
# on its latest stage (a tie goes to the newer event) and the other events become that card's history. Ordering only.
EVENT_STAGE = {"WATCHLIST": 0, "APPROACHING": 1, "IDEA": 2, "NEW_IDEA": 3, "ACTIVATED": 3}


# T-1316 (live 22 Oct: build.finish 1.03 s p50 under load; it re-ran ~9 inbox selects per GET): the alerts feed and the
# alert statistics read the same inbox rows and idea links on every /monitor build. Those reads are kept until a change
# hint says the inbox, an alert or a link changed (the one change bus, T-586), and for at most FEED_REUSE_MAX_SECONDS (a
# write that announces nothing). Only the stored rows are reused: everything that depends on the clock (alert service
# expiry and data age, the rolling alert load, the quiet window) is still computed on every build, so each body is
# identical to one built from fresh reads. A store without a change bus (tests, replay) reads fresh every build.
FEED_REUSE_MAX_SECONDS = 30.0


QUALITY_TTL_SECONDS = 30.0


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


HELD_QUOTE_BUDGET_S = 0.8  # the held cards' display-quote read never holds a Desk build longer (the no-wait read is ms)
