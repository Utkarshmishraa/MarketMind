"""T-3756 slice (roadmap Phase 1, design V-02, trades owns it): the position co-pilot block of ONE open position, built from what
the Trades row and its tracker item already hold. Information only: never an order, never a gate (D-006); every modelled figure
says MODELLED.

Built here (pure; the caller passes the clock and the schedule, nothing reads a clock):
  * ``plan``       the entry, the stop in force and the next target as the row shows them, with R now (the tracker's);
  * ``distance``   how far the price is from the stop and from the next target: in premium (or price), in percent of the price,
                   and in UNDERLYING points through the option's delta (MODELLED, linear, "about"); a future or a share
                   has a delta of 1 so its points are its price points (segment generic: bought or sold, option, future,
                   equity);
  * ``decay``      the modelled time decay (calendar-day Black-Scholes theta on the expiry's forward, T-3785, option_facts) in rupees per
                   trading hour (one calendar day's theta spread over the session's own minutes, shared.session) and per day;
                   negative when time works against you (a bought option), positive for a sold one;
  * ``quality``    LIVE, STALE or LAST_CLOSE (the row's own price word); a figure that needs a price or an input that is not
                   held is None with its reason, never a guess.
Left (next slices of the ticket): the invalidation level and its ATR distance, the exposure line, the record line from the
per-kind record (V-06), the behaviour notice (trades/behaviour_notices.py), the snapshots and grades store, the route, and the
Home line. ``from_here`` and the act-now urgency belong to those."""
from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any

import shared.session
from shared.contracts import option_facts
from shared.contracts.kite_names import option_is_index
from shared.contracts.numeric import parse_number
from shared.contracts.session_date import IST

LABEL = "From your position and MarketMind's levels; modelled figures are marked; advice only, never an order"
POINTS_BASIS = "about: the option's delta now (MODELLED) turns a premium distance into underlying points; it moves as the price does"
DECAY_BASIS = ("MODELLED: one calendar day's Black-Scholes theta spread over the trading hours of the session; it understates "
               "intraday decay on a multi-day option")


def _sign(side: Any) -> float:
    return -1.0 if str(side or "").upper() == "SELL" else 1.0


def _quality(word: Any) -> str:
    return {"live": "LIVE", "stale": "STALE"}.get(str(word or ""), "LAST_CLOSE")


def _delta_and_theta(item: dict, now: datetime, schedule, forwards=None) -> tuple[float | None, float | None, str | None, Any]:
    """(delta per unit of the option's premium vs the underlying, theta per calendar day in premium points, why not, the
    forward the option was priced off): for a future or a share the delta is 1 and there is no theta; an option needs its
    spot, strike, expiry and a solvable IV. T-3785: priced off the expiry's forward when ``forwards``
    (trades.option_forwards.ChainForwards) holds one, else off the spot at the rate (``OptionForward.approximate``, said)."""
    kind = str(item.get("kind") or "").upper()
    if kind != "OPTION":
        return 1.0, None, None, None
    spot, strike, ltp = parse_number(item.get("underlying_ltp")), parse_number(item.get("strike")), parse_number(item.get("ltp"))
    side_type = item.get("option_type")
    try:
        expiry = date.fromisoformat(str(item.get("expiry"))[:10])
    except ValueError:
        return None, None, "the contract's expiry is not known", None
    if not spot or not strike or not ltp or side_type not in ("CE", "PE"):
        return None, None, "the underlying price now is not held, so no delta", None
    index = option_is_index(item.get("underlying"), item.get("tradingsymbol"))
    if index is None:
        return None, None, "the contract is not known as an index or a stock option", None
    years = option_facts.years_between(now, expiry, schedule, index=index)
    rate = float(option_facts.load_config()["model"]["risk_free_rate"])
    if years <= 0:
        return None, None, "no implied volatility can be solved at this price", None
    fwd = forwards.forward(item, spot=spot, years=years, rate=rate) if forwards is not None else None
    fwd = fwd or option_facts.option_forward(spot=spot, years=years, rate=rate)
    vol = option_facts.implied_vol(ltp, fwd.underlying(spot), strike, years, rate, side_type)
    if vol is None:
        return None, None, "no implied volatility can be solved at this price", fwd
    return (fwd.delta(spot, strike, years, vol, side_type), fwd.theta_per_day(spot, strike, years, vol, side_type), None, fwd)


def _gap(price: float, level: float | None, sign: float, delta: float | None) -> dict[str, Any] | None:
    """How far the price is from ``level`` on the side the position wants to move (positive = room before the level)."""
    if level is None:
        return None
    room = sign * (price - level)
    return {"premium": round(room, 2), "pct": round(room / price * 100, 2) if price else None,
            "underlying_points": None if not delta else round(abs(room / delta), 2)}


def block(row: dict, item: dict, now: datetime, schedule=None, forwards=None) -> dict[str, Any]:
    """The co-pilot of one open position. ``row``: the Trades open row (view_parts.open_row: entry, stop, target, now,
    risk, side, qty); ``item``: the tracker item it came from (kind, strike, option_type, expiry, underlying_ltp, ltp,
    quantity, lot_size). Fail-soft: a figure it cannot make is None and ``reasons`` says why."""
    # no as_of here: the row's own Now carries its time, and a stamp that changes every build would make every build a change
    out: dict[str, Any] = {"information_only": True, "label": LABEL, "quality": _quality((row.get("now") or {}).get("word")),
                           "reasons": []}
    price = parse_number((row.get("now") or {}).get("price"))
    sign = _sign(row.get("side"))
    out["plan"] = {"entry": parse_number(row.get("entry")), "stop": parse_number(row.get("stop")),
                   "next_target": parse_number(row.get("target")),
                   "r_now": parse_number((row.get("risk") or {}).get("r_now"))}
    if price is None:
        out.update(state="unavailable", distance=None, decay=None)
        out["reasons"].append("no price for this position yet")
        return out
    sched = schedule or shared.session.load()
    try:
        delta, theta_day, why, fwd = _delta_and_theta(item, now, sched, forwards)
    except (shared.session.ScheduleError, ValueError, ArithmeticError) as exc:   # unknown schedule or a failed solve: said, not guessed
        delta, theta_day, why, fwd = None, None, f"the model could not run ({type(exc).__name__})", None
    if fwd is not None:
        out["price_basis"] = fwd.label   # T-3785: how the modelled figures were priced, in plain words
    if why:
        out["reasons"].append(why)
    out["distance"] = {"to_stop": _gap(price, out["plan"]["stop"], sign, delta),
                       "to_target": _gap(price, out["plan"]["next_target"], -sign, delta), "points_basis": POINTS_BASIS}
    decay = None
    qty = parse_number(item.get("quantity"))
    day = now.astimezone(IST).date()
    minutes = sched.session_minutes(day, "FO") if sched else None
    if theta_day is not None and qty is not None and not math.isnan(theta_day):
        per_day = round(sign * abs(qty) * theta_day, 2)    # a bought option loses (negative), a sold one gains
        decay = {"per_day_rupees": per_day, "per_hour_rupees": round(per_day / (minutes / 60.0), 2) if minutes else None,
                 "basis": f"{DECAY_BASIS}; {fwd.label}" if fwd is not None else DECAY_BASIS}
        if not minutes:
            out["reasons"].append("no session hours known today, so no figure per hour")
    elif item.get("kind") == "OPTION" and not why:
        out["reasons"].append("no quantity, so no decay in rupees")
    out["decay"] = decay
    out["state"] = "ok"
    return out
