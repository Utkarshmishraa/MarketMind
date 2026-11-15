"""T-3231 published rules, batch 1 (owner 13 Nov 2026 00:40: "find out more timeframe/strategies/rules/indicators/oscillators from web and
other sources that claim to have worked or is working ... include all those in these testing as well"): published, fully specified price and
indicator rules as rows of the nightly research rule library (backtest/studies/research_rules.yaml, backtest/research_rules.py). RESEARCH
ONLY, NOT CERTIFIED: no Kite call, never an idea, an alert or an order; nothing live reads this module.

Each rule is its pre-registration (backtest/studies/t3231_pub_<rule>_preregistration.json, written 13 Nov 2026 BEFORE any figure of it existed:
the source with URL and retrieved date, the primary values and every neighbour reading, one value changed at a time). ``RULES`` below holds
the same values; ``test_t3231_published_rules`` keeps the two equal. Indicators come only from shared.contracts.indicators.

One trade path for every rule (``walk``), fixed before any outcome:
  entry   ``next_open``: the signal is known at a candle's close, in at the next candle's open. ``stop`` entries (Turtle, Larry Williams,
          NR7, Holy Grail): the level is known before the candle; in on that candle when it trades strictly through the level, at the level or at the
          open when the candle opens beyond it.
  exits   in this order on every candle after the entry candle: the open beyond the stop (out at the open), the stop touched (out at the
          stop), the target touched (out at the target, at the open when it opens beyond), the rule's exit condition at the close (out at
          the close), the time cap (out at the close of the ``max_hold``-th candle counted from the entry candle). A stop and a target in
          one candle: the stop (the order inside a candle is unknown, so the worse one). On the entry candle itself only a close exit runs
          (``day_trade``: out at the entry candle's close). A trade whose candles run out is OPEN (no outcome).
  one at a time per symbol, timeframe, side and reading: a signal while a trade is open is skipped.
  sides   long and short; the short is the rule's own mirror as its source states it (a rule published long-only says so: ``long_only``).

Rows: ``_INDEX`` reads NIFTY and BANKNIFTY on 5, 15, 30, 45 and 60 minutes (the stored 5-minute bars through the one resampler,
oscillator_rules._intraday) and day candles, the series running across sessions as on a chart (an overnight hold is held); ``_STOCKS`` the
F&O stocks on day candles. A day-only rule (``day_only``) reads day candles in both rows. Lines are ``<timeframe>|<side>``; costs are the
registry's (one futures round trip). No CONTROL row matches these exits, so each line is graded on its raw after-cost mean ("no control").

Development windows used tonight (index_study_common.development_windows): selection from backtest.yaml history_from (2018-01-01,
owner 13 Nov 2026) up to 2021-12-31, out-of-sample 2022-01-01 to the end of
development; the library's development figure covers both (its halves split at the middle) and the research holdout is never read.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from shared.contracts import setup_evaluator as af
from backtest import research_rules as rr
from backtest.tools import oscillator_rules as osc
from shared.contracts import indicators as ind

DAY = "day"
SIDES = {1: "long", -1: "short"}
TIMEFRAMES = osc.TIMEFRAMES        # 5m, 15m, 30m, 45m, 60m, day: the oscillator rows' timeframes, one list


@dataclass
class Signal:
    """One entry: candle index of the signal and of the entry, side, entry price, the levels and the exit rules."""
    signal: int
    entry: int
    side: int
    price: float
    stop: float | None = None
    target: float | None = None
    trail: list | None = None         # per candle: a stop level known before that candle (long: exit at or under it), None = none
    exit_when: list | None = None     # per candle: True = out at that candle's close
    max_hold: int | None = None
    day_trade: bool = False


@dataclass(frozen=True)
class Rule:
    name: str
    primary: dict
    neighbours: dict
    signals: object                    # (bars, params, side) -> list[Signal]
    long_only: bool = False
    day_only: bool = False
    extra: dict = field(default_factory=dict)


# ------------------------------------------------------------------------------------------------- the trade path

def _cols(bars):
    return ([float(b.open) for b in bars], [float(b.high) for b in bars], [float(b.low) for b in bars], [float(b.close) for b in bars])


def walk(sig: Signal, bars) -> tuple[int, float | None, str]:
    """(exit candle index, exit price or None while open, outcome) of one signal on ``bars``."""
    side, last = sig.side, len(bars) - 1
    if sig.day_trade:
        return sig.entry, float(bars[sig.entry].close), "CLOSE"
    if sig.exit_when is not None and sig.exit_when[sig.entry]:
        return sig.entry, float(bars[sig.entry].close), "EXIT"
    if sig.max_hold == 1:
        return sig.entry, float(bars[sig.entry].close), "TIME"
    for j in range(sig.entry + 1, last + 1):
        b = bars[j]
        o, h, low, c = float(b.open), float(b.high), float(b.low), float(b.close)
        stops = [x for x in (sig.stop, sig.trail[j] if sig.trail is not None else None) if x is not None]
        if stops:
            stop = max(stops) if side > 0 else min(stops)
            if side * (o - stop) <= 0:
                return j, o, "STOP"
            if (side > 0 and low <= stop) or (side < 0 and h >= stop):
                return j, stop, "STOP"
        if sig.target is not None:
            t = sig.target
            if side * (o - t) >= 0:
                return j, o, "TARGET"
            if (side > 0 and h >= t) or (side < 0 and low <= t):
                return j, t, "TARGET"
        if sig.exit_when is not None and sig.exit_when[j]:
            return j, c, "EXIT"
        if sig.max_hold is not None and j - sig.entry + 1 >= sig.max_hold:
            return j, c, "TIME"
    return last, None, "OPEN"


def events(inp: rr.RuleInput, timeframe: str, bars, signals: list[Signal], reading: str) -> list[dict]:
    """The signals of one reading as library events, one trade at a time per side."""
    out, busy = [], {1: -1, -1: -1}
    for sig in sorted(signals, key=lambda s: (s.entry, s.side)):
        if sig.entry <= busy[sig.side] or sig.entry >= len(bars):
            continue
        day = bars[sig.signal].session
        j, price, outcome = walk(sig, bars)
        busy[sig.side] = j
        if not inp.scored(day):
            continue
        line = f"{timeframe}|{SIDES[sig.side]}"
        entry_day = bars[sig.entry].session
        gross = None if price is None else sig.side * (price / sig.price - 1) * 100
        out.append(rr.event(line, reading, sig.side, day, entry_day, sig.price, sig.stop, sig.target, gross, outcome, sig.price, price,
                             exit_day=None if price is None else bars[j].session))
    return out


def _next_open(bars, i: int, side: int, **kw) -> Signal | None:
    if i + 1 >= len(bars):
        return None
    return Signal(i, i + 1, side, float(bars[i + 1].open), **kw)


def _stop_entry(bars, i: int, side: int, level: float | None, signal: int | None = None, **kw) -> Signal | None:
    """In on candle i when it trades THROUGH ``level`` (strictly beyond it: a candle only touching it is no breakout), at the level, or at
    the open when it opens beyond."""
    if level is None:
        return None
    b = bars[i]
    if side > 0 and float(b.high) > level:
        return Signal(i if signal is None else signal, i, side, max(float(b.open), level), **kw)
    if side < 0 and float(b.low) < level:
        return Signal(i if signal is None else signal, i, side, min(float(b.open), level), **kw)
    return None


def _shift(values: list, k: int = 1) -> list:
    return [None] * k + values[:-k] if k else list(values)


def _cross(side: int, a: list, b: list, i: int) -> bool:
    """a crosses b on candle i in ``side``'s direction (setup_evaluator.crossed: the one cross rule)."""
    if i < 1 or None in (a[i - 1], b[i - 1], a[i], b[i]):
        return False
    return bool(af.crossed(side, a[i - 1] - b[i - 1], a[i] - b[i]))


def _gt(side: int, x, y) -> bool:
    return x is not None and y is not None and side * (x - y) > 0


# ------------------------------------------------------------------------------------------------- the rules

def connors_rsi2(bars, p: dict, side: int) -> list[Signal]:
    """Connors RSI(2): over (under) the 200 SMA, RSI(2) at or under ``entry`` (at or over 100 - entry): long (short) at the next open; out
    at the close back over (under) the ``exit_ma``-SMA; no stop (Connors), a ``max_hold`` cap."""
    _, _, _, c = _cols(bars)
    trend, rsi, exit_ma = ind.sma(c, p["trend_ma"]), ind.rsi(c, p["rsi"]), ind.sma(c, p["exit_ma"])
    exit_when = [_gt(side, x, m) for x, m in zip(c, exit_ma)]
    level = p["entry"] if side > 0 else 100 - p["entry"]
    out = []
    for i in range(len(c)):
        if _gt(side, c[i], trend[i]) and rsi[i] is not None and side * (level - rsi[i]) >= 0:
            s = _next_open(bars, i, side, exit_when=exit_when, max_hold=p["max_hold"])
            if s:
                out.append(s)
    return out


def double_sevens(bars, p: dict, side: int) -> list[Signal]:
    """Connors Double 7s: over (under) the 200 SMA, a close at the lowest (highest) close of ``n`` candles: in at the next open; out at a
    close at the highest (lowest) close of ``n``; a ``max_hold`` cap."""
    _, _, _, c = _cols(bars)
    trend = ind.sma(c, p["trend_ma"])
    hi, lo = ind.donchian(c, c, p["n"])
    exit_when = [(x is not None and v == x) for v, x in zip(c, hi if side > 0 else lo)]
    out = []
    for i in range(len(c)):
        edge = lo[i] if side > 0 else hi[i]
        if _gt(side, c[i], trend[i]) and edge is not None and c[i] == edge:
            s = _next_open(bars, i, side, exit_when=exit_when, max_hold=p["max_hold"])
            if s:
                out.append(s)
    return out


def turtle(bars, p: dict, side: int) -> list[Signal]:
    """Turtle (Faith): in on the candle that trades through the highest high (lowest low) of the ``entry`` candles before it; stop
    ``stop_n`` x N (ATR(20)) from the entry (0 = none); out when a candle trades through the lowest low (highest high) of the ``exit``
    candles before it. The skip-after-a-winner filter of System 1 is NOT applied (stated in the pre-registration)."""
    _, h, low, c = _cols(bars)
    up_in, lo_in = (_shift(x) for x in ind.donchian(h, low, p["entry"]))
    up_out, lo_out = (_shift(x) for x in ind.donchian(h, low, p["exit"]))
    n = _shift(ind.atr(h, low, c, 20))
    trail = lo_out if side > 0 else up_out
    out = []
    for i in range(1, len(c)):
        if n[i] is None:
            continue
        s = _stop_entry(bars, i, side, up_in[i] if side > 0 else lo_in[i], trail=trail, max_hold=p["max_hold"])
        if s:
            if p["stop_n"]:
                s.stop = s.price - side * p["stop_n"] * n[i]
            out.append(s)
    return out


def keltner_breakout(bars, p: dict, side: int) -> list[Signal]:
    """Keltner breakout (ChartSchool): the channel turns up (middle EMA rising) and the close breaks above the upper band: long at the next
    open (short: the mirror); out at a close back under (over) the middle line; a ``max_hold`` cap."""
    _, h, low, c = _cols(bars)
    mid, up, lo = ind.keltner(h, low, c, p["ema"], p["atr"], p["mult"])
    exit_when = [_gt(-side, x, m) for x, m in zip(c, mid)]
    out = []
    for i in range(1, len(c)):
        band = up[i] if side > 0 else lo[i]
        if _gt(side, c[i], band) and _gt(side, mid[i], mid[i - 1]):
            s = _next_open(bars, i, side, exit_when=exit_when, max_hold=p["max_hold"])
            if s:
                out.append(s)
    return out


def bollinger_squeeze(bars, p: dict, side: int) -> list[Signal]:
    """Bollinger squeeze (ChartSchool): BandWidth (upper - lower) / middle of Bollinger(20, 2) at its lowest of the last ``lookback``
    candles marks a squeeze; a close above the upper (under the lower) band within ``window`` candles after it: in at the next open; out at
    a close back through the middle band; a ``max_hold`` cap."""
    _, _, _, c = _cols(bars)
    mid, up, lo = ind.bollinger(c, p["period"], p["k"])
    bw = [None if m in (None, 0) else (u - d) / m for m, u, d in zip(mid, up, lo)]
    lowest = [None] * len(c)
    for i in range(p["lookback"] - 1, len(c)):
        window = bw[i - p["lookback"] + 1:i + 1]
        if None not in window:
            lowest[i] = min(window)
    squeeze = [bw[i] is not None and lowest[i] is not None and bw[i] <= lowest[i] for i in range(len(c))]
    exit_when = [_gt(-side, x, m) for x, m in zip(c, mid)]
    out, last = [], -10 ** 9
    for i in range(len(c)):
        if squeeze[i]:
            last = i
        band = up[i] if side > 0 else lo[i]
        if 0 < i - last <= p["window"] and _gt(side, c[i], band):
            s = _next_open(bars, i, side, exit_when=exit_when, max_hold=p["max_hold"])
            if s:
                out.append(s)
                last = -10 ** 9          # one breakout per squeeze
    return out


def supertrend_flip(bars, p: dict, side: int) -> list[Signal]:
    """Supertrend (Seban; shared.contracts.indicators.supertrend): the direction flips to ``side``: in at the next open; out at the close
    of the candle it flips back."""
    _, h, low, c = _cols(bars)
    _, d, flip = ind.supertrend(h, low, c, p["period"], p["mult"])
    exit_when = [x is not None and x == -side for x in d]
    return [s for i in range(len(c)) if flip[i] and d[i] == side
            for s in [_next_open(bars, i, side, exit_when=exit_when, max_hold=p["max_hold"])] if s]


def ichimoku_tk(bars, p: dict, side: int) -> list[Signal]:
    """Ichimoku TK cross (ChartSchool / Fidelity): tenkan crosses above (under) kijun with the close above (under) the cloud under that
    candle (both spans, plotted ``kijun`` candles ahead): in at the next open; out when tenkan crosses back."""
    _, h, low, c = _cols(bars)
    t, k, a, b = ind.ichimoku(h, low, p["tenkan"], p["kijun"], p["senkou_b"])
    a, b = _shift(a, p["kijun"]), _shift(b, p["kijun"])
    exit_when = [_cross(-side, t, k, i) for i in range(len(c))]
    out = []
    for i in range(len(c)):
        if not _cross(side, t, k, i):
            continue
        if p["cloud"] and not (_gt(side, c[i], a[i]) and _gt(side, c[i], b[i])):
            continue
        s = _next_open(bars, i, side, exit_when=exit_when, max_hold=p["max_hold"])
        if s:
            out.append(s)
    return out


def heikin_ashi_turn(bars, p: dict, side: int) -> list[Signal]:
    """Heikin-Ashi (Valcu, TASC Feb 2004): after an opposite-colour candle, ``run`` candles of the side's colour, the last with no shadow
    against the side (long: HA low = HA open; short: HA high = HA open, when ``no_shadow``): in at the next open; out at the close of the
    first opposite-colour HA candle."""
    o, h, low, c = _cols(bars)
    ho, hh, hl, hc = ind.heikin_ashi(o, h, low, c)
    colour = [1 if y > x else -1 if y < x else 0 for x, y in zip(ho, hc)]
    exit_when = [x == -side for x in colour]
    run = p["run"]
    out = []
    for i in range(run, len(c)):
        if colour[i - run] != -side or any(colour[j] != side for j in range(i - run + 1, i + 1)):
            continue
        if p["no_shadow"] and not math.isclose(hl[i] if side > 0 else hh[i], ho[i], rel_tol=0, abs_tol=1e-9 * max(1.0, abs(ho[i]))):
            continue
        s = _next_open(bars, i, side, exit_when=exit_when, max_hold=p["max_hold"])
        if s:
            out.append(s)
    return out


def adx_dmi(bars, p: dict, side: int) -> list[Signal]:
    """Wilder DMI with ADX (1978; ChartSchool ADX): +DI crosses above -DI (short: -DI over +DI) with ADX(14) at or over ``adx_min``: in
    at the next open; out when the DIs cross back."""
    _, h, low, c = _cols(bars)
    plus, minus = ind.dmi(h, low, c, p["period"])
    adx = ind.adx(h, low, c, p["period"])
    first, second = (plus, minus) if side > 0 else (minus, plus)
    exit_when = [_cross(1, second, first, i) for i in range(len(c))]
    return [s for i in range(len(c)) if _cross(1, first, second, i) and adx[i] is not None and adx[i] >= p["adx_min"]
            for s in [_next_open(bars, i, side, exit_when=exit_when, max_hold=p["max_hold"])] if s]


def macd_adx(bars, p: dict, side: int) -> list[Signal]:
    """MACD(12,26,9) crosses its signal line in the side's direction with ADX(14) at or over ``adx_min`` (the trend filter of the
    ADX ChartSchool page): in at the next open; out at the opposite cross."""
    _, h, low, c = _cols(bars)
    line, signal, _ = ind.macd(c, *p["macd"])
    adx = ind.adx(h, low, c, p["period"])
    exit_when = [_cross(-side, line, signal, i) for i in range(len(c))]
    return [s for i in range(len(c)) if _cross(side, line, signal, i) and adx[i] is not None and adx[i] >= p["adx_min"]
            for s in [_next_open(bars, i, side, exit_when=exit_when, max_hold=p["max_hold"])] if s]


def psar_flip(bars, p: dict, side: int) -> list[Signal]:
    """Parabolic SAR (Wilder 1978): the trend turns to ``side`` (the SAR flips under (over) price): in at the next open; the SAR in force
    on each later candle is the trailing stop (out where it is touched, the candle that reverses it)."""
    _, h, low, _ = _cols(bars)
    sar, d = ind.parabolic_sar(h, low, p["step"], p["max_step"])
    trail = [None] + [s if x == side else None for s, x in zip(sar[1:], d[:-1])]   # the SAR in force on candle j, if the trend into it is ours
    out = []
    for i in range(1, len(h)):
        if d[i] == side and d[i - 1] == -side:
            s = _next_open(bars, i, side, trail=trail, max_hold=p["max_hold"])
            if s:
                out.append(s)
    return out


def holy_grail(bars, p: dict, side: int) -> list[Signal]:
    """Raschke and Connors' Holy Grail (Street Smarts, 1995): ADX(14) over ``adx_min`` with the trend's DI on top, a candle touching the
    20 EMA (long: low at or under it); in on the next candle that trades over that candle's high (short: under its low); stop that
    candle's low (high); target the highest high (lowest low) of the ``swing`` candles before the touch; a ``max_hold`` cap."""
    _, h, low, c = _cols(bars)
    e = ind.ema(c, p["ema"])
    adx = ind.adx(h, low, c, p["period"])
    plus, minus = ind.dmi(h, low, c, p["period"])
    swing_hi, swing_lo = (_shift(x) for x in ind.donchian(h, low, p["swing"]))
    out = []
    for i in range(len(c) - 1):
        if e[i] is None or adx[i] is None or adx[i] < p["adx_min"] or not _gt(side, plus[i], minus[i]):
            continue
        touched = low[i] <= e[i] if side > 0 else h[i] >= e[i]
        if not touched:
            continue
        target = swing_hi[i] if side > 0 else swing_lo[i]
        stop = low[i] if side > 0 else h[i]
        s = _stop_entry(bars, i + 1, side, h[i] if side > 0 else low[i], signal=i, stop=stop, target=target, max_hold=p["max_hold"])
        if s and target is not None and side * (target - s.price) > 0:
            out.append(s)
    return out


def nr7_breakout(bars, p: dict, side: int) -> list[Signal]:
    """Crabel's narrow range (1990) and Raschke's NR4 inside day: a candle with the narrowest high-low range of the last ``nr`` (and inside
    the candle before it when ``inside``); the next candle trading above its high (under its low): in at the level, out at that candle's
    close (a day trade)."""
    _, h, low, _ = _cols(bars)
    rng = [x - y for x, y in zip(h, low)]
    out = []
    for i in range(p["nr"] - 1, len(h) - 1):
        if rng[i] > min(rng[i - p["nr"] + 1:i + 1]):
            continue
        if p["inside"] and not (i >= 1 and h[i] <= h[i - 1] and low[i] >= low[i - 1]):
            continue
        s = _stop_entry(bars, i + 1, side, h[i] if side > 0 else low[i], signal=i, day_trade=True)
        if s:
            out.append(s)
    return out


def williams_breakout(bars, p: dict, side: int) -> list[Signal]:
    """Larry Williams' volatility breakout: today's open +/- ``k`` x yesterday's high-low range; the candle trading through it: in at the
    level, out at that candle's close (a day trade)."""
    o, h, low, _ = _cols(bars)
    out = []
    for i in range(1, len(o)):
        level = o[i] + side * p["k"] * (h[i - 1] - low[i - 1])
        s = _stop_entry(bars, i, side, level, day_trade=True)
        if s:
            out.append(s)
    return out


def tsmom(bars, p: dict, side: int) -> list[Signal]:
    """Time-series momentum (Moskowitz, Ooi and Pedersen 2012): on a month's last candle, the return over the last ``lookback`` candles
    (252 = 12 months) above zero: long (under: short) at the next open, held to the next month's last candle's close (``hold_months``)."""
    _, _, _, c = _cols(bars)
    months = [(b.session.year, b.session.month) for b in bars]
    ends = [i for i in range(len(bars) - 1) if months[i + 1] != months[i]]
    out = []
    for n, i in enumerate(ends):
        if i < p["lookback"] or side * (c[i] / c[i - p["lookback"]] - 1) <= 0:
            continue
        exit_at = ends[n + p["hold_months"]] if n + p["hold_months"] < len(ends) else None
        exit_when = [False] * len(c)
        if exit_at is not None:
            exit_when[exit_at] = True
        s = _next_open(bars, i, side, exit_when=exit_when)
        if s:
            out.append(s)
    return out


def _r(name, primary, neighbours, fn, **kw) -> Rule:
    return Rule(name, primary, neighbours, fn, **kw)


# The pre-registered values (13 Nov 2026, before any result); every neighbour changes ONE value of the primary.
RULES = {r.name: r for r in (
    _r("connors_rsi2", {"trend_ma": 200, "rsi": 2, "entry": 5, "exit_ma": 5, "max_hold": 20},
       {"entry 10": {"entry": 10}, "exit sma 10": {"exit_ma": 10}}, connors_rsi2),
    _r("double_sevens", {"trend_ma": 200, "n": 7, "max_hold": 20}, {"n 5": {"n": 5}, "n 10": {"n": 10}}, double_sevens),
    _r("turtle", {"entry": 20, "exit": 10, "stop_n": 2.0, "max_hold": 250},
       {"system 2 (55/20)": {"entry": 55, "exit": 20}, "no 2N stop": {"stop_n": 0.0}}, turtle),
    _r("keltner_breakout", {"ema": 20, "atr": 10, "mult": 2.0, "max_hold": 60}, {"mult 1.5": {"mult": 1.5}, "mult 2.5": {"mult": 2.5}},
       keltner_breakout),
    _r("bollinger_squeeze", {"period": 20, "k": 2.0, "lookback": 125, "window": 10, "max_hold": 60},
       {"lookback 90": {"lookback": 90}, "lookback 180": {"lookback": 180}}, bollinger_squeeze),
    _r("supertrend_flip", {"period": 10, "mult": 3.0, "max_hold": 250}, {"7 3": {"period": 7}, "10 2": {"mult": 2.0}}, supertrend_flip),
    _r("ichimoku_tk", {"tenkan": 9, "kijun": 26, "senkou_b": 52, "cloud": True, "max_hold": 250}, {"no cloud filter": {"cloud": False}},
       ichimoku_tk),
    _r("heikin_ashi_turn", {"run": 1, "no_shadow": True, "max_hold": 250}, {"two candles": {"run": 2}, "any shadow": {"no_shadow": False}},
       heikin_ashi_turn),
    _r("adx_dmi", {"period": 14, "adx_min": 25, "max_hold": 250}, {"adx 20": {"adx_min": 20}, "adx 30": {"adx_min": 30}}, adx_dmi),
    _r("macd_adx", {"macd": [12, 26, 9], "period": 14, "adx_min": 25, "max_hold": 250}, {"adx 20": {"adx_min": 20}, "adx 30": {"adx_min": 30}},
       macd_adx),
    _r("psar_flip", {"step": 0.02, "max_step": 0.2, "max_hold": 250}, {"step 0.01": {"step": 0.01}, "max 0.1": {"max_step": 0.1}}, psar_flip),
    _r("holy_grail", {"period": 14, "adx_min": 30, "ema": 20, "swing": 20, "max_hold": 20},
       {"adx 25": {"adx_min": 25}, "hold 10": {"max_hold": 10}}, holy_grail),
    _r("nr7_breakout", {"nr": 7, "inside": False}, {"nr4 inside day": {"nr": 4, "inside": True}, "nr7 inside day": {"inside": True}},
       nr7_breakout, day_only=True),
    _r("williams_breakout", {"k": 0.5}, {"k 0.4": {"k": 0.4}, "k 0.6": {"k": 0.6}}, williams_breakout, day_only=True),
    _r("tsmom", {"lookback": 252, "hold_months": 1}, {"lookback 189": {"lookback": 189}, "lookback 126": {"lookback": 126}}, tsmom,
       day_only=True),
)}


def readings(rule: Rule, wanted) -> dict[str, dict]:
    out = {rr.PRIMARY: dict(rule.primary)}
    out.update({name: {**rule.primary, **change} for name, change in rule.neighbours.items()})
    return {k: v for k, v in out.items() if wanted(k)}


def run(inp: rr.RuleInput, rule: Rule, timeframes) -> list[dict]:
    frames = dict(osc._intraday(inp)) if any(tf != DAY for tf in timeframes) else {}
    frames[DAY] = inp.daily
    out = []
    for tf in timeframes:
        bars = frames.get(tf) or []
        if len(bars) < 3:
            continue
        for reading, p in readings(rule, inp.wants).items():
            for side in SIDES:
                if side < 0 and rule.long_only:
                    continue
                out += events(inp, tf, bars, rule.signals(bars, p, side), reading)
    return out


def tries_of(rule: Rule, timeframes) -> list[tuple[str, str]]:
    sides = ("long",) if rule.long_only else tuple(SIDES.values())
    names = [rr.PRIMARY, *rule.neighbours]
    return [(f"{tf}|{s}", r) for tf in timeframes for s in sides for r in names]


def _detector(rule: Rule, timeframes):
    def detect(inp: rr.RuleInput) -> list[dict]:
        return run(inp, rule, timeframes)
    detect.tries = tries_of(rule, timeframes)
    return detect


# The registry's detectors, one pair per rule: ``index_<rule>`` (NIFTY and BANKNIFTY: every timeframe, or day candles for a day-only
# rule) and ``stocks_<rule>`` (the F&O stocks: day candles). Each declares its own tries (timeframe | side x reading).
DETECTORS = {}
for _rule in RULES.values():
    DETECTORS[f"index_{_rule.name}"] = _detector(_rule, (DAY,) if _rule.day_only else TIMEFRAMES)
    DETECTORS[f"stocks_{_rule.name}"] = _detector(_rule, (DAY,))
globals().update(DETECTORS)
