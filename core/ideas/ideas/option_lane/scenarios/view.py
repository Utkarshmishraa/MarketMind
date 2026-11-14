"""One underlying at one close, as a scenario reads it (MM-MVP-014): CLOSED bars only.

* ``candles(minutes)``: today's candles of that length on the session's real open (fire.closed_candles, the lane's own
  grid), each closed by the read time; a candle still forming is never read;
* ``session_vwap_now()``: the session-anchored VWAP (shared.contracts.indicators.session_vwap) on today's 1-minute bars closed by
  the read; None when the bars carry no volume (an index: VWAP is unavailable, never faked);
* ``trend(settings)``: ADX, +DI / -DI and the fast-minus-slow EMA gap on ``trend_minutes`` candles of the closed history
  (warm sessions + today), and NIFTY's move since the open: the live qualification's own readings (qualify.components,
  the same evaluator the baseline judges with);
* ``candle_ema(minutes, period)``: the EMA of today's candle closes; ``previous_day()`` and ``opening_range(minutes)``.

Built by the runner from the reads it already makes; a test builds it from fixed bars (``trend_override`` stands in for
the trend reading). Pure.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from types import SimpleNamespace

from ideas.ideas.option_lane import fire, qualify
from shared.contracts import indicators as ind
from shared.contracts.engine_bars import first_bar_provisional


@dataclass
class View:
    root: str
    at: datetime                  # the read time (the close being judged)
    day: date
    opened: datetime              # the session's continuous open (the candle grid)
    minutes: list                 # today's 1-minute bars (Bar), any order; only those closed by ``at`` are read
    series: list = field(default_factory=list)    # closed history then today's bars (my_strategies.series_of)
    market: list | None = None    # NIFTY's series (the market reading)
    base: dict | None = None      # the qualification block's settings (qualify.settings): the evaluator's other periods
    trend_override: dict | None = None
    memo: dict = field(default_factory=dict)
    first_bar: dict | None = None  # T-3594: the root's GET /bars first_bar block (None: not known, nothing said)

    def __post_init__(self) -> None:
        self.minutes = sorted((b for b in self.minutes if b.ts + fire.ONE_MINUTE <= self.at and b.session == self.day),
                              key=lambda b: b.ts)

    def candles(self, minutes: int) -> list:
        key = ("candles", minutes)
        if key not in self.memo:
            self.memo[key] = fire.closed_candles(self.minutes, minutes, self.opened, self.at)
        return self.memo[key]

    def session_vwap_now(self) -> float | None:
        if "vwap" not in self.memo:
            rows = self.minutes
            line = ind.session_vwap([b.high for b in rows], [b.low for b in rows], [b.close for b in rows],
                                    [b.volume or 0.0 for b in rows], [b.session for b in rows]) if rows else []
            self.memo["vwap"] = line[-1] if line else None
        return self.memo["vwap"]

    def candle_ema(self, minutes: int, period: int) -> float | None:
        closes = [c.close for c in self.candles(minutes)]
        line = ind.ema(closes, period) if len(closes) >= period else []
        return line[-1] if line else None

    def previous_day(self) -> tuple[float, float] | None:
        before = [b for b in self.series if b.session < self.day]
        if not before:
            return None
        last = max(b.session for b in before)
        rows = [b for b in before if b.session == last]
        return max(b.high for b in rows), min(b.low for b in rows)

    def opening_range(self, minutes: int) -> tuple[float, float] | None:
        cut = self.opened + timedelta(minutes=minutes)
        rows = [b for b in self.minutes if b.ts < cut]
        if self.at < cut or not rows:
            return None
        return max(b.high for b in rows), min(b.low for b in rows)

    def opening_range_note(self) -> str:
        """T-3594: " (opening range provisional (live ticks))" while today's first bar is the tick-built one."""
        return f" ({qualify.OR_PROVISIONAL})" if first_bar_provisional(self.first_bar) else ""

    def trend(self, s: dict) -> dict:
        """{adx, plus_di, minus_di, ema_gap, market_move} on ``s['trend_minutes']`` candles; None values = too few."""
        if self.trend_override is not None:
            return dict(self.trend_override)
        key = ("trend", s["trend_minutes"], s["adx_period"], s["ema_fast"], s["ema_slow"])
        if key in self.memo:
            return self.memo[key]
        if self.base is None:
            out = {"adx": None, "plus_di": None, "minus_di": None, "ema_gap": None, "market_move": None,
                   "why": "the lane's qualification block is off: no trend reading"}
        else:
            cfg = {**self.base, "timeframe_minutes": s["trend_minutes"], "adx_period": s["adx_period"], "adx_min": 0,
                   "min_di_gap": 0, "ema_average": "EMA", "ema_fast": s["ema_fast"], "ema_slow": s["ema_slow"],
                   "opening_range_minutes": s["opening_range_minutes"]}
            last = self.minutes[-1].close if self.minutes else 0.0
            probe = SimpleNamespace(root=self.root, side="CE", bar_close_at=self.at, level=None, spot=last, grade="")
            parts = qualify.components(probe, self.series, cfg, self.market)
            adx = parts["adx"]
            out = {"adx": adx.get("value"), "plus_di": adx.get("plus_di"), "minus_di": adx.get("minus_di"),
                   "ema_gap": parts["ema"]["value"], "market_move": parts["market"]["value"]}
        self.memo[key] = out
        return out
