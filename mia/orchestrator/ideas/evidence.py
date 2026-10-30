"""Outcome evidence for ideas (T-252 / WS-C; trade-analysis section 6).

Two pieces, both family-agnostic (nothing here lists idea families):

* ``entry_evidence``: what was known when the idea became an entry (levels, one-lot risk, reward:risk, underlying
  price). It is stamped into the entry event's detail so the record is immutable.
* ``compute_outcome``: the first of target 1 / stop after the entry, minutes to it, and MAE / MFE in R from stored
  bars. A derived measurement, recomputed idempotently; once an idea is closed its row stops changing.
* T-558 (post-session review 9 Oct, F5): the ACTUAL result is the idea's own closing event (``realised_r``, with a plain
  ``exit_reason`` such as "trailed at cost after T1"), never the T1 print. Because T1 moves the stop to cost and nothing
  is booked at T1, a T1 touch followed by a trail-out at entry is a 0 R result. ``counterfactual_t1_exit_r`` is what the
  policy "whole position out at T1 if T1 traded first, else the recorded exit" would have paid. It is COUNTERFACTUAL:
  not what the idea did, never added to a live result.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterable

from market_contracts.event_kinds import STOP_HIT_KINDS
from orchestrator import reward_risk

ENTRY_EVENT_TYPES = ("ACTIVATED", "NEW_IDEA")   # the event at which the position would be open
OTHER_EXIT_TYPES = {"TIME_EXIT", "EXPIRY_EXIT"}


def entry_evidence(*, entry: float, stop: float, targets: list[float], lot_size: int | float | None,
                   underlying_price: float | None) -> dict:
    risk = entry - stop
    first = targets[0] if targets else None
    return {"entry": entry, "stop": stop, "targets": list(targets), "lot_size": lot_size,
            "risk_points": round(risk, 4),
            "risk_per_lot": round(risk * lot_size, 2) if lot_size and risk > 0 else None,
            # T-1522: the one helper; T1 by name (the evidence row's first-target outcome), long premium (risk > 0)
            "reward_risk_t1": reward_risk.value(entry, stop, [first], "t1", side="BUY"),
            "underlying_price": underlying_price}


def _parse(value) -> datetime | None:
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


COST_BAND_R = 0.05   # |realised R| at or below this after a target counts as "at cost" (a tick or two of premium)
COUNTERFACTUAL_T1_LABEL = ("COUNTERFACTUAL: whole position out at T1 when T1 traded first, otherwise the recorded exit. "
                           "Not what the idea did.")


def exit_reason(exit_ev: dict | None, realised_r: float | None) -> str | None:
    """Plain words for how the idea actually ended (T-558). None while it is open."""
    if exit_ev is None:
        return None
    kind, detail = exit_ev["type"], exit_ev.get("detail") or {}
    hits = detail.get("targets_hit") or 0
    if kind == "TRAILING_STOP_HIT":
        if hits:
            if realised_r is not None and abs(realised_r) <= COST_BAND_R:
                return f"trailed at cost after T{hits}"
            if realised_r is not None and realised_r < 0:
                return f"stopped below cost after T{hits} (the bar opened through the stop)"
            return f"trailing stop after T{hits}" + (f", {realised_r:+.2f} R kept" if realised_r is not None else "")
        return "trailing stop before T1" + (f", {realised_r:+.2f} R" if realised_r is not None else "")
    if kind == "STOP_HIT":
        if detail.get("reason") == "UNDERLYING_INVALIDATION":
            return "underlying invalidation exit"
        return "stop"
    if kind == "TIME_EXIT":
        return {"TIME_STOP": "time stop", "FLASH_TIME_LIMIT": "flash time limit",
                "PLAN_EXIT": "plan exit (flat by the close)"}.get(detail.get("reason"), "time exit")
    if kind == "EXPIRY_EXIT":
        return "expiry exit"
    if kind == "TARGET_HIT":
        return "target"
    if kind.startswith("TARGET_"):
        return f"final target {kind.split('_')[1]}"
    return kind.replace("_", " ").lower()


def entry_event(events: list[dict]) -> dict | None:
    return next((e for e in events if e["type"] in ENTRY_EVENT_TYPES), None)


def compute_outcome(idea: dict, events: list[dict], bars: Iterable = (), bar_minutes: int = 1) -> dict | None:
    """``events``: dicts with type / at / price / detail (non-voided, in order). ``bars``: objects with ts / high / low
    of the idea's own instrument. Returns None while the idea has no entry."""
    entry_ev = entry_event(events)
    if entry_ev is None:
        return None
    entry_at = _parse(entry_ev["at"])
    entry_price = float(idea.get("leg_entry") or entry_ev.get("price") or idea.get("entry") or 0) or None
    state = idea.get("exit_state") or {}
    detail = entry_ev.get("detail") or {}
    stop = state.get("initial_stop")
    if stop is None:
        stop = detail.get("stop")
    if stop is None:
        first = next((e for e in events if (e.get("detail") or {}).get("stop") is not None), None)
        stop = (first or {}).get("detail", {}).get("stop", idea.get("stop"))
    targets = idea.get("targets") or detail.get("targets") or []
    after = [e for e in events if _parse(e["at"]) and entry_at and _parse(e["at"]) >= entry_at]
    first_outcome, outcome_event = "NONE", None
    for event in after:
        kind = event["type"]
        if kind in ("TARGET_1_HIT", "TARGET_HIT"):
            first_outcome, outcome_event = "T1", event
        elif kind in STOP_HIT_KINDS:
            first_outcome, outcome_event = "STOP", event
        elif kind in OTHER_EXIT_TYPES:
            first_outcome, outcome_event = "EXIT_OTHER", event
        if outcome_event:
            break
    closing = next((e for e in after if e["type"] in STOP_HIT_KINDS | OTHER_EXIT_TYPES | {"TARGET_HIT"}
                    or (e["type"].startswith("TARGET_") and (e.get("detail") or {}).get("final"))), None)
    end = _parse(closing["at"]) if closing else None
    risk = (entry_price - stop) if entry_price is not None and stop is not None else None
    mfe = mae = None
    used = 0
    if risk and risk > 0 and entry_at is not None:
        span = timedelta(minutes=bar_minutes)
        window = [b for b in bars if b.ts + span > entry_at and (end is None or b.ts + span <= end)]
        used = len(window)
        if window:
            mfe = round((max(b.high for b in window) - entry_price) / risk, 3)
            mae = round((entry_price - min(b.low for b in window)) / risk, 3)
    minutes = (round((_parse(outcome_event["at"]) - entry_at).total_seconds() / 60, 1)
               if outcome_event and entry_at else None)
    # T-558: the actual result is the closing event; the T1-exit figure is a labelled counterfactual
    sign = -1 if str(idea.get("side") or "BUY").upper() == "SELL" and idea.get("kind") != "OPTION" else 1
    size = abs(entry_price - stop) if entry_price is not None and stop is not None else None

    def r_of(price) -> float | None:
        if not size or price is None:
            return None
        return round(sign * (float(price) - entry_price) / size, 3)

    realised = r_of(closing["price"]) if closing else None
    if first_outcome == "T1":
        counterfactual = r_of(outcome_event["price"])
    else:
        counterfactual = realised   # the policy only differs once T1 has traded
    return {"idea_id": idea["idea_id"], "entry_bar_time": entry_ev["at"], "entry_price": entry_price,
            "initial_stop": stop, "target_1": targets[0] if targets else None, "risk_points": risk,
            "first_outcome": first_outcome, "first_outcome_bar_time": outcome_event["at"] if outcome_event else None,
            "minutes_to_outcome": minutes, "mfe_r": mfe, "mae_r": mae, "bars_used": used,
            "closed": bool(closing) or idea.get("status") in ("CLOSED", "EXPIRED"),
            "status": idea.get("status"),
            "exit_type": closing["type"] if closing else None, "exit_at": closing["at"] if closing else None,
            "exit_price": closing["price"] if closing else None, "realised_r": realised,
            "exit_reason": exit_reason(closing, realised), "counterfactual_t1_exit_r": counterfactual}
