"""Intraday stock-option ideas: daily bias, opening-range break, contract choice and premium levels."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import market_schedule
from market_contracts.kite_names import kite_display_name, option_exchange
from orchestrator.ideas.equity import DailyContext
from orchestrator.ideas.rvol import SlotProfile, describe, relative_volume, slot_of
from orchestrator.ideas.series import IST, Bar, session_vwap



def _norm_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs_price(spot: float, strike: float, years: float, vol: float, rate: float, side: str) -> float:
    if years <= 0 or vol <= 0:
        return max(spot - strike, 0.0) if side == "CE" else max(strike - spot, 0.0)
    root = vol * math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate + vol * vol / 2) * years) / root
    d2 = d1 - root
    discount = strike * math.exp(-rate * years)
    if side == "CE":
        return spot * _norm_cdf(d1) - discount * _norm_cdf(d2)
    return discount * _norm_cdf(-d2) - spot * _norm_cdf(-d1)


def bs_delta(spot: float, strike: float, years: float, vol: float, rate: float, side: str) -> float:
    d1 = (math.log(spot / strike) + (rate + vol * vol / 2) * years) / (vol * math.sqrt(years))
    return _norm_cdf(d1) if side == "CE" else _norm_cdf(d1) - 1


def implied_vol(price: float, spot: float, strike: float, years: float, rate: float, side: str) -> float | None:
    low, high = 0.01, 3.0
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


OPTION_TICK_FALLBACK = 0.05   # = staged.OPTION_TICK (NSE source there); used only when a contract carries no tick_size


def round_premium(value: float, *, round_down: bool = False, tick: float | None = None) -> float:
    """T-875: a premium on the exchange tick (Rs 0.05, see staged.OPTION_TICK for the NSE source); a stop rounds down so it
    is never tightened (was a 0.05 / 0.5 / 1 'published premium' ladder). T-876: ``tick`` = the contract's own Kite
    tick_size when known; 0.05 is the fallback."""
    step = tick if tick and tick > 0 else OPTION_TICK_FALLBACK
    return round(math.floor(value / step + (1e-9 if round_down else 0.5)) * step, 2)


def option_bias(prev: DailyContext) -> str | None:
    if prev.macd_hist is None or prev.ema9 is None:
        return None      # T-369: MACD/EMA9 not warmed up yet: no bias
    if prev.macd_hist < 0 and prev.close < prev.ema9:
        return "PE"
    if prev.macd_hist > 0 and prev.close > prev.ema9:
        return "CE"
    return None


@dataclass(frozen=True)
class IntradaySignal:
    symbol: str
    side: str
    bar: Bar
    spot: float
    invalidation: float
    opening_high: float
    opening_low: float
    prev_high: float
    prev_low: float
    vwap: float
    volume_ratio: float
    reasons: tuple[str, ...]

    @property
    def confirmed_at(self) -> datetime:
        return self.bar.ts + timedelta(minutes=5)


def find_intraday_signal(prev: DailyContext, bars: list[Bar], params: dict,
                         last_entry: time | None = None, profile: SlotProfile | None = None) -> IntradaySignal | None:
    """First closed 5m bar breaking the opening range and prior-day level beyond VWAP on a volume surge.

    T-876: the surge is TIME-OF-DAY relative volume (the bar's volume / the same 5-minute slot's average over earlier
    sessions, ``profile`` from orchestrator.ideas.rvol), as the signal engine scanner defines it; it was the bar / the
    mean of the session's earlier bars. No profile, or no history for the bar's slot, is "not available": that bar
    cannot qualify (fails closed), never a fallback to the session mean."""
    side = option_bias(prev)
    if side is None or not bars:
        return None
    opts = params["options"]
    session = bars[0].session
    if last_entry is None:   # T-873: from config (a labelled house value or a schedule anchor), not a code literal
        # T-905 / D-19: no 14:30 fallback (an old owner value); a missing key is no signal (fail closed)
        spec = opts.get("last_signal_ist")
        last_entry = market_schedule.resolve_time(spec, session) if spec else None
        if last_entry is None:
            return None
    open_at = market_schedule.session_open_at(session)        # T-492: open from the session schedule
    if open_at is None:
        return None                                            # no schedule row: no signal (fail closed)
    range_end = open_at + timedelta(minutes=opts["opening_range_minutes"])
    opening = [b for b in bars if b.ts < range_end]
    if not opening:
        return None
    or_high, or_low = max(b.high for b in opening), min(b.low for b in opening)
    vwaps = session_vwap(bars)
    for index, bar in enumerate(bars):
        local = bar.ts.astimezone(IST)
        if bar.ts < range_end or local.time() > last_entry or vwaps[index] is None:
            continue
        slot = slot_of(bar.ts, 5)
        ratio, _unavailable = relative_volume(bar.volume, slot, profile)
        if ratio is None:
            continue   # unknown relative volume never passes the volume condition (fail closed)
        vwap = vwaps[index]
        if ratio < opts["min_bar_volume_ratio"]:
            continue
        surge = f"5m volume {ratio:.1f}x {describe(profile, slot)}"
        if side == "PE" and bar.close < or_low and bar.close < prev.low and bar.close < vwap:
            invalidation = max(prev.low, vwap, or_low)
            reasons = (f"broke below opening-range low {or_low:,.2f} and prior-day low {prev.low:,.2f}",
                       f"below session VWAP {vwap:,.2f}", surge,
                       f"daily momentum negative (MACD histogram {prev.macd_hist:,.2f}, close below EMA9)")
        elif side == "CE" and bar.close > or_high and bar.close > prev.high and bar.close > vwap:
            invalidation = min(prev.high, vwap, or_high)
            reasons = (f"broke above opening-range high {or_high:,.2f} and prior-day high {prev.high:,.2f}",
                       f"above session VWAP {vwap:,.2f}", surge,
                       f"daily momentum positive (MACD histogram {prev.macd_hist:,.2f}, close above EMA9)")
        else:
            continue
        return IntradaySignal(prev.symbol, side, bar, bar.close, round(invalidation, 2), or_high, or_low,
                              prev.high, prev.low, round(vwap, 2), round(ratio, 1), reasons)
    return None


@dataclass(frozen=True)
class Contract:
    tradingsymbol: str
    instrument_token: int
    underlying: str
    expiry: date
    strike: float
    option_type: str
    lot_size: int
    tick_size: float | None = None   # T-876: Kite instrument master tick_size (None = unknown: 0.05 fallback)
    exchange: str | None = None      # T-1256: Kite instrument master exchange (NFO / BFO); None = not carried

    @property
    def kite_exchange(self) -> str:
        """The instrument master's exchange when carried, else the underlying's F&O exchange (SENSEX/BANKEX: BFO)."""
        return str(self.exchange).upper() if self.exchange else option_exchange(self.underlying)

    @property
    def label(self) -> str:
        """Zerodha Kite display name (e.g. 'NIFTY 6th w OCT 22400 CE'); weekly/monthly from the tradingsymbol."""
        return kite_display_name(self.underlying, self.expiry, self.strike, self.option_type, self.tradingsymbol)


# T-1592 / T-1610: the E-4 window of a physically settled stock option. NSE Clearing circular 009/2020
# (NCL/CMPT/43262, 17 Jan 2020, https://nsearchives.nseindia.com/content/circulars/CMPT43262.pdf, retrieved
# 29 Oct 2026) levies delivery margins from Expiry-4 EOD (10 %, rising to 70 % at E-1) on potential ITM long options;
# Zerodha physical-settlement policy (retrieved 29 Oct 2026,
# https://support.zerodha.com/category/trading-and-markets/margin-leverage-and-product-and-order-types/articles/policy-on-physical-settlement)
# charges it at the start of each day from E-4 on an ITM long (25 % of contract value on E-1) and blocks fresh OTM buys on
# E-1 and expiry day.
EXPIRY_WEEK_SESSIONS = 4


def expiry_week_notice(sessions_left: int) -> str:
    return (f"Expiry week: {sessions_left} trading sessions to expiry (E-{sessions_left}). Exit the same day: an "
            "in-the-money position carried overnight needs physical-delivery margin from the next morning (25 % of "
            "the contract value from E-1 at Zerodha), and fresh out-of-the-money buys are blocked on E-1 and expiry "
            "day. Premium moves and time decay are faster this close to expiry.")


def sessions_to_expiry(session: date, expiry: date) -> int:
    """NSE trading sessions from ``session`` to ``expiry`` (entry day not counted, expiry day counted, exchange holidays
    excluded): market_schedule.trading_sessions_to_expiry on the configured calendar."""
    return market_schedule.trading_sessions_to_expiry(session, expiry, holidays=market_schedule.load().holidays)


def session_eligible(contracts: list[Contract], side: str, session: date, minimum: int) -> list[Contract]:
    """The ONE expiry floor of every option chooser (T-1610): staged stock and index cards (staged.expiry_eligible) and
    the intraday option family (choose_contract, which also serves the watchlist scan, the signal router and the
    backtest / replay through simulate_options). Contracts of ``side`` with at least ``minimum`` NSE trading sessions
    to expiry (``sessions_to_expiry``)."""
    left = {expiry: sessions_to_expiry(session, expiry)
            for expiry in {c.expiry for c in contracts if c.option_type == side and c.expiry >= session}}
    return [c for c in contracts if c.option_type == side and left.get(c.expiry, -1) >= minimum]


def same_day_exit_due(session: date, expiry: date) -> bool:
    """T-1610: an intraday-family idea open on ``session`` exits at that session's F&O close instead of being carried:
    True inside the expiry week, the E-4 window (``EXPIRY_WEEK_SESSIONS``, the same window as the staged cards'
    expiry-week line), where a carried ITM position pays delivery margin and the margin climbs to 25 % of the contract
    value on E-1. An E-5 idea may still be carried one night and exits at the E-4 close (the E-4 charge is 10 % of
    VaR+ELM: small, T-1592 section 5). Replaces options.exit_days_before_expiry (7 calendar days), which closed a
    current-month idea opened inside the window at the latest bar, i.e. at once in a live pass. The 19 Oct 2026 replay
    (E-5 exit tried first) lowered 10 E-5 ideas' paper net from Rs +2,631 to Rs -5,885 (docs/reviews/2026-10/
    t1592-expiry-week-contract.md section 9), so the window stays E-4."""
    return sessions_to_expiry(session, expiry) <= EXPIRY_WEEK_SESSIONS


def choose_contract(contracts: list[Contract], spot: float, side: str, session: date, params: dict) -> Contract | None:
    """Nearest expiry with at least ``options.min_sessions_to_expiry`` NSE trading sessions left (T-1610: was
    ``min_days_to_expiry`` 7 calendar days, which skipped the current month for the whole roll week); first
    out-of-the-money strike on the idea's side. A missing key fails (no code default)."""
    eligible = session_eligible(contracts, side, session, int(params["options"]["min_sessions_to_expiry"]))
    if not eligible:
        return None
    expiry = min(c.expiry for c in eligible)
    chain = [c for c in eligible if c.expiry == expiry]
    if side == "PE":
        below = [c for c in chain if c.strike < spot]
        return max(below, key=lambda c: c.strike) if below else None
    above = [c for c in chain if c.strike > spot]
    return min(above, key=lambda c: c.strike) if above else None


@dataclass(frozen=True)
class OptionLevels:
    entry: float
    stop: float
    targets: tuple[float, ...]
    implied_vol: float
    delta: float
    potential_return_pct: float


def r_targets(entry: float, stop: float, tick: float | None, opts: dict) -> tuple[float, ...]:
    """Targets of the intraday option rule: ``options.targets_r`` multiples of the premium risk (entry - stop)."""
    return tuple(round_premium(entry + k * (entry - stop), tick=tick) for k in opts["targets_r"])


def premium_floor_levels(entry: float, contract: Contract, params: dict,
                         nearer: float | None = None) -> tuple[float, tuple[float, ...]] | None:
    """T-2003: same-day premium levels of the intraday option rule (``options`` block): the stop never further than the
    rule's premium floor ``options.min_risk_pct`` below entry (a ``nearer`` stop below entry, e.g. the staged one, is
    kept), targets ``options.targets_r`` x R. The levels ``premium_levels`` gives when the underlying invalidation is
    nearer than that floor; used for a contract inside the staged expiry floor, where the staged 2-session ATR move
    priced one session before expiry put the stop 42 % below entry. None when the stop is not below entry."""
    opts = params["options"]
    stop = round_premium(entry * (1 - opts["min_risk_pct"] / 100), round_down=True, tick=contract.tick_size)
    if nearer is not None and stop < nearer < entry:
        stop = nearer
    if stop <= 0 or stop >= entry:
        return None
    return stop, r_targets(entry, stop, contract.tick_size, opts)


def premium_levels(entry: float, spot: float, invalidation: float, contract: Contract, at: datetime,
                   params: dict) -> OptionLevels | None:
    """Map the underlying invalidation to a premium stop with the entry's implied volatility; targets are R multiples."""
    opts = params["options"]
    expiry_close = market_schedule.option_expiry_at(contract.expiry)     # T-360: schedule (15:30, XD-007)
    years = (expiry_close - at).total_seconds() / (365 * 86400)
    rate = opts["risk_free_rate"]
    vol = implied_vol(entry, spot, contract.strike, years, rate, contract.option_type)
    if vol is None:
        return None
    mapped = bs_price(invalidation, contract.strike, years, vol, rate, contract.option_type)
    tick = contract.tick_size   # T-876: the contract's own tick; round_premium falls back to 0.05 when unknown
    stop = round_premium(min(mapped, entry * (1 - opts["min_risk_pct"] / 100)), round_down=True, tick=tick)
    if stop <= 0 or stop >= entry:
        return None
    targets = r_targets(entry, stop, tick, opts)
    return OptionLevels(round(entry, 2), stop, targets, round(vol, 4),
                        round(bs_delta(spot, contract.strike, years, vol, rate, contract.option_type), 3),
                        round((targets[-1] - entry) / entry * 100, 1))
