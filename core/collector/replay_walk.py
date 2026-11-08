"""The signal engine's closed-bar walk, shared by every offline replay (T-3021).

``walk_contexts`` feeds closed 5m / 15m / 60m bars through the SAME ``IndicatorSeries`` the live service uses and yields
each 5m bar's ``MarketContext`` exactly as service._on_5m builds it: the latest CLOSED higher-timeframe snapshots at that
5m close, the arming lookback, the previous-day close. Pure: no clock, no store, no network. Readers:
``collector.replay_report`` (the descriptive T-246 replay) and ``backtest.core.ema44`` (the 44 EMA backtest family), so
neither holds a copy of the walk. The decision itself stays ``rules.evaluate`` / ``state.step``.
"""
from __future__ import annotations

from collections import deque
from datetime import date, datetime, timedelta
from typing import Callable, Iterator, Optional, Sequence

from shared.contracts.engine_bars import resample

from .bars import BUCKET_GRID, TF_MINUTES, _Row, _combine, clipped_end, in_session, to_ist
from .indicators import IndicatorSeries
from .types import Bar, MarketContext, Snapshot

BAR_MINUTES = 5


def roll_up(bars5: Sequence[Bar], tf: str) -> list[Bar]:
    """Complete ``tf`` bars from closed 5-minute bars, on the engine's own 09:15 grid through the one resampler (T-3248:
    ``bars.BUCKET_GRID``; each bucket clipped at the close, ``bars.clipped_end``). For a history held only as 5-minute
    bars (the long backtest series); ``bars.aggregate`` does the same from 1-minute bars. A bucket missing any of its
    5-minute bars is no bar (fail closed)."""
    step = timedelta(minutes=BAR_MINUTES)
    rows = [_Row(b, to_ist(b.ts_open)) for b in sorted(bars5, key=lambda x: x.ts_open) if in_session(to_ist(b.ts_open))]
    out = []
    for bucket in resample(rows, TF_MINUTES[tf], BUCKET_GRID):
        start, group = bucket.at, [r.bar for r in bucket.rows]
        want = int((clipped_end(start, tf) - start) / step)
        if len(group) == want and all(to_ist(b.ts_open) == start + i * step for i, b in enumerate(group)):
            combined = _combine(group[0].symbol, tf, start, group)
            out.append(Bar(combined.symbol, tf, start, combined.o, combined.h, combined.l, combined.c, combined.v,
                           combined.source, combined.n_ticks, True))
    return out


def walk_contexts(symbol: str, bars5: Sequence[Bar], bars15: Sequence[Bar], bars60: Sequence[Bar], cfg,
                  pdc_of: Callable[[date], Optional[float]], has_volume: bool
                  ) -> Iterator[tuple[Bar, datetime, Snapshot, MarketContext]]:
    """(5m bar, its close, its snapshot, its context), oldest first. ``pdc_of(day)``: the previous session's close."""
    ind, rules, k = cfg.rules.indicators, cfg.rules, cfg.warmup.bars_multiple
    ind5 = IndicatorSeries("5m", tuple(ind.ema), ind.rsi, ind.atr, ind.vol_ma, k)
    ind15 = IndicatorSeries("15m", (200,), ind.rsi, ind.atr, ind.vol_ma, k)
    ind60 = IndicatorSeries("60m", (), ind.rsi, ind.atr, ind.vol_ma, k)
    n_look = int(rules.pullback.arm_lookback_bars) + 1
    recent5: deque = deque(maxlen=n_look)
    i15 = i60 = 0
    for bar5 in bars5:
        close = to_ist(bar5.ts_open) + timedelta(minutes=BAR_MINUTES)
        while i15 < len(bars15) and clipped_end(to_ist(bars15[i15].ts_open), "15m") <= close:
            ind15.push(bars15[i15])
            i15 += 1
        while i60 < len(bars60) and clipped_end(to_ist(bars60[i60].ts_open), "60m") <= close:
            ind60.push(bars60[i60])
            i60 += 1
        snap = ind5.push(bar5)
        prev = recent5[-1] if recent5 else None
        recent5.append(bar5)
        s15, s60 = ind15.snapshots(1), ind60.snapshots(1)
        yield bar5, close, snap, MarketContext(
            symbol=symbol, ts_close=close, bar5=bar5, prev5=prev, snaps5=ind5.snapshots(n_look),
            snap15=s15[-1] if s15 else None, snap60=s60[-1] if s60 else None, pdc=pdc_of(close.date()),
            bars5=tuple(recent5), gap_open=False, volume_known=has_volume)
