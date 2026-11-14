"""T-3377 (board review 12 Nov 2026, architecture F2): THE regime window of NIFTY's 5-minute bars, owned by ideas.

The options lane's regime router (option_lane.qualify) and the backtest's replay of it (backtest.core.regime_report,
backtest.sandbox) read NIFTY's regime through these functions: one bar preparation, one window of closed bars, one
classifier (ideas.ideas.regime.classify_regime on ideas.indicators.compute_snapshot). They lived in
backtest.core.regime_report, so the live lane imported research code in-process and a research refactor could change a
live rule unseen; the live classifier's preparation now lives with the classifier's owner and the replay imports it from
here (T-3291 parity unchanged: the same code on both paths). Pure: bars in, a label out; nothing here reads a file or a
clock.
"""
from __future__ import annotations

from bisect import bisect_right
from datetime import datetime, timedelta, timezone

REGIMES = ("TREND_UP", "RANGE", "TREND_DOWN", "unknown")   # the gate vocabulary (ideas.regime_vocab) plus unknown
LOOKBACK_DAYS = 4   # calendar days before a session whose last bars give the regime of an entry before 09:20


def live_canonical(native: str | None) -> str:
    """A live MarketRegime value in the gate vocabulary (ideas.regime_vocab)."""
    from ideas import regime_vocab
    label = regime_vocab.to_canonical(native)["canonical"] if native else None
    return label if label in REGIMES else "unknown"


def prepare(five_minute: list) -> list:
    """THE bar preparation of the regime classifier (T-3291 parity, owner 10 Nov 2026: "the same 260 closed 5-minute
    NIFTY bars as replay ... the same indicator implementation and preprocessing"), used by the replay
    (backtest.core.regime_report.intraday_regimes, backtest.sandbox.lane_matrix) and the live options lane
    (:func:`regime_at` through option_lane.qualify.regime_of) alike: NIFTY 5-minute bars (``ts`` = bar open, aware) as
    closed ideas.candles.Candle (close = open + 5 minutes), oldest first, one bar per open time (a repeated open keeps
    the last read). Session anchoring is the source's own, the same in both: open + k x 5 minutes from the session's real
    open (Kite's 5-minute series live; the backtest's resample of its 1-minute cache in replay, shared.session's open).
    Gaps are not filled and nothing is resampled here: a missing bar is missing in both paths."""
    from ideas.candles import Candle
    by_open = {b.ts: b for b in sorted(five_minute, key=lambda b: b.ts)}
    return [Candle(b.ts.astimezone(timezone.utc), (b.ts + timedelta(minutes=5)).astimezone(timezone.utc),
                   b.open, b.high, b.low, b.close, int(b.volume or 0), True, "5m")
            for b in (by_open[t] for t in sorted(by_open))]


def classifier_window(candles: list, at: datetime, bars: int, closes: list | None = None) -> tuple[list | None, dict]:
    """The classifier's input at ``at`` (both paths): exactly the last ``bars`` candles of :func:`prepare` CLOSED by
    ``at`` (close time <= ``at``; the forming candle and every later one excluded). (window, {}) or (None, why) when
    fewer than ``bars`` closed candles exist (counted: ``closed_bars``) or the last one is over LOOKBACK_DAYS old.
    ``closes``: the candles' close times, when the caller already has them (the replay walks every bar)."""
    closes = closes if closes is not None else [c.close_time for c in candles]
    end = bisect_right(closes, at)
    if end < bars:
        return None, {"why": f"fewer than {bars} closed NIFTY 5-minute bars", "closed_bars": end, "needed": bars}
    if at - closes[end - 1] > timedelta(days=LOOKBACK_DAYS):
        return None, {"why": f"the last closed NIFTY 5-minute bar is over {LOOKBACK_DAYS} days old"}
    return candles[end - bars:end], {}


def classify(window: list) -> tuple[str, dict] | None:
    """The live classifier at the last candle's close of ``window`` (:func:`classifier_window`; that session's candles
    for VWAP): (MarketRegime value, the inputs it read), None when no snapshot can be made. Reads nothing after it."""
    from ideas.indicators import compute_snapshot
    from ideas.ideas.regime import classify_regime
    from ideas.ideas.series import IST
    candle = window[-1]
    day = candle.open_time.astimezone(IST).date()
    session = [c for c in window if c.open_time.astimezone(IST).date() == day]
    tech = compute_snapshot(window, "NIFTY", session_candles=session)
    if tech is None:
        return None
    regime = classify_regime(tech.close, tech.ema_20, tech.ema_50, tech.ema_200, tech.supertrend_direction,
                             tech.supertrend_crossover, tech.rsi, tech.vwap, tech.atr, tech.atr_pct,
                             timestamp=candle.close_time)
    inputs = {"bar_close": candle.close_time.astimezone(IST).isoformat(), "candles": len(window), "close": tech.close,
              "ema_20": tech.ema_20, "ema_50": tech.ema_50, "ema_200": tech.ema_200,
              "supertrend_direction": tech.supertrend_direction, "supertrend_crossover": tech.supertrend_crossover,
              "rsi": tech.rsi, "vwap": tech.vwap, "atr_pct": tech.atr_pct, "breadth": "INSUFFICIENT"}
    return regime.regime.value, {k: (round(v, 2) if isinstance(v, float) else v) for k, v in inputs.items()}


def regime_at(five_minute: list, at: datetime, warmup: int) -> tuple[str, dict]:
    """T-3291 (owner 10 Nov 2026, the options lane's regime router): the gate label (TREND_UP / RANGE / TREND_DOWN /
    unknown) at the last 5-minute bar CLOSED by ``at``, on the same :func:`prepare` + :func:`classifier_window` as the
    replay (one preparation, one classifier): exactly ``warmup`` closed bars, no bar closing after ``at`` read.
    "unknown" with fewer closed bars (``closed_bars`` counted), a last bar over LOOKBACK_DAYS old or no snapshot.
    Returns (label, the classifier's inputs: the NIFTY values it read). ``warmup`` has no default (T-3294): the lane
    passes its own regime_bars."""
    window, why = classifier_window(prepare(five_minute), at, warmup)
    if window is None:
        return "unknown", why
    got = classify(window)
    if got is None:
        return "unknown", {"why": "no classifier snapshot on the NIFTY 5-minute bars"}
    native, inputs = got
    return live_canonical(native), {**inputs, "classifier": native}
