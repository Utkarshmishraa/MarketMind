"""
Recommendation Service.

Converts one signal (POST /wealth/recommendations/single) into a FACTUAL level sheet:
  - Entry reference (current close)
  - ATR-based stop-loss and take-profit reference levels
  - Reward-to-risk of the reference levels

D-008 (6 Oct 2026): no invented win rates, no Kelly sizing, no confidence-scaled size.
T-3615 (15 Nov 2026): no strategy statistics either: the strategy_performance table they came from had no writer, so
the sheet always said NO_DATA; the table, its read and GET /wealth/signals/performance are deleted. Measured strategy
records are the ideas service's (performance records, backtest families).

No AI calls; entirely deterministic. No position size (T-1177, 21 Oct 2026): the Orchestrator (Desk) is the only
risk and sizing authority, so this sheet carries levels only and says where sizing comes from.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

_log = logging.getLogger(__name__)

# ATR multiples of the reference stop / target (1:2 reward-to-risk reference levels, not a sizing input).
_STOP_ATR = 2.0
_TARGET_ATR = 4.0
SIZING_SOURCE = "Sizing comes from Ideas (ideas service), the only risk and sizing authority"


def _fetch_live_price_atr(symbol: str) -> tuple[float, float]:
    """The last final close and the Wilder ATR(14) of Kite's day bars (``data_fetcher``, the only candle source,
    T-3745); (0.0, 0.0) when they cannot be read or are too few for an ATR."""
    try:
        from src.services import wilder_indicators as _wi
        from src.services.data_fetcher import fetch_candles
        from src.services.market_data_service import _dataframe_from_candles

        df = _dataframe_from_candles(fetch_candles(symbol))
        if len(df) >= 15:
            close = df["Close"]
            atr = float(_wi.atr(df["High"], df["Low"], close, 14).iloc[-1])  # Wilder ATR (C-003)
            if atr == atr and atr > 0:
                return float(close.iloc[-1]), atr
        _log.info("recommendation: too few Kite day bars for %s to give a price and ATR", symbol)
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
        return {"error": "No price: Kite's day bars could not be read for this symbol", "symbol": symbol}

    atr = atr if atr > 0 else current_price * 0.02  # fallback 2 %

    side = 1.0 if direction == "BUY" else -1.0
    stop_loss = current_price - side * _STOP_ATR * atr
    take_profit = current_price + side * _TARGET_ATR * atr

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
        "sizingBasis":    SIZING_SOURCE,
        "atrUsed":        round(atr, 2),
        "generatedAt":    datetime.now(timezone.utc).isoformat(),
    }
