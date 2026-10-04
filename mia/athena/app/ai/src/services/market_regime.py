"""
Market Regime Classifier — Phase 5.

Computes ADX and ATR% for Nifty 50 to classify the market into one of four regimes:
  - TRENDING_LOW    (ADX > 25, ATR% < 2%)
  - TRENDING_HIGH   (ADX > 25, ATR% >= 2%)
  - RANGING_LOW     (ADX <= 25, ATR% < 2%)
  - RANGING_HIGH    (ADX <= 25, ATR% >= 2%)

The regime is stored in market_regime_log and is read by the confidence-decay
worker to tune decay rates.

Confidence decay rates by regime (exported for use by other modules):
  TRENDING_LOW  → slow decay (0.005 / day)
  TRENDING_HIGH → normal decay (0.01 / day)
  RANGING_LOW   → normal decay (0.01 / day)
  RANGING_HIGH  → fast decay (0.02 / day)
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from src.services.wealth_db import connect_db, ensure_wealth_schema

DECAY_RATES: dict[str, float] = {
    "TRENDING_LOW":  0.005,
    "TRENDING_HIGH": 0.010,
    "RANGING_LOW":   0.010,
    "RANGING_HIGH":  0.020,
}

_NIFTY_TICKER = "^NSEI"


def _adx(high, low, close, period: int = 14):
    """Compute ADX series using pandas; returns the final scalar value."""
    import pandas as pd
    import numpy as np

    tr    = pd.concat([high - low,
                       (high - close.shift()).abs(),
                       (low  - close.shift()).abs()], axis=1).max(axis=1)
    atr   = tr.ewm(span=period, adjust=False).mean()

    dm_pos = high.diff()
    dm_neg = -low.diff()
    dm_pos = dm_pos.where((dm_pos > dm_neg) & (dm_pos > 0), 0.0)
    dm_neg = dm_neg.where((dm_neg > dm_pos) & (dm_neg > 0), 0.0)

    di_pos = 100 * dm_pos.ewm(span=period, adjust=False).mean() / atr.replace(0, float("nan"))
    di_neg = 100 * dm_neg.ewm(span=period, adjust=False).mean() / atr.replace(0, float("nan"))
    dx     = 100 * (di_pos - di_neg).abs() / (di_pos + di_neg).replace(0, float("nan"))
    adx_s  = dx.ewm(span=period, adjust=False).mean()
    return float(adx_s.iloc[-1]) if adx_s.iloc[-1] == adx_s.iloc[-1] else 20.0


def classify_regime() -> dict:
    """
    Fetch Nifty 50 data, compute ADX + ATR%, classify, persist, and return regime dict.
    """
    ensure_wealth_schema()
    result = {
        "regime":     "RANGING_LOW",
        "adx":        0.0,
        "atr_pct":    0.0,
        "nifty_close": 0.0,
        "error":      None,
        "classifiedAt": datetime.now(timezone.utc).isoformat(),
    }

    try:
        from src.services.market_data import suppress_yf_output
        import yfinance as yf

        with suppress_yf_output():
            df = yf.Ticker(_NIFTY_TICKER).history(period="90d", auto_adjust=True)

        if df is None or df.empty or len(df) < 20:
            result["error"] = "Insufficient Nifty data"
            return result

        close       = df["Close"]
        high        = df["High"]
        low         = df["Low"]

        import pandas as pd
        tr          = pd.concat([high - low,
                                 (high - close.shift()).abs(),
                                 (low  - close.shift()).abs()], axis=1).max(axis=1)
        atr14       = float(tr.ewm(span=14, adjust=False).mean().iloc[-1])
        last_close  = float(close.iloc[-1])
        atr_pct     = (atr14 / last_close) if last_close > 0 else 0.0
        adx_val     = _adx(high, low, close)

        trend_flag  = adx_val > 25
        vol_flag    = atr_pct >= 0.02

        regime = (
            "TRENDING_HIGH" if trend_flag and vol_flag else
            "TRENDING_LOW"  if trend_flag else
            "RANGING_HIGH"  if vol_flag else
            "RANGING_LOW"
        )

        result.update({
            "regime":      regime,
            "adx":         round(adx_val, 2),
            "atr_pct":     round(atr_pct, 6),
            "nifty_close": round(last_close, 2),
        })

        with connect_db() as conn:
            conn.execute(
                """
                INSERT INTO market_regime_log (captured_at, regime, adx, atr_pct, nifty_close)
                VALUES (?, ?, ?, ?, ?)
                """,
                (result["classifiedAt"], regime, adx_val, atr_pct, last_close),
            )
            conn.commit()

    except Exception as exc:
        result["error"] = str(exc)[:200]

    return result


def get_current_regime() -> dict:
    """Return the most recently persisted regime, or classify fresh if table is empty."""
    ensure_wealth_schema()
    with connect_db() as conn:
        row = conn.execute(
            "SELECT regime, adx, atr_pct, nifty_close, captured_at "
            "FROM market_regime_log ORDER BY captured_at DESC LIMIT 1"
        ).fetchone()
    if row:
        return {
            "regime": row[0], "adx": row[1], "atrPct": row[2],
            "niftyClose": row[3], "capturedAt": row[4],
            "decayRate": DECAY_RATES.get(row[0], 0.01),
        }
    return classify_regime()
