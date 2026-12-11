"""T-3249 (owner 8 Nov 2026: "oscillators and crossovers must be backtested for each market type, bull, sideways and bear, on the same
timeframes"): one generic detector for every oscillator and crossover row of the nightly research rule library
(backtest/studies/research_rules.yaml, backtest/research_rules.py). RESEARCH ONLY, NOT CERTIFIED: no Kite call, no idea, no alert, no order.

The row's ``params`` say the rule; nothing is tuned (textbook defaults, pre-registered in the row on its registration day):
  signal: level   ``series`` crosses a level: long when it crosses UP through ``long_up``, short when it crosses DOWN through ``short_down``
                  (RSI 30/70 and 50, MACD zero line, CCI -100/+100, Williams %R -80/-20)
  signal: cross   ``fast`` crosses ``slow``: long when it crosses above, short when it crosses below (MACD / signal, EMA / SMA / DEMA pairs,
                  Stochastic %K / %D). ``long_below`` / ``short_above``: the cross counts only with ``slow`` under / over that level on the
                  signal candle (Stochastic: %K over %D with %D under 20; %K under %D with %D over 80)
A cross is ``shared.contracts.setup_evaluator.crossed`` (the one cross rule: the candle before at or on the wrong side, this candle strictly over it) on
closed candles; an undefined value is no cross. Series (``name:periods``): rsi:14, macd_line:12,26,9, macd_signal:12,26,9, ema:N, sma:N
dema:N, stoch_k:14,3,3, stoch_d:14,3,3, cci:20, williams_r:14 (all shared.contracts.indicators, the one implementation).

Timeframes (the same for every row): 5, 15, 30, 45 and 60 minutes from the stored 5-minute bars, resampled by the one resampler
(``backtest.core.data.resample``: shared.contracts.engine_bars, the session's open grid, the 45 and 60-minute day's last candle the short one to
the close, as Kite's), and day candles. Indicators run over the whole series across sessions, as on a chart.

Trade (the same for every row, fixed before any outcome): known at the signal candle's close, in at the next candle's open, out at the close of
the HOLD-th candle of the timeframe counted from the entry candle (primary 10; neighbour readings 5 and 20). Overnight is held (one futures
round trip, the registry's costs). Every cross is a trade (overlapping trades allowed; the day-clustered t carries the clustering). A trade
whose bars run out is OPEN (no outcome).

Market type at signal time: the backtest's own regime label (``backtest.core.engine.regime_labeller``: NIFTY's daily trend as of the previous
close, ``shared.contracts.daily_trend.trend``, the gate cells' TREND_UP / RANGE / TREND_DOWN), read through ``RuleInput.market_type``. A signal on a
day without a label (the classifier's warm-up) is not scored.

FAST variants (T-3249 follow-up, owner 8 Nov 2026: "Let's give them the tuning they need for fast detection"): rows with a ``baseline`` (the
textbook row they speed up) and the ``research_rule_fast`` / ``research_rule_fast_day`` detectors. Their params are one fixed, named, commonly
published fast setting each (RSI 7 / 9, Stochastic 5,3,3, MACD 5,13,5 and 8,17,9, CCI 10, Williams %R 7, EMA 5/13 and 8/21, DEMA 5/13, SMA
20/50), chosen on 8 Nov BEFORE any result was seen; no grid search. Fast detection means an earlier entry and exit, so their hold is shorter:
primary 5 candles, neighbours 3 and 10 (``HOLDS_FAST``). They are TUNED VARIANTS (selection bias: a fast setting is picked because it is
expected to react sooner), so every one of their tries is counted in the library's Holm / BH like any row, and their titles say so.
``lead_bars`` measures how much earlier a fast variant fires than its baseline on the same series.

Lines are cells: ``<timeframe>|<side>|<market type>`` (``CELL_FIELDS``), so every (rule, timeframe, side, market type) gets n, win %, after-cost
mean, t and its tier from the library, with Holm over every try the library counts.

CONTROL (T-3256, owner 8 Nov 2026): ``signal: control`` is NO signal: a long AND a short entry on every ``every``-th candle (default
``CONTROL_EVERY`` 3) of the same series, through the same ``trades`` path, so entry, exit, costs and the market-type label are identical to a
rule's. The ``control_*`` detectors run the primary hold only (the library compares a rule's primary cell with the control's same cell). A
control row (name CONTROL_*) is never graded, never counted as a try and never fires: the library grades every rule row that has a matching
control (same universe, timeframe and ``control_group``: the timeframes and hold its detector uses) on the rule's mean MINUS the control's.
Why: on today's F&O stocks (survivors) a long on every 3rd day candle held 10 candles made +1.17 % in TREND_UP after costs, so a raw mean of
+1.2 % there is drift, not an edge (local-data/reviews/2026-11-08-oscillator-control.txt).
"""
from __future__ import annotations

from datetime import date

from shared.contracts import setup_evaluator as af
from backtest import research_rules as rr
from shared.contracts import indicators as ind

INTRADAY_MINUTES = (5, 15, 30, 45, 60)
DAY = "day"
TIMEFRAMES = tuple(f"{m}m" for m in INTRADAY_MINUTES) + (DAY,)
SIDES = {1: "long", -1: "short"}
MARKET_TYPES = ("TREND_UP", "RANGE", "TREND_DOWN")
HOLDS = {rr.PRIMARY: 10, "hold 5": 5, "hold 20": 20}   # candles of the signal timeframe
HOLDS_FAST = {rr.PRIMARY: 5, "hold 3": 3, "hold 10": 10}   # the fast variants: earlier entry, earlier exit
LEAD_WINDOW = 20   # a baseline signal's fast lead is looked for at most this many candles back
CELL_FIELDS = ("timeframe", "side", "market_type")
SIGNALS = ("level", "cross", "control")
CONTROL_EVERY = 3   # T-3256: the control's entry candle step (every 3rd candle), when the row's params do not say ``every``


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
        return ind.dema(closes, *n)
    if name in ("stoch_k", "stoch_d"):
        k, d = ind.stochastic(highs, lows, closes, *n)
        return k if name == "stoch_k" else d
    if name == "cci":
        return ind.cci(highs, lows, closes, *n)
    if name == "williams_r":
        return ind.williams_r(highs, lows, closes, *n)
    raise ValueError(f"unknown series {spec!r}")


def check_row(row: dict) -> None:
    """A row's params are a known rule (``research_rules check`` calls it for every row of this detector): ValueError otherwise."""
    params = row["params"]
    fn = str(row.get("detector", "")).rsplit(":", 1)[-1]
    fast = fn in ("research_rule_fast", "research_rule_fast_day")
    if fast != bool(row.get("baseline")):
        raise ValueError("a FAST variant (research_rule_fast / research_rule_fast_day) names its textbook ``baseline`` row, and only it does")
    kind = params.get("signal")
    if kind not in SIGNALS:
        raise ValueError(f"signal must be one of {SIGNALS}, got {kind!r}")
    if (kind == "control") != fn.startswith("control_"):
        raise ValueError("signal: control runs only on a control_* detector, and a control_* detector only on signal: control")
    if kind == "control":
        every = params.get("every", CONTROL_EVERY)
        if not (isinstance(every, int) and not isinstance(every, bool) and every >= 1):
            raise ValueError(f"a control's every is a whole number of candles >= 1, got {every!r}")
        return
    need = ("series", "long_up", "short_down") if kind == "level" else ("fast", "slow")
    missing = [k for k in need if k not in params]
    if missing:
        raise ValueError(f"params missing {missing}")
    bars = []
    for key in ("series", "fast", "slow"):
        if key in params:
            series(params[key], bars)   # an unknown series name fails here, before any data is read


def signals(params: dict, bars) -> list[tuple[int, int]]:
    """(candle index, side) of every signal of the rule on ``bars``, in time order. A control (T-3256): every ``every``-th candle, both sides."""
    out = []
    if params["signal"] == "control":
        return [(i, side) for i in range(0, len(bars), int(params.get("every", CONTROL_EVERY))) for side in (1, -1)]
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


def lead_bars(fast: dict, baseline: dict, bars) -> list[int]:
    """For every baseline signal: how many candles earlier the fast rule fired on the same side (0 = the same candle), its latest same-side
    signal at or before the baseline's, after the baseline's previous same-side signal and at most ``LEAD_WINDOW`` candles back. A baseline
    signal with no such fast signal has no lead (left out)."""
    quick = signals(fast, bars)
    out, previous = [], {1: -1, -1: -1}
    for i, side in signals(baseline, bars):
        found = [j for j, s in quick if s == side and previous[side] < j <= i and i - j <= LEAD_WINDOW]
        if found:
            out.append(i - found[-1])
        previous[side] = i
    return out


def median_lead(fast: dict, baseline: dict, bars) -> float | None:
    """The median of ``lead_bars``; None when no baseline signal has a fast lead."""
    from statistics import median
    leads = lead_bars(fast, baseline, bars)
    return float(median(leads)) if leads else None


def trades(inp: rr.RuleInput, timeframe: str, bars, holds: dict = HOLDS) -> list[dict]:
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
        for reading, hold in holds.items():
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
            out.append(rr.event(line, reading, side, day, _session(entry_bar), level, None, None, gross, "TIME", entry, exit_price,
                                 exit_day=_session(bars[last])))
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


def _all_timeframes(inp: rr.RuleInput, holds: dict) -> list[dict]:
    out = []
    for timeframe, bars in _intraday(inp).items():
        out += trades(inp, timeframe, bars, holds)
    out += trades(inp, DAY, inp.daily, holds)
    return out


def research_rule(inp: rr.RuleInput) -> list[dict]:
    """Every timeframe (5 to 60 minutes from the 5-minute bars, and day candles) of the row's rule, both sides, split by market type."""
    return _all_timeframes(inp, HOLDS)


def research_rule_day(inp: rr.RuleInput) -> list[dict]:
    """Day candles only (the F&O stock rows: see the registry header for why their intraday timeframes are not registered)."""
    return trades(inp, DAY, inp.daily)


def research_rule_fast(inp: rr.RuleInput) -> list[dict]:
    """A FAST variant on every timeframe: as ``research_rule`` with the short hold (``HOLDS_FAST``)."""
    return _all_timeframes(inp, HOLDS_FAST)


def research_rule_fast_day(inp: rr.RuleInput) -> list[dict]:
    """A FAST variant on day candles only (the F&O stock rows), with the short hold."""
    return trades(inp, DAY, inp.daily, HOLDS_FAST)


def _primary(holds: dict) -> dict:
    return {rr.PRIMARY: holds[rr.PRIMARY]}


def control_rule(inp: rr.RuleInput) -> list[dict]:
    """T-3256: the no-signal CONTROL of ``research_rule`` (every timeframe, primary hold 10 candles): an entry every Nth candle, both sides."""
    out = []
    for timeframe, bars in _intraday(inp).items():
        out += trades(inp, timeframe, bars, _primary(HOLDS))
    return out + trades(inp, DAY, inp.daily, _primary(HOLDS))


def control_rule_day(inp: rr.RuleInput) -> list[dict]:
    """T-3256: the CONTROL of ``research_rule_day`` (day candles, hold 10)."""
    return trades(inp, DAY, inp.daily, _primary(HOLDS))


def control_rule_fast(inp: rr.RuleInput) -> list[dict]:
    """T-3256: the CONTROL of ``research_rule_fast`` (every timeframe, hold 5)."""
    out = []
    for timeframe, bars in _intraday(inp).items():
        out += trades(inp, timeframe, bars, _primary(HOLDS_FAST))
    return out + trades(inp, DAY, inp.daily, _primary(HOLDS_FAST))


def control_rule_fast_day(inp: rr.RuleInput) -> list[dict]:
    """T-3256: the CONTROL of ``research_rule_fast_day`` (day candles, hold 5)."""
    return trades(inp, DAY, inp.daily, _primary(HOLDS_FAST))


def _tries(timeframes, holds: dict = HOLDS) -> list[tuple[str, str]]:
    return [(f"{tf}|{side}|{kind}", reading) for tf in timeframes for side in SIDES.values() for kind in MARKET_TYPES for reading in holds]


def _group(timeframes, holds: dict) -> str:
    """T-3256: which control a detector's rows compare with: its timeframes and primary hold (the library adds universe and bar timeframe)."""
    return f"{'+'.join(timeframes)}|hold {holds[rr.PRIMARY]}"


for _fn, _timeframes, _holds, _control in ((research_rule, TIMEFRAMES, HOLDS, False), (research_rule_day, (DAY,), HOLDS, False),
                                           (research_rule_fast, TIMEFRAMES, HOLDS_FAST, False), (research_rule_fast_day, (DAY,), HOLDS_FAST, False),
                                           (control_rule, TIMEFRAMES, HOLDS, True), (control_rule_day, (DAY,), HOLDS, True),
                                           (control_rule_fast, TIMEFRAMES, HOLDS_FAST, True), (control_rule_fast_day, (DAY,), HOLDS_FAST, True)):
    _fn.tries = _tries(_timeframes, _primary(_holds) if _control else _holds)
    _fn.cell_fields = CELL_FIELDS
    _fn.control_group = _group(_timeframes, _holds)
    _fn.control = _control
