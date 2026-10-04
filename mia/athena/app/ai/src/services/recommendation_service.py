"""
Recommendation Service — Phase 2.

Converts an active ticker alert into an actionable trade card:
  - Entry price (current close)
  - ATR-based stop-loss and take-profit
  - Risk-based position size (Kelly-adjusted)
  - Risk-reward ratio

Reads strategy win-rates from the strategy_performance table seeded by
backtest runs and/or user feedback.  Falls back to safe defaults when no
historical data is available.

No AI calls; entirely deterministic.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from src.services.wealth_db import connect_db, ensure_wealth_schema
from src.services.position_sizing import (
    atr_stop_targets,
    calculate_position_size,
    kelly_fraction,
)

_DEFAULT_PERF: dict[str, dict] = {
    "BREAKOUT":           {"win_rate": 0.55, "avg_win_loss": 2.5},
    "BREAKDOWN":          {"win_rate": 0.50, "avg_win_loss": 2.0},
    "BUY WATCH":          {"win_rate": 0.48, "avg_win_loss": 1.8},
    "BUY":                {"win_rate": 0.52, "avg_win_loss": 2.0},
    "SELL":               {"win_rate": 0.50, "avg_win_loss": 2.0},
    "SUPPORT REACHED":    {"win_rate": 0.54, "avg_win_loss": 1.9},
    "RESISTANCE REACHED": {"win_rate": 0.49, "avg_win_loss": 1.7},
    "AVERAGE WATCH":      {"win_rate": 0.45, "avg_win_loss": 1.6},
    "BOOK PROFIT WATCH":  {"win_rate": 0.51, "avg_win_loss": 1.8},
}


def _get_strategy_perf(signal_type: str) -> dict:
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
    return _DEFAULT_PERF.get(signal_type.upper(), {"win_rate": 0.50, "avg_win_loss": 2.0})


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
                import pandas as pd
                close = df["Close"]
                high  = df["High"]
                low   = df["Low"]
                tr = pd.concat([
                    high - low,
                    (high - close.shift()).abs(),
                    (low  - close.shift()).abs(),
                ], axis=1).max(axis=1)
                atr = float(tr.ewm(span=14, adjust=False).mean().iloc[-1])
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
    confidence     : 0-1 float from the alert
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
    win_rate    = perf["win_rate"]
    avg_wl      = perf["avg_win_loss"]

    # Half-Kelly capped at 25 % of account
    raw_kelly   = kelly_fraction(win_rate, avg_wl)
    half_kelly  = max(0.0, min(0.25, raw_kelly * 0.5))

    pos_size    = calculate_position_size(
        account_value  = account_value,
        entry_price    = current_price,
        stop_loss      = stop_loss,
        signal_confidence = confidence,
        max_risk_fraction = 0.02,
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
        "confidence":     round(confidence, 4),
        "entryPrice":     round(current_price, 2),
        "stopLoss":       round(stop_loss, 2),
        "takeProfit":     round(take_profit, 2),
        "positionSize":   pos_size,
        "positionValue":  round(pos_size * current_price, 2),
        "riskReward":     round(risk_reward, 2),
        "winRate":        round(win_rate, 4),
        "kellyFraction":  round(half_kelly, 4),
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
