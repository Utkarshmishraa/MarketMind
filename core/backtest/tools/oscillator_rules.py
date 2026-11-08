"""T-3249 (owner 8 Nov 2026: "oscillators and crossovers must be backtested for each market type, bull, sideways and bear, on the same
timeframes"): one generic detector for every oscillator and crossover row of the nightly research rule library
(backtest/studies/research_rules.yaml, backtest/research_rules.py). RESEARCH ONLY, NOT CERTIFIED: no Kite call, no idea, no alert, no order.

The row's ``params`` say the rule; nothing is tuned (textbook defaults, pre-registered in the row on its registration day):
  signal: level   ``series`` crosses a level: long when it crosses UP through ``long_up``, short when it crosses DOWN through ``short_down``
                  (RSI 30/70 and 50, MACD zero line, CCI -100/+100, Williams %R -80/-20)
  signal: cross   ``fast`` crosses ``slow``: long when it crosses above, short when it crosses below (MACD / signal, EMA / SMA / DEMA pairs,
                  Stochastic %K / %D). ``long_below`` / ``short_above``: the cross counts only with ``slow`` under / over that level on the
                  signal candle (Stochastic: %K over %D with %D under 20; %K under %D with %D over 80)
A cross is ``backtest.alert_filter.crossed`` (the one cross rule: the candle before at or on the wrong side, this candle strictly over it) on
closed candles; an undefined value is no cross. Series (``name:periods``): rsi:14, macd_line:12,26,9, macd_signal:12,26,9, ema:N, sma:N
(shared.contracts.indicators), dema:N (backtest.alert_filter.dema), stoch_k:14,3,3, stoch_d:14,3,3, cci:20, williams_r:14
(backtest.oscillators).

Timeframes (the same for every row): 5, 15, 30, 45 and 60 minutes from the stored 5-minute bars, resampled by the one resampler
(``backtest.core.data.resample``: shared.contracts.engine_bars, the session's open grid, the 45 and 60-minute day's last candle the short one to
the close, as Kite's), and day candles. Indicators run over the whole series across sessions, as on a chart.

Trade (the same for every row, fixed before any outcome): known at the signal candle's close, in at the next candle's open, out at the close of
the HOLD-th candle of the timeframe counted from the entry candle (primary 10; neighbour readings 5 and 20). Overnight is held (one futures
round trip, the registry's costs). Every cross is a trade (overlapping trades allowed; the day-clustered t carries the clustering). A trade
whose bars run out is OPEN (no outcome).

Market type at signal time: the backtest's own regime label (``backtest.core.engine.regime_labeller``: NIFTY's daily trend as of the previous
close, ``backtest.selection.regime.trend``, the gate cells' TREND_UP / RANGE / TREND_DOWN), read through ``RuleInput.market_type``. A signal on a
day without a label (the classifier's warm-up) is not scored.

Lines are cells: ``<timeframe>|<side>|<market type>`` (``CELL_FIELDS``), so every (rule, timeframe, side, market type) gets n, win %, after-cost
mean, t and its tier from the library, with Holm over every try the library counts.
"""
from __future__ import annotations

from datetime import date

from backtest import alert_filter as af
from backtest import oscillators as osc
from backtest import research_rules as rr
from shared.contracts import indicators as ind

INTRADAY_MINUTES = (5, 15, 30, 45, 60)
DAY = "day"
TIMEFRAMES = tuple(f"{m}m" for m in INTRADAY_MINUTES) + (DAY,)
SIDES = {1: "long", -1: "short"}
MARKET_TYPES = ("TREND_UP", "RANGE", "TREND_DOWN")
HOLDS = {rr.PRIMARY: 10, "hold 5": 5, "hold 20": 20}   # candles of the signal timeframe
CELL_FIELDS = ("timeframe", "side", "market_type")
SIGNALS = ("level", "cross")


def _cols(bars) -> tuple[list[float], list[float], list[float]]:
    return [float(b.high) for b in bars], [float(b.low) for b in bars], [float(b.close) for b in bars]


def _ints(text: str) -> list[int]:
    return [int(x) for x in text.split(",") if x.strip()]


def series(spec: str, bars) -> list:
    """The values of ``spec`` (``name:periods``) on ``bars``, one per bar, None where undefined."""
    name, _, args = str(spec).partition(":")
    n = _ints(args)
    highs, lows, closes = _cols(bars)
    if name == "rsi":
        return ind.rsi(closes, *n)
    if name in ("macd_line", "macd_signal"):
        line, signal, _ = ind.macd(closes, *n)
        return line if name == "macd_line" else signal
    if name == "ema":
        return ind.ema(closes, *n)
    if name == "sma":
        return ind.sma(closes, *n)
    if name == "dema":
        return af.dema(closes, *n)
    if name in ("stoch_k", "stoch_d"):
        k, d = osc.stochastic(highs, lows, closes, *n)
        return k if name == "stoch_k" else d
    if name == "cci":
        return osc.cci(highs, lows, closes, *n)
    if name == "williams_r":
        return osc.williams_r(highs, lows, closes, *n)
    raise ValueError(f"unknown series {spec!r}")


def check_row(row: dict) -> None:
    """A row's params are a known rule (``research_rules check`` calls it for every row of this detector): ValueError otherwise."""
    params = row["params"]
    kind = params.get("signal")
    if kind not in SIGNALS:
        raise ValueError(f"signal must be one of {SIGNALS}, got {kind!r}")
    need = ("series", "long_up", "short_down") if kind == "level" else ("fast", "slow")
    missing = [k for k in need if k not in params]
    if missing:
        raise ValueError(f"params missing {missing}")
    bars = []
    for key in ("series", "fast", "slow"):
        if key in params:
            series(params[key], bars)   # an unknown series name fails here, before any data is read


def signals(params: dict, bars) -> list[tuple[int, int]]:
    """(candle index, side) of every signal of the rule on ``bars``, in time order."""
    out = []
    if params["signal"] == "level":
        v = series(params["series"], bars)
        levels = {1: float(params["long_up"]), -1: float(params["short_down"])}
        for i in range(1, len(v)):
            if v[i - 1] is None or v[i] is None:
                continue
            for side, level in levels.items():
                if af.crossed(side, v[i - 1] - level, v[i] - level):
                    out.append((i, side))
        return out
    fast, slow = series(params["fast"], bars), series(params["slow"], bars)
    below, above = params.get("long_below"), params.get("short_above")
    for i in range(1, len(fast)):
        if None in (fast[i - 1], slow[i - 1], fast[i], slow[i]):
            continue
        for side in (1, -1):
            if not af.crossed(side, fast[i - 1] - slow[i - 1], fast[i] - slow[i]):
                continue
            if side > 0 and below is not None and not slow[i] < float(below):
                continue
            if side < 0 and above is not None and not slow[i] > float(above):
                continue
            out.append((i, side))
    return out


def _session(bar) -> date:
    return bar.session


def trades(inp: rr.RuleInput, timeframe: str, bars) -> list[dict]:
    """Every signal on ``bars`` (one timeframe) as events of every wanted reading, labelled with the market type at the signal day."""
    out = []
    for i, side in signals(inp.params, bars):
        day = _session(bars[i])
        if not inp.scored(day):
            continue
        kind = inp.market_type(day) if inp.market_type else None
        if kind not in MARKET_TYPES:
            continue
        line = f"{timeframe}|{SIDES[side]}|{kind}"
        level = float(bars[i].close)
        for reading, hold in HOLDS.items():
            if not inp.wants(reading):
                continue
            if i + 1 >= len(bars):
                out.append(rr.event(line, reading, side, day, None, level, None, None, None, "OPEN"))
                continue
            entry_bar, last = bars[i + 1], i + hold
            entry = float(entry_bar.open)
            if last >= len(bars):
                out.append(rr.event(line, reading, side, day, _session(entry_bar), level, None, None, None, "OPEN", entry, None))
                continue
            exit_price = float(bars[last].close)
            gross = side * (exit_price / entry - 1) * 100
            out.append(rr.event(line, reading, side, day, _session(entry_bar), level, None, None, gross, "TIME", entry, exit_price))
    return out


def _intraday(inp: rr.RuleInput) -> dict[str, list]:
    from backtest.core.data import resample
    days = sorted(inp.intraday or {})
    base = [b for d in days for b in inp.intraday[d]]
    if not base or inp.bar_minutes != INTRADAY_MINUTES[0]:
        return {}
    out = {f"{INTRADAY_MINUTES[0]}m": base}
    for minutes in INTRADAY_MINUTES[1:]:
        out[f"{minutes}m"] = resample(base, minutes)
    return out


def research_rule(inp: rr.RuleInput) -> list[dict]:
    """Every timeframe (5 to 60 minutes from the 5-minute bars, and day candles) of the row's rule, both sides, split by market type."""
    out = []
    for timeframe, bars in _intraday(inp).items():
        out += trades(inp, timeframe, bars)
    out += trades(inp, DAY, inp.daily)
    return out


def research_rule_day(inp: rr.RuleInput) -> list[dict]:
    """Day candles only (the F&O stock rows: see the registry header for why their intraday timeframes are not registered)."""
    return trades(inp, DAY, inp.daily)


def _tries(timeframes) -> list[tuple[str, str]]:
    return [(f"{tf}|{side}|{kind}", reading) for tf in timeframes for side in SIDES.values() for kind in MARKET_TYPES for reading in HOLDS]


research_rule.tries = _tries(TIMEFRAMES)
research_rule.cell_fields = CELL_FIELDS
research_rule_day.tries = _tries((DAY,))
research_rule_day.cell_fields = CELL_FIELDS
