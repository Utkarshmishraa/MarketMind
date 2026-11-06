"""T-1006: the staged family's three loss-cutting filters (T-869 study), ONE definition for the live pass and the backtest.

Both paths reach these through ``staged.simulate_staged`` (live: ``IdeaService``; backtest: ``backtest.core.engine``
``_staged_ideas``), which asks ``verdicts`` at the instant an idea would ACTIVATE (for an immediate "at" entry that is
the posting minute), on bars closed by that instant only, so replay == live.

The filters (config/ideas.yaml ``staged.loss_filters``; every value UNCALIBRATED, read from the T-869 development tables
and confirmed on its 614-session holdout only as HARM REDUCTION, docs/reviews/2026-10/t869-improvement-study.md):

* ``market_agrees``: the market index (NIFTY 50) has moved the trade's way since the session open (the first bar's open
  to the last bar closed by the activation). Bullish exposure needs a rise, bearish a fall; flat, missing or stale
  index bars = not taken (fails closed).
* ``cost_share``: the modelled round-trip cost of a T1 exit (``option_charges``: charges + slippage on both sides, the
  formula ``option_charges.costs_for`` uses) is at most ``max_pct`` % of the T1 reward in rupees. Unknown cost =
  not taken.
* ``late_cutoff``: no activation after ``after`` (a session-schedule anchor, "CM_CAS.open+285m" = 14:00 IST in
  every schedule era so far) for the listed exposures (BEARISH: the PE-buy side today). No schedule era = not taken.

Exposure is segment-generic: an option BUY of a CE, a future BUY or a stock BUY is BULLISH; a PE BUY, a future SELL or a
stock SELL is BEARISH; an option SELL flips the option's direction. Only option buying is built today; the other rows
are the placeholders the same filters will read.

``mode``: ``enforce`` (a failing idea is cancelled, IDEA_CANCELLED reason LOSS_FILTER), ``shadow`` (every verdict is
stamped on the ACTIVATED event, nothing dropped: the per-filter study run) or ``off``.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Iterable

import shared.session
import option_charges
from shared.contracts.money import rupees
from ideas.ideas.series import IST, Bar

REASON = "LOSS_FILTER"
DETAIL_KEY = "loss_filters"
NAMES = ("market_agrees", "cost_share", "late_cutoff")
MODES = ("enforce", "shadow", "off")
BULLISH, BEARISH = "BULLISH", "BEARISH"
STOCK, INDEX = "STOCK", "INDEX"


def settings(params: dict) -> dict:
    """The loss filters in force from the staged parameters: {"mode", "apply_to", <name>: its block} for every enabled
    filter. {} = none in force (mode off, block absent or every filter disabled): the rule is unchanged."""
    raw = params.get("loss_filters") or {}
    mode = str(raw.get("mode") or "off")
    if mode not in MODES or mode == "off":
        return {}
    enabled = {n: dict(raw[n]) for n in NAMES if isinstance(raw.get(n), dict) and raw[n].get("enabled")}
    if not enabled:
        return {}
    return {"mode": mode, "apply_to": [str(a).upper() for a in raw.get("apply_to") or (STOCK,)], **enabled}


def applies(cfg: dict, index: bool) -> bool:
    return bool(cfg) and (INDEX if index else STOCK) in cfg["apply_to"]


def exposure(option_type: str | None, side: str = "BUY") -> str:
    """BULLISH / BEARISH underlying exposure of a position: CE (or a future / stock, option_type None or "FUT") bought
    is BULLISH, PE bought is BEARISH; selling flips it."""
    bullish = str(option_type or "FUT").upper() != "PE"
    return BULLISH if bullish == (str(side).upper() == "BUY") else BEARISH


def market_return(market_bars: Iterable[Bar], at: datetime, max_age_minutes: float) -> float | None:
    """Fractional move of the market index from the session's first bar open to the last 1-minute bar closed by
    ``at`` (same session). None when there is no such bar or it closed more than ``max_age_minutes`` before ``at``."""
    day = at.astimezone(IST).date()
    session = [b for b in market_bars if b.session == day]
    closed = [b for b in session if b.ts + timedelta(minutes=1) <= at]
    if not closed or session[0].open <= 0:
        return None
    if at - (closed[-1].ts + timedelta(minutes=1)) > timedelta(minutes=float(max_age_minutes)):
        return None
    return closed[-1].close / session[0].open - 1


def round_trip_cost(entry: float, exit_price: float, quantity: int, costs: dict | None, exchange: str | None = None,
                    symbol: str | None = None, tick: float | None = None, *, at=None,
                    spread_pct: float | None = None) -> float | None:
    """T-3132 (finding 1): what the trade pays on a round trip ``entry`` -> ``exit_price``, in rupees: charges plus crossing
    the spread on both sides. ``spread_pct``: the contract's live quoted spread, % of mid, charged as half that percent of
    each side's premium; without it the measured table for this class, time and premium, labelled by ``cost_basis``. It
    does not narrow by moneyness: on the ideas' own quotes that cell read 1.10 % against 0.77 % quoted, the wider one 0.90 %,
    so the narrow cell would refuse ideas on a cost they do not pay. The shared formulas of ``option_charges``. None: UNAVAILABLE."""
    charges = option_charges.round_trip(entry, exit_price, quantity, costs, exchange, symbol)
    sides = [option_charges.slippage_per_unit(p, None if spread_pct is None else p * spread_pct / 100.0, costs, tick,
                                              symbol, at) for p in (entry, exit_price)]
    if charges is None or None in sides:
        return None
    return round(charges + sum(sides) * quantity, option_charges.decimals(costs))


def cost_basis(entry: float, symbol: str | None, costs: dict | None, at, spread_pct: float | None) -> dict:
    """What the cost filter read, for the stored verdict: the live quote, or the table's cell with its sample."""
    if spread_pct is not None:
        return {"basis": "LIVE_QUOTE", "spread_pct": round(spread_pct, 3)}
    if ((costs or {}).get("slippage") or {}).get("friction_table"):
        cell = option_charges.friction_for(symbol, entry, at)
        if cell is None:
            return {"basis": option_charges.UNMEASURED}
        return {"basis": "FRICTION_TABLE", "cell": cell["cell"], "asked": cell["asked"], "half_spread_pct": cell["pct"],
                "n": cell["n"], "sessions": cell["sessions"], "sparse": cell["sparse"], "table": cell["table"]}
    return {"basis": "FALLBACK_PCT"}


def _cutoff(value: Any, day: date) -> datetime | None:
    try:
        t = shared.session.resolve_time(value, day)
    except shared.session.ScheduleError:
        return None
    return datetime.combine(day, t, IST) if t is not None else None


def verdicts(cfg: dict, *, at: datetime, direction: str, entry: float, t1: float, lot_size: int | None,
             market_bars: list[Bar] | None, costs: dict | None, exchange: str | None = None,
             symbol: str | None = None, tick: float | None = None, spread_pct: float | None = None) -> dict[str, dict]:
    """{name: {"passed": bool, "why": plain words, ...measured values}} for every filter in ``cfg``, all evaluated (no
    short cut), so a study can read each filter alone and the combination from one run."""
    out: dict[str, dict] = {}
    if "market_agrees" in cfg:
        f = cfg["market_agrees"]
        move = market_return(market_bars or [], at, float(f.get("max_bar_age_minutes", 5)))
        index = f.get("index", "NIFTY 50")
        if move is None:
            out["market_agrees"] = {"passed": False, "move_pct": None,
                                    "why": f"{index} direction since the open is unknown (no recent closed bar)"}
        else:
            ok = move > 0 if direction == BULLISH else move < 0
            out["market_agrees"] = {"passed": ok, "move_pct": round(move * 100, 3),
                                    "why": f"{index} {move * 100:+.2f}% since the open "
                                           f"{'agrees with' if ok else 'is against'} a {direction.lower()} trade"}
    if "cost_share" in cfg:
        f = cfg["cost_share"]
        limit = float(f["max_pct"])
        qty = int(lot_size or 0)
        reward = abs(t1 - entry) * qty
        cost = round_trip_cost(entry, t1, qty, costs, exchange, symbol, tick, at=at,
                               spread_pct=spread_pct) if qty > 0 else None
        read = cost_basis(entry, symbol, costs, at, spread_pct)
        if cost is None or reward <= 0:
            out["cost_share"] = {"passed": False, "cost_rupees": cost, "reward_rupees": round(reward, 2),
                                 "max_pct": limit, "cost_read": read, "why": "the round-trip cost of a T1 exit is unknown"}
        else:
            share = 100 * cost / reward
            out["cost_share"] = {"passed": share <= limit, "cost_rupees": cost, "reward_rupees": round(reward, 2),
                                 "share_pct": round(share, 1), "max_pct": limit, "cost_read": read,
                                 "why": f"round-trip cost of a T1 exit {rupees(cost)} is {share:.0f}% of the T1 reward "
                                        f"{rupees(reward)} (limit {limit:g}%)"}
    if "late_cutoff" in cfg:
        f = cfg["late_cutoff"]
        exposures = [str(e).upper() for e in f.get("exposures") or ()]
        if direction in exposures:
            cutoff = _cutoff(f["after"], at.astimezone(IST).date())
            if cutoff is None:
                out["late_cutoff"] = {"passed": False, "cutoff": None,
                                      "why": "the session schedule has no time for the late cut-off"}
            else:
                ok = at <= cutoff
                out["late_cutoff"] = {"passed": ok, "cutoff": cutoff.isoformat(),
                                      "why": f"{direction.lower()} activation at {at.astimezone(IST):%H:%M} is "
                                             f"{'before' if ok else 'after'} the {cutoff:%H:%M} cut-off"}
    return out


def failed(result: dict[str, dict]) -> list[str]:
    return [n for n in NAMES if n in result and not result[n]["passed"]]


def plain(result: dict[str, dict]) -> str:
    """The failing filters in plain words, joined (empty when every filter passed)."""
    return "; ".join(result[n]["why"] for n in failed(result))
