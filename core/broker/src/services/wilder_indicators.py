"""The server's numpy/pandas adapter over the ONE indicator implementation, shared/contracts/indicators.py (T-958).

Before T-958 this file held its own Wilder RSI/ATR/ADX, SMA and Supertrend (C-003, 6 Oct 2026); the maths now lives
once in the shared package (the same functions the signal engine, the Orchestrator and the ideas engine use) and this
module only converts: inputs may be lists, numpy arrays or pandas Series; outputs are numpy arrays with NaN where the
shared module says None, or a pandas Series on the input's index when a Series came in.

Definitions (the T-369 indicator audit; independent oracle core/tests/fixtures/indicator_oracle.py):
- RSI: Wilder smoothing (alpha 1/n) seeded with the SMA of the first n gains/losses; first value at index n; 100 when
  the average loss is 0 (all gains AND a flat window: the one flat-price rule, T-958).
- ATR: Wilder RMA of the true range, seeded with the SMA of the first n true ranges (TR[0] = high - low).
- ADX: Wilder summed smoothing of TR/+DM/-DM, DX averaged over the first n values, then Wilder-smoothed.
- EMA: SMA-seeded, alpha 2/(n+1). MACD(12,26,9): TA-Lib seeding. Bollinger: population standard deviation.
- SMA: NaN until a full window exists (never a shorter window).
/opt/core (the mia root) is on PYTHONPATH in the Docker image; a checkout without it loads the same file by path.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

try:
    from shared.contracts import indicators as _mi
except ImportError:  # pragma: no cover - mia root not on sys.path
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("market_contracts_indicators",
                                         Path(__file__).resolve().parents[3] / "shared" / "contracts" / "indicators.py")
    _mi = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_mi)

_IST = timezone(timedelta(hours=5, minutes=30))


def _list(x) -> list[float]:
    return np.asarray(x, dtype=float).tolist()


def _np(values) -> np.ndarray:
    return np.array([np.nan if v is None else v for v in values], dtype=float)


def _wrap(like, out: np.ndarray):
    try:
        import pandas as pd
        if isinstance(like, pd.Series):
            return pd.Series(out, index=like.index)
    except Exception:  # pragma: no cover
        pass
    return out


def sma(values, period: int):
    return _wrap(values, _np(_mi.sma(_list(values), period)))


def ema(values, period: int):
    return _wrap(values, _np(_mi.ema(_list(values), period)))


def rsi(close, period: int = 14):
    return _wrap(close, _np(_mi.rsi(_list(close), period)))


def true_range(high, low, close) -> np.ndarray:
    return np.asarray(_mi.true_range(_list(high), _list(low), _list(close)), dtype=float)


def atr(high, low, close, period: int = 14):
    return _wrap(close, _np(_mi.atr(_list(high), _list(low), _list(close), period)))


def adx(high, low, close, period: int = 14):
    """Returns the ADX series (NaN until 2*period bars exist)."""
    return _wrap(close, _np(_mi.adx(_list(high), _list(low), _list(close), period)))


def macd(close, fast: int = 12, slow: int = 26, signal: int = 9):
    """(line, signal, histogram), each shaped like the input (TA-Lib seeding; NaN while undefined)."""
    line, sig, hist = _mi.macd(_list(close), fast, slow, signal)
    return _wrap(close, _np(line)), _wrap(close, _np(sig)), _wrap(close, _np(hist))


def bollinger(close, period: int = 20, k: float = 2.0):
    """(middle, upper, lower), each shaped like the input; population standard deviation (ddof=0)."""
    mid, up, lo = _mi.bollinger(_list(close), period, k)
    return _wrap(close, _np(mid)), _wrap(close, _np(up)), _wrap(close, _np(lo))


def supertrend(high, low, close, period: int, multiplier: float):   # T-880: no default (each caller names its own)
    """Supertrend (T-954), the Orchestrator's T-875 formula, now the one shared function (T-958). Returns
    (line, direction) numpy arrays, NaN before bar 2 x period; direction 1 = line under price (bullish), -1 = over."""
    line, direction, _ = _mi.supertrend(_list(high), _list(low), _list(close), period, multiplier)
    return _np(line), _np(direction)


def session_vwap(candles: list[dict]) -> np.ndarray:
    """Typical-price VWAP of chart candles ({time (epoch s), high, low, close, volume}), cumulative within each IST
    session date; NaN while the session volume is 0."""
    return _np(_mi.session_vwap([c["high"] for c in candles], [c["low"] for c in candles],
                                [c["close"] for c in candles], [float(c.get("volume") or 0) for c in candles],
                                [datetime.fromtimestamp(c["time"], _IST).date() for c in candles]))
