"""Research tables over cached Kite history (replay_lab/data/history). Read-only.

    python -m backtest.tools.inspect_history AZAD --interval day --rows 40
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2508: the data keeps its folder (core/replay_lab/data)

import numpy as np
import pandas as pd

HISTORY_DIR = BACKTEST_DATA_DIR / "history"


def load(symbol: str, interval: str) -> pd.DataFrame:
    payload = json.loads((HISTORY_DIR / f"{symbol.replace(' ', '_')}_{interval}.json").read_text(encoding="utf-8"))
    rows = payload["candles"]
    frame = pd.DataFrame([r[:6] + ([r[6]] if len(r) > 6 else [0]) for r in rows],
                         columns=["ts", "open", "high", "low", "close", "volume", "oi"])
    frame["ts"] = pd.to_datetime(frame["ts"])
    return frame.set_index("ts")


def wilder(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(alpha=1 / period, adjust=False).mean()


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    close, high, low = out["close"], out["high"], out["low"]
    for span in (9, 20, 50, 200):
        out[f"ema{span}"] = close.ewm(span=span, adjust=False).mean()
    delta = close.diff()
    gain, loss = wilder(delta.clip(lower=0), 14), wilder(-delta.clip(upper=0), 14)
    out["rsi"] = 100 - 100 / (1 + gain / loss.replace(0, np.nan))
    prev_close = close.shift()
    tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    out["atr"] = wilder(tr, 14)
    out["vol20"] = out["volume"].rolling(20).mean().shift()
    out["vratio"] = out["volume"] / out["vol20"]
    out["hh20"] = high.rolling(20).max().shift()
    out["hh50"] = high.rolling(50).max().shift()
    out["ll20"] = low.rolling(20).min().shift()
    out["hh252"] = high.rolling(252, min_periods=120).max().shift()
    out["chg%"] = close.pct_change() * 100
    out["rng_pos"] = (close - low) / (high - low).replace(0, np.nan)
    macd = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    out["macd_h"] = macd - macd.ewm(span=9, adjust=False).mean()
    up, down = high.diff(), -low.diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=out.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=out.index)
    atr = wilder(tr, 14)
    plus_di = 100 * wilder(plus_dm, 14) / atr
    minus_di = 100 * wilder(minus_dm, 14) / atr
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    out["adx"] = wilder(dx, 14)
    out["+di"], out["-di"] = plus_di, minus_di
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("symbol")
    parser.add_argument("--interval", default="day")
    parser.add_argument("--rows", type=int, default=40)
    parser.add_argument("--start")
    parser.add_argument("--end")
    parser.add_argument("--raw", action="store_true", help="OHLCV/OI only")
    args = parser.parse_args()
    df = load(args.symbol, args.interval)
    if not args.raw:
        df = add_indicators(df)
    if args.start:
        df = df[df.index >= pd.Timestamp(args.start, tz=df.index.tz)]
    if args.end:
        df = df[df.index <= pd.Timestamp(args.end, tz=df.index.tz)]
    cols = (["open", "high", "low", "close", "volume", "oi"] if args.raw else
            ["open", "high", "low", "close", "chg%", "vratio", "ema9", "ema20", "ema50", "ema200", "rsi", "atr",
             "adx", "+di", "-di", "macd_h", "hh20", "hh50", "ll20", "hh252", "rng_pos"])
    with pd.option_context("display.width", 260, "display.max_columns", 40, "display.max_rows", 500,
                           "display.float_format", lambda v: f"{v:,.2f}"):
        print(df[cols].tail(args.rows).to_string())


if __name__ == "__main__":
    main()
