"""T-3771 slice (roadmap Phase 3, design V-17, trades owns it): the scenario tool on the owner's live book. The owner
chooses an underlying move (a gap, applied to every underlying the book holds), an implied volatility change in vol
points and a number of trading sessions passing; the read says what each open leg and the whole book would be worth
then. INFORMATION ONLY (D-006): every figure is SIMULATED, nothing gates, approves or sizes, and nothing places, modifies
or cancels an order. Read only, owner only (/api/trades/personal is the owner's prefix).

The pricer sits behind ONE function, ``price_scenario``: it takes the legs, the underlying price now and the three
choices, and returns the model value of each leg now and after the scenario. Today it is Black-Scholes-Merton at each
option's own implied volatility (shared.contracts.strategy_math, the same formula the stress grid uses; Black-76 off a
future of the same expiry); a better-validated pricer replaces ``price_scenario`` alone, the read around it does not
change. A future or a share moves one for one (a future's basis is held).

Left (next slices of the ticket): the to-expiry distribution of the underlying (Merton jump or bootstrap) and the
overnight band's next-morning record (x of n nights). What the figures ignore is said on every read (``IGNORES``)."""
from __future__ import annotations

import asyncio
import math
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query

import shared.session
from shared.contracts import option_facts as of
from shared.contracts import strategy_math as sm
from shared.contracts.kite_names import is_index
from shared.contracts.money import rupees
from shared.contracts.kite_session import ACCOUNT_CHOICE_PATTERN, account_meta, account_scope
from trades import portfolio_risk as pr
from trades.at_open import underlying_name

ROUTE = "/api/trades/personal/portfolio-risk/scenario"
LABEL = ("SIMULATED: what your open positions would be worth after the move, volatility change and days you choose; "
         "a model, not a forecast. Information only: nothing is ordered")
PRICER = ("Black-Scholes-Merton at each option's own implied volatility (Black-76 off a same-expiry future); a future or "
          "a share moves one for one")
IGNORES = [
    "every underlying moves by the same percent, the way you choose it (no beta between them)",
    "the volatility change is the same number of points on every option, with no skew or term structure",
    "days are trading sessions; time decay uses trading minutes, so a weekend costs no more than a night",
    "margin, charges, taxes, dividends, early exercise and a future's basis change are not modelled",
    "an option that expires inside the days chosen is valued at its payoff at the moved price",
]
# What the owner may choose: input bounds of the read (DISPLAY, not a market value); the web draws its fields from them
LIMITS = {"move_pct": [-20.0, 20.0], "iv_points": [-30.0, 30.0], "days": [0, 20]}


def _check_inputs(move_pct: float, iv_points: float, days: int) -> None:
    for name, value in (("move_pct", move_pct), ("iv_points", iv_points), ("days", days)):
        lo, hi = LIMITS[name]
        if not math.isfinite(value) or not lo <= value <= hi:
            raise ValueError(f"{name} must be between {lo:g} and {hi:g}")
    if int(days) != days:
        raise ValueError("days must be a whole number of trading sessions")


def _later(now: datetime, days: int, schedule) -> datetime:
    """The same IST clock time ``days`` trading sessions on (shared.session.next_session, over weekends and holidays)."""
    later = now
    for _ in range(int(days)):
        later = sm.one_session_later(later, schedule)
    return later


def price_scenario(legs: list[sm.Leg], quote: sm.Quote, now: datetime, *, index: bool | None, kind: str,
                   move_pct: float, iv_points: float, days: int, schedule=None, cfg: dict | None = None) -> dict[str, Any]:
    """THE pricer (swap this function, nothing else): the model value in rupees of each leg now and after the scenario.
    {"unavailable": why | None, "quality", "legs": [{"value_now", "value_after", "iv", "years_after"}]}.
    Unavailable (never a guess) when the underlying has no price or an option has no solvable implied volatility."""
    sched = schedule or shared.session.load()
    conf = cfg or sm.load_config()
    marked = sm.mark(legs, quote, now, index=index, underlying_kind=kind, schedule=sched, cfg=conf)
    out: dict[str, Any] = {"unavailable": None, "quality": marked["quality"], "legs": []}
    if marked["underlying"]["quality"] == "MISSING":
        out["unavailable"] = "no price of the underlying is held"
        return out
    rows = marked["legs"]
    no_iv = [i for i, r in enumerate(rows) if r["kind"] in sm.OPTION_KINDS and r["iv"] is None and (r["years"] or 0) > 0]
    if no_iv:
        out["unavailable"] = "no implied volatility can be read for " + ", ".join(str(legs[i].tradingsymbol or f"leg {i + 1}")
                                                                                 for i in no_iv)
        return out
    spot, r, q = float(quote.price), marked["inputs"]["rate"], marked["inputs"]["dividend_yield"]
    after_spot = spot * (1 + move_pct / 100.0)
    later = _later(now, days, sched)
    for leg, row in zip(legs, rows):
        if leg.kind in sm.LINEAR_KINDS:
            base = row["price_now"] if row["price_now"] is not None else spot
            out["legs"].append({"value_now": leg.signed_quantity * base,
                                "value_after": leg.signed_quantity * base * (1 + move_pct / 100.0),
                                "iv": None, "years_after": None})
            continue
        years = row["years"] or 0.0
        if days:
            years_after = of.trading_clock_years_at(now, later, leg.expiry, sched.closed_days(), sched, index=index)
            if years_after is None:
                years_after = of.years_between(later, leg.expiry, sched, index=index)
        else:
            years_after = years
        years_after = max(0.0, years_after)
        vol = row["iv"] or 0.0
        vol_after = max(of.IV_BAND[0], vol + iv_points / 100.0) if vol else 0.0
        value_now = leg.signed_quantity * sm.bsm_price(spot, leg.strike, years, vol, r, q, leg.kind)
        value_after = leg.signed_quantity * sm.bsm_price(after_spot, leg.strike, years_after, vol_after, r, q, leg.kind)
        out["legs"].append({"value_now": value_now, "value_after": value_after, "iv": vol or None,
                            "years_after": years_after})
    return out


def _name(pos: dict) -> str:
    return pr.name_of(pos)


def assess(positions: list[dict], now: datetime, *, move_pct: float, iv_points: float, days: int, schedule=None,
           cfg: dict | None = None, fallbacks: dict[str, tuple[sm.Quote, str]] | None = None) -> dict[str, Any]:
    """The scenario read over the open stored legs. Pure: every input is passed in. A total is given only when every
    leg could be priced (never a partial sum, never 0 for unknown); the legs that could be priced still show."""
    _check_inputs(move_pct, iv_points, days)
    conf = cfg or sm.load_config()
    sched = schedule or shared.session.load()
    out: dict[str, Any] = {"information_only": True, "simulated": True, "label": LABEL, "pricer": PRICER,
                           "ignores": IGNORES, "as_of": now.astimezone(timezone.utc).isoformat(),
                           "inputs": {"move_pct": move_pct, "iv_points": iv_points, "days": int(days), "limits": LIMITS},
                           "unreadable_legs": [], "underlyings": []}
    by_root: dict[str, list[tuple[dict, sm.Leg]]] = {}
    for pos in positions:
        leg, why = pr.to_leg(pos)
        root = underlying_name(pos)
        if leg is None or not root:
            out["unreadable_legs"].append({"name": _name(pos), "reason": why or "no underlying"})
            continue
        by_root.setdefault(root, []).append((pos, leg))
    problems = [f"{u['name']}: {u['reason']}" for u in out["unreadable_legs"]]
    value_now = value_after = pnl_now = 0.0
    for root in sorted(by_root):
        pairs = by_root[root]
        quote, kind, source = pr.spot_of([p for p, _ in pairs], (fallbacks or {}).get(root))
        row: dict[str, Any] = {"underlying": root, "spot": quote.price if quote else None, "spot_source": source,
                               "spot_after": None, "state": "unavailable", "reason": None, "change": None, "legs": []}
        out["underlyings"].append(row)
        if quote is None:
            row["reason"] = source
            problems.append(f"{root}: {source}")
            continue
        priced = price_scenario([leg for _, leg in pairs], quote, now, index=is_index(root), kind=kind,
                                move_pct=move_pct, iv_points=iv_points, days=days, schedule=sched, cfg=conf)
        row["spot_after"] = round(quote.price * (1 + move_pct / 100.0), 2)
        row["quality"] = priced["quality"]
        if priced["unavailable"]:
            row["reason"] = priced["unavailable"]
            problems.append(f"{root}: {priced['unavailable']}")
            continue
        for (pos, leg), got in zip(pairs, priced["legs"]):
            change = got["value_after"] - got["value_now"]
            row["legs"].append({"name": _name(pos), "side": leg.side, "quantity": leg.quantity,
                                "value_now": round(got["value_now"], 2), "value_after": round(got["value_after"], 2),
                                "change": round(change, 2), "iv_pct": round(got["iv"] * 100, 2) if got["iv"] else None})
            pnl_now += got["value_now"] - leg.signed_quantity * leg.price
        row["change"] = round(sum(l["change"] for l in row["legs"]), 2)
        row["state"] = "ok"
        value_now += sum(g["value_now"] for g in priced["legs"])
        value_after += sum(g["value_after"] for g in priced["legs"])
    complete = bool(by_root) and not problems
    out["totals"] = {"complete": complete, "unknown": problems,
                     "change": round(value_after - value_now, 2) if complete else None,
                     "pnl_now": round(pnl_now, 2) if complete else None,
                     "pnl_after": round(pnl_now + value_after - value_now, 2) if complete else None}
    out["lines"] = lines(out)
    return out


def _choice_words(inputs: dict) -> str:
    move, iv, days = inputs["move_pct"], inputs["iv_points"], inputs["days"]
    parts = [f"the underlyings move {move:+g} %" if move else "the prices stay where they are"]
    if iv:
        parts.append(f"implied volatility changes {iv:+g} points")
    if days:
        parts.append(f"{days} trading session{'s' if days != 1 else ''} pass")
    return ", ".join(parts)


def lines(view: dict) -> list[dict]:
    """The plain lines of the read (ranked info: a simulation is never an act-now)."""
    found: list[dict] = []
    totals = view["totals"]
    if not view["underlyings"] and not view["unreadable_legs"]:
        return [{"rank": "info", "text": "No open positions to simulate."}]
    if totals["complete"]:
        found.append({"rank": "info", "text": f"SIMULATED: if {_choice_words(view['inputs'])}, your open positions change by "
                                              f"{rupees(totals['change'], signed=True)} (to {rupees(totals['pnl_after'], signed=True)} against "
                                              "your entry prices)"})
    else:
        found.append({"rank": "info", "text": "No total: " + "; ".join(totals["unknown"])})
    return found


def scenario_router(engine: pr.PortfolioRisk) -> APIRouter:
    """GET ROUTE: the scenario read (owner-only prefix). Read only; it reads the open legs and their prices and writes
    nothing. ``account`` (a | b | both) is the page's selector, as the portfolio risk read takes it."""
    router = APIRouter()

    def build(move: float, iv: float, days: int, accounts) -> dict[str, Any]:
        now = engine.clock.now()
        positions = engine.open_positions(now, accounts)
        roots = sorted({underlying_name(p) for p in positions} - {""})
        out = assess(positions, now, move_pct=move, iv_points=iv, days=days, fallbacks=engine.fallbacks(positions, roots, now))
        if accounts is not None:
            out["accounts"] = [account_meta(a) for a in accounts]
        return out

    @router.get(ROUTE)
    async def scenario(move: float = Query(default=0.0), iv: float = Query(default=0.0), days: int = Query(default=0),
                       account: str | None = Query(default=None, pattern=ACCOUNT_CHOICE_PATTERN)) -> dict[str, Any]:
        """What the open book would be worth after ``move`` % (every underlying), ``iv`` vol points and ``days``
        trading sessions. SIMULATED; information only."""
        try:
            _check_inputs(move, iv, days)
            ids = account_scope(account) if account is not None else None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return await asyncio.to_thread(build, move, iv, days, ids)

    return router
