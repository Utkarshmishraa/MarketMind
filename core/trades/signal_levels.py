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
Trade R stays measured from the stop recorded at entry (``levels_at_entry`` / ``levels.stop``). T-3919: for a leg ENTERED
ON an idea (the signal was out before the leg opened, the idea's stop has not moved since and the leg is still on its
own entry stop) that stop IS the idea's stop: the first follow records it as the leg's stop at entry (``entry_stop``,
the Tracker's own rule stop for the fill is kept for audit), so the Ideas card, the quick view and the trade file say one
stop and "trailed" is said only once the idea's stop (or the Tracker's trail) has moved it. A later plan version, a
signal that came after the entry, or one whose stop was refused never rewrites the stop at entry.
D-41 (owner 21 Nov 2026): that holds whether the idea's stop is tighter or LOOSER than the fill-time one, it is labelled
"stop from the idea's signal" (``stop_basis``), and when the idea's stop is on the wrong side of the entry, or the plan
has none, the fill-time stop is kept and the label says why ("stop from your fill (...)"). Past legs are unchanged.
Pure functions; the Tracker asks, records the event and saves. Decision support only: nothing here places, modifies or
cancels an order.
"""
from __future__ import annotations

from datetime import datetime

from shared.contracts import stop_words
from shared.contracts.event_kinds import STOP_HIT_KINDS
from shared.contracts.session_date import IST
from trades.personal_rules import _iso, _parse, own_plan, stop_in_force, stop_side_problem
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


def entered_on(pos: dict, plan: dict, own_stop: float | None) -> bool:
    """T-3919: was this leg entered on this idea, with the idea's stop still its first one? The first time the leg
    follows the idea, the signal was out at or before the leg opened, the idea's stop has not moved since its entry
    (``levels_at`` = ``signal_at``, ideas' own record) and the leg is still on its own stop at entry (not trailed)."""
    signal_at, opened = _when(plan.get("signal_at")), _when(pos.get("opened_at"))
    initial = parse_number((pos.get("levels") or {}).get("stop"))
    return ((pos.get("levels_source") or {}).get("idea_id") != plan.get("idea_id")
            and signal_at is not None and opened is not None and signal_at <= opened
            and _when(plan.get("levels_at")) == signal_at
            and own_stop is not None and initial is not None and abs(own_stop - initial) <= 1e-6)


def entry_basis(pos: dict, plan: dict, own_stop: float | None, signal_stop: float) -> dict | None:
    """D-41 (owner 21 Nov 2026): the stop basis of a leg entered on this idea (``entered_on``), else None. The leg's stop
    at entry is THE IDEA'S stop (``stop_words.IDEA_SIGNAL``), looser or tighter than the one worked out at the fill;
    when the idea's stop is on the wrong side of the leg's own entry (above it for a long, below it for a short) the
    fill-time stop is kept and the reason is said (``stop_words.FILL``). Past legs are never re-read: only the first
    follow of an idea decides."""
    if not entered_on(pos, plan, own_stop):
        return None
    entry = pos.get("entry_price") if pos.get("entry_price") is not None else pos.get("avg_price")
    if stop_side_problem(pos.get("side"), entry, signal_stop) is not None:
        return stop_words.stop_basis(stop_words.FILL, why="wrong_side", signal_stop=signal_stop,
                                     entry=parse_number(entry), side=pos.get("side"))
    return stop_words.stop_basis(stop_words.IDEA_SIGNAL)


def unusable_stop_basis(pos: dict, body: dict) -> dict | None:
    """D-41: an ACTIVE signal plan of an idea the leg was entered on that carries no usable stop: the fill-time stop is
    kept and says so. None when the plan is not that or the leg was not entered on it."""
    if body.get("status") != "ACTIVE" or not body.get("idea_id"):
        return None
    if parse_number(body.get("stop")) is not None:
        return None
    own = parse_number(pos.get("current_stop"))
    if not entered_on(pos, body, own):
        return None
    return stop_words.stop_basis(stop_words.FILL, why="no_stop")


def follow(pos: dict, plan: dict, now: datetime) -> dict:
    """What the latest ACTIVE signal plan changes on this leg. {"changes": {"targets"?, "current_stop"?}, "event":
    (type, text, extra) or None, "source": the levels' source block, "entry_stop": the idea's stop when it is the
    leg's stop at entry (``entry_basis``), else None, "stop_basis": D-41 where the stop at entry comes from (None when
    this follow does not decide it)}. Pure: the caller applies ``changes``, ``entry_stop`` and ``stop_basis``."""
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
    entry_stop = None
    basis = None   # D-41: where the leg's stop at entry comes from, decided at the first follow of the idea only
    if force["source"] in ("USER_PLAN", "BROKER_GTT") and force["stop"] is not None:
        if abs(signal_stop - force["stop"]) > 1e-6:
            refused = (f"signal stop ₹{_fmt(signal_stop)} not applied: {force['label']} ₹{_fmt(force['stop'])} is in "
                       "force and wins over signal levels")
    elif (basis := entry_basis(pos, plan, mia_stop, signal_stop)) is not None and basis["kind"] == stop_words.FILL:
        refused = f"signal stop ₹{_fmt(signal_stop)} not applied: {basis['reason']}"   # wrong side: the fill-time stop stays
    elif basis is not None:   # the idea's stop IS the stop at entry, tighter or looser than the fill-time one
        if sign * (signal_stop - mia_stop) > 1e-6 and ltp is not None and sign * (ltp - signal_stop) <= 0:
            refused = (f"signal stop ₹{_fmt(signal_stop)} not applied: the price {_fmt(ltp)} is already through it "
                       f"(your stop in force stays ₹{_fmt(mia_stop)})")
            basis = stop_words.stop_basis(stop_words.FILL, why="price_through", signal_stop=signal_stop)
        else:
            entry_stop = signal_stop
            if abs(signal_stop - mia_stop) > 1e-6:
                changes["current_stop"] = signal_stop
                stop_changed = True
                parts.append(f"stop is the idea's {_fmt(signal_stop)} (the rule stop for your own entry was "
                             f"{_fmt(mia_stop)})")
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
             "signal_stop": signal_stop, "refused": refused, "entry_stop_from_idea": entry_stop is not None}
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
    return {"changes": changes, "event": event, "source": source, "entry_stop": entry_stop, "stop_basis": basis}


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
