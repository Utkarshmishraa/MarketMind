"""Entry-event timeliness of the live passes: the entry event types, LATE labels and the T-1339 missed-entry
gate (T-1499: moved from ideas/service.py unchanged)."""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

from ideas import clock as clk
from shared.contracts.money import rupee_price
from ideas.ideas.chase import chase_fact
from ideas.ideas.lifecycle import Idea
from ideas.ideas.messages import LATE_DETAIL_KEY, MISSED_DETAIL_KEY
from ideas.ideas.series import IST

_log = logging.getLogger(__name__)
IDEA_ENTRY_EVENTS = {"IDEA", "ACTIVATED", "NEW_IDEA"}


DEFAULT_MAX_ENTRY_AGE_MINUTES = 5.0   # T-1339 / T-2692: = settings_registry alerts.max_entry_age default (UNCALIBRATED)


def max_entry_age_s(params: dict) -> float:
    """T-1339: config/ideas.yaml monitoring.max_entry_age_minutes in seconds (UNCALIBRATED: 3 x 5-minute bar, a lead
    decision, no primary source). A missing or unreadable value is the registry default, never "no limit"."""
    raw = (params.get("monitoring") or {}).get("max_entry_age_minutes") if isinstance(params, dict) else None
    try:
        minutes = float(raw)
    except (TypeError, ValueError):
        minutes = float("nan")
    if not minutes > 0:   # NaN, zero or negative
        _log.warning("idea_max_entry_age_invalid value=%r default_minutes=%s", raw, DEFAULT_MAX_ENTRY_AGE_MINUTES)
        minutes = DEFAULT_MAX_ENTRY_AGE_MINUTES
    return minutes * 60


def late_words(minutes: float | None, entry: float | None, now_price: float | None) -> str:
    """T-3110 (owner 6 Nov 2026): the one wording of a late entry: 'Late by N min. Entry was X, price now Y'. No live price
    means it cannot be acted on, and it says so."""
    head = f"Late by {minutes:.0f} min." if minutes is not None else "Late: the signal bar or the time it was seen could not be read."
    was = f"Entry was {rupee_price(entry)}" if entry else "Entry price unknown"
    if now_price:
        return f"{head} {was}, price now {rupee_price(now_price)}."
    return f"{head} {was}; no live price now, so it cannot be acted on."


def _age_text(seconds: float) -> str:
    return f"{seconds:.0f} s" if seconds < 120 else f"{seconds / 60:.0f} min"


def held_back_text(record: dict | None, detected: datetime | None = None) -> str | None:
    """T-3003: why a side's entry could not be offered on its bar, in plain words, from its FIRST strike refusal of
    the session (staged.StrikeLiquidity.first: NO_LIQUID_STRIKE or QUOTE_PENDING, with the pass time ``at`` and the
    strikes tried); None without one, or when that refusal is later than ``detected``."""
    from ideas.ideas.staged import NO_LIQUID_STRIKE, QUOTE_PENDING
    if not isinstance(record, dict) or record.get("reason") not in (NO_LIQUID_STRIKE, QUOTE_PENDING):
        return None
    try:
        at = datetime.fromisoformat(str(record.get("at")))
    except (TypeError, ValueError):
        at = None
    if at is not None and detected is not None and at > detected:
        return None
    since = f" from {clk.ist_hhmm(at)} IST" if at is not None else ""
    tried = "; ".join(f"{t.get('tradingsymbol')}: {t.get('reason')}" for t in (record.get("tried") or [])[:3])
    what = ("its strike's option quote was still coming" if record["reason"] == QUOTE_PENDING
            else "no strike passed the liquidity check")
    return f"held back{since}: {what}" + (f" ({tried})" if tried else "")


def label_late_entries(ideas: list[Idea], known: set[str], detected: datetime, target_s: float,
                       max_age_s: float | None = None, live_price: Callable[[Idea], float | None] | None = None,
                       chase_limit_pct: float | None = None,
                       held_back: Callable[[Idea], dict | None] | None = None) -> list[dict]:
    """T-1249: mark each NEW entry event (not in ``known``) of today whose bar closed more than ``target_s`` before
    ``detected`` with ``detail[LATE_DETAIL_KEY]``: still saved and routed, labelled not fresh. An event of an earlier
    IST day is left alone: a live pass stores it as REPLAYED_INTO_LIVE and never routes it (T-365).
    T-1339 alert-quality gate (fails closed): an entry more than ``max_age_s`` after its bar closed, or whose bar or
    detection time cannot be read, also carries ``detail[MISSED_DETAIL_KEY]``; IdeaStore.save_ideas then raises its entry
    alert saying how late (late_words, with the live price from ``live_price`` when there is one, T-3110), never an
    approvable entry. Up to ``target_s`` nothing changes; up to ``max_age_s`` it is LATE only.
    T-2007: an entry still inside ``target_s`` is ALSO labelled LATE when the live price is already past its entry by
    more than ``chase_limit_pct`` (risk.yaml entry.max_premium_chase_percent, the one chase limit; chase.chase_fact is
    the one 'past the entry' arithmetic): the reason then states the price now against the entry, never a fresh alert.
    T-3003: ``held_back(idea)`` (live staged pass) gives the side's first strike refusal of the session; an aged entry
    then says why it could not be offered on its bar (``held_back_text``, also kept as ``held_back`` on the row).
    Returns one row per labelled event."""
    out = []
    try:
        day = detected.astimezone(IST).date()
    except (AttributeError, TypeError, ValueError):
        day = None
    for idea in ideas:
        for event in idea.events:
            if event.type not in IDEA_ENTRY_EVENTS or event.event_id in known:
                continue
            try:
                if day is not None and event.at.astimezone(IST).date() != day:
                    continue
                seconds = round((detected - event.at).total_seconds(), 1)
            except (AttributeError, TypeError, ValueError, OverflowError):
                seconds = None   # unreadable bar or detection time: counts as too old
            aged = seconds is None or seconds > target_s
            now_price = None
            if live_price is not None and (aged and max_age_s is not None and (seconds is None or seconds > max_age_s)
                                           or chase_limit_pct is not None):
                try:
                    now_price = live_price(idea)
                except Exception as exc:  # noqa: BLE001 - the row then says no live quote; never blocks the gate
                    _log.warning("idea_missed_live_price_failed idea_id=%s error=%s", idea.idea_id,
                                 type(exc).__name__)
            past = None
            if chase_limit_pct is not None and now_price and event.price:
                fact = chase_fact(entry=event.price, stop=idea.stop, targets=idea.targets, price=now_price,
                                  lot=1, side=idea.side, basis="live price", chase_limit_pct=chase_limit_pct)
                if fact and fact.get("moved", 0) > 0 and fact["pct"] > chase_limit_pct:
                    past = (f"price now {rupee_price(now_price)} is {fact['pct']:g}% past the entry {rupee_price(event.price)} "
                            f"(limit {chase_limit_pct:g}%)")
            if not aged and past is None:
                continue
            bar_time = event.at.isoformat() if isinstance(event.at, datetime) else str(event.at)
            reasons = []
            why = None
            if aged and held_back is not None:
                try:
                    why = held_back_text(held_back(idea), detected)
                except Exception as exc:  # noqa: BLE001 - the reason then has no held-back text; the label stands
                    _log.warning("idea_held_back_read_failed idea_id=%s error=%s", idea.idea_id, type(exc).__name__)
            if aged:
                reasons.append(f"seen {_age_text(seconds)} after its bar closed (target {target_s:.0f} s)"
                               if seconds is not None else "the bar or detection time could not be read")
            if why:
                reasons.append(why)
            if past:
                reasons.append(past)
            row = {"seconds": seconds, "target_seconds": target_s, "bar_time": bar_time,
                   "detected_at": detected.isoformat() if isinstance(detected, datetime) else str(detected),
                   "reason": "; ".join(reasons)}
            if past:
                row.update(price_past_entry=True, now_price=now_price, entry_price=event.price)
            if why:
                row["held_back"] = why
            event.detail[LATE_DETAIL_KEY] = row
            missed = aged and max_age_s is not None and (seconds is None or seconds > max_age_s)
            if missed:
                minutes = None if seconds is None else seconds / 60
                event.detail[MISSED_DETAIL_KEY] = {
                    **row, "max_seconds": max_age_s, "now_price": now_price,
                    "message": f"{late_words(minutes, event.price, now_price)} ({row['reason']})"}
            out.append({"idea_id": idea.idea_id, "symbol": idea.symbol, "kind": idea.kind, "type": event.type,
                        "missed": missed, **row})
    return out


def log_late_entries(rows: list[dict], stages: dict, lane: str | None) -> None:
    """T-2007: one warning line per entry labelled LATE this pass, with the stage timings of the pass that produced it
    (armed lane, screen lane and its oldest wait, whole fast / slow pass), so a late first sight is explained from the
    log (the in-memory timeliness block resets on a restart). ``stages`` is the pass's ``state["timeliness"]``."""
    for row in rows:
        _log.warning("idea_late_entry idea_id=%s symbol=%s type=%s lane=%s seconds=%s target_s=%s price_past_entry=%s"
                     " fast_pass_s=%s armed_lane_s=%s screen=%s screen_oldest_wait_s=%s slow_pass_s=%s reason=%s",
                     row.get("idea_id"), row.get("symbol"), row.get("type"), lane, row.get("seconds"),
                     row.get("target_seconds"), bool(row.get("price_past_entry")),
                     stages.get("last_fast_pass_seconds"), stages.get("armed_lane_seconds"), stages.get("fast_screen"),
                     stages.get("screen_oldest_wait_s"), stages.get("last_slow_pass_seconds"), row.get("reason"))
