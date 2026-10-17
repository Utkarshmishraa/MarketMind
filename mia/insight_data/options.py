"""Option-chain rows and OI analytics computed only from Kite data (T-143).

Pure functions: no I/O, no clock unless passed in. A value that cannot be computed from the inputs is None —
never a placeholder — so consumers (Orchestrator's option_metrics, the Insight UI) see missing evidence as missing.
Formulas are ours and documented here; they are compared against the old remote Insight in
evidence/insight-reference (T-143), not copied from it.
"""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone

import market_rates
import market_schedule

IST = timezone(timedelta(hours=5, minutes=30))
# T-875 (industry-standard audit 16 Oct 2026): the one dated rate in config/market_rates.yaml (RBI 91-day T-bill), the same
# rate the Orchestrator's implied volatility uses (T-409 single source); was a hard-coded 0.065. Annual, IV only.
RISK_FREE_RATE = market_rates.risk_free_rate()
# T-898 (audit M31): what the IV here is. Black-Scholes on SPOT with no dividend yield at the dated rate above; NSE's own
# option chain computes its IV with a different rate (it states 10 %, "for reference only"), so the two will differ.
IV_BASIS = {"label": "model IV (spot, no dividend)", "model": "BLACK_SCHOLES_SPOT_NO_DIVIDEND", "risk_free_rate": RISK_FREE_RATE,
            "rate_source": "config/market_rates.yaml (RBI 91-day T-bill)",
            "note": "Solved here from the option's last price; NSE's option-chain IV uses a different rate and will differ."}


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def best(depth_side):
    """Best price from a Kite depth side, None when the side is empty or zero-priced."""
    for level in depth_side or []:
        price = _num(level.get("price"))
        if price and price > 0 and (level.get("quantity") or 0) > 0:
            return float(price)
    return None


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_price(spot: float, strike: float, years: float, vol: float, call: bool, rate: float = RISK_FREE_RATE) -> float:
    d1 = (math.log(spot / strike) + (rate + vol * vol / 2) * years) / (vol * math.sqrt(years))
    d2 = d1 - vol * math.sqrt(years)
    if call:
        return spot * _norm_cdf(d1) - strike * math.exp(-rate * years) * _norm_cdf(d2)
    return strike * math.exp(-rate * years) * _norm_cdf(-d2) - spot * _norm_cdf(-d1)


def implied_volatility(price, spot, strike, years, call: bool):
    """Black-Scholes IV in percent (bisection), or None when the price is outside the no-arbitrage band."""
    if not all(_num(v) and v > 0 for v in (price, spot, strike, years)):
        return None
    intrinsic = max(0.0, spot - strike * math.exp(-RISK_FREE_RATE * years)) if call else \
        max(0.0, strike * math.exp(-RISK_FREE_RATE * years) - spot)
    if price <= intrinsic or price >= (spot if call else strike):
        return None
    lo, hi = 0.005, 5.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if bs_price(spot, strike, years, mid, call) > price:
            hi = mid
        else:
            lo = mid
    return round(mid * 100, 2)


def years_to_expiry(expiry: date, now: datetime) -> float:
    # T-360: the settlement instant from the session schedule (15:30 in both eras: the index close is set by the
    # closing auction, options trade on at intrinsic to 15:40; XD-007). No schedule row -> 15:30 (unchanged value).
    instant = market_schedule.load().index_option_expiry_instant(expiry) or time(15, 30)
    close = datetime.combine(expiry, instant, tzinfo=IST)
    return max((close - now).total_seconds(), 60.0) / (365.0 * 24 * 3600)


def buildup(price_change, oi_change, price_pct=None, oi_pct=None, min_price_pct=0.0, min_oi_pct=0.0):
    """Standard price-versus-OI-change quadrants (T-372; NSE-style futures/options build-up classification):

        price up   & OI up   = LONG_BUILDUP     price down & OI up   = SHORT_BUILDUP
        price down & OI down = LONG_UNWINDING   price up   & OI down = SHORT_COVERING

    These names are LABELS OF A QUADRANT, not observed facts about who traded: "short build-up" is CONSISTENT WITH
    writing/shorting, it does not prove it. Materiality: when `min_price_pct` / `min_oi_pct` are above 0, a window
    change smaller than that percentage (needs `price_pct` / `oi_pct`) gives no class. The default 0 is the plain
    sign rule: no primary source publishes a materiality threshold, so none is assumed (config buildup_materiality).
    """
    if price_change is None or oi_change is None or price_change == 0 or oi_change == 0:
        return None
    if min_price_pct and (price_pct is None or abs(price_pct) < min_price_pct):
        return None
    if min_oi_pct and (oi_pct is None or abs(oi_pct) < min_oi_pct):
        return None
    if oi_change > 0:
        return "LONG_BUILDUP" if price_change > 0 else "SHORT_BUILDUP"
    return "SHORT_COVERING" if price_change > 0 else "LONG_UNWINDING"


def option_side(quote: dict | None, *, strike: float, expiry: date, spot, now: datetime | None, call: bool, prev_oi=None) -> dict:
    """One CE or PE entry in the Insight option-chain shape, built from one Kite quote."""
    q = quote or {}
    ltp = _num(q.get("last_price"))
    prev_close = _num((q.get("ohlc") or {}).get("close"))
    change = round(ltp - prev_close, 2) if ltp is not None and prev_close else None
    oi = _num(q.get("oi"))
    oi_change = int(oi - prev_oi) if oi is not None and _num(prev_oi) is not None else None
    bid, ask = best((q.get("depth") or {}).get("buy")), best((q.get("depth") or {}).get("sell"))
    iv = implied_volatility(ltp, spot, strike, years_to_expiry(expiry, now), call) if ltp and spot and now is not None else None
    return {
        "strikePrice": strike, "expiryDate": expiry.isoformat(),
        "lastPrice": ltp, "change": change,
        "pChange": round(change / prev_close * 100, 2) if change is not None else None,
        "openInterest": int(oi) if oi is not None else None, "changeinOpenInterest": oi_change,
        "totalTradedVolume": _num(q.get("volume")),
        "impliedVolatility": iv, "bidprice": bid, "askPrice": ask,
        "open": _num((q.get("ohlc") or {}).get("open")),
        "buildup": buildup(change, oi_change),
        "tradingsymbol": q.get("_tradingsymbol"),
        "instrument_token": q.get("_instrument_token") or q.get("instrument_token"),
        "iv_source": "MODELLED_FROM_QUOTE" if iv is not None else None,
        "timestamp": _ist_stamp(q.get("timestamp") or q.get("last_trade_time")),
        # T-976: the contract's own last trade (Kite quote last_trade_time), so a card can say how long ago anything
        # traded (16 Oct: IEX 107 PE showed an 11-minute-old LTP as if it were the price). None when Kite sends none.
        "lastTradeTime": _ist_stamp(q.get("last_trade_time")) or None,
    }


def _ist_stamp(value):
    """F12: Kite's exchange stamps are naive IST strings; return them with the +05:30 offset so no consumer
    parses them as UTC. Unparseable or empty values stay as they were (never invented)."""
    if not value:
        return value
    if isinstance(value, datetime):
        stamp = value
    else:
        try:
            stamp = datetime.fromisoformat(str(value).strip())
        except ValueError:
            return value
    return (stamp if stamp.tzinfo else stamp.replace(tzinfo=IST)).isoformat()


def max_pain(rows: list[dict]):
    """Strike at which option writers' total payout at expiry is smallest (needs OI on both sides)."""
    usable = [(r["strikePrice"], r["CE"]["openInterest"], r["PE"]["openInterest"]) for r in rows
              if r["CE"]["openInterest"] is not None and r["PE"]["openInterest"] is not None]
    if not usable:
        return None
    def pain(k):
        return sum(ce * max(0.0, k - s) + pe * max(0.0, s - k) for s, ce, pe in usable)
    return min((s for s, _, _ in usable), key=pain)


def _sum(rows, side, field):
    vals = [r[side][field] for r in rows if r[side][field] is not None]
    return sum(vals) if vals else None


# T-372 (D-005/D-006/D-012): definitions and caveats that travel with the numbers.
MAX_PAIN_DEFINITION = ("Strike at which the summed intrinsic value of all options (CE and PE open interest x payoff) at expiry "
                       "is smallest, over the recorded strike window.")
MAX_PAIN_CAVEAT = ("Descriptive only: no evidence it attracts price (pinning is documented for single stocks on expiry day, "
                   "not as an index target).")
WALLS_DEFINITION = "Strike with the largest put OI (support label) / call OI (resistance label) in the recorded window."
WALLS_CAVEAT = ("There is no evidence that largest OI by strike is support or resistance: holder side is not observable from "
                "OI, and the wall's identity flips when its margin to the runner-up is small.")
DEFAULT_WALL_WEAK_MARGIN_PCT = 15.0


def wall_summary(pe_pairs, ce_pairs, weak_margin_pct: float = DEFAULT_WALL_WEAK_MARGIN_PCT) -> dict:
    """OI walls from [(oi, strike)] per side: top strike, runner-up, margin = (top - runner-up) / top x 100 and WEAK when the
    margin is under `weak_margin_pct` (ties and near-ties flip the wall). Zero or missing OI is no wall."""
    out: dict = {}
    for label, pairs in (("support", pe_pairs), ("resistance", ce_pairs)):
        ranked = sorted(((oi, k) for oi, k in pairs if oi), key=lambda t: (-t[0], t[1]))
        top = ranked[0] if ranked else None
        nxt = ranked[1] if len(ranked) > 1 else None
        margin = round((top[0] - nxt[0]) / top[0] * 100, 1) if top and nxt else None
        out[f"{label}_strike"], out[f"{label}_oi"] = (top[1], top[0]) if top else (None, None)
        out[f"{label}_runner_up_strike"], out[f"{label}_runner_up_oi"] = (nxt[1], nxt[0]) if nxt else (None, None)
        out[f"{label}_margin_pct"] = margin
        out[f"{label}_strength"] = None if not top else "SINGLE_STRIKE" if nxt is None else \
            "WEAK" if margin < weak_margin_pct else "CLEAR"
        out[f"{label}_top3"] = [[k, oi] for oi, k in ranked[:3]]
    out.update(wall_range_pts=(out["resistance_strike"] - out["support_strike"])
               if out["support_strike"] is not None and out["resistance_strike"] is not None else None,
               weak_margin_pct=weak_margin_pct, definition=WALLS_DEFINITION, caveat=WALLS_CAVEAT)
    return out


def _window_pcr(rows: list[dict], atm, step, half_width) -> dict:
    keep = [r for r in rows if half_width is None or abs(r["strikePrice"] - atm) <= half_width * step + 1e-9]
    ce, pe = _sum(keep, "CE", "openInterest"), _sum(keep, "PE", "openInterest")
    cv = _sum([{"CE": {"v": r["CE"].get("totalTradedVolume")}} for r in keep], "CE", "v")
    pv = _sum([{"PE": {"v": r["PE"].get("totalTradedVolume")}} for r in keep], "PE", "v")
    return {"oi": round(pe / ce, 3) if ce and pe is not None else None,
            "volume": round(pv / cv, 3) if cv and pv is not None else None, "strikes": len(keep),
            "window": "ALL_RECORDED strikes (the quoted window)" if half_width is None else f"ATM+-{half_width} strikes"}


def analytics(rows: list[dict], spot, atm: float, step: float, weak_margin_pct: float = DEFAULT_WALL_WEAK_MARGIN_PCT) -> dict:
    """Totals, PCR per named window (ATM±2/5/10 and all quoted strikes), max pain, OI walls with their margin, writer
    pressure and ATM straddle."""
    ce_oi, pe_oi = _sum(rows, "CE", "openInterest"), _sum(rows, "PE", "openInterest")
    windows = {f"ATM+-{n}": _window_pcr(rows, atm, step, n) for n in (2, 5, 10)}
    windows["ALL_RECORDED"] = _window_pcr(rows, atm, step, None)
    with_oi = [r for r in rows if r["CE"]["openInterest"] is not None and r["PE"]["openInterest"] is not None]
    wl = wall_summary([(r["PE"]["openInterest"], r["strikePrice"]) for r in with_oi],
                      [(r["CE"]["openInterest"], r["strikePrice"]) for r in with_oi], weak_margin_pct)
    support = next((r for r in with_oi if r["strikePrice"] == wl["support_strike"]), None)
    resistance = next((r for r in with_oi if r["strikePrice"] == wl["resistance_strike"]), None)
    atm_row = next((r for r in rows if r["strikePrice"] == atm), None)
    straddle = None
    if atm_row and atm_row["CE"]["lastPrice"] is not None and atm_row["PE"]["lastPrice"] is not None:
        combined = round(atm_row["CE"]["lastPrice"] + atm_row["PE"]["lastPrice"], 2)
        opened = (round(atm_row["CE"]["open"] + atm_row["PE"]["open"], 2)
                  if atm_row["CE"]["open"] and atm_row["PE"]["open"] else None)
        decay = round(opened - combined, 2) if opened else None
        decay_pct = round(decay / opened * 100, 2) if decay is not None else None
        straddle = {"atm_strike": atm, "combined_premium": combined, "estimated_open": opened,
                    "decay_pts": decay, "decay_pct": decay_pct, "straddle_vwap": None,
                    "status": None if decay_pct is None else
                    "FAST_DECAY" if decay_pct >= 5 else "EXPANDING" if decay_pct <= -5 else "STABLE"}
    total = (ce_oi or 0) + (pe_oi or 0)
    pressure = None
    if ce_oi is not None and pe_oi is not None and total:
        call_pct, put_pct = round(ce_oi / total * 100, 1), round(pe_oi / total * 100, 1)
        pressure = {"call_writer_pressure_pct": call_pct, "put_writer_pressure_pct": put_pct,
                    "dominant_side": "BALANCED" if abs(call_pct - put_pct) < 10 else
                    "CALL_WRITERS" if call_pct > put_pct else "PUT_WRITERS"}
    mp = max_pain(rows)
    comparison = []
    for r in rows:
        ce, pe = r["CE"]["openInterest"], r["PE"]["openInterest"]
        diff = pe - ce if ce is not None and pe is not None else None
        comparison.append({
            "strike": r["strikePrice"], "ce_oi": ce, "pe_oi": pe,
            "ce_oi_chg": r["CE"]["changeinOpenInterest"], "pe_oi_chg": r["PE"]["changeinOpenInterest"],
            "ce_ltp": r["CE"]["lastPrice"], "pe_ltp": r["PE"]["lastPrice"],
            "is_atm": r["strikePrice"] == atm, "is_max_pain": r["strikePrice"] == mp,
            "is_support": bool(support and r is support), "is_resistance": bool(resistance and r is resistance),
            "net_bias": None if diff is None else "BULLISH" if pe > ce * 1.2 else "BEARISH" if ce > pe * 1.2 else "NEUTRAL",
            "oi_difference": diff})
    return {
        "total_ce_oi": ce_oi, "total_pe_oi": pe_oi,
        "pcr": windows["ALL_RECORDED"]["oi"],
        "pcr_window": "ALL_RECORDED (the quoted ATM+-20 window, not every listed strike)",
        "pcr_atm_5": windows["ATM+-5"]["oi"], "pcr_windows": windows,
        "max_pain": mp, "max_pain_definition": MAX_PAIN_DEFINITION, "max_pain_caveat": MAX_PAIN_CAVEAT,
        "walls": {**wl, "migration_velocity_pts_hr": None,  # needs recorded intraday snapshots (phase B)
                  "status": None},
        "pressure": pressure, "straddle": straddle, "strike_comparison": comparison,
    }


# T-964 (audit T-912 row 11): the ONE at-the-money strike rule; every MarketMind caller uses atm_strike or
# atm_from_strikes. "ATM" is the strike closest to the underlying price (SEBI/exchange usage: "option series having
# strike price closest to the [reference price]"). Neither NSE's F&O strike-scheme circulars (checked 17 Oct 2026:
# NSE/CD/58052 22 Aug 2023, https://archives.nseindia.com/content/circulars/CD58052.pdf, and the consolidated F&O
# circular it modifies) nor SEBI name a single ATM when the price sits exactly midway between two strikes, so the tie
# rule is OUR documented convention: ROUND HALF UP -- a tie goes to the HIGHER strike (spot 24575, step 50 -> 24600;
# spot 24525 -> 24550). It replaces Python round()'s half-to-even, which sent ties up or down depending on parity
# (24575 -> 24600 but 24525 -> 24500), and the nearest-by-min copies whose tie depended on list order.
ATM_TIE_RULE = "ROUND_HALF_UP (equidistant spot -> higher strike); MarketMind convention, no NSE/SEBI tie rule published"


def atm_strike(spot: float, step: float) -> float:
    """Strike grid point closest to ``spot`` on a ``step`` grid; an exact midpoint goes to the higher strike."""
    from decimal import ROUND_HALF_UP, Decimal

    units = (Decimal(repr(float(spot))) / Decimal(repr(float(step)))).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return float(units * Decimal(repr(float(step))))


def atm_from_strikes(spot: float, strikes) -> float | None:
    """Listed strike closest to ``spot`` with the same tie rule as atm_strike (equidistant -> the higher strike).

    For callers that hold the listed strikes rather than a step (a recorded chain, a partial window). None when
    there are no finite strikes or no finite spot."""
    s = _num(spot)
    listed = [float(k) for k in (strikes or []) if _num(k) is not None]
    if s is None or not listed:
        return None
    return min(listed, key=lambda k: (round(abs(k - s), 9), -k))
