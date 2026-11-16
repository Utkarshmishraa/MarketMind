"""T-2792 (owner 5 Nov 2026 06:35: "held trades follow the latest MarketMind signal levels"): the rule that moves a held
leg's levels to the latest signal plan the ideas service reports for its contract (``GET /api/ideas/signal-plan``).

Before, a leg's levels stayed anchored to its first entry (trade-analysis conclusion 8). Now, on the Tracker's plan
recheck interval:
  * the signal's targets replace the leg's targets when they differ ("Targets updated 10:45 · T2 627.90 → 640.10");
  * the signal's stop replaces the rule stop in force only when it is TIGHTER (above it for a long, below for a short)
    and the price is not already through it. A stop is never loosened: a looser signal stop is recorded as "signal stop
    ₹X not applied: looser than your stop in force ₹Y" and ignored;
  * your own plan (USER_PLAN) wins over signal levels altogether; with your broker GTT stop in force the signal's stop
    is not applied (its targets still are);
  * a leg with no open signal on its contract keeps its levels, said plainly (``source``).
Trade R stays measured from the stop recorded at entry (``levels_at_entry`` / ``levels.stop`` are never rewritten).
Pure functions; the Tracker asks, records the event and saves. Decision support only: nothing here places, modifies or
cancels an order.
"""
from __future__ import annotations

from datetime import datetime

from shared.contracts.event_kinds import STOP_HIT_KINDS
from shared.contracts.session_date import IST
from trades.personal_rules import _iso, _parse, own_plan, stop_in_force
from shared.contracts.numeric import parse_number

LEVELS_UPDATED = "LEVELS_UPDATED"                    # signal levels applied (targets and / or a tighter stop)
SIGNAL_STOP_NOT_APPLIED = "SIGNAL_STOP_NOT_APPLIED"  # only a signal stop that was refused (looser, or yours in force)


def _when(value) -> datetime | None:
    try:
        at = _parse(str(value)) if value else None
    except ValueError:
        return None
    return at if at is not None and at.tzinfo else None


def _hm(at: datetime) -> str:
    return at.astimezone(IST).strftime("%H:%M")


def signal_words(signal_at, now: datetime) -> str:
    """'the 10:42 signal' (today, IST); 'the 4 Nov 10:42 signal' on another day; 'the signal' when undated."""
    at = _when(signal_at)
    if at is None:
        return "the signal"
    local = at.astimezone(IST)
    same_day = local.date() == now.astimezone(IST).date()
    return f"the {local:%H:%M} signal" if same_day else f"the {local.day} {local:%b %H:%M} signal"


def plan_key(plan: dict) -> str:
    """One version of a signal plan: its idea, stop and targets (a change of any is a new plan)."""
    targets = ",".join(f"{float(t):.2f}" for t in plan.get("targets") or [])
    return f"{plan.get('idea_id')}|{float(plan['stop']):.2f}|{targets}"


def _fmt(value: float) -> str:
    return f"{value:,.2f}"


def entry_source(now: datetime) -> dict:
    return {"kind": "ENTRY", "checked_at": _iso(now),
            "text": "set at entry; no open MarketMind signal on this contract, so they stay as they are"}


def own_plan_source() -> dict:
    return {"kind": "YOUR_PLAN", "text": "your own plan is in force; MarketMind signal levels are not applied"}


def follow(pos: dict, plan: dict, now: datetime) -> dict:
    """What the latest ACTIVE signal plan changes on this leg. {"changes": {"targets"?, "current_stop"?}, "event":
    (type, text, extra) or None, "source": the levels' source block}. Pure: the caller applies ``changes``."""
    levels = pos.get("levels") or {}
    sign = 1 if pos.get("side") == "BUY" else -1
    words = signal_words(plan.get("signal_at"), now)
    source = {"kind": "SIGNAL", "idea_id": plan.get("idea_id"), "signal_at": plan.get("signal_at"),
              "levels_at": plan.get("levels_at"), "key": plan_key(plan), "text": f"from {words}"}
    changes: dict = {}
    parts: list[str] = []
    old_targets = [t for t in (parse_number(v) for v in levels.get("targets") or []) if t is not None]
    new_targets = [float(t) for t in plan["targets"]]
    if len(old_targets) != len(new_targets) or any(abs(a - b) > 1e-6 for a, b in zip(old_targets, new_targets)):
        changes["targets"] = new_targets
        moved = []
        for n in range(max(len(old_targets), len(new_targets))):
            old = old_targets[n] if n < len(old_targets) else None
            new = new_targets[n] if n < len(new_targets) else None
            if old is None:
                moved.append(f"T{n + 1} {_fmt(new)} added")
            elif new is None:
                moved.append(f"T{n + 1} {_fmt(old)} dropped")
            elif abs(old - new) > 1e-6:
                moved.append(f"T{n + 1} {_fmt(old)} → {_fmt(new)}")
        parts.append(" · ".join(moved))
    force = stop_in_force(pos)
    mia_stop, signal_stop = parse_number(pos.get("current_stop")), float(plan["stop"])
    ltp = parse_number(pos.get("ltp"))
    refused = None
    stop_changed = False
    if force["source"] in ("USER_PLAN", "BROKER_GTT") and force["stop"] is not None:
        if abs(signal_stop - force["stop"]) > 1e-6:
            refused = (f"signal stop ₹{_fmt(signal_stop)} not applied: {force['label']} ₹{_fmt(force['stop'])} is in "
                       "force and wins over signal levels")
    elif mia_stop is not None and sign * (signal_stop - mia_stop) > 1e-6:
        if ltp is not None and sign * (ltp - signal_stop) <= 0:
            refused = (f"signal stop ₹{_fmt(signal_stop)} not applied: the price {_fmt(ltp)} is already through it "
                       f"(your stop in force stays ₹{_fmt(mia_stop)})")
        else:
            changes["current_stop"] = signal_stop
            stop_changed = True
            parts.append(f"stop {_fmt(mia_stop)} → {_fmt(signal_stop)}")
    elif mia_stop is not None and sign * (signal_stop - mia_stop) < -1e-6:
        refused = (f"signal stop ₹{_fmt(signal_stop)} not applied: looser than your stop in force ₹{_fmt(mia_stop)}")
    what = ("Targets and stop" if "targets" in changes and stop_changed else "Stop" if stop_changed
            else "Targets" if "targets" in changes else None)
    extra = {"idea_id": plan.get("idea_id"), "signal_at": plan.get("signal_at"), "levels_at": plan.get("levels_at"),
             "previous_targets": old_targets, "new_targets": new_targets, "previous_stop": mia_stop,
             "signal_stop": signal_stop, "refused": refused}
    if what:
        summary = f"{what} updated {_hm(now)} · {' · '.join(parts)}" + (f"; {refused}" if refused else "")
        extra.update(summary=summary, new_stop=signal_stop if stop_changed else None,
                     level=signal_stop if stop_changed else None)
        event = (LEVELS_UPDATED, f"{pos.get('tradingsymbol')}: {summary} (follows {words}, idea {plan.get('idea_id')}).",
                 extra)
    elif refused:
        summary = f"Stop unchanged {_hm(now)} · {refused}"
        extra["summary"] = summary
        event = (SIGNAL_STOP_NOT_APPLIED, f"{pos.get('tradingsymbol')}: {refused} ({words}, idea {plan.get('idea_id')}).",
                 extra)
    else:
        event = None
    return {"changes": changes, "event": event, "source": source}


def targets_still_hit(old_hit, targets: list[float], side: str, peak: float | None) -> int:
    """T-2957: how many of a replacing signal's targets the leg has reached, for its kept ``targets_hit``. A signal that
    replaces extended targets (5 Nov: T1-T6 hit, the new plan has 3 targets above the price) left the old count, so the
    leg read 'every target reached'. In order from T1: a BUY leg's best price since entry (``peak``) reached it; never
    more than before, never more than the new plan has. A SELL leg (no best price kept) only loses the excess."""
    hit = max(0, int(old_hit or 0))
    if str(side).upper() != "BUY" or peak is None:
        return min(hit, len(targets))
    reached = 0
    for target in targets:
        if peak < target:
            break
        reached += 1
    return min(hit, reached)


def ended_source(previous: dict | None, now: datetime) -> dict:
    """No open signal now: a leg whose levels came from a signal keeps them (said so); else its entry levels."""
    if previous and previous.get("kind") == "SIGNAL":
        # live 5 Nov 16:20: called on every recheck, so the note was appended again each time (50 copies on the card);
        # the note is added once to the signal's own text (stored repeats are cleaned on the next recheck)
        base = str(previous.get("text") or "from the signal").split(" (that signal is no longer open")[0]
        return {**previous, "ended_at": previous.get("ended_at") or _iso(now),
                "text": f"{base} (that signal is no longer open; the levels stay)"}
    return entry_source(now)


def skip_reason(pos: dict) -> str | None:
    """Why the leg does not follow signal levels at all: not open, no levels, its stop already hit, or your plan."""
    if pos.get("status") != "OPEN":
        return "closed"
    if (pos.get("levels") or {}).get("status") != "AVAILABLE":
        return "no levels"
    if STOP_HIT_KINDS & set(pos.get("events_seen") or []):
        return "stop hit"
    if own_plan(pos) is not None:
        return "your plan"
    return None
