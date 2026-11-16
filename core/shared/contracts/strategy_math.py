"""The strategy math engine (T-3527, owner 14 Nov 2026: the multi-leg strategy platform). INFORMATION ONLY: nothing
here approves, sizes, alerts or orders; MarketMind never places, modifies or cancels an order.

Pure functions, legs in -> numbers out, every output labelled with the quality of its inputs:

* ``payoff``: the value at expiry of any combination of option (BUY / SELL, CE / PE), future and equity legs with
  quantity ratios and lot sizes: net debit / credit, max profit, max loss (``UNLIMITED`` where it is), the exact
  breakevens (roots of the piecewise-linear payoff) and ``curve`` points for a chart. EXACT arithmetic of the legs.
* ``mark``: the value before expiry with Black-Scholes-Merton per option leg (the one formula,
  shared.contracts.option_facts; a dividend yield q prices the spot at S e^(-qT); ``underlying_kind="FUTURE"`` prices
  off the same-expiry future, Black-76 = q = r): the implied volatility (``solve_iv``: no-arbitrage bounds, the one
  bisection solver ``option_facts.implied_vol``, an ``UNSOLVABLE`` state with the reason), delta, gamma, vega and theta
  per TRADING SESSION (the value lost from now to the same clock time on the next session, on the shared.session
  calendar and the trading-minute variance clock: a Friday -> Monday step is one session), summed per strategy. A quote
  older than the one quote stale limit (ideas.yaml monitoring.quote_stale_seconds) while its market trades is STALE
  and so is every Greek built on it; off-market the last good quote is OFF_MARKET (labelled, never stale).
* ``stress``: the change of the strategy's model value for underlying moves, IV shifts, one session of decay and an
  overnight gap (config/strategy_math.yaml).
* ``margin_legs`` / ``read_margin``: the Kite basket margin CALCULATION through market-data's
  GET /api/kite/basket-margin (market_data/basket_margin.py: Kite basket margin calculation through the shared Kite
  limiter, service token; https://kite.trade/docs/connect/v3/margins/, retrieved 2026-11-14). Margin is the broker's
  blocked capital, NEVER the strategy's maximum loss. T-3551: 1 to kite_api_catalogue.CALCULATION_LEGS legs (a single
  leg too; Kite's page states no basket limit).
* ``read_charges``: the charges of the legs at their entry prices from Kite's charges CALCULATION (virtual contract
  note) through market-data's GET /api/kite/charges/legs (market_data/kite_charges.py; retrieved 2026-11-14), with the
  modelled charges beside it; when Kite cannot answer the MODELLED charges are the costs, labelled.

Time comes from shared.session (the expiry instant ``option_expiry_at``, sessions, the trading-minute clock); lot sizes
and expiries come from the Kite instrument master (the caller passes them), never from constants here. The risk-free
rate is the one dated value (market_rates, RBI 91-day T-bill, VALIDATED); the dividend yield is a config value
(UNCALIBRATED). Greeks are MODELLED (European exercise, which NSE index and stock options both are), not exchange
figures."""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

import market_rates
import shared.session
from config_cache import load_yaml
from shared.contracts import market_data_client
from shared.contracts import option_facts as of
from shared.contracts.kite_api_catalogue import CALCULATION_LEGS
from shared.session import IST

log = logging.getLogger(__name__)

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
OPTION_KINDS = frozenset({"CE", "PE"})
LINEAR_KINDS = frozenset({"FUT", "EQ"})
SIDES = {"BUY": 1, "SELL": -1}
UNLIMITED = "UNLIMITED"
DEFAULT_PRODUCT = {"CE": "NRML", "PE": "NRML", "FUT": "NRML", "EQ": "CNC"}   # the carry products (Kite values)
CALLER = {"X-MarketMind-Caller": "strategy-math"}
MARGIN_NOTE = "Margin is the capital the broker blocks, not the maximum loss: read the payoff's max loss for that"
# quote quality, worst last (a strategy is labelled by its worst input)
QUALITY_ORDER = ("LIVE", "OFF_MARKET", "STALE", "MISSING")
DEFAULTS: dict[str, Any] = {
    "model": {"dividend_yield": 0.0},
    "payoff_curve": {"range_pct": 10.0, "points": 121},
    "stress": {"underlying_moves_pct": [-3.0, -2.0, -1.0, 1.0, 2.0, 3.0], "iv_shift_points": [-5.0, 5.0],
               "gap_pct": [-5.0, 5.0]},
    "event_risk": {"scenario_gap_pct": 1.5, "min_sample": 4, "history_days": 730, "max_lines": 4},
    "recovery": {"range_sessions": 14, "range_calendar_days": 40},
}


def _yaml(name: str) -> dict:
    try:
        data = load_yaml(CONFIG_DIR / name) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def load_config() -> dict:
    """config/strategy_math.yaml over the documented defaults, plus the one risk-free rate and quote stale limit."""
    loaded = _yaml("strategy_math.yaml")
    cfg = {k: {**v, **(loaded.get(k) or {})} for k, v in DEFAULTS.items()}
    cfg["risk_free_rate"] = market_rates.risk_free_rate()
    stale = (_yaml("ideas.yaml").get("monitoring") or {}).get("quote_stale_seconds")
    cfg["quote_stale_seconds"] = float(stale) if _real(stale) and stale > 0 else None
    return cfg


def _real(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _clean(value: float) -> float:
    """Float noise off an exact sum (25000 + 80.000000000004 -> 25080.0)."""
    return round(value, 9) + 0.0


# ── legs ──────────────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Quote:
    """A price and when it was quoted (None = age unknown, treated as stale in session)."""
    price: float
    at: datetime | None = None


@dataclass(frozen=True)
class Leg:
    """One leg. ``price`` = the entry price per unit (the premium of an option, the traded price of a future or a
    share); ``lot_size`` and ``expiry`` come from the Kite instrument master; ``lots`` may be any positive ratio
    (a 1:2 ratio spread is lots 1 and 2). ``quote`` = the current price for mark to market; ``iv`` = a known implied
    volatility (a fraction) used instead of solving it from the quote."""
    kind: str
    side: str
    price: float
    lot_size: int = 1
    lots: float = 1
    strike: float | None = None
    expiry: date | None = None
    quote: Quote | None = None
    iv: float | None = None
    exchange: str | None = None
    tradingsymbol: str | None = None
    product: str | None = None

    def __post_init__(self):
        if self.kind not in OPTION_KINDS | LINEAR_KINDS:
            raise ValueError(f"leg kind {self.kind!r} is not CE, PE, FUT or EQ")
        if self.side not in SIDES:
            raise ValueError(f"leg side {self.side!r} is not BUY or SELL")
        if not _real(self.price) or self.price < 0:
            raise ValueError("leg price must be a finite number >= 0")
        if not _real(self.lot_size) or self.lot_size <= 0 or not _real(self.lots) or self.lots <= 0:
            raise ValueError("lot size and lots must be positive")
        if self.kind in OPTION_KINDS and not (_real(self.strike) and self.strike > 0):
            raise ValueError("an option leg needs a positive strike")
        if self.kind in OPTION_KINDS | {"FUT"} and not isinstance(self.expiry, date):
            raise ValueError("an option or future leg needs its expiry (from the instrument master)")

    @property
    def quantity(self) -> float:
        return self.lots * self.lot_size

    @property
    def sign(self) -> int:
        return SIDES[self.side]

    @property
    def signed_quantity(self) -> float:
        return self.sign * self.quantity


def _check(legs) -> list[Leg]:
    legs = list(legs or [])
    if not legs or not all(isinstance(leg, Leg) for leg in legs):
        raise ValueError("a strategy needs one or more Leg values")
    return legs


# ── payoff at expiry (EXACT) ──────────────────────────────────────────────────────────────────────────────────────
def _unit_payoff(leg: Leg, spot: float) -> float:
    if leg.kind == "CE":
        return max(spot - leg.strike, 0.0) - leg.price
    if leg.kind == "PE":
        return max(leg.strike - spot, 0.0) - leg.price
    return spot - leg.price


def value_at_expiry(legs, spot: float) -> float:
    """Profit or loss in rupees of the whole strategy if the underlying settles at ``spot`` (every leg at one expiry)."""
    return _clean(sum(leg.signed_quantity * _unit_payoff(leg, spot) for leg in _check(legs)))


def _slope_above(legs: list[Leg]) -> float:
    """d(payoff)/d(spot) above the highest strike: calls, futures and shares count, puts are flat there."""
    return sum(leg.signed_quantity for leg in legs if leg.kind in ("CE", "FUT", "EQ"))


def _unit_quantity(legs: list[Leg]) -> float:
    """The quantity one 'unit' of the strategy stands for: the greatest common divisor of the leg quantities when they
    are whole numbers (a 75-lot bull call: 75), else the smallest leg."""
    qty = [leg.quantity for leg in legs]
    if all(float(q).is_integer() for q in qty):
        g = 0
        for q in qty:
            g = math.gcd(g, int(q))
        return float(g)
    return min(qty)


def payoff(legs) -> dict:
    """The strategy at expiry, EXACT (piecewise linear in the underlying, kinks at the strikes, the underlying >= 0).

    ``net_premium`` > 0 is a net DEBIT paid, < 0 a net CREDIT received (option legs; futures and shares are traded at
    their price, not paid as premium). ``max_profit`` / ``max_loss`` are rupees (``max_loss`` as a positive amount
    lost) or ``UNLIMITED`` when the payoff keeps rising / falling above the highest strike (the downside is bounded:
    the underlying stops at 0). ``breakevens`` are the exact roots. ``per_unit`` divides each figure by
    ``unit_quantity`` (one lot-unit of the ratio). Legs with different expiries: unavailable (value the later legs with
    ``mark`` at the first expiry instead)."""
    legs = _check(legs)
    expiries = {leg.expiry for leg in legs if leg.kind in OPTION_KINDS | {"FUT"}}
    out: dict[str, Any] = {"label": "EXACT", "basis": "payoff at expiry of every leg; the underlying settles at one price",
                           "unavailable": {}}
    if len(expiries) > 1:
        out["unavailable"]["payoff"] = ("legs expire on different days: a payoff at one expiry does not exist; use "
                                        "mark-to-market at the first expiry")
        return out
    net = _clean(sum(leg.signed_quantity * leg.price for leg in legs if leg.kind in OPTION_KINDS))
    strikes = sorted({float(leg.strike) for leg in legs if leg.kind in OPTION_KINDS})
    xs = [0.0] + [k for k in strikes if k > 0]
    values = [value_at_expiry(legs, x) for x in xs]
    slope = _clean(_slope_above(legs))
    breakevens: list[float] = []
    for (a, fa), (b, fb) in zip(zip(xs, values), zip(xs[1:], values[1:])):
        if fa == 0:
            breakevens.append(a)
        elif fa * fb < 0:
            breakevens.append(_clean(a + (0.0 - fa) * (b - a) / (fb - fa)))
    last, f_last = xs[-1], values[-1]
    if f_last == 0:
        breakevens.append(last)
    elif slope != 0 and f_last * slope < 0:
        breakevens.append(_clean(last - f_last / slope))
    breakevens = sorted(set(breakevens))
    best, worst = max(values), min(values)
    max_profit: float | str = UNLIMITED if slope > 0 else best
    max_loss: float | str = UNLIMITED if slope < 0 else _clean(-worst)
    unit = _unit_quantity(legs)

    def per(value):
        return value if isinstance(value, str) else _clean(value / unit)

    out.update({
        "net_premium": net, "net": "DEBIT" if net > 0 else ("CREDIT" if net < 0 else "EVEN"),
        "max_profit": max_profit, "max_loss": max_loss,
        "max_profit_at": [] if slope > 0 else [x for x, v in zip(xs, values) if v == best],
        "max_loss_at": [] if slope < 0 else [x for x, v in zip(xs, values) if v == worst],
        "breakevens": breakevens, "slope_above_highest_strike": slope, "unit_quantity": unit,
        "per_unit": {"net_premium": per(net), "max_profit": per(max_profit), "max_loss": per(max_loss)},
        "strikes": strikes,
    })
    return out


def curve(legs, reference: float | None = None, *, range_pct: float | None = None, points: int | None = None,
          cfg: dict | None = None) -> list[dict]:
    """Chart points [{spot, pnl}] of the payoff at expiry over ``reference`` +- ``range_pct`` (config payoff_curve),
    evenly spaced, with every strike and breakeven in the range added so the kinks and zero crossings are exact."""
    legs = _check(legs)
    conf = (cfg or load_config())["payoff_curve"]
    range_pct = float(range_pct if range_pct is not None else conf["range_pct"])
    points = int(points if points is not None else conf["points"])
    strikes = sorted(float(leg.strike) for leg in legs if leg.kind in OPTION_KINDS)
    if reference is None:
        reference = (strikes[0] + strikes[-1]) / 2 if strikes else max(leg.price for leg in legs)
    lo, hi = max(0.0, reference * (1 - range_pct / 100.0)), reference * (1 + range_pct / 100.0)
    lo, hi = min([lo] + strikes), max([hi] + strikes)
    xs = {lo + (hi - lo) * i / max(points - 1, 1) for i in range(points)}
    summary = payoff(legs)
    xs |= {x for x in strikes + list(summary.get("breakevens") or []) if lo <= x <= hi}
    return [{"spot": _clean(x), "pnl": value_at_expiry(legs, x)} for x in sorted(xs)]


# ── Black-Scholes-Merton per leg (the one formula: option_facts) ─────────────────────────────────────────────────
def bsm_price(spot: float, strike: float, years: float, vol: float, rate: float, div_yield: float, side: str) -> float:
    """Black-Scholes-Merton price with a continuous dividend yield (Black-76 off a future: ``div_yield`` = ``rate``)."""
    return of.bs_price(spot * math.exp(-div_yield * max(years, 0.0)), strike, years, vol, rate, side)


def bsm_greeks(spot: float, strike: float, years: float, vol: float, rate: float, div_yield: float,
               side: str) -> dict:
    """Delta (per 1 point of the underlying), gamma (delta change per 1 point), vega (price change per 1 vol point)
    of ONE unit. An expired contract: delta = its intrinsic slope, the others 0."""
    if years <= 0 or vol <= 0:
        itm = spot > strike if side == "CE" else spot < strike
        return {"delta": (1.0 if side == "CE" else -1.0) if itm else 0.0, "gamma": 0.0, "vega": 0.0}
    carry = math.exp(-div_yield * years)
    fwd_spot = spot * carry
    return {"delta": carry * of.bs_delta(fwd_spot, strike, years, vol, rate, side),
            "gamma": carry * carry * of.bs_gamma(fwd_spot, strike, years, vol, rate),
            "vega": of.bs_vega(fwd_spot, strike, years, vol, rate) / 100.0}


def solve_iv(price: float, spot: float, strike: float, years: float, rate: float, div_yield: float, side: str, *,
             band: tuple[float, float] = of.IV_BAND) -> dict:
    """The implied volatility of one option price: {iv, state, reason}. States: SOLVED; BELOW_INTRINSIC (under the
    no-arbitrage floor max(0, S e^-qT - K e^-rT) for a call, max(0, K e^-rT - S e^-qT) for a put); ABOVE_UPPER_BOUND
    (above S e^-qT for a call, K e^-rT for a put); OUTSIDE_BAND (inside the bounds but no volatility in ``band``
    explains it); EXPIRED; BAD_INPUT. The solve is the one bounded bisection (option_facts.implied_vol)."""
    if not all(_real(v) for v in (price, spot, strike, years, rate, div_yield)) or side not in OPTION_KINDS \
            or spot <= 0 or strike <= 0 or price < 0:
        return {"iv": None, "state": "BAD_INPUT", "reason": "price, spot, strike or time is not a usable number"}
    if years <= 0:
        return {"iv": None, "state": "EXPIRED", "reason": "the contract is past its expiry instant"}
    fwd_spot, disc_strike = spot * math.exp(-div_yield * years), strike * math.exp(-rate * years)
    floor = max(0.0, fwd_spot - disc_strike) if side == "CE" else max(0.0, disc_strike - fwd_spot)
    ceiling = fwd_spot if side == "CE" else disc_strike
    if price < floor:
        return {"iv": None, "state": "BELOW_INTRINSIC",
                "reason": f"price {price:g} is under the no-arbitrage floor {floor:.4f}"}
    if price >= ceiling:
        return {"iv": None, "state": "ABOVE_UPPER_BOUND",
                "reason": f"price {price:g} is at or above the no-arbitrage ceiling {ceiling:.4f}"}
    iv = of.implied_vol(price, fwd_spot, strike, years, rate, side, band=band)
    if iv is None:
        return {"iv": None, "state": "OUTSIDE_BAND",
                "reason": f"no volatility between {band[0]:.0%} and {band[1]:.0%} gives this price"}
    return {"iv": iv, "state": "SOLVED", "reason": None}


# ── time ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def years_left(now: datetime, expiry: date, schedule=None, *, index: bool | None) -> float:
    """Calendar years from ``now`` to the contract's expiry instant (shared.session.option_expiry_at): the index or the
    stock option one (``index``, T-3597)."""
    return of.years_between(now, expiry, schedule, index=index)


def one_session_later(now: datetime, schedule=None) -> datetime:
    """The same IST clock time on the next session (shared.session.next_session): Friday -> Monday, over holidays."""
    local = now.astimezone(IST)
    day = shared.session.next_session(local.date(), schedule=schedule)
    return datetime.combine(day, local.timetz().replace(tzinfo=None), IST)


def years_after_one_session(now: datetime, expiry: date, schedule=None, *, index: bool | None) -> tuple[float, str]:
    """Years left after one session passes: the trading-minute variance clock (option_facts.trading_clock_years_at:
    time decays only in trading minutes, so a weekend costs nothing more than a weeknight), else the calendar clock
    (labelled). (years, clock)."""
    sched = schedule or shared.session.load()
    later = one_session_later(now, sched)
    years = of.trading_clock_years_at(now, later, expiry, sched.closed_days(), sched, index=index)
    if years is not None:
        return max(0.0, years), "TRADING_MINUTES"
    return of.years_between(later, expiry, sched, index=index), "CALENDAR (trading clock unavailable)"


def quote_quality(quote: Quote | None, now: datetime, *, stale_after_seconds: float | None, segment: str = "FO",
                  schedule=None) -> str:
    """LIVE, STALE, OFF_MARKET (the market is not trading: the last good quote, labelled) or MISSING. In session a
    quote with no time, or older than ``stale_after_seconds`` (None: the limit is unknown -> STALE), is STALE."""
    if quote is None or not _real(quote.price):
        return "MISSING"
    sched = schedule or shared.session.load()
    if not sched.in_continuous(now, segment):
        return "OFF_MARKET"
    if quote.at is None or stale_after_seconds is None:
        return "STALE"
    return "STALE" if (now - quote.at).total_seconds() > stale_after_seconds else "LIVE"


def _quote_at(quote: Quote | None) -> str | None:
    """When the quote was read (IST, ISO), None when it carries no time: off-market it names the last close's day."""
    at = getattr(quote, "at", None)
    return at.astimezone(IST).isoformat() if at is not None else None


def _worst(labels) -> str:
    labels = [label for label in labels if label in QUALITY_ORDER]
    return max(labels, key=QUALITY_ORDER.index) if labels else "MISSING"


# ── mark to market ───────────────────────────────────────────────────────────────────────────────────────────────
def _model(cfg: dict | None, rate: float | None, dividend_yield: float | None, underlying_kind: str) -> dict:
    cfg = cfg or load_config()
    if underlying_kind not in ("SPOT", "FUTURE"):
        raise ValueError("underlying_kind is SPOT or FUTURE")
    r = float(rate if rate is not None else cfg["risk_free_rate"])
    if underlying_kind == "FUTURE":
        q, q_label = r, "BLACK76 (priced off the same-expiry future: carry = rate)"
    else:
        q = float(dividend_yield if dividend_yield is not None else cfg["model"]["dividend_yield"])
        q_label = "GIVEN" if dividend_yield is not None else "UNCALIBRATED (config strategy_math.yaml model.dividend_yield)"
    return {"rate": r, "rate_label": ("GIVEN" if rate is not None else
                                      "VALIDATED (config/market_rates.yaml, RBI 91-day T-bill)"),
            "div_yield": q, "div_yield_label": q_label, "underlying_kind": underlying_kind, "cfg": cfg}


def _leg_state(leg: Leg, spot: float, now: datetime, model: dict, sched, stale_after: float | None,
               index: bool | None) -> dict:
    segment = "CM_CAS" if leg.kind == "EQ" else "FO"
    quality = quote_quality(leg.quote, now, stale_after_seconds=stale_after, segment=segment, schedule=sched)
    row: dict[str, Any] = {"kind": leg.kind, "side": leg.side, "strike": leg.strike, "quantity": leg.quantity,
                           "signed_quantity": leg.signed_quantity, "entry": leg.price,
                           "expiry": leg.expiry.isoformat() if leg.expiry else None, "quote_quality": quality,
                           "price_now": None, "price_source": None, "iv": None, "iv_state": None, "iv_reason": None,
                           "years": None, "years_after_session": None, "clock": None,
                           "delta": None, "gamma": None, "vega": None, "theta_session": None, "greeks_label": None}
    if leg.kind in LINEAR_KINDS:
        if quality != "MISSING":
            row["price_now"], row["price_source"] = leg.quote.price, "QUOTE"
        elif (leg.kind == "EQ") == (model["underlying_kind"] == "SPOT"):
            row["price_now"], row["price_source"] = spot, "UNDERLYING"   # the leg IS the priced underlying
        row.update(delta=float(leg.signed_quantity), gamma=0.0, vega=0.0, theta_session=0.0,
                   greeks_label="EXACT (a future or a share moves one for one; a future's basis is held)")
        return row
    years = years_left(now, leg.expiry, sched, index=index)
    later, clock = years_after_one_session(now, leg.expiry, sched, index=index)
    row.update(years=years, years_after_session=later, clock=clock)
    r, q = model["rate"], model["div_yield"]
    if leg.iv is not None:
        iv, row["iv_state"] = (float(leg.iv) if _real(leg.iv) and leg.iv > 0 else None), "GIVEN"
        if iv is None:
            row["iv_state"], row["iv_reason"] = "BAD_INPUT", "the given IV is not a positive number"
    elif quality != "MISSING":
        solved = solve_iv(leg.quote.price, spot, leg.strike, years, r, q, leg.kind)
        iv, row["iv_state"], row["iv_reason"] = solved["iv"], solved["state"], solved["reason"]
    else:
        iv, row["iv_state"], row["iv_reason"] = None, "UNSOLVABLE", "no quote and no IV for this leg"
    row["iv"] = iv
    if quality != "MISSING":
        row["price_now"], row["price_source"] = leg.quote.price, "QUOTE"
    elif iv is not None or years <= 0:
        row["price_now"], row["price_source"] = bsm_price(spot, leg.strike, years, iv or 0.0, r, q, leg.kind), "MODEL"
    if iv is None and years > 0:
        return row
    unit = bsm_greeks(spot, leg.strike, years, iv or 0.0, r, q, leg.kind)
    theta = (bsm_price(spot, leg.strike, later, iv or 0.0, r, q, leg.kind)
             - bsm_price(spot, leg.strike, years, iv or 0.0, r, q, leg.kind))
    n = leg.signed_quantity
    row.update(delta=n * unit["delta"], gamma=n * unit["gamma"], vega=n * unit["vega"], theta_session=n * theta,
               greeks_label="MODELLED")
    return row


def mark(legs, underlying: Quote, now: datetime, *, index: bool | None, underlying_kind: str = "SPOT",
         rate: float | None = None, dividend_yield: float | None = None, stale_after_seconds: float | None = None,
         schedule=None, cfg: dict | None = None) -> dict:
    """Mark to market before expiry: per leg the price now (the quote, else the model), the IV (given, else solved
    from the quote), delta / gamma / vega / theta per session for the leg's signed quantity; the strategy's value
    (sum of signed quantity x price now), P&L against the entry prices and the summed Greeks. A sum is given only when
    every leg has its figure (never a partial sum); ``incomplete`` names the legs that lack one. ``quality`` is the
    worst input (underlying and legs): STALE / MISSING inputs make every Greek built on them ``MODELLED, STALE INPUT``.
    ``index`` (T-3597): the strategy's underlying is an index (True) or a stock (False), for its options' expiry
    instant (shared.contracts.kite_names.option_is_index; None = unknown: an option leg raises ScheduleError)."""
    legs = _check(legs)
    model = _model(cfg, rate, dividend_yield, underlying_kind)
    sched = schedule or shared.session.load()
    stale_after = stale_after_seconds if stale_after_seconds is not None else model["cfg"]["quote_stale_seconds"]
    under_quality = quote_quality(underlying, now, stale_after_seconds=stale_after, schedule=sched,
                                  segment="FO" if underlying_kind == "FUTURE" else "CM_CAS")
    out: dict[str, Any] = {"information_only": True, "at": now.astimezone(IST).isoformat(), "legs": [],
                           "underlying": {"price": getattr(underlying, "price", None), "quality": under_quality,
                                          "kind": underlying_kind, "at": _quote_at(underlying)},
                           "inputs": {"rate": model["rate"], "rate_label": model["rate_label"],
                                      "dividend_yield": model["div_yield"],
                                      "dividend_yield_label": model["div_yield_label"],
                                      "stale_after_seconds": stale_after,
                                      "model": "Black-Scholes-Merton, European exercise (MODELLED)",
                                      "theta_basis": "value change to the same clock time on the next session"},
                           "totals": {}, "incomplete": {}}
    if under_quality == "MISSING":
        out["quality"] = "MISSING"
        out["incomplete"]["underlying"] = "no underlying price: nothing can be valued"
        return out
    spot = float(underlying.price)
    for i, leg in enumerate(legs):
        row = _leg_state(leg, spot, now, model, sched, stale_after, index)
        stale = "STALE" in (row["quote_quality"], under_quality) or (
            row["quote_quality"] == "MISSING" and leg.kind in OPTION_KINDS)
        if row["greeks_label"] and stale and row["greeks_label"] == "MODELLED":
            row["greeks_label"] = "MODELLED, STALE INPUT"
        out["legs"].append(row)
    rows = out["legs"]
    for name in ("delta", "gamma", "vega", "theta_session"):
        missing = [i for i, row in enumerate(rows) if row[name] is None]
        out["totals"][name] = None if missing else _clean(sum(row[name] for row in rows))
        if missing:
            out["incomplete"][name] = f"legs {missing} have no {name} (no IV)"
    missing = [i for i, row in enumerate(rows) if row["price_now"] is None]
    if missing:
        out["incomplete"]["value"] = f"legs {missing} have no price now"
        out["totals"]["value"] = out["totals"]["pnl"] = None
    else:
        out["totals"]["value"] = _clean(sum(row["signed_quantity"] * row["price_now"] for row in rows))
        out["totals"]["pnl"] = _clean(sum(row["signed_quantity"] * (row["price_now"] - row["entry"]) for row in rows))
    out["quality"] = _worst([under_quality] + [row["quote_quality"] for row in rows if row["price_source"] != "UNDERLYING"])
    out["greeks_label"] = "MODELLED, STALE INPUT" if out["quality"] in ("STALE", "MISSING") else "MODELLED"
    return out


# ── stress ───────────────────────────────────────────────────────────────────────────────────────────────────────
def stress(legs, underlying: Quote, now: datetime, *, index: bool | None, underlying_kind: str = "SPOT",
           rate: float | None = None, dividend_yield: float | None = None, moves_pct=None, iv_shifts_points=None,
           gaps_pct=None,
           stale_after_seconds: float | None = None, schedule=None, cfg: dict | None = None) -> dict:
    """The change of the strategy's MODEL value (rupees) against its model value now, for: every underlying move x IV
    shift of the grid (0 included), one session of decay at the current price, and each overnight gap (the move after
    one session of decay). Option legs are repriced with Black-Scholes-Merton at their IV (+ the shift, floored at the
    solver band's low end); futures and shares move with the underlying one for one (a future's basis is held).
    Unavailable when an option leg has no IV."""
    legs = _check(legs)
    conf = (cfg or load_config())
    grid = conf["stress"]
    moves = [0.0] + [float(m) for m in (moves_pct if moves_pct is not None else grid["underlying_moves_pct"])]
    shifts = [0.0] + [float(s) for s in (iv_shifts_points if iv_shifts_points is not None else grid["iv_shift_points"])]
    gaps = [float(g) for g in (gaps_pct if gaps_pct is not None else grid["gap_pct"])]
    marked = mark(legs, underlying, now, index=index, underlying_kind=underlying_kind, rate=rate,
                  dividend_yield=dividend_yield, stale_after_seconds=stale_after_seconds, schedule=schedule, cfg=conf)
    out: dict[str, Any] = {"information_only": True, "label": "MODELLED", "quality": marked["quality"],
                           "inputs": marked["inputs"], "grid": [], "decay": None, "gaps": [], "unavailable": {}}
    if marked["quality"] == "MISSING" and marked["underlying"]["quality"] == "MISSING":
        out["unavailable"]["stress"] = "no underlying price"
        return out
    rows = marked["legs"]
    no_iv = [i for i, row in enumerate(rows) if row["kind"] in OPTION_KINDS and row["iv"] is None and row["years"] > 0]
    if no_iv:
        out["unavailable"]["stress"] = f"legs {no_iv} have no implied volatility: the stress cannot be modelled"
        return out
    spot, r, q = float(underlying.price), marked["inputs"]["rate"], marked["inputs"]["dividend_yield"]
    floor = of.IV_BAND[0]

    def value(move_pct: float, shift_points: float, after_session: bool) -> float:
        s = spot * (1 + move_pct / 100.0)
        total = 0.0
        for leg, row in zip(legs, rows):
            if leg.kind in LINEAR_KINDS:
                base = row["price_now"] if row["price_now"] is not None else spot
                total += leg.signed_quantity * base * (1 + move_pct / 100.0)
                continue
            years = row["years_after_session"] if after_session else row["years"]
            vol = max(floor, (row["iv"] or 0.0) + shift_points / 100.0) if row["iv"] else 0.0
            total += leg.signed_quantity * bsm_price(s, leg.strike, years, vol, r, q, leg.kind)
        return total

    base = value(0.0, 0.0, False)
    out["model_value_now"] = _clean(base)
    for m in moves:
        for sh in shifts:
            out["grid"].append({"move_pct": m, "iv_shift_points": sh, "change": _clean(value(m, sh, False) - base)})
    out["decay"] = {"sessions": 1, "change": _clean(value(0.0, 0.0, True) - base)}
    out["gaps"] = [{"gap_pct": g, "change": _clean(value(g, 0.0, True) - base)} for g in gaps]
    return out


# ── chance to recover by expiry (owner 15 Nov 2026) ──────────────────────────────────────────────────────────────
ODDS_LABEL = "market-implied odds, not a forecast"
TOUCH_LABEL = ("barrier approximation (reflection principle, no drift): market-implied odds of touching the breakeven "
               "before expiry, not a forecast")
DECAY_LABEL = "MODELLED: Black-Scholes at today's implied volatility, the underlying unchanged"


def _unknown(reason: str) -> dict:
    return {"value": None, "state": "UNKNOWN", "reason": reason}


def _profit_odds(legs: list[Leg], breakevens: list[float], spot: float, years: float, vol: float, rate: float,
                 div_yield: float) -> float:
    """Risk-neutral odds that the payoff at expiry is above 0: the lognormal mass (option_facts.prob_finish_above) of
    every interval between breakevens where the exact payoff is positive (its sign is constant between roots)."""
    edges = [0.0] + [b for b in breakevens if b > 0] + [math.inf]

    def above(level: float) -> float:
        if level <= 0:
            return 1.0
        return 0.0 if math.isinf(level) else of.prob_finish_above(spot, level, years, vol, rate, div_yield)

    total = 0.0
    for a, b in zip(edges, edges[1:]):
        probe = (a + b) / 2 if not math.isinf(b) else a * 1.01 + 1.0
        if value_at_expiry(legs, probe) > 0:
            total += above(a) - above(b)
    return min(1.0, max(0.0, total))


def recovery(legs, marked: dict, summary: dict, now: datetime, *, index: bool | None, day_range: dict | None = None,
             schedule=None) -> dict:
    """The chance-to-recover read of one position or strategy before its expiry. INFORMATION ONLY: odds the market
    prices in, never advice and never an order. Built from the engine's own parts: ``summary`` (payoff: the exact
    breakevens), ``marked`` (mark: the underlying, each leg's IV and time left on the session clock) and ``day_range``
    (the underlying's average day range in points: {points, sessions, reason, basis}).

    * ``breakeven``: the breakeven at expiry nearest the price now, the distance in points and %;
    * ``finish_odds``: the risk-neutral lognormal odds that the payoff at expiry is above 0 (N(d2) over each profit
      interval) at the IV of the option leg nearest that breakeven and its time left (shared.session expiry instant);
    * ``touch_odds``: the barrier approximation of touching that breakeven before expiry;
    * ``decay``: the model value change, price and IV unchanged, over the session time to the same clock time next
      session (or to the expiry instant, whichever is first), per hour of that session time;
    * ``lines``: P&L at expiry if the underlying stays here, moves one average day's range the position's way, and the
      same against it.
    A figure that cannot be stated is None with its reason ("unknown"), never 0."""
    legs = _check(legs)
    sched = schedule or shared.session.load()
    under = marked.get("underlying") or {}
    quality = marked.get("quality") or "MISSING"
    out: dict[str, Any] = {"information_only": True, "state": "ok", "reason": None, "odds_label": ODDS_LABEL,
                           "touch_label": TOUCH_LABEL, "quality": quality, "market_open": quality != "OFF_MARKET",
                           "at": marked.get("at"), "underlying": {"price": under.get("price"), "at": under.get("at")}}

    def off(reason: str) -> dict:
        return {**out, "state": "unavailable", "reason": reason}

    if summary.get("unavailable") or "breakevens" not in summary:
        return off("; ".join((summary.get("unavailable") or {}).values()) or "no payoff at expiry")
    if under.get("quality") == "MISSING" or not _real(under.get("price")):
        return off("no underlying price: nothing can be valued")
    options = [(leg, row) for leg, row in zip(legs, marked.get("legs") or []) if leg.kind in OPTION_KINDS]
    if not options:
        return off("no option leg: there is no expiry to recover by")
    spot, expiry = float(under["price"]), options[0][0].expiry
    try:
        expiry_at = shared.session.option_expiry_at(expiry, sched, index=index)
    except ValueError as exc:   # ScheduleError: the expiry instant is unknown, never guessed
        return off(str(exc))
    closed = sched.closed_days()
    minutes_left = of.trading_minutes(now, expiry_at, closed, sched, index=index)
    out["expiry"] = {"date": expiry.isoformat(), "at": expiry_at.isoformat(),
                     "session_hours_left": None if minutes_left is None else round(minutes_left / 60.0, 2),
                     "sessions_after_today": shared.session.trading_sessions_to_expiry(
                         now.astimezone(IST).date(), expiry, sched)}
    pnl_now = (marked.get("totals") or {}).get("pnl")
    here = value_at_expiry(legs, spot)
    out["pnl_now"] = pnl_now
    breakevens = list(summary.get("breakevens") or [])
    past = here > 0
    if breakevens:
        near = min(breakevens, key=lambda b: (abs(b - spot), b))
        out["breakeven"] = {"price": near, "points": _clean(near - spot), "pct": round((near - spot) / spot * 100, 2),
                            "direction": "UP" if near > spot else ("DOWN" if near < spot else "AT"),
                            "past_now": past, "all": breakevens}
    else:
        near = None
        out["breakeven"] = {"price": None, "reason": ("the payoff at expiry is above 0 at every price" if past else
                                                      "the payoff at expiry never crosses 0")}
    # the IV and time of the option leg whose strike is nearest the breakeven (else the price now)
    target = near if near is not None else spot
    leg, row = min(options, key=lambda lr: (abs(lr[0].strike - target), lr[0].strike))
    vol, years = row.get("iv"), row.get("years")
    inputs = marked.get("inputs") or {}
    rate, q = inputs.get("rate"), inputs.get("dividend_yield")
    out["iv"] = {"value": vol, "leg": f"{leg.strike:g} {leg.kind}", "state": row.get("iv_state"), "years_left": years}
    if years is not None and years <= 0:
        out["finish_odds"] = out["touch_odds"] = _unknown("the contract is past its expiry instant")
    elif vol is None:
        why = f"no implied volatility for the {leg.strike:g} {leg.kind} ({row.get('iv_reason') or 'not solved'})"
        out["finish_odds"] = out["touch_odds"] = _unknown(why)
    else:
        out["finish_odds"] = {"value": round(_profit_odds(legs, breakevens, spot, years, vol, rate, q), 4),
                              "state": "MODELLED", "reason": None}
        if near is None:
            out["touch_odds"] = _unknown(out["breakeven"]["reason"])
        elif past:
            out["touch_odds"] = {"value": 1.0, "state": "PAST", "reason": "already past the breakeven at today's price"}
        else:
            out["touch_odds"] = {"value": round(of.prob_touch(spot, near, years, vol), 4), "state": "APPROXIMATE",
                                 "reason": None}
    out["decay"] = _decay(options, spot, now, expiry, expiry_at, closed, sched, index=index, rate=rate, q=q)
    out["lines"] = _lines(legs, spot, near, here, day_range)
    out["decay_to_expiry"] = None if pnl_now is None else _clean(here - pnl_now)
    return out


def _session_end(now: datetime, sched, *, index) -> datetime:
    """The end of the session left: today's option close (the schedule's option expiry instant of the day) while it is
    ahead, else the next session's (off-market: the next whole session)."""
    local = now.astimezone(IST)
    day = local.date()
    close = sched.option_expiry_instant(day, index=bool(index)) if sched.may_be_session(day) else None
    if close is None or local >= datetime.combine(day, close, IST):
        day = shared.session.next_session(day, schedule=sched)
        close = sched.option_expiry_instant(day, index=bool(index))
    if close is None:
        raise shared.session.ScheduleError(f"no session schedule row states the close of {day.isoformat()}")
    return datetime.combine(day, close, IST)


def _decay(options, spot: float, now: datetime, expiry: date, expiry_at: datetime, closed, sched, *, index,
           rate, q) -> dict:
    """The model value change, price and IV unchanged, over the session left (to today's close, off-market the next
    session's, at most the expiry instant), and per hour of that session time (``value``; negative = lost)."""
    missing = [f"{leg.strike:g} {leg.kind}" for leg, row in options
               if row.get("iv") is None and (row.get("years") or 0) > 0]
    if missing:
        return {**_unknown("no implied volatility for the " + ", ".join(missing)), "label": DECAY_LABEL}
    end = min(_session_end(now, sched, index=index), expiry_at)
    minutes = of.trading_minutes(now, end, closed, sched, index=index)
    if not minutes:
        return {**_unknown("no session time is left before the expiry instant" if minutes == 0 else
                           "the session clock cannot measure the time left"), "label": DECAY_LABEL}
    if end >= expiry_at:
        later = 0.0
    else:
        later = of.trading_clock_years_at(now, end, expiry, closed, sched, index=index)
        later = of.years_between(end, expiry, sched, index=index) if later is None else max(0.0, later)
    change = 0.0
    for leg, row in options:
        vol = row.get("iv") or 0.0
        change += leg.signed_quantity * (bsm_price(spot, leg.strike, later, vol, rate, q, leg.kind)
                                         - bsm_price(spot, leg.strike, row["years"] or 0.0, vol, rate, q, leg.kind))
    hours = minutes / 60.0
    return {"value": round(change / hours, 2), "state": "MODELLED", "reason": None, "change": round(change, 2),
            "hours": round(hours, 2), "until": end.astimezone(IST).isoformat(), "label": DECAY_LABEL}


def _lines(legs: list[Leg], spot: float, near: float | None, here: float, day_range: dict | None) -> list[dict]:
    """P&L at expiry: the underlying stays here, moves one average day's range the position's way (the side that
    pays more at expiry) and the same against it."""
    stay = {"key": "stay", "spot": spot, "move_points": 0.0, "pnl": here}
    points = (day_range or {}).get("points")
    if not _real(points) or points <= 0:
        why = (day_range or {}).get("reason") or "the average day range is not read"
        return [stay, {"key": "your_way", "spot": None, "move_points": None, "pnl": None, "reason": why},
                {"key": "against", "spot": None, "move_points": None, "pnl": None, "reason": why}]
    up, down = spot + points, max(0.0, spot - points)
    at_up, at_down = value_at_expiry(legs, up), value_at_expiry(legs, down)
    up_is_yours = at_up > at_down or (at_up == at_down and (near is None or near >= spot))
    mine, theirs = ((up, at_up), (down, at_down)) if up_is_yours else ((down, at_down), (up, at_up))
    basis = (day_range or {}).get("basis")
    return [stay, {"key": "your_way", "spot": _clean(mine[0]), "move_points": _clean(mine[0] - spot), "pnl": mine[1],
                   "basis": basis},
            {"key": "against", "spot": _clean(theirs[0]), "move_points": _clean(theirs[0] - spot), "pnl": theirs[1],
             "basis": basis}]


# ── margin: Kite's basket calculation through market-data (never max loss) ───────────────────────────────────────
def margin_legs(legs) -> tuple[list[str] | None, str | None, list[str]]:
    """The basket-margin legs (market_data_client.basket_leg_spec, EXCHANGE:SYMBOL:SIDE:QUANTITY:PRODUCT:PRICE) or
    (None, reason). A leg without a product takes the carry product (NRML for F&O, CNC for shares), named in the third
    value. Kite's quantity is units: lots x lot size must be whole."""
    legs = _check(legs)
    low, high = CALCULATION_LEGS
    if not low <= len(legs) <= high:
        return None, f"Kite's basket margin route takes {low} to {high} legs", []
    specs, assumed = [], []
    for i, leg in enumerate(legs):
        if not float(leg.quantity).is_integer():
            return None, f"leg {i}: quantity {leg.quantity:g} is not a whole number of units", []
        product = leg.product or DEFAULT_PRODUCT[leg.kind]
        if leg.product is None:
            assumed.append(f"leg {i}: product {product} assumed")
        try:
            specs.append(market_data_client.basket_leg_spec(leg.exchange, leg.tradingsymbol, leg.side,
                                                            int(leg.quantity), product,
                                                            leg.price if leg.price > 0 else None))
        except ValueError as error:
            return None, f"leg {i}: {error}", []
    return specs, None, assumed


def read_margin(client, legs, *, consider_positions: bool = False) -> dict:
    """Kite's basket margin of the legs, read through market-data (``client``: an httpx.Client; the service token and
    the caller tag go with the request). {state: ok, initial, final, benefit, ...} or {state: not_read, reason}. A
    CALCULATION: nothing is ordered. Margin is NEVER the maximum loss (``note``)."""
    from shared.observability.service_token import service_headers
    specs, reason, assumed = margin_legs(legs)
    if specs is None:
        return {"state": "not_read", "reason": reason, "note": MARGIN_NOTE}
    params = [("leg", spec) for spec in specs] + [("consider_positions", str(consider_positions).lower())]
    try:
        response = client.get(market_data_client.basket_margin_url(), params=params,
                              headers={**service_headers(), **CALLER})
        body = response.json()
    except Exception as exc:  # noqa: BLE001 - any transport or body failure: not read, said plainly (logged)
        log.warning("strategy_margin_failed error=%s", type(exc).__name__)
        return {"state": "not_read", "reason": "market-data did not answer", "note": MARGIN_NOTE}
    if response.status_code != 200 or not isinstance(body, dict) or not _real(body.get("final")):
        code = body.get("detail") if isinstance(body, dict) else None
        return {"state": "not_read", "reason": f"market-data answered {response.status_code}"
                + (f" ({code})" if isinstance(code, str) else ""), "note": MARGIN_NOTE}
    return {"state": "ok", "initial": body.get("initial"), "final": body.get("final"), "benefit": body.get("benefit"),
            "legs": body.get("legs"), "fetched_at": body.get("fetched_at"), "source": body.get("source"),
            "basis": body.get("basis"), "assumed": assumed, "note": MARGIN_NOTE}


def read_charges(client, legs) -> dict:
    """T-3551: the charges of the legs at their entry prices, read through market-data's GET /api/kite/charges/legs
    (``client``: an httpx.Client; the service token and the caller tag go with it). {state: ok, total, source: KITE or
    MODELLED, kite_total, model_total, legs, kite_state, basis, ...} or {state: not_read, reason}. Kite's own
    calculation leads where it answered; else the MODELLED total (MarketMind's cost model), labelled. A leg neither can
    price makes the total not stated (None), never 0. A CALCULATION: nothing is ordered."""
    from shared.observability.service_token import service_headers
    specs, reason, assumed = margin_legs(legs)
    if specs is None:
        return {"state": "not_read", "reason": reason}
    if any(spec.count(":") != 5 for spec in specs):   # the charges read needs every leg's price
        return {"state": "not_read", "reason": "a leg has no entry price to price its charges at"}
    try:
        response = client.get(market_data_client.charges_legs_url(), params=[("leg", spec) for spec in specs],
                              headers={**service_headers(), **CALLER})
        body = response.json()
    except Exception as exc:  # noqa: BLE001 - any transport or body failure: not read, said plainly (logged)
        log.warning("strategy_charges_failed error=%s", type(exc).__name__)
        return {"state": "not_read", "reason": "market-data did not answer"}
    if response.status_code != 200 or not isinstance(body, dict) or not isinstance(body.get("summary"), dict):
        code = body.get("detail") if isinstance(body, dict) else None
        return {"state": "not_read", "reason": f"market-data answered {response.status_code}"
                + (f" ({code})" if isinstance(code, str) else "")}
    summary, kite_ok = body["summary"], body.get("kite_state") == "OK"
    rows = body.get("orders") if isinstance(body.get("orders"), list) else []
    complete = bool(rows) and all(r.get("status") in ("OK", "MODELLED") for r in rows if isinstance(r, dict))
    total = summary.get("kite_total") if kite_ok else summary.get("model_total")
    return {"state": "ok", "total": total if complete and _real(total) else None,
            "source": "KITE" if kite_ok else "MODELLED", "kite_state": body.get("kite_state"),
            "kite_total": summary.get("kite_total"), "model_total": summary.get("model_total"),
            "diff": summary.get("diff"), "unpriced": [r.get("tradingsymbol") for r in rows
                                                     if isinstance(r, dict) and r.get("status") not in ("OK", "MODELLED")],
            "legs": rows, "fetched_at": body.get("fetched_at"), "basis": body.get("basis"), "assumed": assumed}
