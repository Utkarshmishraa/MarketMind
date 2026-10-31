"""
Liquidity & Tradability Engine — deterministic scoring only.

Computes, from a market-data tech snapshot (output of analyze_ticker):

  liquidity_score     int  0-100   — composite liquidity quality
  tradability_class   str          — Blue Chip | Mid Cap | Small Cap | Micro Cap | Penny
  investability_class str          — Institution Grade | Retail Friendly | Tradable | Speculative | High Risk
  stars               int  1-5     — investability tier (5=best)
  exit_risk           int  0-100   — estimated difficulty of exiting (100=very hard)
  adtv_cr             float        — average daily traded value in crore INR (price × avg_vol20d / 1e7)
  penny_flags         list[str]    — specific risk factors that classify a stock as Penny/High Risk

All numbers are deterministic; no LLM calls.
"""
from __future__ import annotations

import math


# ---------------------------------------------------------------------------
# ADTV thresholds in crore INR  (1 Cr = 10 million)
# ---------------------------------------------------------------------------

_ADTV_BLUE_CHIP   = 100.0   # ≥ 100 Cr / day  → highly liquid
_ADTV_MID_CAP     =  20.0   # ≥  20 Cr / day
_ADTV_SMALL_CAP   =   5.0   # ≥   5 Cr / day
_ADTV_MICRO_CAP   =   1.0   # ≥   1 Cr / day
# < 1 Cr → Penny / High Risk territory (combined with other signals)

_ADTV_PENNY_HARD  =   0.5   # < 0.5 Cr → unconditional Penny
_PRICE_PENNY      =  50.0   # price < 50 combined with low ADTV = Penny flag


def _adtv_score(adtv_cr: float) -> int:
    """Score 0-50 from ADTV in crore INR — log-scaled."""
    if adtv_cr <= 0:
        return 0
    # log2(0.5) ≈ -1, log2(500) ≈ 8.96
    log_val = math.log2(max(adtv_cr, 0.01))
    # Map [-1 → 0 pts] to [8.96 → 50 pts]
    raw = (log_val + 1.0) / 9.96 * 50.0
    return max(0, min(50, int(round(raw))))


def _price_score(price: float) -> int:
    """Score 0-15 based on absolute price level."""
    if price >= 200:
        return 15
    if price >= 100:
        return 13
    if price >= 50:
        return 10
    if price >= 20:
        return 7
    if price >= 10:
        return 4
    if price >= 5:
        return 2
    return 0


def _volatility_score(atr_pct: float) -> int:
    """Score 0-20 based on ATR as % of price — lower volatility = higher score."""
    if atr_pct <= 0.5:
        return 20
    if atr_pct <= 1.0:
        return 18
    if atr_pct <= 2.0:
        return 15
    if atr_pct <= 3.0:
        return 11
    if atr_pct <= 5.0:
        return 6
    if atr_pct <= 10.0:
        return 2
    return 0


def _data_maturity_score(data_points: int) -> int:
    """Score 0-15 based on how many sessions of history are available."""
    if data_points >= 250:
        return 15
    if data_points >= 180:
        return 12
    if data_points >= 100:
        return 8
    if data_points >= 60:
        return 4
    return 0


def _tradability_class(adtv_cr: float, price: float) -> str:
    """Classify into 5 tiers based on ADTV and price."""
    is_penny_adtv  = adtv_cr < _ADTV_PENNY_HARD
    is_penny_price = price > 0 and price < _PRICE_PENNY and adtv_cr < 10.0
    if is_penny_adtv or is_penny_price:
        return "Penny"
    if adtv_cr < _ADTV_MICRO_CAP:
        return "Micro Cap"
    if adtv_cr < _ADTV_SMALL_CAP:
        return "Small Cap"
    if adtv_cr < _ADTV_BLUE_CHIP:
        return "Mid Cap"
    return "Blue Chip"


def _investability(score: int) -> tuple[str, int]:
    """Return (investability_class, stars) from composite score."""
    if score >= 75:
        return "Institution Grade", 5
    if score >= 55:
        return "Retail Friendly", 4
    if score >= 40:
        return "Tradable", 3
    if score >= 25:
        return "Speculative", 2
    return "High Risk", 1


def _exit_risk(adtv_cr: float, atr_pct: float) -> int:
    """Exit risk 0-100 (100 = very hard to exit)."""
    # ADTV component (0-70 pts of risk from low liquidity)
    if adtv_cr <= 0:
        adtv_component = 70
    elif adtv_cr >= 100:
        adtv_component = 0
    else:
        # log-scale: 0.01 Cr → 70, 100 Cr → 0
        log_ratio = math.log10(max(adtv_cr, 0.01)) / math.log10(100)
        adtv_component = max(0, int(round(70 * (1 - log_ratio))))

    # Volatility component (0-30 pts of risk from high ATR)
    if atr_pct >= 10:
        vol_component = 30
    elif atr_pct <= 1:
        vol_component = 0
    else:
        vol_component = int(round((atr_pct - 1) / 9.0 * 30.0))

    return min(100, adtv_component + vol_component)


def _penny_flags(price: float, adtv_cr: float, atr_pct: float, data_points: int) -> list[str]:
    flags: list[str] = []
    if adtv_cr < _ADTV_PENNY_HARD:
        flags.append(f"Very low ADTV ({adtv_cr:.2f} Cr/day)")
    if price > 0 and price < _PRICE_PENNY:
        flags.append(f"Sub-₹50 price (₹{price:.2f})")
    if atr_pct > 8:
        flags.append(f"High daily volatility ({atr_pct:.1f}% ATR)")
    if data_points < 60:
        flags.append(f"Limited price history ({data_points} sessions)")
    return flags


def compute_liquidity(tech: dict) -> dict:
    """
    Compute liquidity profile from an analyze_ticker result dict.

    Parameters
    ----------
    tech : dict
        Output of market_data_service.analyze_ticker — must include
        ``price``, ``indicators``, and ``dataPoints`` keys.

    Returns
    -------
    dict with keys:
        liquidity_score, tradability_class, investability_class,
        stars, exit_risk, adtv_cr, penny_flags
    """
    price_info  = tech.get("price") or {}
    indicators  = tech.get("indicators") or {}
    data_points = int(tech.get("dataPoints") or 0)

    price    = float(price_info.get("current") or 0)
    atr      = float(indicators.get("atr") or 0)
    avg_vol  = float(tech.get("avgVolume20d") or 0)

    atr_pct  = (atr / price * 100) if price > 0 else 0.0
    adtv_rupees = avg_vol * price
    adtv_cr  = adtv_rupees / 1e7  # 1 Cr = 1e7

    adtv_score = _adtv_score(adtv_cr)
    price_score = _price_score(price)
    volatility_score = _volatility_score(atr_pct)
    history_score = _data_maturity_score(data_points)
    score = adtv_score + price_score + volatility_score + history_score

    tclass = _tradability_class(adtv_cr, price)
    inv_class, stars = _investability(score)
    flags = _penny_flags(price, adtv_cr, atr_pct, data_points)

    return {
        "liquidity_score":     score,
        "tradability_class":   tclass,
        "investability_class": inv_class,
        "stars":               stars,
        "exit_risk":           _exit_risk(adtv_cr, atr_pct),
        "adtv_cr":             round(adtv_cr, 4),
        "avg_volume_20d":      round(avg_vol, 0),
        "atr_pct":             round(atr_pct, 2),
        "penny_flags":         flags,
        "score_components": {
            "adtv": {"value": round(adtv_cr, 4), "points": adtv_score, "maxPoints": 50},
            "price": {"value": round(price, 2), "points": price_score, "maxPoints": 15},
            "volatility": {"value": round(atr_pct, 2), "points": volatility_score, "maxPoints": 20},
            "history": {"value": data_points, "points": history_score, "maxPoints": 15},
        },
    }
