"""T-3021: the 44 EMA pullback (INTRADAY_44EMA_PULLBACK) as a backtest family, on the live rule's own code.

No rule lives here. Closed bars go through ``collector.replay_walk.walk_contexts`` (the live IndicatorSeries) and
``collector.state.step`` (``collector.rules.evaluate`` + the state machine: touch, zone, trigger, cooldown, the daily
cap), with the thresholds of the shipped config/signal_engine.yaml (an explicit path: a machine's gateway override never
reaches a backtest). What this adds is only the conversion of the engine's bars and the shape the engine's option-trade
path reads. Differences from live, each one fails closed or is named in the pre-registration
(backtest/studies/t3021_44ema_backtest_preregistration.json): an index with no volume on its bars never triggers (live
reads the near-month future's volume); no gap flag (a hole in the history is simply no bar); the pre-filter's tags are
not tracked, so ``scanner.prefilter.require_tag`` on would pass nothing (it is off; the move check is the live one).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime
from functools import lru_cache

from collector import bars as collector_bars
from collector import scanner
from collector.config import DEFAULT_CONFIG, load_config
from collector.replay_walk import roll_up, walk_contexts
from collector.state import step
from collector.types import Bar as RuleBar, SymbolState
from shared.contracts.bar import Bar

FAMILY = "INTRADAY_44EMA_PULLBACK"


@dataclass(frozen=True)
class EngineSignal:
    """A TRIGGERED live-rule signal in the engine's terms (the fields the engine's option entry reads)."""
    side: str
    confirmed_at: datetime
    spot: float
    invalidation: float
    bar: Bar
    signal_id: str
    invalidation_quality: str | None


@lru_cache(maxsize=1)
def rule_config():
    return load_config(DEFAULT_CONFIG)


def candidate(sig: EngineSignal) -> dict:
    """The rejection-record shape of a signal (engine._record_rejection)."""
    return {"family": FAMILY, "side": sig.side, "confirmed_at": sig.confirmed_at, "spot": sig.spot, "entry": sig.spot,
            "invalidation": sig.invalidation, "signal_id": sig.signal_id}


def fields(sig: EngineSignal) -> dict:
    """The extra columns of a trade row: which live-rule signal it is."""
    return {"engine_signal_id": sig.signal_id, "invalidation_quality": sig.invalidation_quality,
            "underlying_invalidation": sig.invalidation}


def _rule_bar(symbol: str, tf: str, b: Bar) -> RuleBar:
    return RuleBar(symbol, tf, b.ts, float(b.open), float(b.high), float(b.low), float(b.close), int(b.volume or 0), "HIST")


def signals_by_session(symbol: str, bars: list[Bar], minutes: int, cfg=None) -> dict[date, list[EngineSignal]]:
    """Every signal the live rule gives on ``bars`` (one symbol, all sessions, ``minutes`` 1 or 5), by session. The state
    machine runs over the whole series, so warm-up, cooldown and the daily cap behave as live."""
    cfg = cfg or rule_config()
    if minutes == 1:
        # T-3480: one IST day at a time (a bucket of the 09:15 grid never spans two days; aggregate sorts each day's
        # bars itself), so ~1 M rule bars of a 10-year minute series are never held at once. Same buckets, same order.
        by_day: dict[date, list[Bar]] = defaultdict(list)
        for b in bars:
            by_day[collector_bars.to_ist(b.ts).date()].append(b)
        b5, b15, b60 = [], [], []
        for day in sorted(by_day):
            one = [_rule_bar(symbol, "1m", b) for b in by_day.pop(day)]
            b5 += collector_bars.aggregate(one, "5m")
            b15 += collector_bars.aggregate(one, "15m")
            b60 += collector_bars.aggregate(one, "60m")
        del by_day
    else:
        b5 = [_rule_bar(symbol, "5m", b) for b in bars if collector_bars.in_session(collector_bars.to_ist(b.ts))]
        b15, b60 = roll_up(b5, "15m"), roll_up(b5, "60m")
    closes: dict[date, float] = {}
    for b in b5:
        closes[collector_bars.to_ist(b.ts_open).date()] = b.c
    days = sorted(closes)
    previous = {d: closes[days[i - 1]] for i, d in enumerate(days) if i}
    has_volume = any(b.v > 0 for b in b5)
    st = SymbolState(symbol=symbol)
    out: dict[date, list[EngineSignal]] = defaultdict(list)
    for bar5, close, _snap, ctx in walk_contexts(symbol, b5, b15, b60, cfg, previous.get, has_volume):
        pf = scanner.prefilter_for(cfg.scanner, price=bar5.c, pdc=ctx.pdc, tags=(), tags_known=False)
        st, _transitions, sig = step(st, replace(ctx, prefilter=pf), cfg)
        if sig is not None:
            out[close.date()].append(EngineSignal(
                side=sig.side, confirmed_at=close, spot=sig.trigger_close, invalidation=sig.invalidation,
                bar=Bar(bar5.ts_open, bar5.o, bar5.h, bar5.l, bar5.c, bar5.v), signal_id=sig.signal_id,
                invalidation_quality=sig.data_quality.get("invalidation_quality")))
    return dict(out)
