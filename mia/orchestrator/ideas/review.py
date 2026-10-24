"""Deterministic post-mortem for one idea: outcome, excursions, timing and avoidable-failure flags.

Facts come only from recorded bars and the idea's immutable events. An optional local-LLM narrative
may explain these facts but never adds new ones.
"""
from __future__ import annotations

from datetime import datetime
from math import isfinite

import market_schedule
from market_contracts.event_kinds import STOP_HIT_KINDS
from orchestrator.ideas.series import IST, Bar

CLOSING = {"TARGET_HIT", "STOP_HIT", "TRAILING_STOP_HIT", "TIME_EXIT", "EXPIRY_EXIT"}


def _closing_event(idea: dict) -> dict | None:
    for event in idea["events"]:
        if event["type"] in CLOSING or (event["type"].startswith("TARGET_") and event["detail"].get("final")):
            return event
    return None


def review_idea(idea: dict, bars: list[Bar], bar_minutes: int) -> dict:
    """bars: the idea's own instrument (option premium for options, the stock for equity), any span."""
    entry = idea.get("entry")
    activation = next((event for event in idea.get("events", []) if event.get("type") in {"ACTIVATED", "NEW_IDEA"}), None)
    entered = activation is not None
    opened = activation.get("detail", {}) if activation else {}
    initial_stop = opened.get("stop", idea.get("stop"))
    targets = opened.get("targets") or idea.get("targets", [])
    try:
        entry_at = datetime.fromisoformat(idea.get("entry_at", ""))
        valid_time = entry_at.tzinfo is not None
    except (TypeError, ValueError):
        valid_time = False
    incomplete = (not isinstance(entry, (int, float)) or not isfinite(entry) or entry <= 0
                  or not valid_time or not isinstance(targets, list) or not targets
                  or any(not isinstance(value, (int, float)) or not isfinite(value) or value <= 0 for value in targets)
                  or not isinstance(initial_stop, (int, float)) or not isfinite(initial_stop) or initial_stop <= 0)
    if not entered or incomplete:
        outcome = "INSUFFICIENT_EVIDENCE" if entered else "NOT_ENTERED"
        return {"idea_id": idea["idea_id"], "instrument": idea.get("symbol", "Unknown"),
                "outcome": outcome, "result_pct": None, "entry": entry if entered else None,
                "initial_stop": idea.get("stop") if entered else None, "targets": idea.get("targets", []) if entered else [], "initial_risk_pct": None,
                "max_favourable_excursion_pct": None, "max_adverse_excursion_pct": None,
                "minutes_in_trade": None, "converted": False, "realised_legs": [],
                "bars_examined": 0, "flags": ["Trade review unavailable: recorded trade evidence is incomplete." if entered else "No recorded activation: this idea is not an entered trade."],
                "method": "No return is inferred for an unentered or incomplete idea."}
    buy_premium = idea["kind"] == "OPTION" or idea["side"] == "BUY"
    sign = 1 if buy_premium else -1
    closing = _closing_event(idea)
    closed_at = datetime.fromisoformat(closing["at"]) if closing else None
    during = [b for b in bars if b.ts >= entry_at and (closed_at is None or b.ts < closed_at)]
    after = [b for b in bars if closed_at is not None and b.ts >= closed_at]
    entry = idea["entry"]

    outcome = closing["type"] if closing else "OPEN"
    exit_price = closing["price"] if closing else None
    stopped = outcome in STOP_HIT_KINDS
    target_exit = outcome == "TARGET_HIT" or (closing is not None and outcome.startswith("TARGET_"))

    def excursion(series: list[Bar], favourable: bool) -> float | None:
        """Extremes while the position existed: the exit bar's move beyond the exit fill is not counted."""
        if not series:
            return None
        if favourable == buy_premium:
            extreme = max(b.high for b in series)
        else:
            extreme = min(b.low for b in series)
        capped = (favourable and target_exit) or (not favourable and stopped)
        if capped and exit_price is not None:
            extreme = min(extreme, exit_price) if favourable == buy_premium else max(extreme, exit_price)
        return round(sign * (extreme - entry) / entry * 100, 2)

    result_pct = closing["detail"].get("return_pct") if closing else None
    flags = []
    risk_pct = abs(entry - initial_stop) / entry * 100
    mfe, mae = excursion(during, True), excursion(during, False)
    if outcome in STOP_HIT_KINDS:
        stop_bar = next((b for b in during[-3:] + after[:1] if (b.low <= idea["stop"] if buy_premium else b.high >= idea["stop"])), None)
        if stop_bar and (stop_bar.close > idea["stop"] if buy_premium else stop_bar.close < idea["stop"]):
            flags.append("STOPPED_BY_WICK: the stop traded intrabar but the bar closed back inside the stop")
        if after and (max(b.high for b in after) >= targets[0] if buy_premium else min(b.low for b in after) <= targets[0]):
            flags.append("TARGET_REACHED_AFTER_EXIT: price reached the first target after the stop-out")
        if mfe is not None and mfe >= (targets[0] - entry) / entry * 100 * sign * 0.8:
            flags.append("GAVE_BACK_GAINS: reached at least 80% of the way to target before stopping out")
    if risk_pct < 1.0 and idea["kind"] == "EQUITY":
        flags.append(f"TIGHT_STOP: initial risk only {risk_pct:.2f}% of entry")
    local_entry = entry_at.astimezone(IST)
    opened = market_schedule.session_open_at(local_entry.date())          # T-492: open from the session schedule
    first_bar_minutes = ((local_entry.hour * 60 + local_entry.minute) - (opened.hour * 60 + opened.minute)
                         if opened else None)
    if first_bar_minutes is not None and first_bar_minutes <= bar_minutes * 2:
        flags.append("OPENING_ENTRY: triggered within the first two bars of the session (gap / noise risk)")
    if idea.get("ambiguous_bars"):
        flags.append(f"AMBIGUOUS_BARS: {idea['ambiguous_bars']} bar(s) touched stop and target; stop assumed first")
    minutes = round((closed_at - entry_at).total_seconds() / 60) if closed_at else None
    return {"idea_id": idea["idea_id"], "instrument": idea["contract"]["label"] if idea.get("contract") else idea["symbol"],
            "outcome": outcome, "result_pct": result_pct, "entry": entry, "initial_stop": initial_stop,
            "targets": targets, "initial_risk_pct": round(risk_pct, 2), "max_favourable_excursion_pct": mfe,
            "max_adverse_excursion_pct": mae, "minutes_in_trade": minutes,
            "converted": any(e["type"] == "CONVERTED" for e in idea["events"]),
            "follows_idea_id": idea.get("follows_idea_id"),   # a positional follow-up is its own outcome (panel Q3)
            "realised_legs": idea.get("realised_legs", []), "bars_examined": len(during), "flags": flags,
            "method": "Deterministic from recorded bars and the idea's immutable events; no outcome is inferred."}


def review_prompt(review: dict, reasons: list[str]) -> str:
    return ("You review a rule-based trade idea for a trader. Use ONLY the facts below; do not add prices, news or "
            "predictions, and do not give investment advice. In 4 short sentences: what triggered it, how it played "
            "out, whether any flag points to an avoidable failure, and one concrete rule change worth testing in replay."
            f"\nTrigger reasons: {'; '.join(reasons)}\nFacts: {review}")
