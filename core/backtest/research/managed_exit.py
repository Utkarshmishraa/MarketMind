"""T-3359 (board review 12 Nov 2026, options trader F2): a managed exit for one long-option lane alert. SIMULATED.

The lane exits every alert in full at T1 (about 1 R) or holds it to the session close with no trail and no time stop,
so the large winners a long option needs are cut at 1 R and a dead position bleeds time decay to the close. The exit
tested here is fixed by ``core/backtest/studies/t3359_lane_managed_exit_preregistration.json`` (``RULE``); it is
judged under the same execution models as the lane's own exit (backtest.research.execution: ask in, bid out from the
measured half-spread, slippage ticks, stop gaps, T1 only on a trade-through, stop first on a bar touching both):

* two lots; the original stop for both until T1;
* T1 (the resting sell limit fills on a trade-through): one lot out at T1, the runner's stop moves to the entry fill;
* the runner trails: its stop is the highest bar high since T1 x (1 - h) minus ``trail_r`` x the planned premium risk
  (entry - stop), never below the entry fill; it triggers on a bar low at or below it and fills at min(stop, bar open)
  x (1 - h) minus the slippage ticks (a gap fills worse, as the lane's stop does);
* time stop: if no bar's bid high reached the entry + ``time_stop_r`` R within ``time_stop_minutes`` of the first held
  minute, both lots go at that minute's close bid (minus slippage);
* otherwise out at the exit plan's last bar close bid, as the lane's own time exit.

Figures are per lot (the two lots' net / 2). Charges: option_charges.round_trip on each lot (one buy charged twice,
a few rupees conservative). Missing data is an outcome, never a guess (the execution module's DATA_UNAVAILABLE).
"""
from __future__ import annotations

from datetime import datetime, timedelta

from backtest.research import execution as ex

RULE = {"trail_r": 1.0, "time_stop_minutes": 60, "time_stop_r": 0.5}
T1_RUNNER, T1_RUNNER_TIME, TIME_STOP = "T1_THEN_TRAIL", "T1_THEN_TIME", "TIME_STOP"


def simulate(*, ask: float, stop: float, target: float | None, bars: list, start: datetime, exit_at: datetime,
             lot: float | None, model: ex.Model, cell: dict | None, tick: float, costs: dict | None,
             symbol: str | None = None, rule: dict | None = None) -> dict:
    """The managed exit of one alert (module docstring): {result, net (per lot), r, legs, ...}."""
    from option_charges import round_trip
    rule = {**RULE, **(rule or {})}
    out = {"model": model.name, "result": ex.UNAVAILABLE, "reason": None, "net": None, "r": None, "legs": []}
    if not lot:
        return {**out, "reason": "contract missing: no lot size"}
    h = ex.half_spread(cell, model)
    if h is None:
        return {**out, "reason": "no measured spread for this contract's class"}
    held = sorted((b for b in bars if start <= b.open_time < exit_at), key=lambda b: b.open_time)
    if not held:
        return {**out, "reason": "no bar of the contract after the alert"}
    slip = model.slip_ticks * tick
    entry = ask + slip
    if model.late_entry:
        entry = max(entry, held[0].open * (1.0 + h) + slip)
    risk = ask - stop
    stop_plan = ex._down(stop, h, slip)
    plan_charges = round_trip(entry, stop_plan, lot, costs, None, symbol)
    if plan_charges is None or risk <= 0:
        return {**out, "reason": "charges UNAVAILABLE for this date or contract" if plan_charges is None
                else "stop at or above the entry"}
    loss = (entry - stop_plan) * lot + plan_charges
    through = model.through_ticks * tick
    t_end = start + timedelta(minutes=int(rule["time_stop_minutes"]))
    proof = entry + float(rule["time_stop_r"]) * risk
    legs: list[tuple[str, float, datetime]] = []
    runner_stop, peak, reached = None, None, False
    for b in held:
        bid_high = b.high * (1.0 - h)
        if runner_stop is None:                       # both lots on the original stop
            if b.low <= stop:
                fill = ex._down(min(stop, b.open), h, slip)
                legs = [("STOP", fill, b.open_time), ("STOP", fill, b.open_time)]
                break
            if target is not None and bid_high >= float(target) + through:
                legs.append(("T1", float(target), b.open_time))
                runner_stop, peak = entry, b.high
                continue
            reached = reached or bid_high >= proof
            if not reached and b.open_time >= t_end - timedelta(minutes=1):
                fill = ex._down(b.close, h, slip)
                legs = [(TIME_STOP, fill, b.open_time), (TIME_STOP, fill, b.open_time)]
                break
        else:                                         # the runner after T1
            if b.low <= runner_stop:
                legs.append(("TRAIL", ex._down(min(runner_stop, b.open), h, slip), b.open_time))
                break
            peak = max(peak, b.high)
            runner_stop = max(entry, peak * (1.0 - h) - float(rule["trail_r"]) * risk)
    if len(legs) < 2:
        last = held[-1]
        fill = ex._down(last.close, h, slip)
        legs += [("TIME", fill, last.open_time)] * (2 - len(legs))
    nets = []
    for _, fill, _ in legs:
        charges = round_trip(entry, fill, lot, costs, None, symbol)
        if charges is None:
            return {**out, "reason": "charges UNAVAILABLE for this date or contract"}
        nets.append((fill - entry) * lot - charges)
    net = sum(nets) / 2.0
    kinds = [k for k, _, _ in legs]
    result = (ex.STOP if kinds[0] == "STOP" else TIME_STOP if kinds[0] == TIME_STOP
              else (T1_RUNNER if kinds[1] == "TRAIL" else T1_RUNNER_TIME) if kinds[0] == "T1"
              else ex.TIME_FLAT if abs(net / loss) < ex.NEAR_FLAT_R else ex.TIME_POS if net > 0 else ex.TIME_NEG)
    return {**out, "result": result, "entry_fill": round(entry, 4), "net": round(net, 2), "r": round(net / loss, 4),
            "loss_per_lot": round(loss, 2),
            "legs": [{"kind": k, "fill": round(f, 4), "at": at.isoformat()} for k, f, at in legs]}
