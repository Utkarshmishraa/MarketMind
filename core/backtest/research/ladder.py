"""T-3974: the studied alert channel's exit ladder as a test exit on OUR recorded entries. SIMULATED, RESEARCH ONLY.

R-116 / R-117 read the channel's posts: its ideas carry a stop and two targets, and after a target it moves the stop. The
observed medians (owner 17 Nov 2026; the channel's own words, not ours, never shown as ours) are:

* stock options: stop 30 %, T1 +28 %, T2 +56 % of the entry premium;
* NIFTY options: stop 16 %, T1 +20 %, T2 +35 %;
* when T1 is reached the stop moves to cost (the entry price); when T2 is reached it moves to T1.

Every figure above is UNCALIBRATED (a studied outside ladder, read from posts), registered in ``LADDERS`` before any
result. The question is only: on the SAME entries (our sent alerts and paper trades), after the same spread, slippage and
charges, does this exit ladder do better than our own exit plan (the alert's stop and T1, then the plan exit)? Nothing
here changes an alert, a card or a setting.

What the ticket leaves open is what happens after T2; both readings are registered, so neither is picked after a result:
``runner`` (the stop sits at T1 and the position runs to the plan exit) and ``exit`` (the position is sold at T2).

The fills are execution.simulate's model, unchanged: the bid is the bar's traded price x (1 - half-spread), a stop-market
fills at the worse of the stop and the bar's open at the bid minus the slippage, a resting sell limit at a rung fills only
when the bid traded THROUGH it (a touch is not a fill); a bar touching the stop and the next rung is resolved by
``outcomes.first_in_bar`` (recorded trades, else the configured rule, flagged ambiguous). A raised stop applies from the
bar AFTER the rung bar (the order inside one bar is unknown), the conservative reading. Levels are measured from the alert's
ask, the price the channel's percentages mean; the P&L is from our entry fill.

Grade: ``grade`` never gives PROVEN. A comparison on recorded entries is a development reading; PROVEN needs the research
rule library's forward record, deflated Sharpe and the rest (backtest.research.grading).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from backtest.research import execution as ex
from backtest.research import metrics
from backtest.research.execution import STOP, TARGET, TIME_FLAT, TIME_NEG, TIME_POS, UNAVAILABLE

TRAILED_STOP = "TRAILED_STOP"   # the stop was raised by a rung and then hit
LABEL = ("SIMULATED / UNCALIBRATED: the studied channel's exit ladder (observed medians of its posts) on our recorded "
         "entries, after spread, slippage and charges; a development reading, never shown as ours, never a rule")
MIN_TRADES = 30        # a grade needs this many judged trades (the research library's own minimum)
SMALL_EDGE_P = 0.95    # share of day-resamples above zero a SMALL EDGE needs (UNCALIBRATED convention)


@dataclass(frozen=True)
class Ladder:
    name: str
    stop_pct: float      # the first stop, as a fraction of the entry premium below it
    t1_pct: float
    t2_pct: float
    after_t2: str        # "runner" (stop at T1, held to the plan exit) or "exit" (sold at T2)
    words: str


def _ladders() -> dict[str, Ladder]:
    out = {}
    for who, (stop, t1, t2), source in (
            ("STOCK_OPTION", (0.30, 0.28, 0.56), "stock options: stop 30 %, T1 +28 %, T2 +56 %"),
            ("NIFTY", (0.16, 0.20, 0.35), "NIFTY options: stop 16 %, T1 +20 %, T2 +35 %")):
        for after, tail in (("runner", "after T2 the stop sits at T1 and the position runs to the plan exit"),
                            ("exit", "sold at T2")):
            name = f"{who}_{after.upper()}"
            out[name] = Ladder(name, stop, t1, t2, after,
                               f"studied channel, {source}; stop to cost at T1, to T1 at T2; {tail}")
    return out


LADDERS = _ladders()


def levels(ask: float, ladder: Ladder) -> dict:
    """The ladder's price levels from the alert's ask."""
    return {"stop": ask * (1.0 - ladder.stop_pct), "t1": ask * (1.0 + ladder.t1_pct), "t2": ask * (1.0 + ladder.t2_pct)}


def simulate_ladder(*, ask: float, ladder: Ladder, bars: list, start: datetime, exit_at: datetime, lot: float | None,
                    model: ex.Model, cell: dict | None, tick: float, costs: dict | None, symbol: str | None = None,
                    bar_close: float | None = None, ticks_of=None) -> dict:
    """The outcome of one recorded entry exited by ``ladder``. Same fields as ``execution.simulate`` plus ``rung``
    (0 none, 1 T1, 2 T2 reached), ``ladder`` and ``rung_at``. Missing data is its own outcome (DATA_UNAVAILABLE), never a guess."""
    from backtest.outcomes import first_in_bar
    from option_charges import round_trip
    base = {"model": model.name, "ladder": ladder.name, "result": UNAVAILABLE, "reason": None, "entry_fill": None,
            "exit_fill": None, "exit_at": None, "net": None, "r": None, "loss_per_lot": None, "rung": 0,
            "rung_at": {}, "charges": None, "gap": False, "ambiguous": False, "lot": lot}
    if not lot:
        return {**base, "reason": "contract missing: no lot size"}
    h = ex.half_spread(cell, model)
    if h is None:
        return {**base, "reason": "no measured spread for this contract's class"}
    held = sorted((b for b in bars if start <= b.open_time < exit_at), key=lambda b: b.open_time)
    if not held:
        return {**base, "reason": "no bar of the contract after the alert", "half_spread": h}
    slip = model.slip_ticks * tick
    plan_ask = float(bar_close) * (1.0 + h) if bar_close is not None else float(ask)
    entry = plan_ask + slip
    if model.late_entry:
        entry = max(entry, held[0].open * (1.0 + h) + slip)
    lv = levels(plan_ask, ladder)
    stop0_fill = ex._down(lv["stop"], h, slip)
    first_charges = round_trip(entry, stop0_fill, lot, costs, None, symbol)
    if first_charges is None:
        return {**base, "reason": "charges UNAVAILABLE for this date or contract", "half_spread": h}
    loss = (entry - stop0_fill) * lot + first_charges
    out = {**base, "entry_fill": round(entry, 4), "half_spread": round(h, 6), "loss_per_lot": round(loss, 2)}
    stop, rung, result, fill, at = lv["stop"], 0, None, None, None
    for b in held:
        hit_stop = b.low <= stop
        rungs = []   # the rungs this bar's bid traded through, in order
        probe = rung
        while probe < 2 and b.high * (1.0 - h) >= (lv["t1"] if probe == 0 else lv["t2"]) + model.through_ticks * tick:
            probe += 1
            rungs.append(probe)
        if hit_stop and rungs:
            through = (lv["t1"] if rung == 0 else lv["t2"]) + model.through_ticks * tick
            first, out["ambiguous"] = first_in_bar(b, stop, through / (1.0 - h), ticks_of(b) if ticks_of else None)
            if first == "stop":
                rungs = []
            else:
                hit_stop = False
        if hit_stop:
            out["gap"] = b.open < stop
            fill, at = ex._down(min(stop, b.open), h, slip), b.open_time
            result = STOP if rung == 0 else TRAILED_STOP
            break
        for r in rungs:
            rung = r
            out["rung_at"][f"t{r}"] = b.open_time.isoformat()
        if rungs:
            if rung == 2 and ladder.after_t2 == "exit":
                fill, at, result = lv["t2"], b.open_time, TARGET
                break
            stop = plan_ask if rung == 1 else lv["t1"]   # to cost at T1, to T1 at T2: from the next bar
    if result is None:
        last = held[-1]
        fill, at = ex._down(last.close, h, slip), last.open_time
    charges = round_trip(entry, fill, lot, costs, None, symbol)
    if charges is None:
        return {**out, "reason": "charges UNAVAILABLE for this date or contract"}
    net = (fill - entry) * lot - charges
    r = net / loss if loss > 0 else None
    if result is None:
        result = TIME_FLAT if r is not None and abs(r) < ex.NEAR_FLAT_R else TIME_POS if net > 0 else TIME_NEG
    return {**out, "result": result, "rung": rung, "exit_fill": round(fill, 4), "exit_at": at.isoformat(),
            "net": round(net, 2), "r": None if r is None else round(r, 4), "charges": charges}


def grade(summary: dict, boot: dict) -> str:
    """NO EDGE or SMALL EDGE only (docstring): enough judged trades, a positive total after costs and at least
    ``SMALL_EDGE_P`` of day-resamples above zero."""
    if summary["trades"] < MIN_TRADES or not (summary["total"] or 0) > 0:
        return "NO EDGE"
    return "SMALL EDGE" if (boot.get("p_positive") or 0) >= SMALL_EDGE_P else "NO EDGE"


def compare(entries: list[dict], run, days: list[str], segment=lambda e: "all") -> dict:
    """Our own exit plan against every registered ladder on the same entries.

    ``entries``: dicts (any fields the caller's ``run`` needs, ``session`` and the segment's fields). ``run(entry, policy)``
    -> the simulated trade for ``policy`` "plan" or a ladder name. Result: {segment: {policy: {"summary", "bootstrap",
    "grade", "rungs"}}}, a policy judged only on the entries all policies could judge (so no policy looks better because
    it dropped a hard trade), and the dropped count."""
    policies = ["plan", *LADDERS]
    by_seg: dict[str, list[dict]] = defaultdict(list)
    for e in entries:
        by_seg[segment(e)].append(e)
    out: dict = {"label": LABEL, "segments": {}}
    for seg, rows in sorted(by_seg.items()):
        trades = {p: [{**run(e, p), "session": e["session"]} for e in rows] for p in policies}
        keep = [i for i in range(len(rows)) if all(trades[p][i]["net"] is not None for p in policies)]
        block = {"entries": len(rows), "judged_on_all": len(keep), "dropped": len(rows) - len(keep), "policies": {}}
        for p in policies:
            sel = [trades[p][i] for i in keep]
            s, b = metrics.summary(sel, days), metrics.bootstrap(sel, days)
            block["policies"][p] = {"summary": s, "bootstrap": b, "grade": grade(s, b),
                                    "rungs": {k: sum(1 for t in sel if t.get("rung", 0) >= k) for k in (1, 2)}
                                    if p != "plan" else None,
                                    "words": LADDERS[p].words if p in LADDERS else "our own exit plan: the alert's stop and T1, then the plan exit"}
        out["segments"][seg] = block
    return out
