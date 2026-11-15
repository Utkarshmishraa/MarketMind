"""T-3023: one session's daily facts of an instrument (OHLCV, the SMA-seeded indicators, the rolling highs and lows)
as the ideas equity rules and the backtest selection features read them. The ideas service builds it
(ideas.ideas.equity.daily_contexts); the type lives here so a reader needs no decisions code."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class DailyContext:
    symbol: str
    session: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    # T-369 (C-004): indicator fields are None until the SMA-seeded series has its first value (ema9 after 9 bars,
    # ema20 20, ema50 50, ema200 200, atr 14, macd_hist 34, rsi 15): "not enough history", never a partial number.
    ema9: float | None
    ema20: float | None
    ema50: float | None
    ema200: float | None
    rsi: float | None
    atr: float | None
    macd_hist: float | None
    volume_ratio: float | None
    avg_volume20: float | None
    turnover_cr: float | None
    hh20: float
    hh50: float
    hh252: float
    ll20: float
    ll50: float
    low3: float
    high3: float
    ret20: float | None
    sessions: int
    # T-876: the breakout level over the CONFIGURED lookback (ideas.yaml equity.breakout.lookback_sessions; was the
    # hard-coded 20-session hh20 / ll20 while the reason printed the configured number). None on a hand-built context.
    breakout_high: float | None = None
    breakout_low: float | None = None
    breakout_lookback: int | None = None
    # T-876: sessions behind ``hh252``. It is a 52-week (252-session) high only when 252 sessions were available;
    # otherwise it is the high of the sessions actually held and is named so (``long_high_label``).
    hh252_sessions: int | None = None
    # T-876: the instrument's own price tick from the Kite instrument master (None = unknown: NSE band fallback).
    tick_size: float | None = None

    @property
    def long_high_label(self) -> str:
        """'52-week high' only with 252 sessions of daily history; else 'N-session high' (T-876)."""
        sessions = self.hh252_sessions if self.hh252_sessions is not None else self.sessions
        return "52-week high" if sessions >= LONG_HIGH_SESSIONS else f"{sessions}-session high"


LONG_HIGH_SESSIONS = 252   # NSE trading sessions in a year (the conventional 52-week window)
