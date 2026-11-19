"""A premium plan on a MODELLED option path, with the research execution model. RESEARCH, SIMULATED, UNCALIBRATED.

Companion of ``channel_rules`` (which finds the entries). Here: the Black-Scholes premium of one contract over the
underlying's recorded minutes (``premium_path``; MODELLED = UNVALIDATED, the same convention as the backtest engine's
``premium_bars``) and the channel's premium plan on it (``Plan``: stop %, target ladder, partial booking, stop moved to
cost or to the previous rung, time exit; ``plan_trade``).

Fills are ``execution.simulate``'s model, unchanged: the bar's traded price is read as the mid, the bid is the mid x
(1 - h), h the measured half-spread of the contract's class and premium band (the friction table, Oct-Nov 2026 quotes,
labelled there); the entry is the first minute's open x (1 + h) plus the model's slippage ticks; a stop-market sells at the
worse of the stop and the bar's open at the bid, minus the slippage; a resting target fills only when the bid traded
THROUGH it (a touch is not a fill); a bar that touches the stop and a target counts as the stop (T-053, the conservative
ambiguous-bar rule, no tick data in a modelled path); a raised stop applies from the NEXT bar. Charges are
``option_charges.round_trip`` once per sold leg (brokerage is per order, so a partial booking pays a second order).

R = net over the planned loss of the whole position at its first stop (stop fill and charges included), as in
``execution.simulate``.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np

from backtest.research import execution as ex
from backtest.research.channel_rules import FLAT_MIN, IST, day_epoch  # noqa: F401  (the one session constants)

LABEL = ("SIMULATED / UNCALIBRATED: a modelled (Black-Scholes, UNVALIDATED) premium path from recorded underlying bars; "
         "half-spread from the friction table, slippage ticks UNCALIBRATED, charges from the dated schedule")
RISK_FREE_NOTE = "backtest.yaml engine.modelled.risk_free_rate"


@dataclass(frozen=True)
class OptionSpec:
    """The contract a rule buys. ``expiry_ts`` is the expiry instant in epoch seconds (shared.session's, 15:30 IST)."""
    underlying: str
    side: str
    strike: float
    expiry: date
    expiry_ts: float
    lot: int
    tick: float


def _ndtr(x):
    from scipy.special import ndtr
    return ndtr(x)


def bs_vec(spot: np.ndarray, strike: float, years: np.ndarray, sigma: np.ndarray, rate: float, call: bool) -> np.ndarray:
    """Black-Scholes premium (``shared.contracts.option_facts.bs_price`` vectorised: same formula, no dividend)."""
    years = np.maximum(years, 1e-6)
    root = sigma * np.sqrt(years)
    d1 = (np.log(spot / strike) + (rate + 0.5 * sigma * sigma) * years) / root
    d2 = d1 - root
    disc = strike * np.exp(-rate * years)
    return spot * _ndtr(d1) - disc * _ndtr(d2) if call else disc * _ndtr(-d2) - spot * _ndtr(-d1)


def tick_round(values: np.ndarray, tick: float) -> np.ndarray:
    """Premiums on the contract tick (ideas.ideas.options.round_premium, vectorised)."""
    return np.round(np.floor(values / tick + 0.5) * tick, 2)


def iv_const(sigma: float):
    return lambda spot: np.full(np.shape(spot), float(sigma))


def iv_path(sigma0: float, ref: float, elasticity: float, floor: float, cap: float):
    """The engine's ``IvPath`` as a vector function: sigma(S) = sigma0 x (S / ref)^-elasticity, clipped to [floor, cap]."""
    return lambda spot: np.clip(sigma0 * np.power(np.asarray(spot, dtype=float) / ref, -elasticity), floor, cap)


def premium_path(parts: list[tuple[date, np.ndarray]], spec: OptionSpec, iv, rate: float) -> dict:
    """The MODELLED premium bars of ``spec`` over underlying minute rows (``parts``: [(session, rows [m, o, h, l, c])] in
    time order). The engine's convention: a call's high comes from the underlying's high, a put's from its low; time to
    expiry at each bar's end; ``iv``: a vector function of the spot (``iv_const`` / ``iv_path``). Returns arrays ``t``
    (epoch seconds of the bar open), ``o h l c`` (premium), ``u`` (underlying open) and the ``session`` list."""
    call = spec.side == "CE"
    out = {k: [] for k in ("t", "o", "h", "l", "c", "u")}
    sess: list = []
    for session, rows in parts:
        if not len(rows):
            continue
        ts = day_epoch(session) + rows[:, 0] * 60.0
        years = (spec.expiry_ts - (ts + 60.0)) / (365.0 * 86400.0)

        def price(s):
            return tick_round(bs_vec(s, spec.strike, years, iv(s), rate, call), spec.tick)
        hi_src, lo_src = (rows[:, 2], rows[:, 3]) if call else (rows[:, 3], rows[:, 2])
        out["t"].append(ts)
        out["u"].append(rows[:, 1])
        out["o"].append(price(rows[:, 1]))
        out["h"].append(price(hi_src))
        out["l"].append(price(lo_src))
        out["c"].append(price(rows[:, 4]))
        sess += [session] * len(rows)
    cat = {k: (np.concatenate(v) if v else np.zeros(0)) for k, v in out.items()}
    return {**cat, "session": sess}


# ------------------------------------------------------------------------------------------------------ the plan

@dataclass(frozen=True)
class Plan:
    """A premium plan, levels measured from the entry ask (the price the channel's percentages mean).

    ``targets``: gains over the ask that are sold into (resting limits). ``book``: the share of the position sold at each
    target (zeros = the target only moves the stop). ``stop_after``: after target i the stop goes to "cost" (the ask) or
    "prev" (the previous target, or the cost after the first). ``exit_rule``: "EOD" sell at 15:15 of the entry session,
    "NEXT" at 15:15 of the next session, "H<minutes>" that many minutes after the entry (never past the EOD)."""
    name: str
    stop_pct: float
    targets: tuple = ()
    book: tuple = ()
    stop_after: tuple = ()
    exit_rule: str = "EOD"
    words: str = ""


STOP, TRAILED, TARGET, TIME = "STOP", "TRAILED_STOP", "TARGET", "TIME"


def exit_epoch_for(rule: str, entry_epoch: float, session: date, next_session: date | None) -> float:
    """The epoch second a held position is sold at the latest (bars opening before it are held): "EOD" 15:15 of the entry
    session, "NEXT" 15:15 of the next session (the entry session's when none is held), "H<m>" ``m`` minutes after the entry,
    never past the entry session's 15:15."""
    eod = day_epoch(session) + FLAT_MIN * 60.0
    if rule == "EOD":
        return eod
    if rule == "NEXT":
        return day_epoch(next_session) + FLAT_MIN * 60.0 if next_session is not None else eod
    return min(entry_epoch + int(rule[1:]) * 60.0, eod)


def plan_trade(path: dict, start: int, plan: Plan, *, half_spread: float, tick: float, lot: float, costs: dict | None,
               symbol: str, model: ex.Model = ex.MODELS["base"], exit_epoch: float | None = None) -> dict:
    """Run ``plan`` on the premium ``path`` entered at bar index ``start`` (its open). ``exit_epoch``: bars opening at or
    after it are not held (the time exit sells at the last held bar's close). Returns the trade (``net`` rupees for one
    lot, ``r``, ``result``, the legs, ``exit_at`` epoch seconds, ``rungs``)."""
    from option_charges import round_trip
    o, h, l, c, t = (path[k].tolist() if isinstance(path[k], np.ndarray) else path[k] for k in ("o", "h", "l", "c", "t"))
    n = len(o)
    base = {"plan": plan.name, "result": ex.UNAVAILABLE, "net": None, "r": None, "reason": None, "rungs": 0,
            "ambiguous": 0, "legs": [], "entry_fill": None, "exit_at": None, "lot": lot}
    if start >= n:
        return {**base, "reason": "no bar after the signal"}
    mid0 = float(o[start])
    if mid0 <= 0:
        return {**base, "reason": "premium at the entry minute is zero"}
    slip = model.slip_ticks * tick
    ask = mid0 * (1.0 + half_spread)
    entry = ask + slip
    through = model.through_ticks * tick
    stop = max(ask * (1.0 - plan.stop_pct), 0.0)
    levels = [ask * (1.0 + g) for g in plan.targets]
    stop0_fill = ex._down(stop, half_spread, slip)
    first_charges = round_trip(entry, stop0_fill, lot, costs, None, symbol)
    if first_charges is None:
        return {**base, "reason": "charges UNAVAILABLE for this date or contract"}
    loss = (entry - stop0_fill) * lot + first_charges
    if loss <= 0:
        return {**base, "reason": "no planned loss"}
    limit = exit_epoch if exit_epoch is not None else float("inf")
    remaining, rung, legs, ambiguous, result = 1.0, 0, [], 0, None
    last_i = start
    exit_at = float(t[start])
    for i in range(start, n):
        if t[i] >= limit:
            break
        last_i = i
        hit_stop = l[i] <= stop
        reached = []
        probe = rung
        while probe < len(levels) and h[i] * (1.0 - half_spread) >= levels[probe] + through:
            probe += 1
            reached.append(probe)
        if hit_stop:
            if reached:
                ambiguous += 1
            fill = ex._down(min(stop, o[i]), half_spread, slip)
            legs.append((remaining, fill))
            remaining, exit_at, result = 0.0, float(t[i]), (STOP if rung == 0 else TRAILED)
            break
        for r_ in reached:
            sold = plan.book[r_ - 1] if r_ - 1 < len(plan.book) else 0.0
            sold = min(sold, remaining)
            if sold > 0:
                legs.append((sold, levels[r_ - 1]))
                remaining -= sold
            rung = r_
            move = plan.stop_after[r_ - 1] if r_ - 1 < len(plan.stop_after) else "none"
            if move == "cost":
                stop = max(stop, ask)
            elif move == "prev":
                stop = max(stop, levels[r_ - 2] if r_ >= 2 else ask)
        if remaining <= 1e-9:
            exit_at, result = float(t[i]), TARGET
            remaining = 0.0
            break
    if remaining > 1e-9:
        fill = ex._down(float(c[last_i]), half_spread, slip)
        legs.append((remaining, fill))
        exit_at = float(t[last_i])
    gross = sum(f * (fill - entry) * lot for f, fill in legs)
    charges = 0.0
    for f, fill in legs:
        part = round_trip(entry, fill, lot * f, costs, None, symbol)
        if part is None:
            return {**base, "reason": "charges UNAVAILABLE for this date or contract"}
        charges += part
    net = gross - charges
    r = net / loss
    if result is None:
        result = ex.TIME_FLAT if abs(r) < ex.NEAR_FLAT_R else ex.TIME_POS if net > 0 else ex.TIME_NEG
    return {**base, "result": result, "net": round(net, 2), "r": round(r, 4), "rungs": rung, "ambiguous": ambiguous,
            "legs": [(round(f, 4), round(p, 4)) for f, p in legs], "entry_fill": round(entry, 4),
            "exit_at": exit_at, "charges": round(charges, 2), "loss_per_lot": round(loss, 2),
            "ret_pct": round(sum(f * (p - entry) for f, p in legs) / entry * 100, 3)}


# -------------------------------------------------------------------------------------------- registered plans

def _ladder_plans() -> dict[str, Plan]:
    """The four ladders of backtest.research.ladder (the studied channel's medians), as plans with no partial booking."""
    out = {}
    for who, (stop, t1, t2) in (("STOCK_OPTION", (0.30, 0.28, 0.56)), ("NIFTY", (0.16, 0.20, 0.35))):
        out[f"LADDER_{who}_RUNNER"] = Plan(f"LADDER_{who}_RUNNER", stop, (t1, t2), (0.0, 0.0), ("cost", "prev"), "EOD",
                                           f"ladder.py {who}: stop {stop:.0%}, T1 +{t1:.0%} (stop to cost), T2 +{t2:.0%} "
                                           "(stop to T1), runs to 15:15")
        out[f"LADDER_{who}_EXIT"] = Plan(f"LADDER_{who}_EXIT", stop, (t1, t2), (0.0, 1.0), ("cost", "prev"), "EOD",
                                         f"ladder.py {who}: stop {stop:.0%}, T1 +{t1:.0%} (stop to cost), sold at T2 +{t2:.0%}")
    return out


LADDER_PLANS = _ladder_plans()


def overnight_plans() -> dict[str, Plan]:
    """Held to 15:15 of the NEXT session (the channel holds 17 % of its ideas overnight): three plans, to read the effect of
    the overnight hold on the same entries."""
    return {
        "S25_CHAN_BOOK50_NEXT": Plan("S25_CHAN_BOOK50_NEXT", 0.25, (0.30, 0.48), (0.5, 0.25), ("cost", "prev"), "NEXT",
                                     "stop 25 %, targets +30 % / +48 %, 50 % at T1 and 25 % at T2, stop to cost then T1, held to 15:15 of the next session"),
        "S25_CHAN_NOBOOK_NEXT": Plan("S25_CHAN_NOBOOK_NEXT", 0.25, (0.30, 0.48), (0.0, 0.0), ("cost", "prev"), "NEXT",
                                     "stop 25 %, targets +30 % / +48 % (no booking), stop to cost then T1, held to 15:15 of the next session"),
        "S25_NOTARGET_NEXT": Plan("S25_NOTARGET_NEXT", 0.25, (), (), (), "NEXT",
                                  "stop 25 %, no target, held to 15:15 of the next session"),
    }


def plan_grid() -> dict[str, Plan]:
    """The registered plan grid, fixed before any result: stop % x target ladder x partial booking x time exit.
    The channel's observed medians (posts, UNCALIBRATED): stop about 22 %, T1 about +30 %, T2 about +48 %; it books part
    at T1 and moves the stop to cost (1,148 of 2,892 ideas show a stop update, 1,074 to cost)."""
    out: dict[str, Plan] = dict(LADDER_PLANS)
    ladders = {"TIGHT": (0.20, 0.35), "CHAN": (0.30, 0.48), "WIDE": (0.50, 1.00)}
    for stop in (0.15, 0.25, 0.35):
        for lname, tg in ladders.items():
            for part, (book, after) in {"BOOK50": ((0.5, 0.25), ("cost", "prev")),
                                         "NOBOOK": ((0.0, 0.0), ("cost", "prev"))}.items():
                for exit_rule in ("H45", "EOD"):
                    name = f"S{int(stop * 100)}_{lname}_{part}_{exit_rule}"
                    out[name] = Plan(name, stop, tg, book, after, exit_rule,
                                     f"stop {stop:.0%}, targets +{tg[0]:.0%} / +{tg[1]:.0%}, "
                                     f"{'50 % at T1 and 25 % at T2, stop to cost then T1' if part == 'BOOK50' else 'no booking, stop to cost then T1'}, "
                                     f"{'time exit 45 min after entry' if exit_rule == 'H45' else 'time exit 15:15'}")
    for stop in (0.15, 0.25, 0.35):          # no targets at all: the stop and the time exit only
        for exit_rule in ("H45", "EOD"):
            name = f"S{int(stop * 100)}_NOTARGET_{exit_rule}"
            out[name] = Plan(name, stop, (), (), (), exit_rule, f"stop {stop:.0%}, no target, time exit {exit_rule}")
    out.update(overnight_plans())
    return out
