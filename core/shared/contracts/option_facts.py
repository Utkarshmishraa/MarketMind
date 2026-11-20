"""Option facts shared by every service (T-2145, moved from ideas/option_guide.py). INFORMATION ONLY.

Black-Scholes (European; MODELLED, not exchange Greeks) on the expiry's forward (T-3785: option_forward, the one
parity / future / spot-at-rate forward with its plain-word basis), the trading-time variance clock,
the round-trip charges and break-even premiums (option_charges, the one formula), time facts of one held or planned
contract (days to expiry, plan exit, Zerodha MIS square-off, F&O close, theta to the plan exit) and the per-lot profit
steps. ``load_config`` reads config/option_guide.yaml over the documented defaults plus costs, the event calendar,
holidays, broker rules and the early-exit time stop. Pure functions apart from those config reads: no store, no
network. Decisions (option guide, card risk, levels) and trades (held-position facts) both call it.
"""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import yaml

from config_cache import load_yaml

import market_rates
import shared.session
from shared.contracts import broker_mis
from shared.contracts.kite_names import option_is_index
import option_charges
from shared.session import IST   # the one IST zone

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
DAYS_PER_YEAR = 365.0

# ── configuration ────────────────────────────────────────────────────────────
def _yaml(name: str) -> dict:
    try:
        data = load_yaml(CONFIG_DIR / name) or {}   # T-1515: parsed once per file content
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


DEFAULTS: dict[str, Any] = {
    "model": {"risk_free_rate": market_rates.risk_free_rate(), "iv_min_pct": 5.0, "iv_max_pct": 80.0},
    "plan": {"default_exit_minutes": 60, "spread_width_steps": 2, "profit_steps_rupees_per_lot": [1000, 2500]},
    "flags": {"delta_low": 0.2, "delta_high": 0.7, "iv_percentile_high": 80},
    "iv_history": {"min_days": 20},
}


def load_config() -> dict:
    """config/option_guide.yaml over the documented defaults, plus costs, calendars and the broker rules. T-400: there
    is no rupee ceiling; the budget is 1R available from the daily budget (`budget(day)`), passed in by the caller."""
    loaded = _yaml("option_guide.yaml")
    cfg = {k: {**v, **(loaded.get(k) or {})} for k, v in DEFAULTS.items()}
    cfg["option_quality"] = (_yaml("risk.yaml").get("option_quality") or {})
    try:
        cfg["costs"] = option_charges.load_costs()   # the one costs.yaml reader; unreadable stays {} as before
    except (OSError, yaml.YAMLError):
        cfg["costs"] = {}
    cfg["events"] = load_events()
    cfg["holidays"] = holidays()
    cfg["broker_rules"] = _yaml("broker_rules.yaml")
    cfg["time_stop"] = (_yaml("early_exit.yaml").get("time_stop") or {})
    return cfg


def holidays() -> set[str]:
    """Days known not to be sessions (T-956: shared.session.closed_days: verified holidays + pending special sessions)."""
    return shared.session.load().closed_days()


def load_events(path: Path | None = None) -> list[dict]:
    """config/event_calendar.yaml entries that are well formed; anything malformed is skipped, never invented."""
    try:
        data = load_yaml(path or CONFIG_DIR / "event_calendar.yaml") or {}   # T-1515: parsed once per file content
    except (OSError, yaml.YAMLError):
        return []
    out = []
    for item in (data.get("events") or []) if isinstance(data, dict) else []:
        if not isinstance(item, dict):
            continue
        try:
            day = date.fromisoformat(str(item["date"]))
        except (KeyError, ValueError):
            continue
        symbols = item.get("symbols") or []
        out.append({"date": day, "kind": str(item.get("kind") or "OTHER"), "label": str(item.get("label") or ""),
                    "symbols": [str(s).upper() for s in symbols] if isinstance(symbols, list) else [],
                    "source": str(item.get("source") or ""),
                    # T-2684: when the official page was read; verified false = it could not be opened (UNVERIFIED)
                    "retrieved": str(item.get("retrieved") or "") or None, "verified": item.get("verified") is not False})
    return out


# ── trading calendar (T-319 code part) ───────────────────────────────────────
def is_trading_day(day: date, holiday_set: set[str]) -> bool:
    """May ``day`` be a session, for session counts (T-956: shared.session's counting rule on ``holiday_set``)."""
    return shared.session.may_be_session(day, holiday_set)


def add_trading_days(start: date, n: int, holiday_set: set[str]) -> date:
    day = start
    while n > 0:
        day += timedelta(days=1)
        if is_trading_day(day, holiday_set):
            n -= 1
    return day


# ── Black-Scholes (European approximation) ───────────────────────────────────
def norm_cdf(x: float) -> float:
    """The standard normal cumulative distribution (the one copy of the trading code, T-2788)."""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def _d1_d2(spot: float, strike: float, years: float, vol: float, rate: float) -> tuple[float, float]:
    root = vol * math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * vol * vol) * years) / root
    return d1, d1 - root


def bs_price(spot: float, strike: float, years: float, vol: float, rate: float, side: str) -> float:
    if years <= 0 or vol <= 0:
        return max(0.0, spot - strike) if side == "CE" else max(0.0, strike - spot)
    d1, d2 = _d1_d2(spot, strike, years, vol, rate)
    disc = strike * math.exp(-rate * years)
    if side == "CE":
        return spot * norm_cdf(d1) - disc * norm_cdf(d2)
    return disc * norm_cdf(-d2) - spot * norm_cdf(-d1)


def bs_delta(spot: float, strike: float, years: float, vol: float, rate: float, side: str) -> float:
    d1, _ = _d1_d2(spot, strike, years, vol, rate)
    return norm_cdf(d1) if side == "CE" else norm_cdf(d1) - 1.0


def bs_gamma(spot: float, strike: float, years: float, vol: float, rate: float) -> float:
    """Black-Scholes gamma (change of delta per 1 point of the underlying); the same for a call and a put."""
    d1, _ = _d1_d2(spot, strike, years, vol, rate)
    return _pdf(d1) / (spot * vol * math.sqrt(years))


def bs_vega(spot: float, strike: float, years: float, vol: float, rate: float) -> float:
    """Black-Scholes vega: change of the price per 1.00 of volatility (divide by 100 for one vol point); the same for a
    call and a put (T-3527, the strategy engine's Greeks)."""
    d1, _ = _d1_d2(spot, strike, years, vol, rate)
    return spot * _pdf(d1) * math.sqrt(years)


def prob_finish_above(spot: float, level: float, years: float, vol: float, rate: float,
                      div_yield: float = 0.0) -> float:
    """Risk-neutral lognormal probability that the underlying settles above ``level`` at expiry: N(d2) of
    Black-Scholes-Merton (forward drift r - q) at the volatility ``vol``. MARKET-IMPLIED odds, not a forecast. An
    expired contract (or vol 0): 1 when the spot is above the level, else 0 (owner 15 Nov 2026: recovery card)."""
    if years <= 0 or vol <= 0:
        return 1.0 if spot > level else 0.0
    _, d2 = _d1_d2(spot * math.exp(-div_yield * years), level, years, vol, rate)
    return norm_cdf(d2)


def prob_touch(spot: float, level: float, years: float, vol: float) -> float:
    """The standard barrier approximation of the odds that the underlying touches ``level`` before expiry: the
    reflection principle with no drift, 2 N(-|ln(level / spot)| / (vol sqrt(T))), at most 1. APPROXIMATE,
    market-implied, not a forecast. Already at the level: 1; expired: 0 (owner 15 Nov 2026: recovery card)."""
    if spot == level:
        return 1.0
    if years <= 0 or vol <= 0:
        return 0.0
    return min(1.0, 2.0 * norm_cdf(-abs(math.log(level / spot)) / (vol * math.sqrt(years))))


IV_BAND = (0.01, 3.0)   # the default solver band (a fraction: 1 % to 300 %)


def implied_vol(price: float, spot: float, strike: float, years: float, rate: float, side: str, *,
                band: tuple[float, float] = IV_BAND) -> float | None:
    """Black-Scholes implied volatility (a fraction) solved from an option's price by bisection inside ``band``
    (default 1 % to 300 %); None when the price lies outside that band (or the contract has expired). The ONE solver
    of the trading code (ideas' staged levels, the backtest tools, trades' expected open and, T-2788, market-data's
    option chain with its wider band share it; was ideas.ideas.options and market_data.options)."""
    low, high = band
    if years <= 0 or not bs_price(spot, strike, years, low, rate, side) <= price <= bs_price(
            spot, strike, years, high, rate, side):
        return None
    for _ in range(80):
        mid = (low + high) / 2
        if bs_price(spot, strike, years, mid, rate, side) < price:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def black76_price(forward: float, strike: float, years: float, vol: float, rate: float, side: str) -> float:
    """Black-76 price of a European option on a forward / future (T-3449: NSE options priced off the same-expiry future):
    e^(-rT) x the Black-Scholes price with the forward as the spot and no carry. The same one formula (bs_price)."""
    return math.exp(-rate * max(years, 0.0)) * bs_price(forward, strike, years, vol, 0.0, side)


def black76_implied_vol(price: float, forward: float, strike: float, years: float, rate: float, side: str, *,
                        band: tuple[float, float] = IV_BAND) -> float | None:
    """Black-76 implied volatility (a fraction) through the one solver (implied_vol on the undiscounted price, rate 0);
    None outside ``band`` (a price below the discounted intrinsic value, or one no volatility in the band explains)."""
    if years <= 0 or forward <= 0 or strike <= 0 or price <= 0:
        return None
    return implied_vol(price * math.exp(rate * years), forward, strike, years, 0.0, side, band=band)


def spot_for_price(price: float, strike: float, years: float, vol: float, rate: float, side: str) -> float | None:
    """The underlying level at which the Black-Scholes price of the option equals ``price`` (the inverse of bs_price in
    the spot, at a fixed volatility and time; MODELLED), by bisection between 30 % and 300 % of the strike. A call's
    price rises with the spot and a put's falls, so the root is unique. None outside that band, for an expired
    contract or a non-positive price."""
    if years <= 0 or vol <= 0 or price <= 0 or strike <= 0 or side not in ("CE", "PE"):
        return None
    low, high = strike * 0.3, strike * 3.0
    at_low, at_high = bs_price(low, strike, years, vol, rate, side), bs_price(high, strike, years, vol, rate, side)
    if not min(at_low, at_high) <= price <= max(at_low, at_high):
        return None
    rising = side == "CE"
    for _ in range(100):
        mid = (low + high) / 2
        if (bs_price(mid, strike, years, vol, rate, side) < price) == rising:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def bs_theta_per_day(spot: float, strike: float, years: float, vol: float, rate: float, side: str) -> float:
    """Calendar-day theta in premium points (negative = value lost per day to time decay)."""
    d1, d2 = _d1_d2(spot, strike, years, vol, rate)
    decay = -spot * _pdf(d1) * vol / (2.0 * math.sqrt(years))
    carry = rate * strike * math.exp(-rate * years)
    annual = decay - carry * norm_cdf(d2) if side == "CE" else decay + carry * norm_cdf(-d2)
    return annual / DAYS_PER_YEAR


# ── The forward an option is priced off (T-3785) ─────────────────────────────
# An NSE option and the same-expiry future settle on the same number (the underlying's final settlement price on the
# last trading day: NSE Clearing consolidated circular 001/2020 Part B 4.4.1 and the NSE Clearing "Settlement Price"
# page, cited in the settings registry under rules.fo_index_final_settlement), so the option's underlying is that
# expiry's FORWARD, not the spot carried at a rate: the spot leaves out dividends to expiry and the futures basis.
# Measured 17 Nov 2026 (local-data/reviews/2026-11-17-pricing-model-report.md 3.2): put-call parity error Rs 16 (NIFTY)
# to Rs 141 (BANKNIFTY) median per strike pair off the spot at the rate, Rs 0.9 to 3.5 off the parity forward; ATM IV
# off by 0.7 to 1.7 vol points. One forward for the whole code: market-data's chain, the idea engine, trades, research.
FORWARD_PARITY, FORWARD_FUTURE, FORWARD_SPOT = "PARITY", "FUTURE", "SPOT_AT_RATE"
PARITY_STRIKES = 3   # the at-the-money call/put pairs whose median gives the parity forward (T-2956)
FORWARD_WORDS = {   # the plain words a card shows beside every number priced this way
    FORWARD_PARITY: "priced off this expiry's forward, from its call and put prices (put-call parity)",
    FORWARD_FUTURE: "priced off this expiry's future",
    FORWARD_SPOT: "approximate: priced off the spot at the interest rate, not this expiry's forward",
}


def parity_forward(pairs, years: float, rate: float, *, near: float | None = None,
                   strikes: int = PARITY_STRIKES) -> dict | None:
    """The forward of one expiry by put-call parity of European options, F = K + (C - P) e^(rT), as the median over
    ``strikes`` call/put pairs: the strikes nearest ``near`` (the spot) when given, else the pairs whose call and put
    prices are closest (the at-the-money pairs). ``pairs``: iterable of (strike, call price, put price); a pair without
    two positive prices is left out. {forward, dispersion (largest minus smallest pair forward), pairs, basis PARITY};
    None with no pair, no time or a non-positive result. THE one parity forward (was market_data.options.parity_spot,
    backtest.quant.surface.parity_forward, backtest.tools.fo_iv.forwards and ideas.data_integrity.parity_forward)."""
    if not years or years <= 0:
        return None
    rows = []
    for k, c, p in pairs:
        if all(isinstance(v, (int, float)) and math.isfinite(v) for v in (k, c, p)) and c > 0 and p > 0:
            rows.append((float(k), float(c), float(p)))
    if not rows:
        return None
    if near is not None:
        rows.sort(key=lambda r: abs(r[0] - float(near)))
    else:
        rows.sort(key=lambda r: abs(r[1] - r[2]))
    vals = sorted(k + (c - p) * math.exp(rate * years) for k, c, p in rows[:max(1, strikes)])
    mid = len(vals) // 2
    value = vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2
    if value <= 0:
        return None
    return {"forward": value, "dispersion": vals[-1] - vals[0], "pairs": len(vals), "basis": FORWARD_PARITY}


class OptionForward:
    """The forward one expiry's options are priced off, with its basis and plain words. Black-Scholes on the spot-like
    value F e^(-rT) at rate r is Black-76 on the forward F (the one formula, bs_price), so every pricer keeps its
    signature and is handed ``underlying(level)`` in place of an index level. The carry from the spot to the forward is
    an implied yield q (F = S e^((r - q) T)), so an index level L at a remaining time t prices as L e^(-q t); with the
    spot-at-rate basis q = 0 and every number equals the old spot-at-rate one (labelled approximate)."""

    __slots__ = ("forward", "spot", "years", "rate", "basis", "detail")

    def __init__(self, forward: float, spot: float, years: float, rate: float, basis: str, detail: dict | None = None):
        if basis not in FORWARD_WORDS:
            raise ValueError(f"unknown forward basis {basis!r}")
        self.forward, self.spot, self.years, self.rate = float(forward), float(spot), float(years), float(rate)
        self.basis, self.detail = basis, dict(detail or {})

    @property
    def approximate(self) -> bool:
        return self.basis == FORWARD_SPOT

    @property
    def label(self) -> str:
        return FORWARD_WORDS[self.basis]

    @property
    def carry_yield(self) -> float:
        """q of F = S e^((r - q) T): dividends and the futures basis as a yield; 0 on the spot-at-rate basis."""
        if self.approximate or self.years <= 0:
            return 0.0
        return self.rate - math.log(self.forward / self.spot) / self.years

    def underlying(self, level: float, years: float | None = None) -> float:
        """The value to hand a Black-Scholes call (bs_price, implied_vol, bs_delta, ...) for the index level ``level``
        with ``years`` left (default: now)."""
        t = self.years if years is None else max(float(years), 0.0)
        return float(level) * math.exp(-self.carry_yield * t)

    def level_of(self, underlying: float | None, years: float | None = None) -> float | None:
        """The index level whose ``underlying`` value is this one (the inverse of ``underlying``)."""
        if underlying is None:
            return None
        t = self.years if years is None else max(float(years), 0.0)
        return float(underlying) * math.exp(self.carry_yield * t)

    def delta(self, level: float, strike: float, years: float, vol: float, side: str) -> float:
        """Delta per point of the index (Black-Scholes delta on the underlying value x e^(-qT))."""
        return bs_delta(self.underlying(level, years), strike, years, vol, self.rate, side) * math.exp(-self.carry_yield * years)

    def gamma(self, level: float, strike: float, years: float, vol: float) -> float:
        """Gamma per point of the index squared."""
        return bs_gamma(self.underlying(level, years), strike, years, vol, self.rate) * math.exp(-2 * self.carry_yield * years)

    def theta_per_day(self, level: float, strike: float, years: float, vol: float, side: str) -> float:
        """Calendar-day theta with the carry: Black-Scholes-Merton theta at yield q (q = 0: bs_theta_per_day)."""
        s = self.underlying(level, years)
        base = bs_theta_per_day(s, strike, years, vol, self.rate, side)
        q = self.carry_yield
        if not q:
            return base
        d1, _ = _d1_d2(s, strike, years, vol, self.rate)
        extra = q * s * norm_cdf(d1) if side == "CE" else -q * s * norm_cdf(-d1)
        return base + extra / DAYS_PER_YEAR

    def as_dict(self) -> dict:
        return {"forward": round(self.forward, 2), "spot": round(self.spot, 2), "basis": self.basis,
                "label": self.label, "approximate": self.approximate, **self.detail}

    def __repr__(self) -> str:
        return f"OptionForward({self.forward:.2f}, basis={self.basis})"


def option_forward(*, spot: float, years: float, rate: float, pairs=None, future: float | None = None,
                   parity_spot: float | None = None) -> OptionForward | None:
    """THE forward of one expiry, in this order: put-call parity of that expiry's fresh call/put prices (``pairs``, the
    caller passes only quotes it holds as fresh; or ``parity_spot``, the parity value e^(-rT) F that market-data's chain
    already computed for the same expiry, its ``iv_spot``), else the same-expiry future price (``future``), else the
    spot carried at the rate, labelled approximate. None without a positive spot or time."""
    if not (isinstance(spot, (int, float)) and spot > 0 and years and years > 0):
        return None
    par = parity_forward(pairs, years, rate, near=spot) if pairs is not None else None
    if par is not None:
        return OptionForward(par["forward"], spot, years, rate, FORWARD_PARITY,
                             {"pairs": par["pairs"], "dispersion": round(par["dispersion"], 2)})
    if isinstance(parity_spot, (int, float)) and parity_spot > 0:
        return OptionForward(parity_spot * math.exp(rate * years), spot, years, rate, FORWARD_PARITY)
    if isinstance(future, (int, float)) and future > 0:
        return OptionForward(future, spot, years, rate, FORWARD_FUTURE)
    return OptionForward(spot * math.exp(rate * years), spot, years, rate, FORWARD_SPOT)


def chain_forward(chain: dict | None, *, expiry, spot: float, years: float, rate: float) -> OptionForward:
    """The forward of ``expiry`` from a market-data option chain payload (its ``iv_spot``, the parity value of the
    chain's own expiry, T-2956) when the chain is of that expiry; else spot at rate (approximate). ``expiry``: a date
    or an ISO day."""
    day = expiry.isoformat() if hasattr(expiry, "isoformat") else str(expiry or "")
    iv_spot = None
    if isinstance(chain, dict) and str(chain.get("expiry") or "")[:10] == day[:10]:
        iv_spot = _num(chain.get("iv_spot"))
    return option_forward(spot=spot, years=years, rate=rate, parity_spot=iv_spot)


# ── helpers ──────────────────────────────────────────────────────────────────
def _real(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _num(value: Any) -> float | None:
    return float(value) if _real(value) else None


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def years_between(now: datetime, expiry: date, schedule=None, *, index: bool | None) -> float:
    """Calendar years from ``now`` to the expiry instant of an index (``index`` True) or a stock option (False);
    T-3597: the caller states which (kite_names.option_is_index); None raises ScheduleError (unknown, fail closed)."""
    close = shared.session.option_expiry_at(expiry, schedule, index=index)   # T-360 / T-3595: the schedule's instant
    return max(0.0, (close - now.astimezone(IST)).total_seconds() / 86400.0 / DAYS_PER_YEAR)


def round_trip_costs(buy: float, sell: float, qty: float, costs: dict, exchange: str | None = None,
                     symbol: str | None = None) -> float | None:
    """Zerodha option charges for buying at ``buy`` and selling at ``sell`` (premium per unit), in rupees: the one
    formula ``option_charges.round_trip`` (T-955). A leg that is sold first uses the same arithmetic. An unreadable or
    incomplete costs table gives None, never 0 (T-400 M3); SENSEX/BANKEX take the BSE (BFO) rate."""
    return option_charges.round_trip(buy, sell, qty, costs, exchange, symbol)


def premium_for_net(buy: float, qty: float, net: float, costs: dict, symbol: str | None = None,
                    exchange: str | None = None) -> float | None:
    """T-2101: the sale premium at which a bought leg of ``qty`` units nets ``net`` rupees after the round-trip charges
    (option_charges.round_trip): (sell - buy) x qty - charges(buy, sell) = net. Exact arithmetic, solved by bisection
    (charges grow with the sale premium). None when an input or the costs table is unusable."""
    if not _real(buy) or not _real(qty) or not _real(net) or buy <= 0 or qty <= 0:
        return None

    def reached(sell: float) -> bool | None:
        charge = round_trip_costs(buy, sell, qty, costs, exchange, symbol)
        return None if charge is None else (sell - buy) * qty - charge >= net

    low, high = buy, buy + max(1.0, net / qty if net > 0 else 0.0)
    for _ in range(24):
        ok = reached(high)
        if ok is None:
            return None
        if ok:
            break
        high = buy + (high - buy) * 2
    else:
        return None
    for _ in range(40):
        mid = (low + high) / 2
        ok = reached(mid)
        if ok is None:
            return None
        if ok:
            high = mid
        else:
            low = mid
    return high


def _break_even_premium(buy: float, qty: float, costs: dict, symbol: str | None = None) -> float | None:
    """Solve for the sale premium whose modeled proceeds after charges equal the buy premium."""
    return premium_for_net(buy, qty, 0.0, costs, symbol=symbol)


# ── trading-time clock (review M4) ───────────────────────────────────────────
def trading_minutes(start: datetime, end: datetime, holiday_set: set[str], schedule=None, *,
                    index: bool | None) -> float | None:
    """Minutes of the option variance clock between two instants: on each trading day, the F&O continuous open to the
    option expiry instant of the contract's kind (``index``: index or stock option, T-3597; config/session_schedule.yaml;
    09:15-15:30 in the CAS era). None when a day in the span has no schedule row or the kind is unknown (callers fall
    back to the calendar clock and say so)."""
    if index is None:
        return None
    sched = schedule or shared.session.load()
    s, e = start.astimezone(IST), end.astimezone(IST)
    if e <= s:
        return 0.0
    total, day = 0.0, s.date()
    while day <= e.date():
        if is_trading_day(day, holiday_set):
            opens, ends = sched.open_time(day, "FO", any_day=True), sched.option_expiry_instant(day, index=index)
            if opens is None or ends is None:
                return None
            lo = max(s, datetime.combine(day, opens, IST))
            hi = min(e, datetime.combine(day, ends, IST))
            if hi > lo:
                total += (hi - lo).total_seconds() / 60.0
        day += timedelta(days=1)
    return total


def trading_clock_years_at(now: datetime, later: datetime, expiry: date, holiday_set: set[str],
                           schedule=None, *, index: bool | None) -> float | None:
    """Remaining calendar-convention years at ``later`` if variance is consumed only in trading minutes: the total
    variance time of the chain IV convention (R-17, calendar, UNVERIFIED) is kept and the passage of time from ``now``
    uses up the trading-minute share of it. None when the schedule cannot measure the span. MODELLED estimate."""
    try:
        years_now = years_between(now, expiry, schedule, index=index)
        end = shared.session.option_expiry_at(expiry, schedule, index=index)
        left_now = trading_minutes(now, end, holiday_set, schedule, index=index)
        left_later = trading_minutes(later, end, holiday_set, schedule, index=index)
    except Exception:  # noqa: BLE001 - no schedule row: the trading clock is unknown, never guessed
        return None
    if left_now is None or left_later is None or left_now <= 0:
        return None
    return years_now * left_later / left_now



# ── T-400.7 option time facts (design 5.8 / 6, review M4 and should-fixes 5, 9, 10) ────────────────────────────
# T-2100 (owner 28 Oct 2026: "even if I buy monthly expiry the system tells me to exit the trade at 3:15"): THE rule of
# which plans the plan exit time (early_exit.yaml time_stop.last_exit_ist) applies to. Intraday plans only: product MIS
# (Zerodha squares it off the same day), a contract expiring today, or an idea whose horizon is intraday. A carried
# position (NRML / CNC, expiry after today) gets no plan-exit instruction; its card shows days to expiry, the time-decay
# holding cost and the overnight gap note instead. Unknown product or expiry: the reminder stays on (fail closed).
INTRADAY_HORIZONS = frozenset({"INTRADAY", "SAME_DAY"})   # ideas lifecycle INTRADAY; levels SAME_DAY (expiry floor)
# T-2348 (D-001 revised, owner 30 Oct 2026): an idea card's own plan is flat by the plan exit whatever its expiry; only
# the trader's own position (product NRML / CNC: his choice to carry) is exempt
CARD_PLAN = "CARD_PLAN"
CARRY_PRODUCTS = frozenset({"NRML", "CNC"})
GAP_NOTE = "Overnight gap risk: the stop does not protect against a gap"
HOLDING_COST_LABEL = ("approximate: Black-Scholes calendar-day time decay (theta) x lot size at the entry implied "
                      "volatility; changes with IV, price and days left (MODELLED)")


def plan_exit_rule(*, product: str | None, expiry: date | None, today: date, horizon: str | None = None) -> dict:
    """{applies, reason}: does the plan exit time apply to this plan today (T-2100, the one rule)?"""
    prod = str(product or "").strip().upper() or None
    hz = str(horizon or "").strip().upper() or None
    if hz == CARD_PLAN:
        return {"applies": True, "reason": "the card's plan: flat by the plan exit (D-001, T-2348); carrying overnight "
                                           "is your own choice"}
    if hz in INTRADAY_HORIZONS:
        return {"applies": True, "reason": f"intraday idea ({hz.replace('_', ' ').lower()})"}
    if prod == "MIS":
        return {"applies": True, "reason": "MIS: an intraday product"}
    if isinstance(expiry, date) and expiry <= today:
        return {"applies": True, "reason": "the contract expires today"}
    if prod in CARRY_PRODUCTS and (isinstance(expiry, date) or prod == "CNC"):
        return {"applies": False, "reason": f"{prod}: a carried position"
                + (f" (expiry {expiry.isoformat()})" if isinstance(expiry, date) else "")
                + "; the plan exit time applies to intraday plans only"}
    return {"applies": True, "reason": "product or expiry unknown: the plan exit reminder stays on"}


def expiry_kind(tradingsymbol: str | None, underlying: str | None = None) -> str | None:
    """WEEKLY or MONTHLY from the contract's own exchange tradingsymbol (Kite convention, shared.contracts.kite_names:
    a monthly contract carries the month name, a weekly one the day); None when it does not parse."""
    from shared.contracts.kite_names import parse_tradingsymbol
    parsed = parse_tradingsymbol(tradingsymbol or "", underlying) if tradingsymbol else None
    style = (parsed or {}).get("style")
    return style if style in ("WEEKLY", "MONTHLY") else None


def _minutes_until(now: datetime, day: date, at: time | None) -> int | None:
    if at is None:
        return None
    return int(round((datetime.combine(day, at, IST) - now.astimezone(IST)).total_seconds() / 60.0))


def time_facts(*, expiry: date | None, now: datetime, cfg: dict, product: str | None = None,
               strike: float | None = None, side: str | None = None, spot: float | None = None,
               iv_pct: float | None = None, premium: float | None = None, lot: float | None = None,
               one_r: float | None = None, plan_exit: datetime | None = None, schedule=None,
               horizon: str | None = None, tradingsymbol: str | None = None, underlying: str | None = None) -> dict:
    """Facts for one option contract: days to expiry, expiry today, minutes to the plan exit / Zerodha MIS square-off /
    F&O close, and theta to the plan exit (MODELLED, trading-time clock; the calendar-clock figure beside it). Every
    time comes from config (early_exit.yaml time_stop, broker_rules.yaml, session_schedule.yaml). A missing IV or
    leg gives UNAVAILABLE for the Greeks; the times still show. T-927: ``schedule`` (shared.session.load(), read once
    by a list annotation) replaces the up to eight schedule file reads of one call. T-2100: ``plan_exit_applies`` (the one
    rule, ``plan_exit_rule``); a carried plan has no plan exit and gets ``carry`` (expiry kind, sessions left, holding
    cost per lot per day from theta x lot, the gap note) instead."""
    local = now.astimezone(IST)
    today = local.date()
    holiday_set = cfg.get("holidays") or set()
    index = option_is_index(underlying, tradingsymbol)   # T-3597: the index or the stock option expiry instant
    out: dict[str, Any] = {"information_only": True, "label": "FACT", "unavailable": {},
                           "dte_calendar": None, "dte_trading": None, "expires_today": None,
                           "plan_exit_at": None, "minutes_to_plan_exit": None, "minutes_to_mis_square_off": None,
                           "mis_square_off_at": None, "mis_applies": None, "mis_note": None,
                           "auto_square_off_charge": None, "minutes_to_fo_close": None, "fo_close_at": None,
                           "theta_per_day_points": None,
                           "theta_per_day_label": "calendar-day Black-Scholes theta (MODELLED)",
                           "theta_to_plan_exit_rupees_per_lot": None, "theta_to_plan_exit_rupees_per_lot_calendar": None,
                           "theta_to_plan_exit_r": None, "theta_to_plan_exit_pct_of_premium": None,
                           "theta_label": "MODELLED estimate: trading-time clock (variance used only in trading minutes); "
                                          "the calendar clock understates intraday decay on multi-day options. IV held "
                                          "at the current value; R-17 (IV clock) UNVERIFIED",
                           "expiry_note": None}
    if isinstance(expiry, date):
        out["dte_calendar"] = (expiry - today).days
        # T-2107 / T-2849: the one sessions-to-expiry count (today not counted, the expiry day counted)
        out["dte_trading"] = shared.session.sessions_left(now, expiry, holidays=holiday_set)   # T-4269: the one countdown day
        out["expires_today"] = expiry == today
        if out["expires_today"]:
            out["expiry_note"] = ("EXPIRES TODAY: time value is zero at expiry; holding a bought option to expiry in "
                                  "the money attracts STT on the intrinsic value (costs.yaml stt.exercised_pct_of_intrinsic)")
    else:
        out["unavailable"]["expiry"] = "contract expiry unknown"
    rule = plan_exit_rule(product=product, expiry=expiry if isinstance(expiry, date) else None, today=today,
                          horizon=horizon)
    out["plan_exit_applies"], out["plan_exit_rule"] = rule["applies"], rule["reason"]
    if not rule["applies"] and isinstance(expiry, date):
        kind = expiry_kind(tradingsymbol, underlying)
        out["carry"] = {"expiry": expiry.isoformat(), "expiry_kind": kind, "sessions_left": out["dte_trading"],
                        "sessions_left_basis": shared.session.SESSIONS_TO_EXPIRY_BASIS,
                        "holding_cost_rupees_per_lot_day": None, "theta_per_day_points": None,
                        "holding_cost_label": HOLDING_COST_LABEL, "gap_note": GAP_NOTE, "unavailable": {}}
        if kind is None:
            out["carry"]["unavailable"]["expiry_kind"] = "weekly or monthly unknown (the tradingsymbol did not parse)"
    # plan exit (policy, early_exit.yaml time_stop.last_exit_ist) unless the caller gives one; none for a carried plan
    last = None
    if plan_exit is None:
        try:
            last = shared.session.resolve_time((cfg.get("time_stop") or {}).get("last_exit_ist"), today, schedule)
        except Exception:  # noqa: BLE001
            last = None
    if "carry" in out and last is not None:   # T-2500: the carried plan's words name the plan exit by this one time
        out["carry"]["plan_exit_hhmm"] = last.strftime("%H:%M")
    no_session = plan_exit is None and rule["applies"] and shared.session.session_open_at(today, "CM_CAS", schedule) is None
    if plan_exit is None and rule["applies"] and not no_session:
        plan_exit = datetime.combine(today, last, IST) if last else None
    if no_session:   # T-3165: a day with no session has no plan exit (seen: plan_exit_at on a Saturday)
        out["unavailable"]["plan_exit"] = "no session today"
    elif plan_exit is not None:
        out["plan_exit_at"] = plan_exit.astimezone(IST).isoformat(timespec="minutes")
        out["minutes_to_plan_exit"] = int(round((plan_exit - now).total_seconds() / 60.0))
    elif rule["applies"]:
        out["unavailable"]["plan_exit"] = "early_exit.yaml time_stop.last_exit_ist not readable"
    rules = (cfg.get("broker_rules") or {}).get("zerodha") or {}
    special = (schedule or shared.session.load()).special_session(today)
    # T-1642: a special session (Muhurat Sun 8 Nov 2026) uses only its own cited broker_rules.yaml row; without one the
    # square-off is UNAVAILABLE (fail closed), never the regular-day time guessed onto it
    mis = broker_mis.mis_square_off(rules, today, "fo", schedule)
    prod = str(product or "").upper() or None
    out["mis_applies"] = None if prod is None else prod == "MIS"
    charge = rules.get("auto_square_off_charge") or {}
    if _num(charge.get("rupees_per_order")) is not None:
        out["auto_square_off_charge"] = {"rupees_per_order": charge["rupees_per_order"], "gst_pct": charge.get("gst_pct")}
    if mis is not None:
        out["mis_square_off_at"] = mis.strftime("%H:%M")
        out["minutes_to_mis_square_off"] = _minutes_until(now, today, mis)
        if prod not in (None, "MIS"):
            out["mis_note"] = f"{prod}: not auto squared off by Zerodha; an open position carries overnight (D-001)"
    elif special is not None:
        out["unavailable"]["mis_square_off"] = (f"Zerodha has not published MIS square-off times for {special.name} "
                                                f"({today.isoformat()}); check the broker's notice")
    else:
        out["unavailable"]["mis_square_off"] = "broker_rules.yaml zerodha.mis_square_off_ist.fo not readable"
    try:
        fo_close = (schedule or shared.session.load()).close_time(today, "FO")
    except Exception:  # noqa: BLE001
        fo_close = None
    if fo_close is not None:
        out["fo_close_at"] = fo_close.strftime("%H:%M")
        out["minutes_to_fo_close"] = _minutes_until(now, today, fo_close)
    else:
        out["unavailable"]["fo_close"] = "session schedule has no F&O close for today"
    # Greeks (MODELLED)
    vol_ok = _num(iv_pct) is not None and cfg["model"]["iv_min_pct"] <= iv_pct <= cfg["model"]["iv_max_pct"]
    carry = out.get("carry")
    if not (isinstance(expiry, date) and vol_ok and _num(spot) and _num(strike) and side in ("CE", "PE")
            and _num(lot) and lot > 0):
        out["unavailable"]["theta"] = "IV, spot, strike or lot unavailable: Greeks not computed"
        if carry is not None:
            carry["unavailable"]["holding_cost"] = out["unavailable"]["theta"]
        return out
    if index is None:
        out["unavailable"]["theta"] = "underlying unknown (index or stock option): expiry instant not known"
        if carry is not None:
            carry["unavailable"]["holding_cost"] = out["unavailable"]["theta"]
        return out
    years = years_between(now, expiry, schedule, index=index)
    if years <= 0:
        out["unavailable"]["theta"] = "contract already past its expiry instant"
        if carry is not None:
            carry["unavailable"]["holding_cost"] = out["unavailable"]["theta"]
        return out
    rate, vol = cfg["model"]["risk_free_rate"], iv_pct / 100.0
    theta = bs_theta_per_day(spot, strike, years, vol, rate, side)
    out["theta_per_day_points"] = round(theta, 2)
    if carry is not None:   # T-2100: what holding one lot one more day costs in time decay (a bought leg loses theta)
        carry["holding_cost_rupees_per_lot_day"] = round(max(0.0, -theta) * lot, 0)
        carry["theta_per_day_points"] = round(theta, 2)
    if plan_exit is None:
        return out
    now_price = bs_price(spot, strike, years, vol, rate, side)

    def value(y: float | None) -> float | None:
        if y is None:
            return None
        if y > 0:
            return bs_price(spot, strike, y, vol, rate, side)
        return max(0.0, spot - strike) if side == "CE" else max(0.0, strike - spot)

    cal = value(years_between(plan_exit, expiry, schedule, index=index))
    trd = value(trading_clock_years_at(now, plan_exit, expiry, holiday_set, schedule, index=index))
    out["theta_to_plan_exit_rupees_per_lot_calendar"] = round((now_price - cal) * lot, 2)
    shown = trd if trd is not None else cal
    if trd is None:
        out["theta_label"] += "; trading clock unavailable (schedule): calendar clock shown"
    rupees = round((now_price - shown) * lot, 2)
    out["theta_to_plan_exit_rupees_per_lot"] = rupees
    out["theta_to_plan_exit_r"] = round(rupees / one_r, 2) if _num(one_r) and one_r > 0 else None
    base = _num(premium) if _num(premium) else now_price
    out["theta_to_plan_exit_pct_of_premium"] = round(100.0 * rupees / (base * lot), 1) if base else None
    out["model_premium_now"] = round(now_price, 2)
    return out


# ── T-2101 profit steps per lot (owner 28 Oct 2026) ──────────────────────────────────────────────────────────────
PROFIT_STEP_APPROX = "approx., changes with IV and time"


def profit_steps(*, avg: float | None, lot: float | None, ltp: float | None, targets: list | None, costs: dict,
                 cfg: dict, now: datetime, side: str | None = None, option_type: str | None = None,
                 strike: float | None = None, expiry: date | None = None, spot: float | None = None,
                 iv_pct: float | None = None, symbol: str | None = None, exchange: str | None = None,
                 tick: float | None = None, schedule=None) -> dict:
    """For one bought option leg, per lot: the premium at which each profit step is reached (the rule targets T1-T3
    and option_guide.yaml plan.profit_steps_rupees_per_lot, net of the round-trip charges) and the underlying spot that
    would roughly give it. The premium is exact arithmetic (average, lot size, option_charges.round_trip); the
    underlying is a delta approximation (spot + (premium - LTP) / delta, Black-Scholes delta at the entry IV),
    labelled PROFIT_STEP_APPROX. Information only; a sold leg or a missing input is UNAVAILABLE with a reason."""
    out: dict[str, Any] = {"steps": [], "basis": "premium per unit at which ONE lot nets the step after the round-trip "
                           "charges (option_charges.round_trip) from your average; underlying = delta approximation",
                           "underlying_label": PROFIT_STEP_APPROX, "delta": None, "unavailable": {}}
    if str(side or "BUY").upper() != "BUY" or option_type not in ("CE", "PE"):
        out["unavailable"]["steps"] = "profit steps are shown for a bought option leg only"
        return out
    if not (_num(avg) and avg > 0 and _num(lot) and lot > 0):
        out["unavailable"]["steps"] = "average price or lot size unknown"
        return out
    step = tick if _num(tick) and tick > 0 else 0.05   # NSE option tick (the fallback the rule levels use, T-876)
    delta = None
    vol_ok = _num(iv_pct) is not None and cfg["model"]["iv_min_pct"] <= iv_pct <= cfg["model"]["iv_max_pct"]
    index = option_is_index(symbol)   # T-3597: ``symbol`` is the leg's underlying
    if isinstance(expiry, date) and vol_ok and _num(spot) and _num(strike) and _num(ltp) and index is not None:
        years = years_between(now, expiry, schedule, index=index)
        if years > 0:
            delta = bs_delta(spot, strike, years, iv_pct / 100.0, cfg["model"]["risk_free_rate"], option_type)
    if delta is None or abs(delta) < 0.01:
        out["unavailable"]["underlying"] = "IV, spot, strike, LTP or expiry unavailable (or delta ~0): no underlying level"
        delta = None
    out["delta"] = _round(delta, 3)

    def underlying_at(premium: float) -> float | None:
        return None if delta is None else round(spot + (premium - ltp) / delta, 1)

    def net_at(premium: float) -> float | None:
        charge = round_trip_costs(avg, premium, lot, costs, exchange, symbol)
        return None if charge is None else round((premium - avg) * lot - charge, 2)

    for n, target in enumerate([t for t in (targets or []) if _num(t)][:3]):
        out["steps"].append({"label": f"T{n + 1}", "kind": "TARGET", "premium": round(target, 2),
                             "net_per_lot": net_at(target), "underlying_approx": underlying_at(target)})
    for rupees in (cfg.get("plan") or {}).get("profit_steps_rupees_per_lot") or []:
        if not _num(rupees) or rupees <= 0:
            continue
        exact = premium_for_net(avg, lot, float(rupees), costs, symbol=symbol, exchange=exchange)
        if exact is None:
            out["unavailable"]["costs"] = "costs table unreadable: rupee steps not computed"
            continue
        premium = round(math.ceil(round(exact / step, 6)) * step, 2)   # the first tradable premium at or above it
        out["steps"].append({"label": f"+₹{rupees:,.0f} / lot", "kind": "RUPEES", "rupees_per_lot": rupees,
                             "premium": premium, "net_per_lot": net_at(premium),
                             "underlying_approx": underlying_at(premium)})
    return out
