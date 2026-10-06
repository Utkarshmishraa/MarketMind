"""
Holding Analysis Service – deterministic technical analysis pipeline.

Computes full TA indicator set, 6 strategies with entry/exit markers,
and a peer comparison summary from daily candle snapshots.
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from src.services.market_config import get_sector_benchmarks
from src.services.market_data import quiet_info, yahoo_symbol_candidates


# ---------------------------------------------------------------------------
# Snapshot helpers
# ---------------------------------------------------------------------------

_CANDLE_DIR = Path(__file__).resolve().parents[4] / "data" / "zerodha"


# Sector benchmark peers — loaded dynamically from market_config (NSE Nifty 500 data).
# Falls back to static defaults when NSE is unreachable.
def _SECTOR_BENCHMARKS() -> dict[str, list[dict]]:
    return get_sector_benchmarks()

_DEFAULT_PEERS = [
    {"symbol": "NIFTY50",  "name": "NIFTY 50 Index",     "sector": "Benchmark"},
    {"symbol": "NIFTYMID", "name": "NIFTY Midcap 100",   "sector": "Benchmark"},
]


def _dynamic_peers(symbol: str, fundamentals: dict | None = None) -> list[dict]:
    """Build peer list from industry classification only.

    Production rule: never derive peers from portfolio holdings, because that
    can mix unrelated names and distort relative-strength evidence.
    """
    try:
        f = fundamentals or {}
        target_sector = str(
            f.get("industry")
            or f.get("sector")
            or ""
        ).strip().upper()
        if not target_sector:
            return _DEFAULT_PEERS

        benchmarks = _SECTOR_BENCHMARKS().get(target_sector, [])
        sector_peers = [
            {
                "symbol": str(peer.get("symbol") or "").upper(),
                "name": str(peer.get("name") or peer.get("symbol") or "").strip(),
                "sector": str(peer.get("sector") or target_sector),
            }
            for peer in benchmarks
            if str(peer.get("symbol") or "").strip().upper() and str(peer.get("symbol") or "").strip().upper() != symbol.upper()
        ]

        if not sector_peers:
            return _DEFAULT_PEERS

        result = sector_peers[:6]
        if all(str(peer.get("sector") or "").lower() != "benchmark" for peer in result):
            result.append({"symbol": "NIFTY50", "name": "NIFTY 50 Index", "sector": "Benchmark"})
        return result[:6]
    except Exception:
        return _DEFAULT_PEERS

_ANALYSIS_SNAPSHOT_PATH = _CANDLE_DIR / "portfolio_analysis_snapshot.json"


def _candle_path(symbol: str) -> Path:
    return _CANDLE_DIR / f"candles_{symbol}_day.json"


def _load_candles(
    symbol: str,
    exchange_hint: str = "",
    instrument_token: int | None = None,
    display_name: str = "",
) -> list[dict]:
    """Load candles from disk cache or auto-fetch from Yahoo Finance / Stooq / NSE."""
    from src.services.data_fetcher import fetch_candles  # lazy — avoids circular import
    return fetch_candles(
        symbol,
        exchange_hint=exchange_hint,
        instrument_token=instrument_token,
        company_name=display_name,
    )


# ---------------------------------------------------------------------------
# Position + fundamentals loading (for Position Intelligence engine)
# ---------------------------------------------------------------------------

def _load_position(symbol: str) -> dict | None:
    """Load the user's position for *symbol* from the holdings snapshot, and
    attach the position's portfolio weight (by invested value)."""
    def _is_active_holding(holding: dict) -> bool:
        quantity = holding.get("quantity")
        if quantity is None:
            return True
        try:
            return float(quantity) > 0
        except (TypeError, ValueError):
            return False

    path = _CANDLE_DIR / "holdings_snapshot.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        holdings = data.get("holdings", data) if isinstance(data, dict) else data
        if not isinstance(holdings, list):
            return None

        total_invested = 0.0
        for h in holdings:
            if not isinstance(h, dict) or not _is_active_holding(h):
                continue
            total_invested += float(h.get("avgPrice", 0) or 0) * float(h.get("quantity", 0) or 0)

        for h in holdings:
            if (
                isinstance(h, dict)
                and _is_active_holding(h)
                and str(h.get("symbol", "")).upper() == symbol.upper()
            ):
                pos = dict(h)
                invested = float(h.get("avgPrice", 0) or 0) * float(h.get("quantity", 0) or 0)
                pos["_portfolioWeightPct"] = (
                    round(invested / total_invested * 100, 1) if total_invested > 0 else None
                )
                return pos
        return None
    except Exception:
        return None


# Process-lifetime cache so we don't re-hit yfinance on every modal open.
_FUND_CACHE: dict[str, dict] = {}


def _load_fundamentals(symbol: str, exchange_hint: str = "") -> dict | None:
    """Best-effort fundamentals from yfinance .info (guarded, cached, non-blocking).

    Returns None if yfinance is unavailable or the lookup fails — the Position
    Intelligence engine treats missing fundamentals as `na` checks.
    """
    key = f"{symbol.upper()}:{str(exchange_hint or '').upper()}"
    if key in _FUND_CACHE:
        return _FUND_CACHE[key]
    try:
        import yfinance as yf
    except ImportError:
        return None

    info: dict = {}
    for candidate_symbol in yahoo_symbol_candidates(symbol, exchange_hint):
        try:
            candidate = quiet_info(yf.Ticker(candidate_symbol))
            if candidate.get("regularMarketPrice") or candidate.get("trailingPE") or candidate.get("returnOnEquity"):
                info = candidate
                break
        except Exception:
            continue
    if info:
        _FUND_CACHE[key] = info
    return info or None


# ---------------------------------------------------------------------------
# Core TA helpers (numpy only, no ta-lib needed)
# ---------------------------------------------------------------------------

def _ema(prices: np.ndarray, period: int) -> np.ndarray:
    k = 2.0 / (period + 1)
    out = np.full_like(prices, np.nan)
    # seed with first valid SMA
    if len(prices) < period:
        return out
    out[period - 1] = np.mean(prices[:period])
    for i in range(period, len(prices)):
        out[i] = prices[i] * k + out[i - 1] * (1 - k)
    return out


def _sma(prices: np.ndarray, period: int) -> np.ndarray:
    out = np.full_like(prices, np.nan)
    for i in range(period - 1, len(prices)):
        out[i] = np.mean(prices[i - period + 1 : i + 1])
    return out


def _rsi(prices: np.ndarray, period: int = 14) -> np.ndarray:
    out = np.full_like(prices, np.nan)
    if len(prices) < period + 1:
        return out
    deltas = np.diff(prices)
    gain = np.where(deltas > 0, deltas, 0.0)
    loss = np.where(deltas < 0, -deltas, 0.0)
    avg_gain = np.mean(gain[:period])
    avg_loss = np.mean(loss[:period])
    def _val(ag, al):
        if al == 0:
            return np.nan if ag == 0 else 100.0  # flat window: undefined, not 50
        return 100 - (100 / (1 + ag / al))

    out[period] = _val(avg_gain, avg_loss)  # first value uses the SMA seed only (Wilder)
    for i in range(period + 1, len(prices)):
        avg_gain = (avg_gain * (period - 1) + gain[i - 1]) / period
        avg_loss = (avg_loss * (period - 1) + loss[i - 1]) / period
        out[i] = _val(avg_gain, avg_loss)
    return out


def _macd(prices: np.ndarray, fast=12, slow=26, signal=9):
    ema_fast = _ema(prices, fast)
    ema_slow = _ema(prices, slow)
    macd_line = ema_fast - ema_slow
    # signal only where macd is valid
    valid = np.where(~np.isnan(macd_line))[0]
    signal_line = np.full_like(prices, np.nan)
    if len(valid) >= signal:
        vals = macd_line[valid]
        sig_vals = _ema(vals, signal)
        for j, idx in enumerate(valid):
            signal_line[idx] = sig_vals[j]
    histogram = macd_line - signal_line
    return macd_line, signal_line, histogram


def _weekly_close_series(dates: list[str], closes: np.ndarray) -> np.ndarray:
    """Aggregate daily closes into week-ending closes (Fri-aligned)."""
    if not dates or len(dates) != len(closes):
        return np.array([], dtype=float)
    weekly: dict[str, float] = {}
    for idx, date_text in enumerate(dates):
        if not date_text:
            continue
        # Input dates are ISO-like; week key uses ISO year-week.
        dt = datetime.fromisoformat(str(date_text).replace("Z", "+00:00"))
        week_key = f"{dt.isocalendar().year:04d}-W{dt.isocalendar().week:02d}"
        weekly[week_key] = float(closes[idx])
    return np.array(list(weekly.values()), dtype=float)


def _bollinger(prices: np.ndarray, period=20, std_dev=2.0):
    mid = _sma(prices, period)
    upper = np.full_like(prices, np.nan)
    lower = np.full_like(prices, np.nan)
    for i in range(period - 1, len(prices)):
        s = np.std(prices[i - period + 1 : i + 1], ddof=0)
        upper[i] = mid[i] + std_dev * s
        lower[i] = mid[i] - std_dev * s
    return upper, mid, lower


def _atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, period=14) -> np.ndarray:
    n = len(close)
    tr = np.zeros(n)
    for i in range(1, n):
        hl = high[i] - low[i]
        hc = abs(high[i] - close[i - 1])
        lc = abs(low[i] - close[i - 1])
        tr[i] = max(hl, hc, lc)
    tr[0] = high[0] - low[0]
    out = np.full(n, np.nan)
    out[period - 1] = np.mean(tr[:period])
    for i in range(period, n):
        out[i] = (out[i - 1] * (period - 1) + tr[i]) / period
    return out


def _supertrend(
    high: np.ndarray, low: np.ndarray, close: np.ndarray, period=10, multiplier=3.0
):
    atr = _atr(high, low, close, period)
    n = len(close)
    upper_band = np.full(n, np.nan)
    lower_band = np.full(n, np.nan)
    trend = np.full(n, np.nan)  # 1 = bullish, -1 = bearish

    for i in range(period - 1, n):
        hl2 = (high[i] + low[i]) / 2
        upper_band[i] = hl2 + multiplier * atr[i]
        lower_band[i] = hl2 - multiplier * atr[i]

    for i in range(period, n):
        # Adjust bands
        if not np.isnan(lower_band[i - 1]):
            if lower_band[i] < lower_band[i - 1]:
                lower_band[i] = lower_band[i - 1]
        if not np.isnan(upper_band[i - 1]):
            if upper_band[i] > upper_band[i - 1]:
                upper_band[i] = upper_band[i - 1]

        if np.isnan(trend[i - 1]):
            trend[i] = 1.0 if close[i] > upper_band[i] else -1.0
        elif trend[i - 1] == -1.0:
            trend[i] = 1.0 if close[i] > upper_band[i] else -1.0
        else:
            trend[i] = -1.0 if close[i] < lower_band[i] else 1.0

    return trend, lower_band, upper_band


# ---------------------------------------------------------------------------
# Strategy generators  (return list of signal dicts {date, signal, price})
# ---------------------------------------------------------------------------

def _sig_ema_cross(dates, close, ema9, ema21):
    """Strategy 1: 9/21 EMA crossover."""
    signals = []
    for i in range(1, len(close)):
        if np.isnan(ema9[i]) or np.isnan(ema21[i]):
            continue
        was_below = not np.isnan(ema9[i-1]) and ema9[i-1] <= ema21[i-1]
        was_above = not np.isnan(ema9[i-1]) and ema9[i-1] >= ema21[i-1]
        if was_below and ema9[i] > ema21[i]:
            signals.append({"date": dates[i], "signal": "BUY",  "price": float(close[i]), "note": "9-EMA crossed above 21-EMA"})
        elif was_above and ema9[i] < ema21[i]:
            signals.append({"date": dates[i], "signal": "SELL", "price": float(close[i]), "note": "9-EMA crossed below 21-EMA"})
    return signals


def _sig_bollinger_mean_reversion(dates, close, upper, lower):
    """Strategy 2: Bollinger Band Mean Reversion."""
    signals = []
    in_oversold = False
    in_overbought = False
    for i in range(len(close)):
        if np.isnan(upper[i]) or np.isnan(lower[i]):
            continue
        if close[i] <= lower[i] and not in_oversold:
            in_oversold = True
            in_overbought = False
            signals.append({"date": dates[i], "signal": "BUY", "price": float(close[i]), "note": "Price touched lower Bollinger Band (oversold zone)"})
        elif close[i] >= upper[i] and not in_overbought:
            in_overbought = True
            in_oversold = False
            signals.append({"date": dates[i], "signal": "SELL", "price": float(close[i]), "note": "Price touched upper Bollinger Band (overbought zone)"})
        elif lower[i] < close[i] < upper[i]:
            in_oversold = False
            in_overbought = False
    return signals


def _sig_rsi_extremes(dates, close, rsi, ema50, oversold=30, overbought=70):
    """Strategy 3: RSI + EMA50 filter."""
    signals = []
    prev_rsi = None
    for i in range(len(close)):
        if np.isnan(rsi[i]) or np.isnan(ema50[i]):
            prev_rsi = rsi[i] if not np.isnan(rsi[i]) else prev_rsi
            continue
        if prev_rsi is not None:
            if prev_rsi < oversold and rsi[i] >= oversold:
                signals.append({"date": dates[i], "signal": "BUY", "price": float(close[i]), "note": f"RSI crossed above {oversold} from oversold; price above EMA50" if close[i] >= ema50[i] else f"RSI crossed above {oversold} (below EMA50 – weak signal)"})
            elif prev_rsi > overbought and rsi[i] <= overbought:
                signals.append({"date": dates[i], "signal": "SELL", "price": float(close[i]), "note": f"RSI crossed below {overbought} from overbought"})
        prev_rsi = rsi[i]
    return signals


def _sig_macd_cross(dates, close, macd_line, signal_line):
    """Strategy 4: MACD line / signal line crossover."""
    signals = []
    for i in range(1, len(close)):
        if np.isnan(macd_line[i]) or np.isnan(signal_line[i]):
            continue
        if np.isnan(macd_line[i-1]) or np.isnan(signal_line[i-1]):
            continue
        was_below = macd_line[i-1] <= signal_line[i-1]
        was_above = macd_line[i-1] >= signal_line[i-1]
        if was_below and macd_line[i] > signal_line[i]:
            signals.append({"date": dates[i], "signal": "BUY",  "price": float(close[i]), "note": "MACD crossed above signal line"})
        elif was_above and macd_line[i] < signal_line[i]:
            signals.append({"date": dates[i], "signal": "SELL", "price": float(close[i]), "note": "MACD crossed below signal line"})
    return signals


def _sig_supertrend(dates, close, trend):
    """Strategy 5: Supertrend flip."""
    signals = []
    for i in range(1, len(close)):
        if np.isnan(trend[i]) or np.isnan(trend[i-1]):
            continue
        if trend[i-1] == -1 and trend[i] == 1:
            signals.append({"date": dates[i], "signal": "BUY",  "price": float(close[i]), "note": "Supertrend flipped bullish"})
        elif trend[i-1] == 1 and trend[i] == -1:
            signals.append({"date": dates[i], "signal": "SELL", "price": float(close[i]), "note": "Supertrend flipped bearish"})
    return signals


def _sig_dual_ema_rsi(dates, close, ema50, ema200, rsi):
    """Strategy 6: Golden/death cross 50/200 EMA filtered by RSI."""
    signals = []
    for i in range(1, len(close)):
        if np.isnan(ema50[i]) or np.isnan(ema200[i]) or np.isnan(rsi[i]):
            continue
        if np.isnan(ema50[i-1]) or np.isnan(ema200[i-1]):
            continue
        was_below = ema50[i-1] <= ema200[i-1]
        was_above = ema50[i-1] >= ema200[i-1]
        if was_below and ema50[i] > ema200[i] and rsi[i] > 50:
            signals.append({"date": dates[i], "signal": "BUY",  "price": float(close[i]), "note": "Golden Cross (EMA50 > EMA200) with RSI above 50"})
        elif was_above and ema50[i] < ema200[i] and rsi[i] < 50:
            signals.append({"date": dates[i], "signal": "SELL", "price": float(close[i]), "note": "Death Cross (EMA50 < EMA200) with RSI below 50"})
    return signals


# ---------------------------------------------------------------------------
# Strategy back-test P&L
# ---------------------------------------------------------------------------

def _backtest(signals: list[dict], last_close: float) -> dict:
    trades = []
    open_trade = None
    for sig in signals:
        if sig["signal"] == "BUY" and open_trade is None:
            open_trade = {"entry": sig["price"], "entryDate": sig["date"]}
        elif sig["signal"] == "SELL" and open_trade is not None:
            entry = open_trade["entry"]
            exit_p = sig["price"]
            pnl_pct = round((exit_p - entry) / entry * 100, 2)
            trades.append({"entry": entry, "exit": exit_p, "pnlPct": pnl_pct,
                           "entryDate": open_trade["entryDate"], "exitDate": sig["date"]})
            open_trade = None
    # open trade
    open_pnl = None
    if open_trade:
        open_pnl = round((last_close - open_trade["entry"]) / open_trade["entry"] * 100, 2)

    wins = [t for t in trades if t["pnlPct"] > 0]
    losses = [t for t in trades if t["pnlPct"] <= 0]
    total_return = sum(t["pnlPct"] for t in trades)
    win_rate = round(len(wins) / len(trades) * 100, 1) if trades else 0.0
    reliability = "HIGH" if len(trades) >= 30 else "MEDIUM" if len(trades) >= 10 else "LOW"

    gross_profit = sum(t["pnlPct"] for t in wins)
    gross_loss = abs(sum(t["pnlPct"] for t in losses))
    profit_factor = round(gross_profit / gross_loss, 2) if gross_loss > 0 else (None if gross_profit <= 0 else 99.0)
    avg_winner = round(gross_profit / len(wins), 2) if wins else None
    avg_loser = round(sum(t["pnlPct"] for t in losses) / len(losses), 2) if losses else None
    win_prob = len(wins) / len(trades) if trades else 0.0
    expectancy = None
    if trades and avg_winner is not None and avg_loser is not None:
        expectancy = round(win_prob * avg_winner + (1.0 - win_prob) * avg_loser, 2)

    equity = 100.0
    peak = 100.0
    max_drawdown = 0.0
    returns = [float(t["pnlPct"]) for t in trades]
    for ret in returns:
        equity *= (1.0 + ret / 100.0)
        peak = max(peak, equity)
        if peak > 0:
            drawdown = (equity - peak) / peak * 100.0
            max_drawdown = min(max_drawdown, drawdown)

    sharpe = None
    if len(returns) >= 2:
        mean_ret = float(np.mean(returns))
        std_ret = float(np.std(returns, ddof=1))
        if std_ret > 1e-9:
            sharpe = round((mean_ret / std_ret) * float(np.sqrt(len(returns))), 2)

    return {
        "trades": trades[-10:],          # last 10 for display
        "totalTrades": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "winRate": win_rate,
        "reliability": reliability,
        "totalReturnPct": round(total_return, 2),
        "profitFactor": profit_factor,
        "avgWinnerPct": avg_winner,
        "avgLoserPct": avg_loser,
        "expectancyPct": expectancy,
        "maxDrawdownPct": round(abs(max_drawdown), 2),
        "sharpe": sharpe,
        "openTradePnlPct": open_pnl,
        "openTrade": open_trade,
    }


# ---------------------------------------------------------------------------
# Support / resistance (basic pivot method)
# ---------------------------------------------------------------------------

def _support_resistance(high, low, close, lookback=20):
    levels = []
    n = len(close)
    for i in range(lookback, n - lookback):
        if high[i] == max(high[i - lookback: i + lookback + 1]):
            levels.append({"price": float(high[i]), "type": "resistance"})
        if low[i] == min(low[i - lookback: i + lookback + 1]):
            levels.append({"price": float(low[i]), "type": "support"})
    # de-dup within 1%
    seen, out = [], []
    for lv in sorted(levels, key=lambda x: x["price"]):
        if not any(abs(lv["price"] - s) / max(s, 1) < 0.01 for s in seen):
            out.append(lv)
            seen.append(lv["price"])
    return out


def _active_levels_from_sr(sr_levels: list[dict], price: float) -> tuple[float | None, float | None]:
    supports = sorted(
        {
            float(level.get("price"))
            for level in sr_levels
            if level.get("price") is not None and float(level.get("price")) <= price
        }
    )
    resistances = sorted(
        {
            float(level.get("price"))
            for level in sr_levels
            if level.get("price") is not None and float(level.get("price")) > price
        }
    )
    support = round(supports[-1], 2) if supports else None
    resistance = round(resistances[0], 2) if resistances else None
    return support, resistance


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_holding_analysis(
    symbol: str,
    exchange_hint: str = "",
    instrument_token: int | None = None,
    display_name: str = "",
    position_override: dict | None = None,
) -> dict:
    bars = _load_candles(
        symbol,
        exchange_hint=exchange_hint,
        instrument_token=instrument_token,
        display_name=display_name,
    )
    if not bars:
        return {"error": f"No candle data for {symbol}"}

    dates = [b["date"] for b in bars]
    opens  = np.array([float(b["open"])   for b in bars], dtype=float)
    highs  = np.array([float(b["high"])   for b in bars], dtype=float)
    lows   = np.array([float(b["low"])    for b in bars], dtype=float)
    closes = np.array([float(b["close"])  for b in bars], dtype=float)
    volumes= np.array([float(b["volume"]) for b in bars], dtype=float)

    n = len(closes)

    # ─ Indicators ─────────────────────────────────────────────────────────
    ema9   = _ema(closes, 9)
    ema21  = _ema(closes, 21)
    ema50  = _ema(closes, 50)
    ema200 = _ema(closes, 200)
    rsi14  = _rsi(closes, 14)
    macd_line, sig_line, macd_hist = _macd(closes)
    bb_upper, bb_mid, bb_lower = _bollinger(closes)
    atr14  = _atr(highs, lows, closes, 14)
    vol_ma20 = _sma(volumes, 20)
    st_trend, st_lower, st_upper = _supertrend(highs, lows, closes)

    # ─ Strategies ─────────────────────────────────────────────────────────
    strat_ema_cross        = _sig_ema_cross(dates, closes, ema9, ema21)
    strat_bb_revert        = _sig_bollinger_mean_reversion(dates, closes, bb_upper, bb_lower)
    strat_rsi              = _sig_rsi_extremes(dates, closes, rsi14, ema50)
    strat_macd             = _sig_macd_cross(dates, closes, macd_line, sig_line)
    strat_supertrend       = _sig_supertrend(dates, closes, st_trend)
    strat_golden_cross     = _sig_dual_ema_rsi(dates, closes, ema50, ema200, rsi14)

    last = float(closes[-1])
    live_price: float | None = None
    live_source = "candle"
    try:
        from src.services.live_prices_service import get_live_prices as _get_lp
        lp_result = _get_lp([symbol])
        if lp_result.get("source") != "none" and lp_result.get("prices"):
            p = lp_result["prices"][0]
            if p.get("ohlcFresh") and p.get("ltp", 0) > 0:
                live_price = float(p["ltp"])
                live_source = lp_result["source"]
                last = live_price  # use live price for open-trade P&L and summary
    except Exception:
        pass

    strategies = [
        {
            "id": "ema_cross",
            "name": "EMA Crossover (9/21)",
            "description": "Buy when the 9-period EMA crosses above the 21-period EMA. Sell on the reverse cross. Classic trend-following strategy.",
            "signals": strat_ema_cross,
            "backtest": _backtest(strat_ema_cross, last),
        },
        {
            "id": "bb_mean_revert",
            "name": "Bollinger Band Mean Reversion",
            "description": "Buy when price touches the lower Bollinger Band (2σ). Sell at the upper band. Works well in ranging markets.",
            "signals": strat_bb_revert,
            "backtest": _backtest(strat_bb_revert, last),
        },
        {
            "id": "rsi_ema",
            "name": "RSI Extremes + EMA50 Filter",
            "description": "Buy when RSI exits oversold (<30) territory and price is above EMA50. Sell when RSI exits overbought (>70). Combines momentum and trend.",
            "signals": strat_rsi,
            "backtest": _backtest(strat_rsi, last),
        },
        {
            "id": "macd_cross",
            "name": "MACD Signal Cross",
            "description": "Buy when the MACD line crosses above the signal line. Sell on reverse. A lagging trend-confirmation strategy.",
            "signals": strat_macd,
            "backtest": _backtest(strat_macd, last),
        },
        {
            "id": "supertrend",
            "name": "Supertrend (10,3)",
            "description": "ATR-based trailing stop strategy. Buy when price crosses above the Supertrend line. Sell when it crosses below.",
            "signals": strat_supertrend,
            "backtest": _backtest(strat_supertrend, last),
        },
        {
            "id": "golden_cross",
            "name": "Golden/Death Cross (EMA 50/200)",
            "description": "Long-term strategy. Buy on Golden Cross (EMA50 > EMA200) + RSI > 50. Sell on Death Cross + RSI < 50.",
            "signals": strat_golden_cross,
            "backtest": _backtest(strat_golden_cross, last),
        },
    ]

    # ─ Candle series (full, for chart) ────────────────────────────────────
    def _f(v):
        return None if (v is None or (isinstance(v, float) and math.isnan(v))) else round(float(v), 4)

    candles = []
    for i in range(n):
        candles.append({
            "date":     dates[i],
            "open":     float(opens[i]),
            "high":     float(highs[i]),
            "low":      float(lows[i]),
            "close":    float(closes[i]),
            "volume":   float(volumes[i]),
            "ema9":     _f(ema9[i]),
            "ema21":    _f(ema21[i]),
            "ema50":    _f(ema50[i]),
            "ema200":   _f(ema200[i]),
            "rsi":      _f(rsi14[i]),
            "macd":     _f(macd_line[i]),
            "macdSig":  _f(sig_line[i]),
            "macdHist": _f(macd_hist[i]),
            "bbUpper":  _f(bb_upper[i]),
            "bbMid":    _f(bb_mid[i]),
            "bbLower":  _f(bb_lower[i]),
            "volMa20":  _f(vol_ma20[i]),
            "atr":      _f(atr14[i]),
            "stTrend":  _f(st_trend[i]),
            "stLine":   _f(st_lower[i]) if (not math.isnan(st_trend[i]) if not (st_trend[i] is None) else True) and st_trend[i] == 1 else _f(st_upper[i]),
        })

    # ─ SR levels ──────────────────────────────────────────────────────────
    sr_levels = _support_resistance(highs, lows, closes)

    # ─ Summary stats ──────────────────────────────────────────────────────
    valid_rsi = [x for x in rsi14 if not math.isnan(x)]
    cur_rsi   = valid_rsi[-1] if valid_rsi else None
    valid_macd_h = [x for x in macd_hist if not math.isnan(x)]
    cur_hist  = valid_macd_h[-1] if valid_macd_h else None
    cur_st    = None
    for v in reversed(st_trend):
        if not math.isnan(v):
            cur_st = int(v)
            break

    trend_str = "bullish" if cur_st == 1 else "bearish" if cur_st == -1 else "neutral"
    rsi_label = "oversold" if (cur_rsi is not None and cur_rsi < 30) else \
                "overbought" if (cur_rsi is not None and cur_rsi > 70) else "neutral"
    weekly_close = _weekly_close_series(dates, closes)
    weekly_rsi_arr = _rsi(weekly_close, 14) if len(weekly_close) >= 15 else np.array([], dtype=float)
    weekly_valid = [x for x in weekly_rsi_arr if not math.isnan(x)] if len(weekly_rsi_arr) else []
    weekly_rsi = _f(weekly_valid[-1]) if weekly_valid else None

    summary = {
        "lastClose":     last,
        "candleClose":   float(closes[-1]),
        "livePrice":     live_price,
        "priceSource":   live_source,
        "high52w":       float(np.max(highs)),
        "low52w":        float(np.min(lows)),
        "avgVolume20d":  float(np.nanmean(vol_ma20[-20:])) if n >= 20 else float(np.mean(volumes)),
        "currentRsi":    _f(cur_rsi),
        "weeklyRsi":     weekly_rsi,
        "rsiLabel":      rsi_label,
        "rsiContexts": {
            "daily": {
                "timeframe": "1D",
                "period": 14,
                "value": _f(cur_rsi),
                "source": "holding_analysis_daily_candles",
                "asOf": dates[-1],
            },
            "weekly": {
                "timeframe": "1W",
                "period": 14,
                "value": weekly_rsi,
                "source": "holding_analysis_weekly_aggregation",
                "asOf": dates[-1],
            },
        },
        "currentMacdHist": _f(cur_hist),
        "supertrend":    trend_str,
        "ema9":          _f(ema9[-1]),
        "ema21":         _f(ema21[-1]),
        "ema50":         _f(ema50[-1]),
        "ema200":        _f(ema200[-1]),
        "atr":           _f(atr14[-1]),
        "drawdownFromHighPct": round((last - float(np.max(highs))) / float(np.max(highs)) * 100, 2),
        "totalBars":     n,
        "fromDate":      dates[0],
        "toDate":        dates[-1],
    }

    # ─ Position Intelligence (portfolio-manager decision engine) ─────────
    from src.services.position_intelligence import build_position_intelligence
    from src.services.decision_evidence_service import collect_decision_evidence
    position = position_override if position_override is not None else _load_position(symbol)
    fundamentals = _load_fundamentals(symbol, exchange_hint)
    # ─ Peers (industry-classification benchmarks only) ───────────────────
    peers = _dynamic_peers(symbol, fundamentals)
    decision_evidence = collect_decision_evidence(symbol, candles, peers, strategies, fundamentals=fundamentals)
    position_intelligence = build_position_intelligence(
        symbol=symbol,
        summary=summary,
        strategies=strategies,
        sr_levels=sr_levels,
        peers=peers,
        candles=candles,
        position=position,
        fundamentals=fundamentals,
        decision_evidence=decision_evidence,
    )

    technical_snapshot = {}
    try:
        from src.services.market_data_service import analyze_ticker

        snapshot = analyze_ticker(symbol, exchange=exchange_hint)
        if isinstance(snapshot, dict) and not snapshot.get("error"):
            technical_snapshot = snapshot
    except Exception:
        technical_snapshot = {}

    fallback_support, fallback_resistance = _active_levels_from_sr(sr_levels, float(last))
    decision_panel_analysis = dict(technical_snapshot) if technical_snapshot else {
        "symbol": symbol,
        "exchange": exchange_hint.upper(),
        "price": {
            "current": float(last),
            "dayHigh": float(highs[-1]),
            "dayLow": float(lows[-1]),
            "pctChange": round((float(closes[-1]) - float(closes[-2])) / float(closes[-2]) * 100, 2) if len(closes) > 1 and float(closes[-2]) else 0.0,
            "high52w": summary.get("high52w"),
            "low52w": summary.get("low52w"),
        },
        "indicators": {
            "rsi": summary.get("currentRsi"),
            "rsiWeekly": summary.get("weeklyRsi"),
            "macd": {"histogram": summary.get("currentMacdHist")},
            "atr": summary.get("atr"),
            "sma20": summary.get("ema21"),
            "sma200": summary.get("ema200"),
        },
        "levels": {
            "support": fallback_support,
            "resistance": fallback_resistance,
        },
        "signal": "WATCH",
        "confidence": 0.5,
    }
    decision_panel_analysis["rsiContexts"] = decision_panel_analysis.get("rsiContexts") or summary.get("rsiContexts")
    decision_panel_analysis["positionDecision"] = {
        "recommendation": position_intelligence.get("recommendation"),
        "recommendationLabel": position_intelligence.get("recommendationLabel"),
        "suggestedAction": position_intelligence.get("suggestedAction"),
        "confidence": position_intelligence.get("confidence"),
        "confidenceModel": position_intelligence.get("confidenceModel"),
        "hasActivePosition": bool(position_intelligence.get("hasActivePosition")),
        "positionContext": position_intelligence.get("positionContext"),
        "addMoreZone": position_intelligence.get("addMoreZone"),
        "exitLevel": position_intelligence.get("exitLevel"),
        "targets": position_intelligence.get("targets"),
        "actionLevel": position_intelligence.get("actionLevel"),
    }
    decision_panel_analysis["positionIntelligence"] = position_intelligence

    return {
        "symbol":     symbol,
        "candles":    candles,
        "summary":    summary,
        "srLevels":   sr_levels,
        "strategies": strategies,
        "peers":      peers,
        "positionIntelligence": position_intelligence,
        "decisionPanelAnalysis": decision_panel_analysis,
        "livePrice":  live_price,
        "priceSource": live_source,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
    }
