"""Outcome labeller for long-premium option trades (T-182, T-053). One labeller for MIA ideas and references.

Accuracy (user decision 5 Oct 2026): T1 traded before the stop, always reported with net rupees after costs.
Ambiguous bars (user decision T-053): a bar touching both the stop and T1 is resolved with finer bars when they
are supplied (``rules["fine_bars"]``); if it is still ambiguous it follows ``rules["ambiguous_bar_rule"]``
(default ``stop_first``). See docs/research/T-053-ambiguous-bars.md.

Labelling exit policy: the whole position exits at T1 or the stop, whichever trades first (a gap through the stop
fills at the bar open, the worse price; a gap through T1 is filled at T1, the conservative price). When neither
trades, the trade exits at the last close supplied (the caller limits ``bars`` to the horizon).
Costs come from ``config/costs.yaml`` (``option_charges.load_costs``). Pure functions: no I/O except the loaders.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from statistics import median
from typing import Any

from option_charges import costs_for


OUTCOMES = ("T1_BEFORE_STOP", "STOP_FIRST", "NEITHER", "NO_DATA")
# stop_first / open_heuristic: the live rule's values (ideas.ideas.lifecycle.ambiguous_rule, config/ideas.yaml
# ambiguous_bar_rule); target_first / ohlc_path: research sensitivity readings only
AMBIGUOUS_RULES = ("stop_first", "open_heuristic", "target_first", "ohlc_path")


# ── the one ambiguous-bar rule ──────────────────────────────────────────────────────────────────────────────────

def ambiguous_rule() -> str:
    """The configured rule for a bar touching both the stop and the target: config/ideas.yaml ``ambiguous_bar_rule`` read
    by its one owner (ideas.ideas.lifecycle.ambiguous_rule, which the live lifecycle step reads too)."""
    from ideas.ideas.lifecycle import ambiguous_rule as live_rule
    from shared.contracts.ideas_params import load_params
    return live_rule(load_params())


def first_in_bar(bar, stop: float, target: float, ticks=None, rule: str | None = None) -> tuple[str, bool]:
    """Review C (17 Nov 2026): which of the stop and the target a long-premium bar touching BOTH traded first, the one
    resolver of every outcome path (lane_outcome.walk, research.execution.simulate, this labeller's 1-minute bars).
    ``ticks``: the trades inside the bar, oldest first, as (time, price) pairs (the recorded tick tape) or None. The
    first tick at or below ``stop`` or at or above ``target`` decides, and the bar is then NOT ambiguous. Without a
    deciding tick the configured rule decides (``ambiguous_rule``; ``rule`` overrides it for a sensitivity reading)
    and the bar IS ambiguous. -> ("stop" | "t1", ambiguous)."""
    for _at, price in ticks or ():
        if price <= stop:
            return "stop", False
        if price >= target:
            return "t1", False
    return _order_in_bar(bar, stop, target, rule or ambiguous_rule()), True


# ── labeller ──────────────────────────────────────────────────────────────────────────────────────────────────

def _interval(bars: list) -> timedelta:
    gaps = [b.ts - a.ts for a, b in zip(bars, bars[1:]) if b.ts > a.ts]
    gaps = [g for g in gaps if g <= timedelta(hours=1)] or gaps
    return median(gaps) if gaps else timedelta(minutes=1)


def _order_in_bar(bar, stop: float, t1: float, rule: str) -> str:
    """'stop' or 't1' for a bar touching both levels, by rule (no finer data)."""
    if rule not in AMBIGUOUS_RULES:
        raise ValueError(f"unknown ambiguous_bar_rule {rule!r}")
    if rule == "target_first":
        return "t1"
    if rule == "open_heuristic":   # the live lifecycle's reading: a bar that OPENED at or beyond the target took it first
        return "t1" if bar.open >= t1 else "stop"
    if rule == "ohlc_path":  # TradingView broker-emulator heuristic: the extreme nearer the open trades first
        return "t1" if (bar.high - bar.open) <= (bar.open - bar.low) else "stop"
    return "stop"


def _resolve(bar, interval: timedelta, stop: float, t1: float, fine: list, rule: str) -> tuple[str, Any, bool]:
    """Return (first, at, ambiguous) for a bar touching both levels, using finer bars inside it if available."""
    inside = [f for f in fine if bar.ts <= f.ts < bar.ts + interval]
    for f in inside:
        hit_stop, hit_t1 = f.low <= stop, f.high >= t1
        if hit_stop and hit_t1:
            return _order_in_bar(f, stop, t1, rule), f.ts, True
        if hit_stop:
            return "stop", f.ts, False
        if hit_t1:
            return "t1", f.ts, False
    return _order_in_bar(bar, stop, t1, rule), bar.ts, True


def _empty(entry: float, stop: float, reason: str) -> dict:
    return {"outcome": "NO_DATA", "reason": reason, "first_touch_at": None, "ambiguous": False, "entry": entry,
            "stop": stop, "t1": None, "exit_price": None, "exit_reason": None, "mfe_points": None, "mae_points": None,
            "mfe_r": None, "mae_r": None, "time_to_t1_minutes": None, "gross_rupees": None, "cost_rupees": None,
            "costs": None, "net_rupees": None, "r_multiple": None, "net_r_multiple": None, "bars_used": 0}


STOP, MARKET = "STOP", "MARKET"   # T-2496 entry orders (rules["entry_order"])
# T-2735 (diagnosis stage 3: the replay filled 79 % of staged trades exactly at the trigger; live pays the market after
# reading the card): a buy-stop the trader enters only once the activation bar has closed (the card's first moment).
# It fills at the open of the next bar of the same IST day, never better than the trigger (a market buy after a
# trigger that pulled back is not credited the lower price).
STOP_NEXT_OPEN = "STOP_NEXT_OPEN"
# T-2802: the fill basis of a multi-day card on its session's last bar (the paper side: ideas.ideas.lifecycle
# OVERNIGHT_GAP_BASIS, the same word; backtest/tests/test_t2802_overnight_gap_entry.py keeps the two equal)
OVERNIGHT_GAP_OPEN = "OVERNIGHT_GAP_OPEN"
ENTRY_ORDERS = (STOP, MARKET, STOP_NEXT_OPEN)


def entry_fill(trigger: float, bars: list, entry_at: datetime, interval: timedelta, order: str,
               next_open: bool = False):
    """T-2496: (fill price, the bar the fill happened in, fill_basis) of a long-premium entry, or None when no bar
    can fill it. ``bars`` sorted by time.

    STOP: a buy-stop at ``trigger`` that activated in the bar ending at ``entry_at`` (``ts < entry_at <= ts +
    interval``). A bar that OPENED at or above the trigger gapped through it: the order fills at that open (GAP_OPEN),
    never at the trigger; otherwise at the trigger (TRIGGER). No such bar: at the trigger (the trigger time is the
    bar's own close, e.g. a 1-minute activation), basis TRIGGER.
    MARKET: an order placed at ``entry_at`` (the signal bar's close) fills at the open of the first bar starting at
    or after it on the same IST day (NEXT_BAR_OPEN); none = no fill.
    STOP_NEXT_OPEN (T-2735): the buy-stop activated by ``entry_at``; the trader acts on the card after that bar closed,
    so the fill is the next same-day bar's open (NEXT_BAR_OPEN), or the trigger when that open is below it
    (TRIGGER_FLOOR, conservative); no such bar = no fill.
    ``next_open`` (T-2802, owner 12 Nov 2026: a multi-day idea, lifecycle.fills_next_open): a MARKET order with no bar
    left in its session fills at the open of the next session's first bar (OVERNIGHT_GAP_OPEN, an overnight gap entry);
    a gap in the data (that bar is not of the next session) is still no fill."""
    if order == STOP:
        act = next((b for b in bars if b.ts < entry_at <= b.ts + interval), None)
        if act is not None and act.open >= trigger:
            return act.open, act, "GAP_OPEN"
        return trigger, act, "TRIGGER"
    from shared.contracts.session_date import ist_today
    nxt = next((b for b in bars if b.ts >= entry_at), None)
    if nxt is not None and next_open and order == MARKET and ist_today(nxt.ts) != ist_today(entry_at):
        import shared.session
        if ist_today(nxt.ts) == shared.session.next_session(ist_today(entry_at)):
            return nxt.open, nxt, OVERNIGHT_GAP_OPEN
        return None
    if nxt is None or ist_today(nxt.ts) != ist_today(entry_at):
        return None
    if order == STOP_NEXT_OPEN and nxt.open < trigger:
        return trigger, nxt, "TRIGGER_FLOOR"
    return nxt.open, nxt, "NEXT_BAR_OPEN"


def label_option_trade(entry: float, stop: float, targets: list[float], lot_size: int, bars: list, entry_at,
                       costs: dict, rules: dict, lots: int = 1) -> dict:
    """Label one long-premium trade. ``bars``: premium ``Bar``s from the entry onward, finest available.

    ``rules`` keys (all optional): ``ambiguous_bar_rule`` (stop_first | target_first | ohlc_path),
    ``fine_bars`` (1-minute bars used to resolve ambiguous coarser bars), ``until`` (datetime horizon end),
    ``spread`` (see ``option_charges.costs_for``), ``bar_interval_minutes`` (bar length; inferred from spacing if absent).
    ``exchange`` / ``symbol`` (T-955: a SENSEX/BANKEX or BFO trade is charged the BSE rate, see ``option_charges.costs_for``).
    ``entry_order`` (T-2496, :func:`entry_fill`): STOP or MARKET fills the entry at the first available price at or
    after the order (a gap is never filled at the planned price); absent = filled at ``entry`` (reference alerts).
    The STOP activation bar is labelled too: a T1 touch in it is after the fill (the path crosses the trigger first),
    a stop touch in it is counted conservatively (ambiguous unless the bar gapped, then it follows the fill).
    """
    rule = (rules or {}).get("ambiguous_bar_rule", "stop_first")
    if rule not in AMBIGUOUS_RULES:
        raise ValueError(f"unknown ambiguous_bar_rule {rule!r}")
    if not targets or entry is None or stop is None or not entry > stop:
        return _empty(entry, stop, "invalid levels (need entry > stop and a T1)")
    t1 = float(targets[0])
    if isinstance(entry_at, str):
        entry_at = datetime.fromisoformat(entry_at.replace(" ", "T"))
    ordered = sorted(bars or [], key=lambda b: b.ts)
    given = (rules or {}).get("bar_interval_minutes")
    interval = timedelta(minutes=float(given)) if given else _interval(ordered)
    until = (rules or {}).get("until")
    window = [b for b in ordered if b.ts + interval > entry_at and (until is None or b.ts < until)]
    planned, order = entry, (rules or {}).get("entry_order")
    fill_bar, fill_basis = None, None
    if order in ENTRY_ORDERS:
        filled = entry_fill(entry, ordered, entry_at, interval, order, bool((rules or {}).get("next_open")))
        if filled is None:
            return {**_empty(entry, stop, "no bar to fill the entry order after the signal on its day"),
                    "planned_entry": planned, "fill_basis": None}
        entry, fill_bar, fill_basis = filled
        if order != STOP:   # T-2645: a market fill happens at its bar's open; a bar before it is not the trade's
            window = [b for b in window if b.ts >= fill_bar.ts]
        if (order == STOP and fill_bar is not None and (until is None or fill_bar.ts < until)
                and all(b is not fill_bar for b in window)):
            window = [fill_bar] + window
    if not window:
        return _empty(entry, stop, "no premium bars after entry")
    fine = sorted((rules or {}).get("fine_bars") or [], key=lambda b: b.ts)
    # the plan's risk when the fill itself is at or below the stop (a market fill that opened through it)
    risk = entry - stop if entry > stop else planned - stop
    first, at, ambiguous, exit_price, used = None, None, False, None, []
    for bar in window:
        used.append(bar)
        hit_stop, hit_t1 = bar.low <= stop, bar.high >= t1
        if not (hit_stop or hit_t1):
            continue
        # T-2496: a bar opening AT the entry instant opens after the fill (it was ``>``: the bar right after a 5-minute
        # activation, whose open IS the next price, filled a gap through the stop at the stop instead of its open)
        after = bar.ts >= entry_at
        activation = order == STOP and bar is fill_bar and bar.ts < entry_at
        if activation:
            if hit_stop and hit_t1:
                first, at, ambiguous = _order_in_bar(bar, stop, t1, rule), bar.ts, True
            else:
                first, at = ("stop" if hit_stop else "t1"), bar.ts
                ambiguous = hit_stop and fill_basis != "GAP_OPEN"   # the low may precede the fill
        elif hit_stop and hit_t1 and after and (bar.open <= stop or bar.open >= t1):
            first, at = ("stop" if bar.open <= stop else "t1"), bar.ts  # the open already decides the order
        elif hit_stop and hit_t1:
            first, at, ambiguous = _resolve(bar, interval, stop, t1, fine, rule)
        else:
            first, at = ("stop" if hit_stop else "t1"), bar.ts
        if first == "stop":
            # a bar that opens after the entry beyond the stop (gap) fills at its open, the worse price
            exit_price = min(stop, bar.open) if after else stop
        else:
            exit_price = t1
        break
    if first is None:
        outcome, exit_price, exit_reason = "NEITHER", window[-1].close, "HORIZON_CLOSE"
    elif first == "t1":
        outcome, exit_reason = "T1_BEFORE_STOP", "T1"
    else:
        outcome, exit_reason = "STOP_FIRST", "STOP"
    high = max(b.high for b in used)
    low = min(b.low for b in used)
    if first == "t1":
        high = max(high, t1)
    mfe, mae = max(high - entry, 0.0), max(entry - low, 0.0)
    if first == "t1":  # an ambiguous/T1 bar's low may come after the exit; cap the adverse side at the stop
        mae = min(mae, risk)
    elif first == "stop":  # the stop bar's high may come after the exit; cap the favourable side below T1
        mfe = min(mfe, t1 - entry)
    qty = int(lot_size) * int(lots)
    gross = (exit_price - entry) * qty
    import option_charges
    from shared.contracts.session_date import ist_today
    # T-1157: price the trade with the fee schedule valid on its IST trade date (or a labelled current-fee scenario);
    # T-3145: the sale's STT at the rate of the sale's own date
    dated, schedule = option_charges.schedule_for_trade(costs, ist_today(entry_at), ist_today(at or window[-1].ts))
    # T-3369: a stop filled AT its level pays the measured overrun beyond it (a gap through it already fills at the open)
    at_level = "STOP_HIT" if first == "stop" and exit_price == stop else None
    cost = costs_for(entry, exit_price, lot_size, lots, dated, (rules or {}).get("spread"),
                     (rules or {}).get("exchange"), (rules or {}).get("symbol"), at_entry=entry_at, at_exit=at,
                     stop_exit=at_level, risk=risk)
    cost["fee_schedule"] = schedule
    net = gross - cost["total"] if cost["total"] is not None else None   # T-955: unknown charges stay unknown
    minutes = round((at - entry_at).total_seconds() / 60.0, 1) if first == "t1" else None
    return {"outcome": outcome, "first_touch_at": at.isoformat() if at else None, "ambiguous": ambiguous,
            "ambiguous_rule": rule if ambiguous else None, "entry": entry, "stop": stop, "t1": t1,
            "exit_price": round(exit_price, 2), "exit_reason": exit_reason,
            "mfe_points": round(mfe, 2), "mae_points": round(mae, 2),
            "mfe_r": round(mfe / risk, 3), "mae_r": round(mae / risk, 3),
            "time_to_t1_minutes": max(minutes, 0.0) if minutes is not None else None,
            "gross_rupees": round(gross, 2), "cost_rupees": cost["total"], "costs": cost,
            "net_rupees": round(net, 2) if net is not None else None,
            "r_multiple": round((exit_price - entry) / risk, 3),
            "net_r_multiple": round(net / (risk * qty), 3) if qty and net is not None else None, "lots": lots, "lot_size": lot_size,
            "bars_used": len(used), "bar_interval_minutes": round(interval.total_seconds() / 60.0, 1),
            **({"planned_entry": planned, "fill_basis": fill_basis} if order in ENTRY_ORDERS else {})}


def label_walked_exit(entry: float, stop: float, t1: float | None, exit_price: float, exit_reason: str, exit_at: datetime,
                      lot_size: int, entry_at: datetime, costs: dict, rules: dict, lots: int = 1) -> dict:
    """T-3021: one long-premium trade whose exit its own rule already decided (a paper trial's index walk): no bar is
    read here, only the same fill-to-rupees arithmetic and the same dated costs as ``label_option_trade``. ``stop``: the
    premium stop at the entry, the trade's risk unit. T1_BEFORE_STOP on a target exit, STOP_FIRST on the first stop,
    NEITHER on anything else (a trail, a flip, the plan exit)."""
    import option_charges
    from shared.contracts.session_date import ist_today
    risk = entry - stop
    qty = int(lot_size) * int(lots)
    dated, schedule = option_charges.schedule_for_trade(costs, ist_today(entry_at), ist_today(exit_at))   # T-3145
    cost = costs_for(entry, exit_price, lot_size, lots, dated, (rules or {}).get("spread"),
                     (rules or {}).get("exchange"), (rules or {}).get("symbol"), at_entry=entry_at, at_exit=exit_at,
                     stop_exit="STOP_HIT" if exit_reason == "STOP" else None, risk=risk)   # T-3369
    cost["fee_schedule"] = schedule
    gross = (exit_price - entry) * qty
    net = gross - cost["total"] if cost["total"] is not None else None
    outcome = {"TARGET": "T1_BEFORE_STOP", "STOP": "STOP_FIRST"}.get(exit_reason, "NEITHER")
    minutes = round((exit_at - entry_at).total_seconds() / 60.0, 1) if outcome == "T1_BEFORE_STOP" else None
    return {"outcome": outcome, "first_touch_at": exit_at.isoformat(), "ambiguous": False, "ambiguous_rule": None,
            "entry": entry, "stop": stop, "t1": t1, "exit_price": round(exit_price, 2), "exit_reason": exit_reason,
            "time_to_t1_minutes": minutes, "gross_rupees": round(gross, 2), "cost_rupees": cost["total"], "costs": cost,
            "net_rupees": round(net, 2) if net is not None else None,
            "r_multiple": round((exit_price - entry) / risk, 3) if risk > 0 else None,
            "net_r_multiple": round(net / (risk * qty), 3) if risk > 0 and qty and net is not None else None,
            "lots": lots, "lot_size": lot_size, "fill_basis": "SLOT_PRICE"}


# ── T-2346: the managed exit (the exit the trader is shown) ──────────────────────────────────────────────────────
# docs/reviews/2026-10-30-strategy-research.md H3c / P1: half the position exits at T1; the other half moves its stop to
# the entry price and runs to T2 = entry + runner_t1_multiple x (T1 - entry); everything still open is flat by the plan
# exit (D-001 revised, T-2348). Scored in its own cells next to the in-force t1_or_stop labelling (validation.yaml
# labelling.managed_exit); T-2421 (owner 30 Oct): the gate and the certification judge it (labelling.certify_exit).
MANAGED_EXIT = "managed_exit"


def runner_exit(entry: float, t2: float, bars: list, after: datetime, until: datetime | None) -> float | None:
    """The runner half after T1: stop at the entry price, target ``t2``, else the last close in the window. Starts on
    the bar after the T1 bar (no intrabar order is known); stop first on a bar touching both; a bar opening through a
    level fills at its open (through the stop: the worse price; through T2: a resting limit sell fills at the open).
    The research's own runner (docs/reviews/2026-10-30-strategy-research.md H3b/H3c), moved here as the one copy."""
    window = [b for b in bars if b.ts > after and (until is None or b.ts < until)]
    if not window:
        return None
    for b in window:
        if b.low <= entry:
            return min(entry, b.open)
        if b.high >= t2:
            return max(t2, b.open)
    return window[-1].close


def label_managed_exit(entry: float, stop: float, targets: list[float], lot_size: int, bars: list, entry_at,
                       costs: dict, rules: dict, plan_exit_at: datetime, policy: dict) -> dict | None:
    """One trade under the managed exit, per lot (two halves of one lot each, averaged; the research's own measure).
    ``plan_exit_at``: the entry session's plan exit (aware); bars ending after it are not used. None when the entry is
    at or after the plan exit, or the trade cannot be labelled (no rupees)."""
    if isinstance(entry_at, str):
        entry_at = datetime.fromisoformat(entry_at.replace(" ", "T"))
    given = (rules or {}).get("bar_interval_minutes")
    interval = timedelta(minutes=float(given)) if given else _interval(sorted(bars or [], key=lambda b: b.ts))
    until = plan_exit_at - interval + timedelta(seconds=1)   # the last bar used ends by the plan exit
    if entry_at >= until:
        return None
    first = label_option_trade(entry, stop, targets, lot_size, bars, entry_at, costs, {**(rules or {}), "until": until})
    if first.get("net_rupees") is None:
        return None
    entry = first["entry"]   # T-2496: the fill (rules["entry_order"]); the runner and the risk use it
    out = {"outcome": first["outcome"], "exit_reason": "PLAN_EXIT" if first["exit_reason"] == "HORIZON_CLOSE"
           else first["exit_reason"], "plan_exit_at": plan_exit_at.isoformat(), "runner_exit_price": None}
    net, gross, cost = first["net_rupees"], first["gross_rupees"], first["cost_rupees"]
    if first["outcome"] == "T1_BEFORE_STOP":
        t1 = float(targets[0])
        plan = first.get("planned_entry", entry)   # T2 is a level of the plan, not of the fill
        t2 = plan + float(policy["runner_t1_multiple"]) * (t1 - plan)
        price = runner_exit(entry, t2, bars, datetime.fromisoformat(first["first_touch_at"]), until)
        price = t1 if price is None else price   # no bar after the T1 bar: the runner exits at T1 too
        import option_charges
        from shared.contracts.session_date import ist_today
        dated, _ = option_charges.schedule_for(costs, ist_today(entry_at))
        leg = costs_for(entry, price, lot_size, 1, dated, (rules or {}).get("spread"), (rules or {}).get("exchange"),
                        (rules or {}).get("symbol"), at_entry=entry_at)
        if leg["total"] is None:
            return None
        g2 = (price - entry) * int(lot_size)
        share = float(policy["partial_at_t1"])
        net = share * net + (1 - share) * (g2 - leg["total"])
        gross = share * gross + (1 - share) * g2
        cost = share * cost + (1 - share) * leg["total"]
        out["runner_exit_price"] = round(price, 2)
        out["exit_reason"] = "T1_THEN_" + ("STOP_AT_ENTRY" if price <= entry else "T2" if price >= t2 else "PLAN_EXIT")
    risk = (entry - stop) * int(lot_size)
    return {**out, "net_rupees": round(net, 2), "gross_rupees": round(gross, 2), "cost_rupees": round(cost, 2),
            "net_r_multiple": round(net / risk, 3) if risk > 0 else None}
