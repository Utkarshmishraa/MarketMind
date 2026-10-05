"""Option-chain rows and OI analytics computed only from Kite data (T-143).

Pure functions: no I/O, no clock unless passed in. A value that cannot be computed from the inputs is None —
never a placeholder — so consumers (Orchestrator's option_metrics, the Insight UI) see missing evidence as missing.
Formulas are ours and documented here; they are compared against the old remote Insight in
evidence/insight-reference (T-143), not copied from it.
"""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
RISK_FREE_RATE = 0.065  # annual, used only for implied volatility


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
    close = datetime.combine(expiry, time(15, 30), tzinfo=IST)
    return max((close - now).total_seconds(), 60.0) / (365.0 * 24 * 3600)


def buildup(price_change, oi_change):
    """Standard futures/options buildup classification from price change and OI change."""
    if price_change is None or oi_change is None or price_change == 0 or oi_change == 0:
        return None
    if oi_change > 0:
        return "LONG_BUILDUP" if price_change > 0 else "SHORT_BUILDUP"
    return "SHORT_COVERING" if price_change > 0 else "LONG_UNWINDING"


def option_side(quote: dict | None, *, strike: float, expiry: date, spot, now: datetime, call: bool, prev_oi=None) -> dict:
    """One CE or PE entry in the Insight option-chain shape, built from one Kite quote."""
    q = quote or {}
    ltp = _num(q.get("last_price"))
    prev_close = _num((q.get("ohlc") or {}).get("close"))
    change = round(ltp - prev_close, 2) if ltp is not None and prev_close else None
    oi = _num(q.get("oi"))
    oi_change = int(oi - prev_oi) if oi is not None and _num(prev_oi) is not None else None
    bid, ask = best((q.get("depth") or {}).get("buy")), best((q.get("depth") or {}).get("sell"))
    iv = implied_volatility(ltp, spot, strike, years_to_expiry(expiry, now), call) if ltp and spot else None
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
        "timestamp": _ist_stamp(q.get("timestamp") or q.get("last_trade_time")),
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


def analytics(rows: list[dict], spot, atm: float, step: float) -> dict:
    """Totals, PCR (all strikes and ATM±5), max pain, OI walls, writer pressure and ATM straddle."""
    ce_oi, pe_oi = _sum(rows, "CE", "openInterest"), _sum(rows, "PE", "openInterest")
    near = [r for r in rows if abs(r["strikePrice"] - atm) <= 5 * step]
    n_ce, n_pe = _sum(near, "CE", "openInterest"), _sum(near, "PE", "openInterest")
    with_oi = [r for r in rows if r["CE"]["openInterest"] is not None and r["PE"]["openInterest"] is not None]
    support = max(with_oi, key=lambda r: r["PE"]["openInterest"]) if with_oi else None
    resistance = max(with_oi, key=lambda r: r["CE"]["openInterest"]) if with_oi else None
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
        "pcr": round(pe_oi / ce_oi, 3) if ce_oi and pe_oi is not None else None,
        "pcr_atm_5": round(n_pe / n_ce, 3) if n_ce and n_pe is not None else None,
        "max_pain": mp,
        "walls": {"support_strike": support["strikePrice"] if support else None,
                  "support_oi": support["PE"]["openInterest"] if support else None,
                  "resistance_strike": resistance["strikePrice"] if resistance else None,
                  "resistance_oi": resistance["CE"]["openInterest"] if resistance else None,
                  "wall_range_pts": (resistance["strikePrice"] - support["strikePrice"]) if support and resistance else None,
                  "migration_velocity_pts_hr": None,  # needs recorded intraday snapshots (phase B)
                  "status": None},
        "pressure": pressure, "straddle": straddle, "strike_comparison": comparison,
    }


def atm_strike(spot: float, step: float) -> float:
    return float(round(spot / step) * step)
