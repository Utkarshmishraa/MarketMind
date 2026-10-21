"""
Backtest Service — Phase 1.

Replays historical OHLCV data through the existing deterministic signal engine
(derive_signal_from_technicals) to produce win-rate, Sharpe, max-drawdown metrics.

No external AI calls; entirely deterministic.  Uses yfinance only when the local
candle cache is missing, consistent with the rest of the codebase.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from src.services.wealth_db import connect_db, ensure_wealth_schema

try:
    import numpy as np
    import pandas as pd
    _available = True
except ImportError:
    _available = False


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dataframe_from_candles(candles: list[dict]) -> "pd.DataFrame | None":
    if not _available or not candles:
        return None
    rows = []
    for candle in candles:
        rows.append(
            {
                "Date": str(candle.get("date", ""))[:10],
                "Open": float(candle.get("open", 0) or 0),
                "High": float(candle.get("high", 0) or 0),
                "Low": float(candle.get("low", 0) or 0),
                "Close": float(candle.get("close", 0) or 0),
                "Volume": float(candle.get("volume", 0) or 0),
            }
        )
    df = pd.DataFrame(rows)
    df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
    df = df.dropna(subset=["Date", "Close"])
    if df.empty:
        return None
    return df.set_index("Date").sort_index()


def _fetch_ohlcv(symbol: str, start_date: str, end_date: str) -> "pd.DataFrame | None":
    """Fetch OHLCV from cached multi-source candles, with yfinance fallback."""
    if not _available:
        return None
    try:
        from src.services.data_fetcher import fetch_candles

        cached = fetch_candles(symbol)
        df = _dataframe_from_candles(cached)
        if df is not None and not df.empty:
            start_ts = pd.to_datetime(start_date)
            end_ts = pd.to_datetime(end_date)
            df = df[(df.index >= start_ts) & (df.index <= end_ts)]
            if len(df) >= 20:
                return df
    except Exception:
        pass
    try:
        from src.services.market_data import suppress_yf_output
        import yfinance as yf

        for suffix in (".NS", ".BO", ""):
            ticker_sym = symbol + suffix if suffix else symbol
            with suppress_yf_output():
                df = yf.Ticker(ticker_sym).history(start=start_date, end=end_date, auto_adjust=True)
            if df is not None and not df.empty and len(df) >= 20:
                return df
    except Exception:
        pass
    return None


def _compute_indicators(df: "pd.DataFrame") -> dict:
    """Compute the same indicators used by market_data_service.derive_signal_from_technicals."""
    close = df["Close"]
    high  = df["High"]
    low   = df["Low"]
    vol   = df["Volume"]

    rsi_d = close.diff()
    from src.services import wilder_indicators as _wi
    rsi_s = _wi.rsi(close, 14)  # Wilder (C-003)

    ema12  = close.ewm(span=12, adjust=False).mean()
    ema26  = close.ewm(span=26, adjust=False).mean()
    macd_h = (ema12 - ema26) - (ema12 - ema26).ewm(span=9, adjust=False).mean()

    sma20  = close.rolling(20).mean()
    sma50  = close.rolling(50).mean()
    sma200 = close.rolling(200).mean()  # NaN until 200 bars (strict window)
    bb_std = close.rolling(20).std(ddof=0)
    bb_up  = sma20 + 2 * bb_std
    bb_lo  = sma20 - 2 * bb_std

    atr14 = _wi.atr(high, low, close, 14)  # Wilder (C-003)

    vol_ma = vol.rolling(20).mean()

    return {
        "rsi":       rsi_s,
        "macd_hist": macd_h,
        "sma20":     sma20,
        "sma50":     sma50,
        "sma200":    sma200,
        "bb_upper":  bb_up,
        "bb_lower":  bb_lo,
        "atr14":     atr14,
        "vol_ma":    vol_ma,
    }


def _safe(series: "pd.Series", i: int) -> float:
    try:
        v = float(series.iloc[i])
        return v if v == v else 0.0
    except Exception:
        return 0.0


def _signal_on_bar(df: "pd.DataFrame", ind: dict, i: int, params: dict | None = None) -> tuple[str, float]:
    from src.services.market_data_service import derive_signal_from_technicals

    price  = _safe(df["Close"], i)
    hi20   = float(df["High"].iloc[max(0, i-20):i+1].max())
    lo20   = float(df["Low"].iloc[max(0, i-20):i+1].min())
    vol    = _safe(df["Volume"], i)
    vol_ma = _safe(ind["vol_ma"], i) or 1.0

    return derive_signal_from_technicals(
        price        = price,
        rsi          = _safe(ind["rsi"],       i),
        macd_hist    = _safe(ind["macd_hist"], i),
        sma20        = _safe(ind["sma20"],     i),
        sma50        = _safe(ind["sma50"],     i),
        sma200       = _safe(ind["sma200"],    i),
        bb_upper     = _safe(ind["bb_upper"],  i),
        bb_lower     = _safe(ind["bb_lower"],  i),
        support      = lo20,
        resistance   = hi20,
        vol_ratio    = vol / vol_ma,
        pct_change   = ((price / _safe(df["Close"], i - 1)) - 1) * 100 if i > 0 else 0.0,
        params       = params,
    )


def _pct_change(df: "pd.DataFrame", i: int) -> float | None:
    prev = _safe(df["Close"], i - 1) if i > 0 else 0.0
    return ((_safe(df["Close"], i) / prev) - 1) * 100 if prev > 0 else None


def _tech_snapshot(df: "pd.DataFrame", ind: dict, i: int, signal: str, confidence: float) -> dict:
    price = _safe(df["Close"], i)
    return {
        "signal": signal,
        "confidence": confidence,
        "trend": (
            "BULLISH" if price > _safe(ind["sma20"], i) > _safe(ind["sma50"], i) else
            "BEARISH" if price < _safe(ind["sma20"], i) < _safe(ind["sma50"], i) else
            "SIDEWAYS"
        ),
        # C6: the alert gate fails closed without pctChange, so the replayed snapshot carries the day's move.
        "price": {"current": price, "pctChange": _pct_change(df, i)},
        "indicators": {
            "atr": _safe(ind["atr14"], i),
            "volumeRatio": (_safe(df["Volume"], i) / (_safe(ind["vol_ma"], i) or 1.0)),
        },
    }


def _forward_return(df: "pd.DataFrame", i: int, horizon_days: int) -> float | None:
    exit_idx = i + max(1, horizon_days)
    if exit_idx >= len(df):
        return None
    entry_price = _safe(df["Close"], i)
    exit_price = _safe(df["Close"], exit_idx)
    if entry_price <= 0 or exit_price <= 0:
        return None
    return ((exit_price / entry_price) - 1.0) * 100.0


def _calibration_metrics(samples: list[dict]) -> dict:
    if not _available or not samples:
        return {
            "signal_samples": 0,
            "actionable_signals": 0,
            "positive_outcome_rate": 0.0,
            "avg_forward_return_pct": 0.0,
            "avg_actionable_return_pct": 0.0,
        }

    returns = np.array([s["forward_return_pct"] for s in samples], dtype=float)
    actionable = [s for s in samples if s["gate_status"] in {"passed", "downgraded"}]
    actionable_returns = np.array([s["forward_return_pct"] for s in actionable], dtype=float) if actionable else np.array([], dtype=float)
    positives = returns[returns > 0]

    return {
        "signal_samples": len(samples),
        "actionable_signals": len(actionable),
        "positive_outcome_rate": round(float(len(positives) / len(returns)), 4),
        "avg_forward_return_pct": round(float(returns.mean()), 4),
        "avg_actionable_return_pct": round(float(actionable_returns.mean()), 4) if actionable_returns.size else 0.0,
    }


# ─── Core backtest ────────────────────────────────────────────────────────────

def run_backtest(symbol: str, start_date: str, end_date: str, config: dict) -> dict | None:
    """
    Replay daily candles through the signal engine and simulate long-only trades.

    Returns a dict with 'trades' list and 'metrics' dict, or None if data unavailable.
    """
    ensure_wealth_schema()
    if not _available:
        return None

    df = _fetch_ohlcv(symbol, start_date, end_date)
    if df is None or df.empty:
        return None

    df = df.reset_index()
    ind = _compute_indicators(df)
    horizon_days = max(1, int(config.get("horizon_days", 5)))
    signal_params = dict(config.get("signal_params") or {})

    buy_signals  = {"BUY", "BREAKOUT", "BUY WATCH", "SUPPORT REACHED"}
    sell_signals = {"SELL", "BREAKDOWN", "BOOK PROFIT WATCH", "HIGH RISK"}

    trades: list[dict] = []
    signal_samples: list[dict] = []
    position: dict | None = None
    prev_signal = ""

    for i in range(60, len(df)):  # 60-bar warm-up for SMA200
        sig, conf = _signal_on_bar(df, ind, i, params=signal_params)
        tech = _tech_snapshot(df, ind, i, sig, conf)
        from src.services.ticker_intelligence_service import _evaluate_alert_gate
        gate_eval = _evaluate_alert_gate(sig, conf, tech, prev_signal, params=signal_params)
        price  = float(df["Close"].iloc[i])
        bar_dt = str(df.iloc[i, 0])[:10]
        atr    = _safe(ind["atr14"], i)
        fwd_ret = _forward_return(df, i, horizon_days)
        if fwd_ret is not None and sig in (buy_signals | sell_signals | {"WATCH"}):
            direction = -1.0 if sig in sell_signals else 1.0
            signal_samples.append(
                {
                    "date": bar_dt,
                    "signal": sig,
                    "confidence": round(conf, 4),
                    "gate_status": gate_eval["gateStatus"],
                    "forward_return_pct": round(direction * fwd_ret, 4),
                }
            )

        if sig in buy_signals and position is None:
            position = {
                "entry_price":    price,
                "entry_date":     bar_dt,
                "signal_type":    sig,
                "confidence":     conf,
                "gate_status":    gate_eval["gateStatus"],
                "atr_at_entry":   atr,
                "stop_loss":      price - 2 * atr if atr > 0 else price * 0.97,
                "take_profit":    price + 4 * atr if atr > 0 else price * 1.06,
            }
        elif position is not None:
            hit_stop   = price <= position["stop_loss"]
            hit_target = price >= position["take_profit"]
            is_sell    = sig in sell_signals

            if hit_stop or hit_target or is_sell:
                exit_price = price
                pnl        = exit_price - position["entry_price"]
                pnl_pct    = (pnl / position["entry_price"]) * 100
                trades.append({
                    "entry_date":      position["entry_date"],
                    "exit_date":       bar_dt,
                    "entry_price":     round(position["entry_price"], 2),
                    "exit_price":      round(exit_price, 2),
                    "direction":       "BUY",
                    "signal_type":     position["signal_type"],
                    "signal_confidence": round(position["confidence"], 4),
                    "gate_status":     position["gate_status"],
                    "pnl":             round(pnl, 2),
                    "pnl_pct":         round(pnl_pct, 4),
                    "exit_reason":     "stop" if hit_stop else ("target" if hit_target else "signal"),
                })
                position = None
        prev_signal = sig

    # Close any open position at the last bar
    if position is not None:
        exit_price = float(df["Close"].iloc[-1])
        pnl        = exit_price - position["entry_price"]
        pnl_pct    = (pnl / position["entry_price"]) * 100
        trades.append({
            "entry_date":      position["entry_date"],
            "exit_date":       str(df.iloc[-1, 0])[:10],
            "entry_price":     round(position["entry_price"], 2),
            "exit_price":      round(exit_price, 2),
            "direction":       "BUY",
            "signal_type":     position["signal_type"],
            "signal_confidence": round(position["confidence"], 4),
            "gate_status":     position["gate_status"],
            "pnl":             round(pnl, 2),
            "pnl_pct":         round(pnl_pct, 4),
            "exit_reason":     "end_of_period",
        })

    metrics = _compute_metrics(trades)
    metrics.update(_calibration_metrics(signal_samples))
    return {"symbol": symbol, "trades": trades, "metrics": metrics, "signal_samples": signal_samples}


def _compute_metrics(trades: list[dict]) -> dict:
    if not _available or not trades:
        return {
            "total_trades": 0, "win_rate": 0.0, "profit_factor": 0.0,
            "sharpe": 0.0, "max_drawdown": 0.0, "total_pnl_pct": 0.0,
            "avg_pnl_pct": 0.0,
        }

    pnl_pcts    = np.array([t["pnl_pct"] for t in trades], dtype=float)
    wins        = pnl_pcts[pnl_pcts > 0]
    losses      = pnl_pcts[pnl_pcts < 0]
    win_rate    = float(len(wins) / len(pnl_pcts))
    if losses.size > 0:
        pf = float(wins.sum() / abs(losses.sum()))
    else:
        pf = 99.0 if wins.size > 0 else 0.0
    sharpe      = float(pnl_pcts.mean() / (pnl_pcts.std() + 1e-8) * np.sqrt(252))
    cumulative  = np.cumprod(1 + pnl_pcts / 100)
    peak        = np.maximum.accumulate(cumulative)
    drawdown    = (peak - cumulative) / peak
    max_dd      = float(drawdown.max())

    return {
        "total_trades": len(trades),
        "win_rate":       round(win_rate, 4),
        "profit_factor":  round(min(pf, 99.0), 2),
        "sharpe":         round(sharpe, 4),
        "max_drawdown":   round(max_dd, 4),
        "total_pnl_pct":  round(float(pnl_pcts.sum()), 4),
        "avg_pnl_pct":    round(float(pnl_pcts.mean()), 4),
    }


# ─── Persistence ─────────────────────────────────────────────────────────────

def save_backtest(symbol: str, start_date: str, end_date: str,
                  config: dict, result: dict) -> int:
    """Write a backtest run + its trades to SQLite; return the run_id."""
    ensure_wealth_schema()
    with connect_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO backtest_runs (strategy_name, start_date, end_date, symbol, config_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (config.get("strategy_name", "composite"), start_date, end_date,
             symbol, json.dumps(config)),
        )
        run_id = int(cur.lastrowid)
        for t in result.get("trades", []):
            conn.execute(
                """
                INSERT INTO backtest_trades
                (run_id, symbol, entry_date, exit_date, entry_price, exit_price,
                 direction, signal_type, signal_confidence, pnl, pnl_pct)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, symbol, t["entry_date"], t["exit_date"],
                 t["entry_price"], t["exit_price"], t["direction"],
                 t["signal_type"], t["signal_confidence"], t["pnl"], t["pnl_pct"]),
            )
        # Refresh strategy_performance from all backtest_trades for this signal_type
        _refresh_strategy_performance(conn, result.get("trades", []))
        conn.commit()
    return run_id


def _refresh_strategy_performance(conn: sqlite3.Connection, trades: list[dict]) -> None:
    """Update strategy_performance table based on new trades."""
    from collections import defaultdict
    by_type: dict[str, list[float]] = defaultdict(list)
    for t in trades:
        by_type[t["signal_type"]].append(t["pnl_pct"])
    for sig_type, pcts in by_type.items():
        if not _available or not pcts:
            continue
        pcts_arr = np.array(pcts, dtype=float)
        wins     = pcts_arr[pcts_arr > 0]
        losses   = pcts_arr[pcts_arr < 0]
        wr       = float(len(wins) / len(pcts_arr))
        avg_win  = float(wins.mean()) if wins.size > 0 else 2.0
        avg_loss = float(abs(losses.mean())) if losses.size > 0 else 1.0
        awl      = avg_win / avg_loss if avg_loss > 0 else 2.0
        sharpe   = float(pcts_arr.mean() / (pcts_arr.std() + 1e-8) * np.sqrt(252))
        # Fetch existing totals first
        row = conn.execute(
            "SELECT total_trades, winning_trades FROM strategy_performance WHERE strategy_name = ?",
            (sig_type,),
        ).fetchone()
        prev_total = int(row[0]) if row else 0
        prev_wins  = int(row[1]) if row else 0
        new_total  = prev_total + len(pcts_arr)
        new_wins   = prev_wins  + int(len(wins))
        new_wr     = new_wins / new_total if new_total > 0 else wr
        conn.execute(
            """
            INSERT INTO strategy_performance
                (strategy_name, total_trades, winning_trades, win_rate,
                 avg_win_pct, avg_loss_pct, avg_win_loss, sharpe, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT(strategy_name) DO UPDATE SET
                total_trades   = excluded.total_trades,
                winning_trades = excluded.winning_trades,
                win_rate       = excluded.win_rate,
                avg_win_pct    = excluded.avg_win_pct,
                avg_loss_pct   = excluded.avg_loss_pct,
                avg_win_loss   = excluded.avg_win_loss,
                sharpe         = excluded.sharpe,
                updated_at     = excluded.updated_at
            """,
            (sig_type, new_total, new_wins, round(new_wr, 4),
             round(avg_win, 4), round(avg_loss, 4), round(awl, 4), round(sharpe, 4)),
        )


def list_backtest_runs(symbol: str | None = None, limit: int = 20) -> list[dict]:
    ensure_wealth_schema()
    with connect_db() as conn:
        if symbol:
            rows = conn.execute(
                "SELECT id, run_time, strategy_name, start_date, end_date, symbol FROM backtest_runs "
                "WHERE symbol = ? ORDER BY run_time DESC LIMIT ?",
                (symbol.upper(), limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, run_time, strategy_name, start_date, end_date, symbol FROM backtest_runs "
                "ORDER BY run_time DESC LIMIT ?",
                (limit,),
            ).fetchall()
    return [
        {"id": r[0], "runTime": r[1], "strategyName": r[2],
         "startDate": r[3], "endDate": r[4], "symbol": r[5]}
        for r in rows
    ]


def get_backtest_run(run_id: int) -> dict | None:
    ensure_wealth_schema()
    with connect_db() as conn:
        run = conn.execute(
            "SELECT id, run_time, strategy_name, start_date, end_date, symbol, config_json "
            "FROM backtest_runs WHERE id = ?",
            (run_id,),
        ).fetchone()
        if not run:
            return None
        trades = conn.execute(
            "SELECT entry_date, exit_date, entry_price, exit_price, direction, "
            "signal_type, signal_confidence, pnl, pnl_pct FROM backtest_trades WHERE run_id = ?",
            (run_id,),
        ).fetchall()
    trade_dicts = [
        {"entryDate": t[0], "exitDate": t[1], "entryPrice": t[2], "exitPrice": t[3],
         "direction": t[4], "signalType": t[5], "confidence": t[6],
         "pnl": t[7], "pnlPct": t[8]}
        for t in trades
    ]
    config = {}
    try:
        config = json.loads(run[6])
    except Exception:
        pass
    return {
        "id": run[0], "runTime": run[1], "strategyName": run[2],
        "startDate": run[3], "endDate": run[4], "symbol": run[5],
        "config": config, "trades": trade_dicts,
        "metrics": _compute_metrics(
            [{"pnl_pct": t["pnlPct"], "signal_type": t["signalType"]} for t in trade_dicts]
        ),
    }
