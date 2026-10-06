"""
Recommendation Service.

Converts an active ticker alert into a FACTUAL level sheet:
  - Entry reference (current close)
  - ATR-based stop-loss and take-profit reference levels
  - Fixed-fraction risk sizing (an illustrative parameter, not a statistic)
  - Reward-to-risk of the reference levels

D-008 (6 Oct 2026): no invented win rates, no Kelly sizing, no confidence-scaled size.
Strategy statistics are returned ONLY when a measured strategy_performance row exists, and are
labelled IN_SAMPLE_BACKTEST_UNVALIDATED. No row -> null with basis NO_DATA.

No AI calls; entirely deterministic.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from src.services.wealth_db import connect_db, ensure_wealth_schema
from src.services.position_sizing import (
    atr_stop_targets,
    calculate_position_size,
)

# Illustrative fixed fraction of the account risked between entry and stop (not a statistic).
_RISK_FRACTION = 0.01
EVIDENCE_STATUS_NO_DATA = "NO_DATA"
EVIDENCE_STATUS_MEASURED = "IN_SAMPLE_BACKTEST_UNVALIDATED"


def _get_strategy_perf(signal_type: str) -> dict | None:
    """Measured strategy statistics, or None when no row exists (never a default)."""
    ensure_wealth_schema()
    try:
        with connect_db() as conn:
            row = conn.execute(
                "SELECT win_rate, avg_win_loss FROM strategy_performance WHERE strategy_name = ?",
                (signal_type.upper(),),
            ).fetchone()
        if row:
            return {"win_rate": float(row[0]), "avg_win_loss": float(row[1])}
    except Exception:
        pass
    return None


def _current_price_and_atr(symbol: str) -> tuple[float, float]:
    """Pull current price + ATR from the ticker_universe cache (no network call)."""
    ensure_wealth_schema()
    try:
        with connect_db() as conn:
            row = conn.execute(
                "SELECT last_confidence FROM ticker_universe WHERE symbol = ?",
                (symbol.upper(),),
            ).fetchone()
    except Exception:
        row = None
    # We don't store ATR in ticker_universe yet; fall back to live yfinance call
    return _fetch_live_price_atr(symbol)


def _fetch_live_price_atr(symbol: str) -> tuple[float, float]:
    try:
        from src.services.market_data import suppress_yf_output
        import yfinance as yf

        for suffix in (".NS", ".BO", ""):
            ts = symbol + suffix if suffix else symbol
            with suppress_yf_output():
                df = yf.Ticker(ts).history(period="30d", auto_adjust=True)
            if df is not None and not df.empty and len(df) >= 5:
                from src.services import wilder_indicators as _wi
                close = df["Close"]
                atr = float(_wi.atr(df["High"], df["Low"], close, 14).iloc[-1])  # Wilder ATR (C-003)
                if atr != atr:
                    continue
                price = float(close.iloc[-1])
                return price, atr
    except Exception:
        pass
    return 0.0, 0.0


def generate_recommendation(
    symbol: str,
    signal: str,
    confidence: float,
    account_value: float = 100_000.0,
    current_price: float | None = None,
    atr: float | None = None,
) -> dict:
    """
    Build a trade card for the given signal.

    Parameters
    ----------
    symbol         : NSE symbol (e.g. 'SBIN')
    signal         : signal type (e.g. 'BREAKOUT')
    confidence     : 0-1 alert score (uncalibrated; echoed as alertScore, never used for sizing)
    account_value  : portfolio value in ₹ (default ₹1 lakh)
    current_price  : override live price fetch (optional)
    atr            : override live ATR fetch (optional)
    """
    direction = (
        "BUY"  if signal.upper() in {"BUY", "BREAKOUT", "BUY WATCH", "SUPPORT REACHED", "AVERAGE WATCH"}
        else "SELL"
    )

    if current_price is None or atr is None:
        live_price, live_atr = _fetch_live_price_atr(symbol)
        if current_price is None:
            current_price = live_price
        if atr is None:
            atr = live_atr

    if current_price <= 0:
        return {"error": "Price data unavailable", "symbol": symbol}

    atr = atr if atr > 0 else current_price * 0.02  # fallback 2 %

    stop_loss, take_profit = atr_stop_targets(current_price, atr, direction)

    perf = _get_strategy_perf(signal)
    if perf:
        strategy_stats = {
            "winRate": round(perf["win_rate"], 4),
            "avgWinLoss": round(perf["avg_win_loss"], 4),
            "evidenceStatus": EVIDENCE_STATUS_MEASURED,
        }
    else:
        strategy_stats = None

    pos_size    = calculate_position_size(
        account_value  = account_value,
        entry_price    = current_price,
        stop_loss      = stop_loss,
        signal_confidence = 1.0,
        max_risk_fraction = _RISK_FRACTION,
    )
    pos_size = max(0, round(pos_size))

    risk_reward = (
        abs(take_profit - current_price) / abs(current_price - stop_loss)
        if abs(current_price - stop_loss) > 0 else 0.0
    )

    return {
        "symbol":         symbol.upper(),
        "signal":         signal.upper(),
        "direction":      direction,
        "alertScore":     round(confidence, 4),
        "alertScoreStatus": "UNCALIBRATED_NOT_A_PROBABILITY",
        "entryPrice":     round(current_price, 2),
        "stopLoss":       round(stop_loss, 2),
        "takeProfit":     round(take_profit, 2),
        "positionSize":   pos_size,
        "positionValue":  round(pos_size * current_price, 2),
        "riskReward":     round(risk_reward, 2),
        "strategyStats":  strategy_stats,
        "basis":          EVIDENCE_STATUS_MEASURED if strategy_stats else EVIDENCE_STATUS_NO_DATA,
        "sizingBasis":    f"fixed {_RISK_FRACTION:.0%} of account risked to the stop (illustrative; not an edge estimate)",
        "atrUsed":        round(atr, 2),
        "generatedAt":    datetime.now(timezone.utc).isoformat(),
    }


def recommendations_for_recent_alerts(
    account_value: float = 100_000.0,
    hours: int = 24,
    limit: int = 20,
) -> list[dict]:
    """Return recommendations for the most recent high-quality alerts."""
    ensure_wealth_schema()
    cutoff = datetime.now(timezone.utc)
    from datetime import timedelta
    cutoff_iso = (cutoff - timedelta(hours=hours)).isoformat()

    try:
        with connect_db() as conn:
            rows = conn.execute(
                """
                SELECT symbol, signal, confidence
                FROM ticker_alerts
                WHERE created_at >= ? AND severity IN ('critical','high')
                  AND signal IN ('BUY','SELL','BREAKOUT','BREAKDOWN','SUPPORT REACHED',
                                 'BUY WATCH','BOOK PROFIT WATCH')
                ORDER BY confidence DESC, created_at DESC
                LIMIT ?
                """,
                (cutoff_iso, limit),
            ).fetchall()
    except Exception:
        return []

    results = []
    seen = set()
    for sym, sig, conf in rows:
        key = (sym, sig)
        if key in seen:
            continue
        seen.add(key)
        rec = generate_recommendation(sym, sig, float(conf), account_value)
        if "error" not in rec:
            results.append(rec)
    return results
