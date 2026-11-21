"""T-229 /monitor read model: the cards (split out of monitor.py, 17 Nov 2026, one role per module).

One card per idea out of the queue's events (T-1356), the alert feed rows reused between reads, the Desk actions and
lifecycle stamps, the held cards (state, reward:risk, floor) and the finished answer (``_monitor_finish``).
Decision support only: nothing here places, modifies or cancels an order, approves anything or calls Kite.
"""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import threading
from datetime import date, datetime, timezone
from typing import Any

from ideas import alert_budget, stage_timing
from ideas.contract_validity import contract_check
from shared.session import IST
from ideas.inbox import ALERT_ONLY, HELD_BACKTEST, LAPSED
from ideas import clock as clk
from ideas.ideas.display_errors import mark_display_error
from ideas.ideas import monitor
from ideas.ideas import monitor_settings
from ideas.ideas.messages import NOT_OFFERED_EVENT

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability


QUEUE_LANES = ("items", "blocked", "hard_to_exit", "held", "notices", "watch")
_NOTICES: dict = {"at": 0.0, "events": None}
NOTICE_DEFAULT = frozenset({"APPROACHING"})   # the risk.yaml value, used only while risk.yaml cannot be read


def _event_type(item: dict) -> str:
    return str((item.get("payload") or {}).get("event_type") or "").upper()


def _notice_events() -> frozenset:
    """risk.yaml idea_gate.not_approvable_events (the approve route's own refusal list), re-read at most every 30 s."""
    if _NOTICES["events"] is not None and clk.monotonic() - _NOTICES["at"] < monitor_settings.QUALITY_TTL_SECONDS:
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
        at = monitor._event_time(item)
        return (monitor_settings.EVENT_STAGE.get(_event_type(item), 2), at.timestamp() if at else 0.0, str(item.get("event_id")))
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
            "name": payload.get("display_name") or (payload.get("contract") or {}).get("display_name"),
            **_said(payload)}


def _said(payload: dict) -> dict:
    """T-3917 / T-4171 (live 19 Nov 2026: 'Not offered · VIJAYA' and 'Stop hit · PAYTM' opened a card with a title and
    nothing in it): what an information-only row says beyond its name, from its own inbox payload: ``said`` {why: the
    reason a Not offered row carries, price: the event's price, paper: a paper trial's result}. Only the keys the row
    has; nothing for any other row (the feed stays small)."""
    detail = payload.get("detail") if isinstance(payload.get("detail"), dict) else {}
    out = {}
    if str(payload.get("event_type") or "").upper() == NOT_OFFERED_EVENT and detail.get("why"):
        out["why"] = str(detail["why"])
    if isinstance(payload.get("paper_trial"), dict):
        out["paper"] = True
    if out and isinstance(payload.get("price"), (int, float)) and not isinstance(payload.get("price"), bool):
        out["price"] = payload["price"]
    return {"said": out} if out else {}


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
                and stage_timing.clock() - memo.at < monitor_settings.FEED_REUSE_MAX_SECONDS):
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
        # 19 Nov 2026: only today's rows are kept below (at.date() == today), so the read starts at today's floor
        # (held_floor, the same rule as the alert statistics, T-2790) instead of decoding 500 rows of the past week
        extra = select(statuses=[ALERT_ONLY, monitor.PENDING, "APPROVED", "REJECTED", LAPSED],
                       categories=list(HELD_FEED_CATEGORIES), oldest_first=False, limit=500, not_before=held_floor(today))
        for item in extra:
            event = str((item.get("payload") or {}).get("event_type") or (item.get("payload") or {}).get("decision")
                        or "").upper()
            at = monitor._event_time(item)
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
    _refresh_records(store)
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


def _refresh_records(store) -> None:
    """The record of past alerts by kind (ideas/alert_record.py), read again only when the outcome store changed; the
    alert cards and the Ideas rows are worded from it. A label only: it never changes a lane, a tier, a rank or a sound."""
    from ideas import alert_record
    from ideas.paper_ledger import ledger_path
    try:
        alert_record.refresh(ledger_path(store.database_path))
    except Exception:  # noqa: BLE001 - the record is a label: its failure never touches the feed or the queue
        _log.warning("alert_record_stamp_failed", exc_info=True)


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
    scan, statuses = acfg["stats_scan_limit"], [monitor.PENDING, "APPROVED", "REJECTED", LAPSED]
    # T-2790 (live 4 Nov: build.finish.alert_stats 0.39 s mean): the statistics count today's alerts only, but each
    # build read the newest stats_scan_limit rows of EVERY day per source (3,877 rows on the 4 Nov copy, 541 of them
    # today's) and the inbox changes on nearly every build, so the reuse memo rarely held. The reads now start at
    # held_floor(today) (T-1736's one floor of an IST day's stored times): every row of today sorts at or after it, so
    # compute_stats (today's rows only) counts the same rows.
    since = held_floor(now.astimezone(IST).date())
    rows = select(statuses=[ALERT_ONLY], oldest_first=False, limit=scan, not_before=since)
    rows = rows + select(statuses=statuses, categories=["TRADE"], oldest_first=False, limit=scan, not_before=since)
    rows += [i for i in select(statuses=statuses, categories=cfg["queue_categories"],
                               oldest_first=False, limit=scan, not_before=since) if monitor.queue_kind(i, cfg) == "lifecycle"]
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


def _lane_agree(store, session: str) -> dict[str, list[str]]:
    """T-4054: {idea id: the plain names of the lane rules that agree on its alert} (option_lane.agree.agreeing); empty
    when the lane log cannot be read (the cards then name no agreeing rules, nothing else changes)."""
    try:
        from ideas.ideas.option_lane import agree
        return agree.agreeing(store, session)
    except Exception:  # noqa: BLE001 - names on a card only
        _log.warning("lane_agree_unreadable", exc_info=True)
        return {}


def _stamp_desk(store, lanes: dict[str, list[dict]], now: datetime, writes: bool) -> dict:
    """T-2111: stamp every queue row with its desk_action (ideas/ideas/desk_action.py, the one rule). A TAKE row's
    ready_since is the first firing of its READY_TO_TAKE alert (read here on every build); the worker pass (``writes``,
    LIVE only, never a GET: T-442) reports new TAKE rows to the one alert service first, so the transition sounds once.
    An unreadable alert store leaves ready_since None and never changes a row's action. Returns queue.why_none
    (T-2431: today's setups counted by the step of that rule that stopped them, every segment)."""
    from ideas.alerts import service as alert_service
    from ideas.ideas import desk_action
    from ideas.ideas import desk_why_none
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
        # T-3738: an official news source with no good read in session, one silent alert (never waits for the AI service)
        from ideas.alerts import news_sources
        news_sources.kick(store, now)
        # T-3651: the sent alerts' second opinion (fact log + ai score) in the background, after the alert is out
        from ideas.alerts import second_opinion
        second_opinion.kick(store, now)
        # T-3741: the sent alerts' order book at fire time and +10 / +30 / +60 s, in the background from held quotes only
        from ideas.alerts import book_tape
        book_tape.kick(store)
    why = desk_why_none.why_none(seen, now, _lane_setups(store, session))
    _stamp_stops(store, lanes)
    if (ended := _stamp_lifecycle(store, lanes, session)):
        why["lifecycle_rows"] = ended
    _stamp_ended_levels(store, why)
    if (agree := _lane_agree(store, session)):   # T-4054: the rules that agree on each lane alert (the card names them)
        why["agree"] = agree
    if live_pass:   # T-3111: why_none lived only in this read; the verdict and failing check are kept when they change
        from ideas.ideas import quiet_log
        session = now.astimezone(IST).date()
        quiet_log.record_verdicts(store, [(i, g) for i, g in seen if desk_why_none._row_day(i) == session], why, now)
    return why


def _stamp_stops(store, lanes: dict[str, list[dict]]) -> None:
    """Owner 19 Nov 2026 (BANKNIFTY DEC 62400 CE: the card said 1,167.30, Ask 1,359.30): each queue row of an idea carries
    ``stop_pair`` = level_check.stop_pair of ITS idea as stored (stop in force now, stop at entry, when it moved, when the
    idea ended), the one answer the Desk card, Ask and the alert rail read. The row's own payload stop is the stop of the
    event it shows (the stop at entry for an idea event); the entry-based checks (R:R, risk for one lot, the take
    check) keep reading that. An unreadable store leaves the rows as they are (their payload stop is then shown)."""
    from ideas.ideas import desk_action
    from ideas.ideas.level_check import stop_pair
    from shared.contracts.stop_words import stop_note
    ids = {str(desk_action._pay(i).get("idea_id")) for lane in desk_action.LANES for i in lanes.get(lane) or []
           if isinstance(i, dict) and desk_action._pay(i).get("idea_id")}
    if not ids:
        return
    try:
        ideas = store.ideas_by_id(ids)
    except Exception:  # noqa: BLE001 - the rows show their own event's stop; the next build reads the store again
        _log.warning("idea_stops_unreadable", exc_info=True)
        return
    for lane in desk_action.LANES:
        for item in lanes.get(lane) or []:
            idea = ideas.get(str(desk_action._pay(item).get("idea_id"))) if isinstance(item, dict) else None
            if idea is not None:
                pair = stop_pair(idea)
                item["stop_pair"] = {**pair, "note": stop_note(pair)}


def _stamp_ended_levels(store, why: dict) -> None:
    """T-4231: each ended or missed idea's Desk row (queue.why_none lane_rows and lifecycle_rows, the ones with an idea) carries
    ``levels`` = level_check.ended_levels of its idea as stored, so its case shows entry, final stop and targets instead of an
    empty Levels card. An unreadable store leaves the rows as they are."""
    from ideas.ideas.level_check import ended_levels
    rows = [r for key in ("lane_rows", "lifecycle_rows") for r in why.get(key) or [] if isinstance(r, dict) and r.get("idea_id")]
    if not rows:
        return
    try:
        ideas = store.ideas_by_id({str(r["idea_id"]) for r in rows})
    except Exception:  # noqa: BLE001 - the rows show no levels this build; the next build reads the store again
        _log.warning("ended_levels_unreadable", exc_info=True)
        return
    for row in rows:
        idea = ideas.get(str(row["idea_id"]))
        levels = ended_levels(idea) if idea is not None else None
        if levels is not None:
            row["levels"] = levels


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
    from ideas.ideas import desk_row_kinds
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
            idea_id = str(desk_row_kinds._pay(item).get("idea_id") or "") if isinstance(item, dict) else ""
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


def held_rows(store, cfg: dict, now: datetime) -> list[dict]:
    """queue.held: today's HELD_BACKTEST entry rows, newest first. T-1703: held cards never lapse, so every build decoded
    every held row ever stored (639 on 24 Oct, growing each session) to keep today's. T-1736: the read starts at today's
    IST midnight (held_floor), not at the whole day before it; today's rows are still picked exactly by the IST-date
    test. The ONE held-lane read: _monitor_finish builds the lane from it and held_display_quotes quotes the same rows."""
    today = now.astimezone(IST).date()
    newest = lambda i: (monitor._event_time(i).timestamp() if monitor._event_time(i) else 0.0, i["event_id"])  # noqa: E731
    rows = [i for i in store.inbox.select(statuses=[HELD_BACKTEST], categories=cfg["queue_categories"],
                                          limit=100000, not_before=held_floor(today))
            if (monitor._event_time(i) or now).astimezone(IST).date() == today and monitor.queue_kind(i, cfg) == "entry"]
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
    at = monitor._event_time(item)
    if at is None:
        return None   # no event time: kept (fail towards visibility, as before)
    day = at.astimezone(IST).date()
    if now >= monitor._at(day, monitor.close_on(cfg, day)):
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
        at = monitor._event_time(item)
        check = contract_check(contract if isinstance(contract, dict) and contract.get("tradingsymbol") else None,
                               rows if at and at.astimezone(IST).date() == today else None, today)
        item["contract_state"] = check["state"] if check else None
    stage_timing.lap("build.finish.contracts", t)
    t = stage_timing.clock()
    # T-254: the approval queue holds ENTRY ideas only, newest first (an immutable event time, never P&L or status).
    # Index plans / watchlist rows go to `watch` (information, no approve); lifecycle notices of an idea go to the alerts feed.
    kinds = {i["event_id"]: monitor.queue_kind(i, cfg) for i in pending}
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
    newest = lambda i: (monitor._event_time(i).timestamp() if monitor._event_time(i) else 0.0, i["event_id"])  # noqa: E731
    # Owner 22 Oct 2026 (docs/DECISIONS.md, replaces the T-976 watch-only lane): a THIN option entry is an entry card
    # like any other; its spread / volume / OI checks BLOCK in the gate (approvable with a written reason) and it keeps
    # its "hard to exit" line (router: quote_rules.hard_to_exit).
    # T-1334 / T-1348: a card blocked ONLY by thin liquidity (quote_rules.thin_only) is stamped hard_to_exit.entry_alert and
    # listed in its own queue.hard_to_exit. Owner 22 Oct ~15:15 (reverses T-1334's "flow into the main alerts"): "lets skip
    # hard to exit trades as those are risky, keep on left menu but folded at the footer bar": never in items or the
    # counts, so it never chimes; approving it still needs the written reason (approval OVERRIDE, server check).
    from ideas.ideas import quote_rules
    for item in pending:
        if (item.get("risk_gate") or {}).get("verdict") == "BLOCK" and quote_rules.thin_only(item):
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
        # T-4199: a COUNT, kept apart from the seconds of the build.* steps (it was build.finish.feed_reads, which the slow line read as
        # seconds: "mostly feed reads 8.00 s" when the build made 8 store reads and spent them in milliseconds)
        stages[stage_timing.COUNT_PREFIX + "feed_reads"] = float(reads.reads - before)
    t = stage_timing.clock()

    result = {
        "mode": "LIVE", "as_of": monitor._iso(now),
        "active": active, "active_reason": tracker_reason,
        # T-4077: present only when the positions are the last good Tracker read (a GET whose read was slow)
        **({"active_read": state["active_read"]} if state.get("active_read") else {}),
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
        "config": monitor.public_config(cfg),
        "disclaimer": "Decision support only. Your positions are read from the Trade Tracker; nothing here places, "
                      "modifies or cancels an order.",
    }
    stage_timing.lap("build.finish.result", t)
    result["version"] = stage_timing.timed("build.finish.version", version_of, result)
    return result
