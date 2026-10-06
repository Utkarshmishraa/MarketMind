"""
Market volatility context (was: trend/range regime classifier).

D-005 (6 Oct 2026): the trend/range regime has no measured decision value (audit G-003) and is removed
from every confidence/score path. What remains is a plain VOLATILITY context from Nifty ATR%
(Wilder ATR(14) / close; HIGH when >= 2%), shown as information only. No ADX trend flag.

Output "regime" values: VOLATILITY_HIGH | VOLATILITY_LOW (legacy rows are mapped by their stored ATR%).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from src.services.wealth_db import connect_db, ensure_wealth_schema

VOLATILITY_HIGH_ATR_PCT = 0.02
# Kept for the response schema only; nothing varies by volatility any more.
DEFAULT_DECAY_RATE = 0.01

_NIFTY_TICKER = "^NSEI"


def _volatility_name(atr_pct: float) -> str:
    return "VOLATILITY_HIGH" if atr_pct >= VOLATILITY_HIGH_ATR_PCT else "VOLATILITY_LOW"


def classify_regime() -> dict:
    """
    Fetch Nifty 50 data, compute ATR% (Wilder), label volatility, persist, and return the context dict.
    """
    ensure_wealth_schema()
    result = {
        "regime":     "VOLATILITY_LOW",
        "adx":        None,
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

        from src.services import wilder_indicators as _wi
        atr14       = float(_wi.atr(high, low, close, 14).iloc[-1])
        last_close  = float(close.iloc[-1])
        if atr14 != atr14 or last_close <= 0:
            result["error"] = "ATR undefined"
            return result
        atr_pct     = atr14 / last_close
        regime      = _volatility_name(atr_pct)

        result.update({
            "regime":      regime,
            "adx":         None,
            "atr_pct":     round(atr_pct, 6),
            "nifty_close": round(last_close, 2),
        })

        with connect_db() as conn:
            conn.execute(
                """
                INSERT INTO market_regime_log (captured_at, regime, adx, atr_pct, nifty_close)
                VALUES (?, ?, ?, ?, ?)
                """,
                (result["classifiedAt"], regime, 0.0, atr_pct, last_close),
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
            "regime": _volatility_name(float(row[2] or 0.0)), "adx": None, "atrPct": row[2],
            "niftyClose": row[3], "capturedAt": row[4],
            "decayRate": DEFAULT_DECAY_RATE,
        }
    return classify_regime()
