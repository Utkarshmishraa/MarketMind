"""
Recommendation Service.

Converts one signal (POST /wealth/recommendations/single) into a FACTUAL level sheet:
  - Entry reference (current close)
  - ATR-based stop-loss and take-profit reference levels
  - Reward-to-risk of the reference levels

D-008 (6 Oct 2026): no invented win rates, no Kelly sizing, no confidence-scaled size.
Strategy statistics are returned ONLY when a measured strategy_performance row exists, and are
labelled IN_SAMPLE_BACKTEST_UNVALIDATED. No row -> null with basis NO_DATA.

No AI calls; entirely deterministic. No position size (T-1177, 21 Oct 2026): the Orchestrator (Desk) is the only
risk and sizing authority, so this sheet carries levels only and says where sizing comes from.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from src.services.wealth_db import connect_db, ensure_wealth_schema

_log = logging.getLogger(__name__)

# ATR multiples of the reference stop / target (1:2 reward-to-risk reference levels, not a sizing input).
_STOP_ATR = 2.0
_TARGET_ATR = 4.0
SIZING_SOURCE = "Sizing comes from the Desk (ideas service), the only risk and sizing authority"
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
    except Exception as exc:   # R11-23: said, not swallowed; no measured row stays None (NO_DATA), never a default
        _log.warning("recommendation: strategy statistics read failed: %s", type(exc).__name__)
    return None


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
    except Exception as exc:   # R11-23: said, not swallowed; the caller treats 0.0 as "no live price"
        _log.warning("recommendation: live price / ATR read failed: %s", type(exc).__name__)
    return 0.0, 0.0


def generate_recommendation(
    symbol: str,
    signal: str,
    confidence: float,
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

    side = 1.0 if direction == "BUY" else -1.0
    stop_loss = current_price - side * _STOP_ATR * atr
    take_profit = current_price + side * _TARGET_ATR * atr

    perf = _get_strategy_perf(signal)
    if perf:
        strategy_stats = {
            "winRate": round(perf["win_rate"], 4),
            "avgWinLoss": round(perf["avg_win_loss"], 4),
            "evidenceStatus": EVIDENCE_STATUS_MEASURED,
        }
    else:
        strategy_stats = None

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
        "riskReward":     round(risk_reward, 2),
        "strategyStats":  strategy_stats,
        "basis":          EVIDENCE_STATUS_MEASURED if strategy_stats else EVIDENCE_STATUS_NO_DATA,
        "sizingBasis":    SIZING_SOURCE,
        "atrUsed":        round(atr, 2),
        "generatedAt":    datetime.now(timezone.utc).isoformat(),
    }


def get_strategy_performance() -> list[dict]:
    """The measured strategy_performance table (GET /wealth/signals/performance)."""
    ensure_wealth_schema()
    with connect_db() as conn:
        rows = conn.execute(
            "SELECT strategy_name, total_trades, winning_trades, win_rate, "
            "avg_win_pct, avg_loss_pct, avg_win_loss, sharpe, updated_at "
            "FROM strategy_performance ORDER BY win_rate DESC"
        ).fetchall()
    return [
        {"strategy": r[0], "totalTrades": r[1], "winningTrades": r[2],
         "winRate": r[3], "avgWinPct": r[4], "avgLossPct": r[5],
         "avgWinLoss": r[6], "sharpe": r[7], "updatedAt": r[8]}
        for r in rows
    ]
