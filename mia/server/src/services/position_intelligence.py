"""
Position Intelligence engine.

Transforms raw technical analysis + the user's actual position into a
portfolio-manager-style decision, rather than a shallow "is this stock bullish?"
signal.

The engine answers, for a specific holding:
    - What should I do?  (ADD / HOLD / TRIM / EXIT / ROTATE)
    - Why?               (explainable reason bullets)
    - How confident?     (0-100)
    - What invalidates it? (exit level)
    - Where to add more?  (buy-more zone)
    - What are the targets and risk/reward?
    - Scenario probabilities (bull / base / bear)
    - Multi-dimensional health scores

It is fully deterministic and runs on already-computed indicators, so it adds no
network latency. Fundamental data is optional — checks with no data are marked
`na` and simply excluded from scoring (never faked).

Public API:
    build_position_intelligence(symbol, summary, strategies, sr_levels, peers,
                                candles, position, fundamentals=None) -> dict
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from src.core.numbers import finite_or


# ---------------------------------------------------------------------------
# Verdict scoring helpers
# ---------------------------------------------------------------------------

# Each check carries a verdict that maps to a 0..1 score.
_VERDICT_SCORE = {
    "bullish": 1.0,
    "positive": 1.0,
    "neutral": 0.5,
    "caution": 0.35,
    "bearish": 0.0,
    "negative": 0.0,
}


def _mk(check_id: str, label: str, category: str, value: Any,
        verdict: str, note: str, weight: float = 1.0) -> dict:
    return {
        "id": check_id,
        "label": label,
        "category": category,
        "value": value,
        "verdict": verdict,          # bullish | bearish | neutral | caution | na
        "note": note,
        "weight": weight,
    }


def _na(check_id: str, label: str, category: str, note: str = "Data not available") -> dict:
    return _mk(check_id, label, category, None, "na", note, weight=0.0)


def _score_bucket(checks: list[dict], categories: set[str]) -> tuple[float | None, int]:
    """Weighted 0-100 score across checks in the given categories (skips `na`)."""
    num = 0.0
    den = 0.0
    counted = 0
    for c in checks:
        if c["category"] not in categories:
            continue
        if c["verdict"] == "na":
            continue
        s = _VERDICT_SCORE.get(c["verdict"])
        if s is None:
            continue
        w = finite_or(c.get("weight"), 1.0)
        num += s * w
        den += w
        counted += 1
    if den == 0:
        return None, 0
    return round(num / den * 100, 1), counted


def _pct(a: float, b: float) -> float:
    return 0.0 if b == 0 else (a - b) / b * 100.0


def _signal_indicator_lists(checks: list[dict], limit: int = 6) -> tuple[list[dict], list[dict]]:
    supporting: list[dict] = []
    contradicting: list[dict] = []
    for check in checks:
        verdict = check.get("verdict")
        payload = {
            "id": check.get("id"),
            "label": check.get("label"),
            "category": check.get("category"),
            "value": check.get("value"),
            "note": check.get("note"),
        }
        if verdict in {"bullish", "positive"}:
            supporting.append(payload)
        elif verdict in {"bearish", "negative", "caution"}:
            contradicting.append(payload)
    return supporting[:limit], contradicting[:limit]


def _time_horizon_label(decision: str, overall: float, technical: float | None,
                        momentum: float | None, fundamental: float | None,
                        valuation: float | None) -> str:
    if decision in {"EXIT", "ROTATE"}:
        return "positional"
    if overall >= 75 and (technical or 0) >= 72 and (momentum or 0) >= 65:
        return "swing"
    if overall >= 60 and ((fundamental or 0) >= 60 or (valuation or 0) >= 60):
        return "long_term"
    if overall >= 55:
        return "swing"
    return "positional"


def _historical_similarity_proxy(
    evidence: dict,
    checks: list[dict],
    overall: float,
) -> dict:
    historical = evidence.get("historical") or {}
    hist_score = historical.get("score")
    if hist_score is not None:
        return {
            "value": round(float(hist_score), 1),
            "source": "historical_evidence",
            "method": "stored historical validation",
        }

    bullish = sum(1 for check in checks if check.get("verdict") in {"bullish", "positive"})
    bearish = sum(1 for check in checks if check.get("verdict") in {"bearish", "negative"})
    balance = bullish + bearish
    if balance == 0:
        return {"value": None, "source": "unavailable", "method": "insufficient evidence"}

    aligned = 50.0 + ((bullish - bearish) / balance) * 25.0 + ((overall - 50.0) * 0.15)
    return {
        "value": round(max(0.0, min(100.0, aligned)), 1),
        "source": "pattern_alignment_proxy",
        "method": "current evidence polarity balance",
    }


def _build_signal_profile(
    decision: str,
    overall: float,
    technical: float | None,
    momentum: float | None,
    fundamental: float | None,
    valuation: float | None,
    checks: list[dict],
    evidence: dict,
    confidence_model: dict,
) -> dict:
    supporting, contradicting = _signal_indicator_lists(checks)
    news_context = evidence.get("news") or {}
    fundamental_context = evidence.get("fundamentals") or {}
    if not fundamental_context and (fundamental is not None or valuation is not None):
        summary_bits = []
        if fundamental is not None:
            summary_bits.append(f"fundamentals {fundamental:.0f}/100")
        if valuation is not None:
            summary_bits.append(f"valuation {valuation:.0f}/100")
        fundamental_context = {
            "score": round((fundamental or valuation or 50.0), 1),
            "label": "Fundamental profile",
            "note": "; ".join(summary_bits) or "Fundamental evidence unavailable",
        }

    return {
        "signalVersion": "position-intelligence-v1",
        "timeHorizon": _time_horizon_label(decision, overall, technical, momentum, fundamental, valuation),
        "historicalSimilarity": _historical_similarity_proxy(evidence, checks, overall),
        "supportingIndicators": supporting,
        "contradictingIndicators": contradicting,
        "supportingNews": [news_context] if news_context else [],
        "supportingFundamentals": [fundamental_context] if fundamental_context else [],
        "confidenceCalibration": {
            "method": confidence_model.get("method"),
            "readinessMultiplier": confidence_model.get("readinessMultiplier"),
            "availableWeight": confidence_model.get("availableWeight"),
        },
    }


# ---------------------------------------------------------------------------
# Check builders
# ---------------------------------------------------------------------------

def _technical_checks(summary: dict, strategies: list[dict], sr_levels: list[dict],
                      last: float) -> list[dict]:
    checks: list[dict] = []

    ema9   = summary.get("ema9")
    ema21  = summary.get("ema21")
    ema50  = summary.get("ema50")
    ema200 = summary.get("ema200")
    rsi    = summary.get("currentRsi")
    macd_h = summary.get("currentMacdHist")
    st     = summary.get("supertrend")
    atr    = summary.get("atr")
    high52 = summary.get("high52w")
    low52  = summary.get("low52w")
    dd     = summary.get("drawdownFromHighPct")

    # 1. Supertrend
    if st == "bullish":
        checks.append(_mk("trend", "Trend (Supertrend)", "technical", "bullish", "bullish",
                          "Price above Supertrend line — primary trend is up", 1.6))
    elif st == "bearish":
        checks.append(_mk("trend", "Trend (Supertrend)", "technical", "bearish", "bearish",
                          "Price below Supertrend line — primary trend is down", 1.6))
    else:
        checks.append(_mk("trend", "Trend (Supertrend)", "technical", "neutral", "neutral",
                          "Trend indeterminate", 1.6))

    # 2. EMA alignment
    if all(x is not None for x in (ema9, ema21, ema50, ema200)):
        if ema9 > ema21 > ema50 > ema200:
            checks.append(_mk("ema_align", "EMA Alignment", "technical", "9>21>50>200", "bullish",
                              "Perfect bullish stack (9>21>50>200)", 1.3))
        elif ema9 < ema21 < ema50 < ema200:
            checks.append(_mk("ema_align", "EMA Alignment", "technical", "9<21<50<200", "bearish",
                              "Perfect bearish stack (9<21<50<200)", 1.3))
        else:
            checks.append(_mk("ema_align", "EMA Alignment", "technical", "mixed", "neutral",
                              "EMAs interleaved — no clean trend structure", 1.3))
    else:
        checks.append(_na("ema_align", "EMA Alignment", "technical", "Insufficient history for all EMAs"))

    # 3. Price vs EMA50
    if ema50 and last:
        d = _pct(last, ema50)
        checks.append(_mk("px_ema50", "Price vs EMA50", "technical", f"{d:+.1f}%",
                          "bullish" if last >= ema50 else "bearish",
                          f"Price {'above' if last>=ema50 else 'below'} EMA50 by {abs(d):.1f}%", 1.0))
    else:
        checks.append(_na("px_ema50", "Price vs EMA50", "technical"))

    # 4. Price vs EMA200 (long-term support)
    if ema200 and last:
        d = _pct(last, ema200)
        checks.append(_mk("px_ema200", "Price vs EMA200", "technical", f"{d:+.1f}%",
                          "bullish" if last >= ema200 else "bearish",
                          f"{'Above' if last>=ema200 else 'Below'} long-term 200-EMA by {abs(d):.1f}%", 1.2))
    else:
        checks.append(_na("px_ema200", "Price vs EMA200", "technical"))

    # 5. MACD histogram
    if macd_h is not None:
        checks.append(_mk("macd", "MACD Histogram", "momentum", f"{macd_h:+.2f}",
                          "bullish" if macd_h > 0 else "bearish",
                          f"MACD momentum {'positive' if macd_h>0 else 'negative'}", 1.0))
    else:
        checks.append(_na("macd", "MACD Histogram", "momentum"))

    # 6. RSI
    if rsi is not None:
        if rsi < 30:
            v, note = "bullish", f"RSI {rsi:.0f} — oversold, mean-reversion bounce likely"
        elif rsi > 70:
            v, note = "bearish", f"RSI {rsi:.0f} — overbought, pullback risk"
        elif rsi >= 55:
            v, note = "bullish", f"RSI {rsi:.0f} — healthy momentum"
        elif rsi <= 45:
            v, note = "caution", f"RSI {rsi:.0f} — momentum fading"
        else:
            v, note = "neutral", f"RSI {rsi:.0f} — neutral"
        checks.append(_mk("rsi", "RSI (14)", "momentum", round(rsi, 1), v, note, 1.0))
    else:
        checks.append(_na("rsi", "RSI (14)", "momentum"))

    # 7. Volatility (ATR %)
    if atr and last:
        atr_pct = atr / last * 100
        if atr_pct < 2.5:
            v, note = "bullish", f"Low volatility ({atr_pct:.1f}% ATR) — stable"
        elif atr_pct < 5:
            v, note = "neutral", f"Moderate volatility ({atr_pct:.1f}% ATR)"
        else:
            v, note = "caution", f"High volatility ({atr_pct:.1f}% ATR) — wider risk"
        checks.append(_mk("volatility", "Volatility (ATR%)", "risk", f"{atr_pct:.1f}%", v, note, 1.0))
    else:
        checks.append(_na("volatility", "Volatility (ATR%)", "risk"))

    # 8. Drawdown from 52w high
    if dd is not None:
        if dd > -8:
            v, note = "bullish", f"Near 52W high ({dd:.1f}% off) — strength"
        elif dd > -25:
            v, note = "neutral", f"{abs(dd):.1f}% below 52W high — normal pullback"
        else:
            v, note = "caution", f"{abs(dd):.1f}% below 52W high — deep drawdown"
        checks.append(_mk("drawdown", "Drawdown from 52W High", "technical", f"{dd:.1f}%", v, note, 1.0))
    else:
        checks.append(_na("drawdown", "Drawdown from 52W High", "technical"))

    # 9. Distance from 52w low (downside cushion)
    if low52 and last:
        up_from_low = _pct(last, low52)
        v = "bullish" if up_from_low > 30 else "neutral" if up_from_low > 10 else "caution"
        checks.append(_mk("dist_low", "Distance from 52W Low", "technical", f"+{up_from_low:.0f}%", v,
                          f"{up_from_low:.0f}% above 52W low", 0.7))
    else:
        checks.append(_na("dist_low", "Distance from 52W Low", "technical"))

    # 10. Observed signal counts, not probabilities. In-sample backtests do not
    # establish a calibrated edge and must not weight this reading (D-008).
    buy_w = sell_w = 0
    active = 0
    for s in strategies:
        sigs = s.get("signals") or []
        if not sigs:
            continue
        last_sig = sigs[-1]
        if last_sig.get("signal") == "BUY":
            buy_w += 1
            active += 1
        elif last_sig.get("signal") == "SELL":
            sell_w += 1
            active += 1
    if active:
        if buy_w > sell_w * 1.2:
            v, note = "bullish", f"{active} strategies lean BUY ({buy_w} vs {sell_w} signals; not a probability)"
        elif sell_w > buy_w * 1.2:
            v, note = "bearish", f"{active} strategies lean SELL ({sell_w} vs {buy_w} signals; not a probability)"
        else:
            v, note = "neutral", f"{active} strategies mixed (signal counts; not a probability)"
        checks.append(_mk("strat_consensus", "Strategy Consensus", "technical",
                          f"{buy_w}B / {sell_w}S", v, note, 1.4))
    else:
        checks.append(_na("strat_consensus", "Strategy Consensus", "technical"))

    # 11. Support proximity
    sup = _nearest_support(sr_levels, last)
    if sup:
        d = _pct(last, sup)
        v = "bullish" if 0 < d < 6 else "neutral"
        checks.append(_mk("support", "Nearest Support", "technical", f"₹{sup:.1f}", v,
                          f"Support ₹{sup:.1f} is {d:.1f}% below price", 0.9))
    else:
        checks.append(_na("support", "Nearest Support", "technical", "No pivot support detected"))

    # 12. Resistance proximity
    res = _nearest_resistance(sr_levels, last)
    if res:
        d = _pct(res, last)
        v = "caution" if 0 < d < 3 else "neutral"
        checks.append(_mk("resistance", "Nearest Resistance", "technical", f"₹{res:.1f}", v,
                          f"Resistance ₹{res:.1f} is {d:.1f}% above price", 0.7))
    else:
        checks.append(_na("resistance", "Nearest Resistance", "technical", "No pivot resistance detected"))

    return checks


def _momentum_return_checks(candles: list[dict]) -> list[dict]:
    checks: list[dict] = []
    closes = [c.get("close") for c in candles if c.get("close") is not None]
    vols = [c.get("volume", 0) for c in candles]

    # 20-day return
    if len(closes) >= 21:
        r20 = _pct(closes[-1], closes[-21])
        v = "bullish" if r20 > 3 else "bearish" if r20 < -3 else "neutral"
        checks.append(_mk("ret20", "20-Day Return", "momentum", f"{r20:+.1f}%", v,
                          f"{r20:+.1f}% over last month", 1.0))
    else:
        checks.append(_na("ret20", "20-Day Return", "momentum"))

    # 5-day return
    if len(closes) >= 6:
        r5 = _pct(closes[-1], closes[-6])
        v = "bullish" if r5 > 1.5 else "bearish" if r5 < -1.5 else "neutral"
        checks.append(_mk("ret5", "5-Day Return", "momentum", f"{r5:+.1f}%", v,
                          f"{r5:+.1f}% over last week", 0.7))
    else:
        checks.append(_na("ret5", "5-Day Return", "momentum"))

    # Volume trend (last vs 20d avg)
    if len(vols) >= 21 and vols[-1]:
        avg20 = sum(vols[-21:-1]) / 20 if sum(vols[-21:-1]) else 0
        if avg20:
            ratio = vols[-1] / avg20
            v = "bullish" if ratio > 1.3 else "caution" if ratio < 0.6 else "neutral"
            checks.append(_mk("volume", "Volume vs 20D Avg", "momentum", f"{ratio:.1f}x", v,
                              f"Latest volume {ratio:.1f}x the 20-day average", 0.8))
        else:
            checks.append(_na("volume", "Volume vs 20D Avg", "momentum"))
    else:
        checks.append(_na("volume", "Volume vs 20D Avg", "momentum"))

    return checks


def _fundamental_checks(fundamentals: dict | None, last: float) -> list[dict]:
    """Fundamental checks from yfinance .info (best-effort). All optional."""
    checks: list[dict] = []
    f = fundamentals or {}

    # PE ratio
    pe = f.get("trailingPE") or f.get("forwardPE")
    if pe:
        if pe <= 0:
            v, note = "caution", f"Negative/no earnings (PE {pe:.1f})"
        elif pe < 25:
            v, note = "bullish", f"Reasonable valuation (PE {pe:.1f})"
        elif pe < 60:
            v, note = "neutral", f"Elevated valuation (PE {pe:.1f})"
        else:
            v, note = "caution", f"Very expensive (PE {pe:.1f})"
        checks.append(_mk("pe", "PE Ratio", "valuation", round(pe, 1), v, note, 1.2))
    else:
        checks.append(_na("pe", "PE Ratio", "valuation"))

    # PEG
    peg = f.get("pegRatio") or f.get("trailingPegRatio")
    if peg:
        v = "bullish" if 0 < peg < 1.2 else "neutral" if peg < 2 else "caution"
        checks.append(_mk("peg", "PEG Ratio", "valuation", round(peg, 2), v,
                          f"PEG {peg:.2f} — growth-adjusted valuation", 1.0))
    else:
        checks.append(_na("peg", "PEG Ratio", "valuation"))

    # ROE
    roe = f.get("returnOnEquity")
    if roe is not None:
        roe_pct = roe * 100 if abs(roe) < 5 else roe
        v = "bullish" if roe_pct >= 15 else "neutral" if roe_pct >= 8 else "caution"
        checks.append(_mk("roe", "Return on Equity", "fundamental", f"{roe_pct:.1f}%", v,
                          f"ROE {roe_pct:.1f}%", 1.1))
    else:
        checks.append(_na("roe", "Return on Equity", "fundamental"))

    # Revenue growth
    rg = f.get("revenueGrowth")
    if rg is not None:
        rg_pct = rg * 100 if abs(rg) < 5 else rg
        v = "bullish" if rg_pct > 10 else "neutral" if rg_pct > 0 else "bearish"
        checks.append(_mk("rev_growth", "Revenue Growth", "fundamental", f"{rg_pct:+.1f}%", v,
                          f"Revenue growth {rg_pct:+.1f}% YoY", 1.1))
    else:
        checks.append(_na("rev_growth", "Revenue Growth", "fundamental"))

    # Earnings growth
    eg = f.get("earningsGrowth") or f.get("earningsQuarterlyGrowth")
    if eg is not None:
        eg_pct = eg * 100 if abs(eg) < 5 else eg
        v = "bullish" if eg_pct > 10 else "neutral" if eg_pct > 0 else "bearish"
        checks.append(_mk("earn_growth", "Earnings Growth", "fundamental", f"{eg_pct:+.1f}%", v,
                          f"Earnings growth {eg_pct:+.1f}%", 1.1))
    else:
        checks.append(_na("earn_growth", "Earnings Growth", "fundamental"))

    # Debt to equity
    de = f.get("debtToEquity")
    if de is not None:
        de_val = de / 100 if de > 5 else de   # yfinance reports as % sometimes
        v = "bullish" if de_val < 0.5 else "neutral" if de_val < 1.5 else "caution"
        checks.append(_mk("debt", "Debt / Equity", "fundamental", round(de_val, 2), v,
                          f"D/E {de_val:.2f}", 1.0))
    else:
        checks.append(_na("debt", "Debt / Equity", "fundamental"))

    # Profit margin (cash flow proxy)
    pm = f.get("profitMargins")
    if pm is not None:
        pm_pct = pm * 100 if abs(pm) < 5 else pm
        v = "bullish" if pm_pct > 12 else "neutral" if pm_pct > 3 else "caution"
        checks.append(_mk("margin", "Profit Margin", "fundamental", f"{pm_pct:.1f}%", v,
                          f"Net margin {pm_pct:.1f}%", 0.9))
    else:
        checks.append(_na("margin", "Profit Margin", "fundamental"))

    # Beta
    beta = f.get("beta")
    if beta:
        v = "bullish" if beta < 1.0 else "neutral" if beta < 1.5 else "caution"
        checks.append(_mk("beta", "Beta", "risk", round(beta, 2), v,
                          f"Beta {beta:.2f} — {'defensive' if beta<1 else 'market-like' if beta<1.5 else 'aggressive'}", 1.0))
    else:
        checks.append(_na("beta", "Beta", "risk"))

    # Analyst target vs price
    tgt = f.get("targetMeanPrice")
    if tgt and last:
        upside = _pct(tgt, last)
        v = "bullish" if upside > 10 else "neutral" if upside > -5 else "bearish"
        checks.append(_mk("analyst_target", "Analyst Target", "fundamental", f"₹{tgt:.0f}", v,
                          f"{upside:+.1f}% to mean analyst target", 1.0))
    else:
        checks.append(_na("analyst_target", "Analyst Target", "fundamental"))

    # Analyst rating
    rec = f.get("recommendationKey")
    if rec:
        if rec in ("buy", "strong_buy"):
            v, note = "bullish", f"Analyst consensus: {rec.replace('_',' ').title()}"
        elif rec in ("sell", "strong_sell", "underperform"):
            v, note = "bearish", f"Analyst consensus: {rec.replace('_',' ').title()}"
        else:
            v, note = "neutral", f"Analyst consensus: {rec.replace('_',' ').title()}"
        checks.append(_mk("analyst_rating", "Analyst Rating", "fundamental", rec, v, note, 0.9))
    else:
        checks.append(_na("analyst_rating", "Analyst Rating", "fundamental"))

    return checks


def _unavailable_checks() -> list[dict]:
    """Data sources not available in the local/offline pipeline.

    Listed for transparency so the user sees the full institutional checklist and
    which inputs are missing, rather than silently omitting them.
    """
    items = [
        ("delivery_pct", "Delivery %", "technical"),
        ("open_interest", "Open Interest", "technical"),
        ("fii_flow", "FII Buying", "fundamental"),
        ("dii_flow", "DII Buying", "fundamental"),
        ("promoter", "Promoter Holding", "fundamental"),
        ("insider", "Insider Buying", "fundamental"),
        ("block_deals", "Block Deals", "fundamental"),
        ("mgmt_commentary", "Management Commentary", "fundamental"),
        ("news_sentiment", "News Sentiment", "sentiment"),
        ("holding_period", "Holding Period", "position"),
        ("tax_impact", "Tax Impact", "position"),
    ]
    return [_na(cid, label, cat, "Not available in offline pipeline") for cid, label, cat in items]


def _position_checks(position: dict | None, last: float, high52: float | None,
                     summary: dict) -> list[dict]:
    checks: list[dict] = []
    if not position:
        checks.append(_na("pnl", "Current P&L", "position", "No position data"))
        checks.append(_na("concentration", "Portfolio Concentration", "position"))
        return checks

    avg = float(position.get("avgPrice", 0) or 0)
    qty = float(position.get("quantity", 0) or 0)
    ltp = last or float(position.get("ltp", 0) or 0)

    # Current P&L
    if avg > 0 and ltp:
        pnl_pct = _pct(ltp, avg)
        if pnl_pct > 20:
            v, note = "bullish", f"Sitting on +{pnl_pct:.1f}% profit"
        elif pnl_pct >= -8:
            v, note = "neutral", f"{pnl_pct:+.1f}% vs cost — small move"
        elif pnl_pct >= -25:
            v, note = "caution", f"{pnl_pct:.1f}% underwater — monitor"
        else:
            v, note = "bearish", f"{pnl_pct:.1f}% deep loss — capital impaired"
        checks.append(_mk("pnl", "Current P&L", "position", f"{pnl_pct:+.1f}%", v, note, 1.3))
    else:
        checks.append(_na("pnl", "Current P&L", "position"))

    # Portfolio concentration
    weight = position.get("_portfolioWeightPct")
    if weight is not None:
        if weight > 35:
            v, note = "caution", f"{weight:.0f}% of portfolio — over-concentrated"
        elif weight > 20:
            v, note = "neutral", f"{weight:.0f}% of portfolio — sizeable"
        else:
            v, note = "bullish", f"{weight:.0f}% of portfolio — well-sized"
        checks.append(_mk("concentration", "Portfolio Concentration", "position",
                          f"{weight:.0f}%", v, note, 1.0))
    else:
        checks.append(_na("concentration", "Portfolio Concentration", "position"))

    return checks


# ---------------------------------------------------------------------------
# Support / resistance helpers
# ---------------------------------------------------------------------------

def _nearest_support(sr_levels: list[dict], price: float) -> float | None:
    below = [lv["price"] for lv in sr_levels
             if lv.get("type") == "support" and lv["price"] < price]
    below += [lv["price"] for lv in sr_levels
              if lv.get("type") == "resistance" and lv["price"] < price]
    return max(below) if below else None


def _nearest_resistance(sr_levels: list[dict], price: float) -> float | None:
    above = [lv["price"] for lv in sr_levels
             if lv.get("type") == "resistance" and lv["price"] > price]
    above += [lv["price"] for lv in sr_levels
              if lv.get("type") == "support" and lv["price"] > price]
    return min(above) if above else None


# ---------------------------------------------------------------------------
# Scenario probabilities
# ---------------------------------------------------------------------------

def _scenarios(overall: float, technical: float | None, momentum: float | None) -> dict:
    """Derive bull/base/bear probabilities from health scores (sum to 100)."""
    tech = technical if technical is not None else overall
    mom = momentum if momentum is not None else overall
    # Blend: overall drives base, technical+momentum tilt the tails
    tilt = (overall * 0.5 + tech * 0.3 + mom * 0.2)  # 0..100

    bull = 15 + tilt * 0.45          # 15..60
    bear = 60 - tilt * 0.45          # 15..60
    bull = max(8, min(75, bull))
    bear = max(8, min(75, bear))
    neutral = max(12, 100 - bull - bear)
    total = bull + bear + neutral
    return {
        "bullish": round(bull / total * 100),
        "neutral": round(neutral / total * 100),
        "bearish": round(bear / total * 100),
    }


def _weighted_recommendation_confidence(
    checks: list[dict],
    health_scores: dict,
    evidence: dict,
    readiness: float,
) -> dict:
    """Portfolio recommendation confidence from weighted multi-factor evidence.

    Weights are deterministic and intentionally diversified so technicals alone
    cannot dominate the final recommendation confidence.
    """
    volume_check = next((check for check in checks if check.get("id") == "volume" and check.get("verdict") != "na"), None)
    volume_score = None
    if volume_check:
        volume_score = {
            "bullish": 75,
            "positive": 75,
            "neutral": 50,
            "caution": 35,
            "bearish": 25,
            "negative": 25,
        }.get(str(volume_check.get("verdict") or "").lower(), 50)

    historical_reliability = (evidence.get("historical") or {}).get("reliability") or {}

    components = [
        {"name": "Technical trend", "weight": 25, "score": health_scores.get("technical")},
        {"name": "Momentum", "weight": 15, "score": health_scores.get("momentum")},
        {"name": "Volume confirmation", "weight": 10, "score": volume_score},
        {"name": "Market regime", "weight": 10, "score": health_scores.get("market")},
        {"name": "Sector relative strength", "weight": 10, "score": health_scores.get("sector")},
        {"name": "Fundamentals", "weight": 15, "score": health_scores.get("fundamental")},
        {"name": "Valuation", "weight": 5, "score": health_scores.get("valuation")},
        {"name": "News & events", "weight": 5, "score": health_scores.get("news")},
        {"name": "Historical strategy reliability", "weight": 5, "score": historical_reliability.get("score")},
    ]

    # Missing layers are neutral by score but reduce final confidence through a readiness multiplier.
    weighted_sum = 0.0
    available_weight = 0.0
    for component in components:
        score = component["score"]
        weight = float(component["weight"])
        normalized_score = 50.0 if score is None else float(score)
        weighted_sum += normalized_score * weight
        if score is not None:
            available_weight += weight
    base_score = weighted_sum / 100.0

    # Range contracts when evidence coverage is thin.
    readiness_multiplier = 0.65 + max(0.0, min(1.0, float(readiness) / 100.0)) * 0.35
    centered = (base_score - 50.0) * readiness_multiplier
    confidence = int(max(35, min(95, round(50.0 + centered))))

    return {
        "confidence": confidence,
        "readinessMultiplier": round(readiness_multiplier, 3),
        "availableWeight": round(available_weight, 1),
        "components": [
            {
                "name": component["name"],
                "weight": component["weight"],
                "score": None if component["score"] is None else round(float(component["score"]), 1),
            }
            for component in components
        ],
    }


def _analyst_coverage(fundamentals: dict | None, last_price: float) -> dict:
    f = fundamentals or {}
    analyst_count = int(f.get("numberOfAnalystOpinions") or 0)
    target_mean = f.get("targetMeanPrice")
    target_low = f.get("targetLowPrice")
    target_high = f.get("targetHighPrice")
    recommendation_key = str(f.get("recommendationKey") or "").lower() or None
    recommendation_mean = f.get("recommendationMean")

    upside = None
    if target_mean and last_price:
        upside = round((float(target_mean) - float(last_price)) / float(last_price) * 100.0, 1)

    return {
        "analystCount": analyst_count,
        "recommendationKey": recommendation_key,
        "recommendationMean": round(float(recommendation_mean), 2) if recommendation_mean is not None else None,
        "targetMean": round(float(target_mean), 2) if target_mean is not None else None,
        "targetLow": round(float(target_low), 2) if target_low is not None else None,
        "targetHigh": round(float(target_high), 2) if target_high is not None else None,
        "upsidePct": upside,
        "buyCount": None,
        "holdCount": None,
        "sellCount": None,
        "source": "yfinance_fundamentals_snapshot",
    }


# ---------------------------------------------------------------------------
# Decision engine
# ---------------------------------------------------------------------------

# T-2446 (owner 30 Oct): decision support only. These are plain facts about the evidence, never an instruction to
# buy, sell, exit or redeploy. The code keys (ADD_AGGRESSIVE ... ROTATE) stay internal; this table is the one wording.
_ACTION_META = {
    "ADD_AGGRESSIVE": {"label": "STRONGLY POSITIVE", "action": "Most checks are strongly positive", "color": "#26a69a"},
    "ADD_ON_DIPS":    {"label": "POSITIVE",          "action": "Most checks are positive; the better entry zone is lower", "color": "#54d18a"},
    "HOLD":           {"label": "NEUTRAL",           "action": "Evidence is neutral; nothing flagged", "color": "#ffd700"},
    "HOLD_WITH_STOP": {"label": "RISK RAISED",       "action": "Risk is raised; a stop level is shown", "color": "#f0a020"},
    "BOOK_PARTIAL":   {"label": "EXTENDED",          "action": "The move is extended above its recent range", "color": "#4aa3df"},
    "EXIT":           {"label": "WEAK",              "action": "Most checks are weak", "color": "#ef5350"},
    "ROTATE":         {"label": "WEAKER THAN OTHERS", "action": "Checks are weaker than other candidates", "color": "#e0533f"},
}

_ACTION_META_NO_POSITION = {
    "ADD_AGGRESSIVE": {"label": "STRONG SETUP", "action": "No active position. Evidence for this setup is strongly positive."},
    "ADD_ON_DIPS": {"label": "POSITIVE, ENTRY ZONE LOWER", "action": "No active position. Evidence is positive; the preferred entry zone is below the price."},
    "HOLD": {"label": "STRONG SETUP, ENTRY NOT REACHED", "action": "No active position. Strong setup; price is above the preferred entry zone."},
    "HOLD_WITH_STOP": {"label": "RISK RAISED", "action": "No active position. Risk is raised for a fresh entry right now."},
    "BOOK_PARTIAL": {"label": "EXTENDED", "action": "No active position. The move is extended."},
    "EXIT": {"label": "WEAK SETUP", "action": "No active position. Setup evidence is weak."},
    "ROTATE": {"label": "WEAK SETUP", "action": "No active position. Other candidates score higher."},
}


def _has_active_position(position: dict | None) -> bool:
    if not position or not isinstance(position, dict):
        return False
    quantity = position.get("quantity")
    if quantity is None:
        return True
    try:
        return float(quantity) > 0
    except (TypeError, ValueError):
        return False


def _decide(overall: float, scores: dict, pnl_pct: float | None, trend: str,
            momentum: float | None, valuation: float | None) -> str:
    """Pick a portfolio-manager action from scores + position context."""
    tech = scores.get("technical") or overall
    val = valuation if valuation is not None else 50.0
    mom = momentum if momentum is not None else 50.0
    trend_up = trend == "bullish"

    in_profit = pnl_pct is not None and pnl_pct > 0
    big_profit = pnl_pct is not None and pnl_pct >= 40
    small_loss = pnl_pct is not None and -12 <= pnl_pct < 0
    deep_loss = pnl_pct is not None and pnl_pct <= -25

    # Broken thesis: down trend + weak momentum on a losing position → rotate out.
    # Opportunity cost: dead capital in a bearish, low-momentum loser is better
    # redeployed, even if a single valuation metric looks "cheap".
    if deep_loss and not trend_up and mom < 45:
        return "ROTATE"
    if deep_loss and not trend_up and overall < 45:
        return "ROTATE"
    if overall < 35 and not trend_up:
        return "EXIT"

    # Winner that is getting stretched → trim
    if big_profit and (val < 45 or mom < 45) and not trend_up:
        return "BOOK_PARTIAL"
    if big_profit and val < 40:
        return "BOOK_PARTIAL"

    # Strong all-round → add
    if overall >= 72 and trend_up and val >= 45:
        return "ADD_AGGRESSIVE"
    if overall >= 60 and trend_up:
        return "ADD_ON_DIPS"

    # Weak-ish but not broken, and we're underwater → protect
    if (small_loss or deep_loss) and overall < 55:
        return "HOLD_WITH_STOP"
    if not trend_up and overall < 55:
        return "HOLD_WITH_STOP"

    return "HOLD"


def _build_reasons(checks: list[dict], decision: str, pnl_pct: float | None,
                   trend: str, sup: float | None, res: float | None,
                   overall: float) -> list[str]:
    reasons: list[str] = []

    # Lead with the strongest positive / negative signals
    strong_bull = [c for c in checks if c["verdict"] == "bullish"]
    strong_bear = [c for c in checks if c["verdict"] in ("bearish", "caution")]
    strong_bull.sort(key=lambda c: c.get("weight", 1), reverse=True)
    strong_bear.sort(key=lambda c: c.get("weight", 1), reverse=True)

    if decision in ("ADD_AGGRESSIVE", "ADD_ON_DIPS", "HOLD"):
        for c in strong_bull[:3]:
            reasons.append(c["note"])
    if decision in ("EXIT", "ROTATE", "HOLD_WITH_STOP", "BOOK_PARTIAL"):
        for c in strong_bear[:3]:
            reasons.append(c["note"])

    # Position context
    if pnl_pct is not None:
        if decision == "HOLD" and -12 <= pnl_pct < 0:
            reasons.append(f"Down {abs(pnl_pct):.1f}% from cost; the evidence has not turned weak")
        elif decision == "BOOK_PARTIAL" and pnl_pct > 0:
            reasons.append(f"Up {pnl_pct:.1f}% from cost, with the move extended")
        elif decision in ("EXIT", "ROTATE"):
            reasons.append(f"{abs(pnl_pct):.1f}% {'below' if pnl_pct < 0 else 'above'} cost; checks are weaker than other candidates")

    if sup and decision in ("HOLD", "ADD_ON_DIPS"):
        reasons.append(f"Stock still holding above support near ₹{sup:.0f}")

    # Fallback
    if not reasons:
        reasons.append(f"Overall position health is {overall:.0f}/100 — {trend} bias")

    # de-dup, keep order
    seen, out = set(), []
    for r in reasons:
        if r not in seen:
            out.append(r)
            seen.add(r)
    return out[:6]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def build_position_intelligence(
    symbol: str,
    summary: dict,
    strategies: list[dict],
    sr_levels: list[dict],
    peers: list[dict],
    candles: list[dict],
    position: dict | None = None,
    fundamentals: dict | None = None,
    decision_evidence: dict | None = None,
) -> dict:
    last = float(summary.get("lastClose") or 0)
    high52 = summary.get("high52w")
    low52 = summary.get("low52w")
    trend = summary.get("supertrend", "neutral")
    atr = summary.get("atr")

    # ── Run all checks ──────────────────────────────────────────────────
    checks: list[dict] = []
    checks += _technical_checks(summary, strategies, sr_levels, last)
    checks += _momentum_return_checks(candles)
    checks += _fundamental_checks(fundamentals, last)
    has_active_position = _has_active_position(position)
    active_position = position if has_active_position else None
    checks += _position_checks(active_position, last, high52, summary)
    checks += _unavailable_checks()
    evidence = decision_evidence or {}
    for category, label in (
        ("sector", "Sector Relative Strength"),
        ("news", "Symbol News"),
        ("historical", "Historical Strategy Evidence"),
        ("ownership", "Ownership Quality"),
        ("governance", "Governance Quality"),
        ("management", "Management Commentary"),
    ):
        context = evidence.get(category)
        if not context:
            continue
        score = float(context.get("score") or 0)
        verdict = "bullish" if score >= 60 else "caution" if score <= 40 else "neutral"
        checks.append(_mk(
            f"{category}_evidence",
            label,
            category,
            context.get("label") or f"{score:.0f}/100",
            verdict,
            context.get("note") or "",
            0.8,
        ))

    # ── Health scores ───────────────────────────────────────────────────
    technical, _   = _score_bucket(checks, {"technical"})
    momentum, _    = _score_bucket(checks, {"momentum"})
    fundamental, _ = _score_bucket(checks, {"fundamental"})
    valuation, _   = _score_bucket(checks, {"valuation"})
    risk, _        = _score_bucket(checks, {"risk"})
    sector = float(evidence["sector"]["score"]) if evidence.get("sector") else None
    market = None  # D-005: the market trend/range regime no longer feeds the health score
    news = float(evidence["news"]["score"]) if evidence.get("news") else None
    historical = float(evidence["historical"]["score"]) if evidence.get("historical") else None
    ownership = float(evidence["ownership"]["score"]) if evidence.get("ownership") else None
    governance = float(evidence["governance"]["score"]) if evidence.get("governance") else None
    management = float(evidence["management"]["score"]) if evidence.get("management") else None

    # Overall = weighted blend of available buckets
    weight_map = {
        "technical": (technical, 1.6),
        "momentum": (momentum, 1.2),
        "fundamental": (fundamental, 1.4),
        "valuation": (valuation, 1.0),
        "risk": (risk, 1.0),
        "market": (market, 0.8),
        "sector": (sector, 0.8),
        "news": (news, 0.7),
        "historical": (historical, 0.7),
        "ownership": (ownership, 0.6),
        "governance": (governance, 0.6),
        "management": (management, 0.5),
    }
    num = den = 0.0
    for _name, (val, w) in weight_map.items():
        if val is not None:
            num += val * w
            den += w
    overall = round(num / den, 1) if den else 50.0

    # ── Position numbers ────────────────────────────────────────────────
    pnl_pct = None
    pos_block = None
    if active_position:
        avg = float(active_position.get("avgPrice", 0) or 0)
        qty = float(active_position.get("quantity", 0) or 0)
        ltp = last or float(active_position.get("ltp", 0) or 0)
        if avg > 0 and ltp:
            pnl_pct = _pct(ltp, avg)
        invested = avg * qty
        holding_value = ltp * qty
        pos_block = {
            "avgPrice": round(avg, 2),
            "ltp": round(ltp, 2),
            "qty": qty,
            "invested": round(invested, 2),
            "holdingValue": round(holding_value, 2),
            "pnlPct": round(pnl_pct, 2) if pnl_pct is not None else None,
            "pnlAbs": round((ltp - avg) * qty, 2) if avg else None,
            "portfolioWeightPct": active_position.get("_portfolioWeightPct"),
        }

    # ── Decision ────────────────────────────────────────────────────────
    decision = _decide(overall, {
        "technical": technical, "momentum": momentum, "valuation": valuation,
    }, pnl_pct, trend, momentum, valuation)
    meta = _ACTION_META[decision]
    if not has_active_position:
        no_position_meta = _ACTION_META_NO_POSITION.get(decision) or {}
        meta = {
            "label": no_position_meta.get("label") or meta["label"],
            "action": no_position_meta.get("action") or meta["action"],
            "color": meta["color"],
        }

    # ── Confidence ──────────────────────────────────────────────────────
    graded = [c for c in checks if c["verdict"] != "na"]

    # ── Price zones & targets ───────────────────────────────────────────
    sup = _nearest_support(sr_levels, last) if last else None
    res = _nearest_resistance(sr_levels, last) if last else None
    ema50 = summary.get("ema50")

    # Buy-more zone: prefer support, else EMA50, else ~5% pullback
    add_anchor = sup or ema50 or (last * 0.95 if last else None)
    add_zone = None
    if add_anchor:
        add_zone = {"low": round(add_anchor * 0.985, 2), "high": round(add_anchor * 1.01, 2)}

    # Exit level: below key support (ATR buffer), else 8% stop
    exit_level = None
    if sup:
        buf = (atr or last * 0.02) if last else 0
        exit_level = round(sup - buf, 2)
    elif last:
        exit_level = round(last * 0.92, 2)

    # Targets: nearest resistance, then 52w high / measured extension
    targets: list[float] = []
    if res:
        targets.append(round(res, 2))
    if high52 and high52 > last:
        if not targets or abs(high52 - (targets[0] if targets else 0)) / high52 > 0.01:
            targets.append(round(high52, 2))
    if last and not targets:
        targets = [round(last * 1.08, 2), round(last * 1.18, 2)]
    targets = targets[:2]

    # Risk/reward
    risk_reward = None
    if targets and exit_level and last and last > exit_level:
        reward = targets[-1] - last
        risk_amt = last - exit_level
        if risk_amt > 0:
            risk_reward = round(reward / risk_amt, 2)

    # ── Scenarios ───────────────────────────────────────────────────────
    scenarios = _scenarios(overall, technical, momentum)

    # ── Reasons ─────────────────────────────────────────────────────────
    reasons = _build_reasons(checks, decision, pnl_pct, trend, sup, res, overall)

    # ── Averaging decision engine ───────────────────────────────────────
    averaging = _averaging_verdict(overall, trend, pnl_pct, fundamental, momentum)

    # ── Partial-exit engine ─────────────────────────────────────────────
    partial = _partial_exit(pnl_pct, valuation, momentum, scenarios)
    action_level = None
    if decision in {"EXIT", "ROTATE"}:
        action_level = round(last, 2) if last else None
        add_zone = None
        targets = []
        risk_reward = None

    graded_count = len(graded)
    fundamental_completion = (
        100 if fundamental is not None and valuation is not None
        else 50 if fundamental is not None or valuation is not None
        else 0
    )
    evidence_coverage = [
        {"layer": "Technical", "status": "available", "displayStatus": "Complete", "completion": 100},
        {
            "layer": "Position context",
            "status": "available" if pos_block else "pending_data",
            "displayStatus": "Complete" if pos_block else "Pending data",
            "completion": 100 if pos_block else 0,
        },
        {
            "layer": "Fundamentals",
            "status": "available" if fundamental_completion == 100 else "partial" if fundamental_completion else "pending_data",
            "displayStatus": "Complete" if fundamental_completion == 100 else "Partial" if fundamental_completion else "Pending data",
            "completion": fundamental_completion,
        },
        {
            "layer": "Market context",
            "status": "available" if evidence.get("market") else "pending_data",
            "displayStatus": "Complete" if evidence.get("market") else "Pending data",
            "completion": int((evidence.get("market") or {}).get("completion") or 0),
        },
        {
            "layer": "Sector strength",
            "status": "available" if evidence.get("sector") else "pending_data",
            "displayStatus": "Complete" if (evidence.get("sector") or {}).get("completion") == 100 else "Partial" if evidence.get("sector") else "Pending data",
            "completion": int((evidence.get("sector") or {}).get("completion") or 0),
        },
        {
            "layer": "News",
            "status": "available" if evidence.get("news") else "unavailable",
            "displayStatus": "Complete" if evidence.get("news") else "Unavailable",
            "completion": int((evidence.get("news") or {}).get("completion") or 0),
        },
        {
            "layer": "Historical validation",
            "status": "available" if evidence.get("historical") else "pending_data",
            "displayStatus": "Complete" if (evidence.get("historical") or {}).get("completion") == 100 else "Partial" if evidence.get("historical") else "Pending data",
            "completion": int((evidence.get("historical") or {}).get("completion") or 0),
        },
        {
            "layer": "Ownership",
            "status": "available" if evidence.get("ownership") else "pending_data",
            "displayStatus": "Complete" if evidence.get("ownership") else "Pending data",
            "completion": int((evidence.get("ownership") or {}).get("completion") or 0),
        },
        {
            "layer": "Governance",
            "status": "available" if evidence.get("governance") else "pending_data",
            "displayStatus": "Complete" if evidence.get("governance") else "Pending data",
            "completion": int((evidence.get("governance") or {}).get("completion") or 0),
        },
        {
            "layer": "Management commentary",
            "status": "available" if evidence.get("management") else "pending_data",
            "displayStatus": "Complete" if evidence.get("management") else "Pending data",
            "completion": int((evidence.get("management") or {}).get("completion") or 0),
        },
    ]
    investment_readiness = round(
        sum(layer["completion"] for layer in evidence_coverage) / len(evidence_coverage)
    )
    confidence_model = _weighted_recommendation_confidence(
        checks,
        {
            "technical": technical,
            "momentum": momentum,
            "market": market,
            "sector": sector,
            "fundamental": fundamental,
            "valuation": valuation,
            "news": news,
        },
        evidence,
        investment_readiness,
    )
    confidence = confidence_model["confidence"]
    analyst_coverage = _analyst_coverage(fundamentals, last)
    signal_profile = _build_signal_profile(
        decision,
        overall,
        technical,
        momentum,
        fundamental,
        valuation,
        checks,
        evidence,
        confidence_model,
    )
    return {
        "recommendation": decision,
        "recommendationLabel": meta["label"],
        "recommendationColor": meta["color"],
        "suggestedAction": meta["action"],
        "confidence": confidence,
        "confidenceScope": "available_evidence_only",
        "confidenceModel": {
            "method": "weighted_multifactor_v1",
            "components": confidence_model["components"],
            "readinessMultiplier": confidence_model["readinessMultiplier"],
            "availableWeight": confidence_model["availableWeight"],
            "isRecommendationConfidence": True,
        },
        "reasons": reasons,
        "position": pos_block,
        "hasActivePosition": has_active_position,
        "positionContext": "held" if has_active_position else "not_held",
        "healthScores": {
            "fundamental": fundamental,
            "technical": technical,
            "sector": sector,
            "market": market,
            "valuation": valuation,
            "momentum": momentum,
            "risk": risk,
            "news": news,
            "historical": historical,
            "ownership": ownership,
            "governance": governance,
            "management": management,
            "overall": overall,
        },
        "analystCoverage": analyst_coverage,
        "signalProfile": signal_profile,
        "scenarios": scenarios,
        "scenarioCalibration": {
            "status": "not_calibrated",
            "displayStatus": "Historical calibration pending",
        },
        "evidenceCoverage": evidence_coverage,
        "evidenceContexts": evidence,
        "investmentReadiness": {
            "value": investment_readiness,
            "method": "completed position evidence divided by required recommendation evidence",
            "isRecommendationConfidence": False,
        },
        "addMoreZone": add_zone,
        "actionLevel": action_level,
        "exitLevel": exit_level,
        "targets": targets,
        "riskReward": risk_reward,
        "averaging": averaging,
        "partialExit": partial,
        "checks": checks,
        "checksGraded": graded_count,
        "checksTotal": len(checks),
        "generatedAt": datetime.now(timezone.utc).isoformat(),
    }


def _averaging_verdict(overall: float, trend: str, pnl_pct: float | None,
                       fundamental: float | None, momentum: float | None) -> dict:
    """Should the user average down / add more? Never average a broken loser."""
    if pnl_pct is None or pnl_pct >= 0:
        # Not underwater — averaging question is about adding to a winner
        ok = overall >= 60 and trend == "bullish"
        return {
            "verdict": "yes" if ok else "wait",
            "note": ("Fundamentals and trend are positive"
                     if ok else "The better entry zone is lower than the price"),
        }
    # Underwater — apply the "never average losers" discipline
    fund = fundamental if fundamental is not None else 50
    mom = momentum if momentum is not None else 50
    reasons_no = []
    if trend != "bullish":
        reasons_no.append("trend still down")
    if fund < 50:
        reasons_no.append("fundamentals weak")
    if mom < 45:
        reasons_no.append("momentum negative")
    if overall < 50:
        reasons_no.append("overall health poor")
    if reasons_no:
        return {"verdict": "no",
                "note": "Weak points: " + ", ".join(reasons_no)}
    return {"verdict": "yes",
            "note": "Business checks intact and the price is below cost"}


def _partial_exit(pnl_pct: float | None, valuation: float | None,
                  momentum: float | None, scenarios: dict) -> dict | None:
    """Flag a decent gain that is getting stretched (a fact about the evidence, not an instruction)."""
    if pnl_pct is None or pnl_pct < 25:
        return None
    val = valuation if valuation is not None else 50
    mom = momentum if momentum is not None else 50
    stretched = val < 45
    slowing = mom < 50
    if stretched or slowing:
        book = 40 if (stretched and slowing) else 30
        return {
            "bookPct": book,
            "ridePct": 100 - book,
            "note": (f"Valuation {'stretched' if stretched else 'full'} and momentum "
                     f"{'slowing' if slowing else 'intact'}"),
        }
    return {
        "bookPct": 0,
        "ridePct": 100,
        "note": "Trend and valuation show no sign of a stretched gain",
    }
