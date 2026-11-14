"""T-2642 (owner mandate Part 4.1-4.2): the confirmation block of every entry card. No alert just because one indicator
flashes; independent dimensions, no double counting.

The indicators the ideas service already computes (one maths: shared/contracts/indicators.py, the Black-Scholes helpers
of ideas/ideas/options.py, the quote judge of ideas/ideas/liquidity.py, India VIX of ideas/ideas/vix_context.py) are
organised into independent GROUPS by config/confirmation.yaml (direction, volatility, derivatives, execution quality;
T-2763, owner 12 Nov 2026: price structure, trend, momentum and participation are one direction check, one vote). Each indicator belongs to exactly one group (the config is refused
otherwise) and votes +1 (for the card), -1 (against it), 0 (neutral) or has no data / stale data. A group casts ONE
vote however many of its indicators agree:

* CONFIRMS: more of its indicators for the card than against (a weak qualifier, such as ADX under its floor, turns this
  into MIXED: a trend that is not strong does not confirm);
* CONTRADICTS: more against than for;
* MIXED: as many for as against, or only neutral readings;
* NO_DATA / STALE: none of its indicators could be read (STALE when the data exists but is too old at the signal).

Directional indicators are read in the card's direction (a bullish card: price above the opening range confirms; a
bearish card: it contradicts). Volatility, derivatives and execution quality are not directional: they say whether the
conditions support the trade at all.

The block is stamped on every NEW entry event at signal time (IdeasService._commit -> stamp, event.detail[KEY]), so
outcome_records / performance read it with the idea. It changes no lane by itself: only a group in
``watch_on_contradiction`` (the direction) that CONTRADICTS writes ``watch`` ("Contradicted by direction now: ..."), which
desk_action.readiness_reason shows as the card's watch reason; unreadable rules write ``watch`` too (fails closed).
Pure: the caller passes the bars, the quote, the clock instant and the settings. Every threshold is UNCALIBRATED."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable

from shared.contracts import indicators as mi
from shared.contracts.engine_bars import FIRST_BAR_PROVISIONAL, KNOWN_SESSION, first_bar_provisional, resample
from shared.observability.percentile import percent_rank
from ideas.clock import ist_hhmm
from shared.session import IST
from shared.contracts.bar import Bar

KEY = "confirmation"
VERSION = "confirmation/1"
CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "confirmation.yaml"
CONFIRMS, CONTRADICTS, MIXED, NO_DATA, STALE = "CONFIRMS", "CONTRADICTS", "MIXED", "NO_DATA", "STALE"
WORDS = {CONFIRMS: "confirms", CONTRADICTS: "contradicts", MIXED: "mixed", NO_DATA: "no data", STALE: "stale"}
OK = "ok"
ENTRY_EVENTS = ("IDEA", "ACTIVATED", "NEW_IDEA")
WATCH_PREFIX = "Contradicted by {group} now"

# every indicator this module can judge, with its plain name (the config may only name these)
INDICATORS = {
    "orb": "opening range", "prev_day_levels": "previous day high / low", "swing_structure": "swing highs and lows",
    "retest": "retest of the broken level", "ema_alignment": "EMA 20 / 50", "ema_slope": "EMA 20 slope",
    "supertrend": "Supertrend", "adx": "ADX", "rsi": "RSI", "roc": "rate of change", "atr_percentile": "ATR",
    "bb_width_percentile": "Bollinger width", "vix_regime": "India VIX", "vwap_side": "VWAP",
    "relative_volume": "relative volume", "breadth": "market breadth", "open_interest": "open interest change",
    "implied_volatility": "implied volatility", "delta": "delta", "expiry_distance": "days to expiry",
    "spread": "bid/ask spread", "liquidity": "volume and open interest", "quote_freshness": "quote age",
}
THRESHOLDS = ("orb_minutes", "swing_lookback_bars", "retest_atr_fraction", "ema_fast", "ema_slow", "ema_slope_bars",
              "ema_slope_min_pct", "adx_period", "adx_min", "rsi_period", "rsi_bull", "rsi_bear", "roc_period",
              "roc_min_pct", "atr_period", "percentile_min_bars", "atr_percentile_min", "bb_period", "bb_k",
              "bb_width_percentile_min", "vix_percentile_max", "relative_volume_bars", "relative_volume_min",
              "expiry_min_sessions", "delta_min_abs", "delta_max_abs")
_INTS = ("orb_minutes", "swing_lookback_bars", "ema_fast", "ema_slow", "ema_slope_bars", "adx_period", "rsi_period",
         "roc_period", "atr_period", "percentile_min_bars", "bb_period", "relative_volume_bars")


# ── settings ───────────────────────────────────────────────────────────────────────────────────────────────────────
def settings(path: Path | None = None) -> dict | None:
    """config/confirmation.yaml checked, or None when ``enabled`` is false. Raises ValueError (or OSError / KeyError) on
    a missing or unreadable value, an unknown indicator or one indicator in two groups: the caller fails closed."""
    from config_cache import load_yaml
    raw = load_yaml(path or CONFIG_PATH)
    if not isinstance(raw, dict):
        raise ValueError("config/confirmation.yaml is not a mapping")
    return parse_settings(raw)


def parse_settings(raw: dict) -> dict | None:
    if not raw.get("enabled"):
        return None
    groups_in = raw.get("groups")
    if not isinstance(groups_in, dict) or not groups_in:
        raise ValueError("config/confirmation.yaml needs groups")
    seen: dict[str, str] = {}
    groups: dict[str, dict] = {}
    for name, block in groups_in.items():
        if not isinstance(block, dict) or not isinstance(block.get("indicators"), list) or not block["indicators"]:
            raise ValueError(f"config/confirmation.yaml group {name} needs a list of indicators")
        for ind in block["indicators"]:
            if ind not in INDICATORS:
                raise ValueError(f"config/confirmation.yaml group {name}: unknown indicator {ind!r}")
            if ind in seen:   # one indicator, one group: a reading is never counted twice
                raise ValueError(f"config/confirmation.yaml: {ind} is in both {seen[ind]} and {name}")
            seen[ind] = name
        qualifiers = list(block.get("qualifiers") or [])
        if any(q not in block["indicators"] for q in qualifiers):
            raise ValueError(f"config/confirmation.yaml group {name}: a qualifier must be one of its indicators")
        groups[str(name)] = {"label": str(block.get("label") or name), "indicators": list(block["indicators"]),
                             "qualifiers": qualifiers}
    watch = list(raw.get("watch_on_contradiction") or [])
    if any(g not in groups for g in watch):
        raise ValueError("config/confirmation.yaml watch_on_contradiction names an unknown group")
    thr_in = raw.get("thresholds")
    if not isinstance(thr_in, dict):
        raise ValueError("config/confirmation.yaml needs thresholds")
    thr: dict[str, float] = {}
    for key in THRESHOLDS:
        value = thr_in.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError(f"config/confirmation.yaml thresholds.{key} must be a number >= 0, got {value!r}")
        thr[key] = int(value) if key in _INTS else float(value)
        if key in _INTS and thr[key] < 1:
            raise ValueError(f"config/confirmation.yaml thresholds.{key} must be >= 1")
    out = {"groups": groups, "watch_on_contradiction": watch, "thresholds": thr}
    for key in ("bar_minutes", "max_bar_age_minutes", "history_bars"):
        value = raw.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
            raise ValueError(f"config/confirmation.yaml {key} must be > 0, got {value!r}")
        out[key] = int(value)
    # architecture review F5 (12 Nov 2026): how long a commit waits for a new entry's card bars before it saves
    value = raw.get("card_read_deadline_seconds")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not value > 0:
        raise ValueError(f"config/confirmation.yaml card_read_deadline_seconds must be > 0, got {value!r}")
    out["card_read_deadline_seconds"] = float(value)
    return out


# ── bars ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def bucket_bars(bars_1m: Iterable[Bar], at: datetime, minutes: int = 5) -> list[Bar]:
    """Closed 1-minute bars -> the ``minutes`` bars that ended by ``at``, from the day's real open (T-3162: the one grid,
    shared.session.grid_open; the clock grid put Muhurat's 14:20 open in a 14:15 bucket). A day of unknown times has no
    bars. Like Kite, a bucket is built from the minutes that traded."""
    closed = sorted((b for b in bars_1m or [] if b.ts + timedelta(minutes=1) <= at), key=lambda b: b.ts)
    return [Bar(b.at.astimezone(IST), b.open, b.high, b.low, b.close, b.volume)
            for b in resample(closed, minutes, KNOWN_SESSION, open_of=lambda r: r.ts, through=at)]


def merge_bars(history: Iterable[Bar] | None, session_1m: Iterable[Bar] | None, at: datetime, minutes: int,
               limit: int) -> list[Bar]:
    """The completed ``minutes`` bars of the underlying closed by ``at``: the stored ``history`` bars (earlier sessions
    and any part of today before the 1-minute bars), then today's 1-minute bars bucketed; at most ``limit`` bars."""
    step = timedelta(minutes=minutes)
    fresh = bucket_bars(session_1m or [], at, minutes)
    first = fresh[0].ts if fresh else None
    old = [b for b in history or [] if b.ts + step <= at and (first is None or b.ts < first)]
    return (sorted(old, key=lambda b: b.ts) + fresh)[-limit:]


# ── one indicator reading ──────────────────────────────────────────────────────────────────────────────────────────
def _read(vote: int | None, text: str, value: Any = None, state: str = OK) -> dict:
    out = {"vote": vote if state == OK else None, "state": state, "text": text}
    if value is not None:
        out["value"] = round(value, 4) if isinstance(value, float) else value
    return out


def _none(text: str) -> dict:
    return _read(None, text, state=NO_DATA)


def _stale(text: str) -> dict:
    return _read(None, text, state=STALE)


def _sign(x: float, floor: float = 0.0) -> int:
    return 1 if x > floor else -1 if x < -floor else 0


def _fmt(x: float) -> str:
    return f"{x:,.2f}"


@dataclass
class Inputs:
    """What one card's confirmation is judged on (all closed by ``at``)."""
    direction: int | None                  # +1 bullish / -1 bearish (direction_arbiter.direction)
    at: datetime                           # the entry event's bar close
    bars: list[Bar]                        # completed 5-minute bars of the underlying (merge_bars)
    prev: Any = None                       # the previous session's DailyContext (high, low), None = not loaded
    kind: str = "OPTION"                   # OPTION | EQUITY
    contract: dict | None = None
    quote: dict | None = None              # liquidity.build_quote of the contract at the signal, None = not read
    quote_state: str | None = None         # "fresh" | "stale" | None (no live quote held)
    quote_age_s: float | None = None
    vix: dict | None = None                # vix_context.vix_context, None = not read
    breadth: dict | None = None            # {vote, text}: no breadth is recorded at signal time today
    rate: float | None = None              # the risk-free rate (ideas.yaml options.risk_free_rate)
    sessions_to_expiry: Callable[[date, date], int] | None = None
    # T-3594: the underlying's first_bar block of GET /bars (bar_source.first_bar), None = not known (said nothing)
    first_bar: dict | None = None


def _or_note(inp: Inputs) -> str:
    """T-3594: " (opening range provisional (live ticks))" while the session's first bar is the tick-built one."""
    return f" (opening range {FIRST_BAR_PROVISIONAL})" if first_bar_provisional(inp.first_bar) else ""


class _Bars:
    """The bar series one card is judged on, with the derived lists read once."""

    def __init__(self, inp: Inputs, cfg: dict):
        self.bars = inp.bars
        self.h = [b.high for b in inp.bars]
        self.l = [b.low for b in inp.bars]
        self.c = [b.close for b in inp.bars]
        self.v = [b.volume for b in inp.bars]
        day = inp.at.astimezone(IST).date()
        self.session = [b for b in inp.bars if b.session == day]
        self.minutes = cfg["bar_minutes"]
        last_end = inp.bars[-1].ts + timedelta(minutes=self.minutes) if inp.bars else None
        age = (inp.at - last_end).total_seconds() / 60 if last_end else None
        if last_end is None:
            self.why_missing = "no completed bar of the underlying"
        elif age > cfg["max_bar_age_minutes"]:
            self.why_missing = (f"the last bar closed {ist_hhmm(last_end)}, {age:.0f} min before the signal (limit "
                                f"{cfg['max_bar_age_minutes']} min)")
        else:
            self.why_missing = None
        self.stale = last_end is not None and self.why_missing is not None
        self._atr = None

    def atr_values(self, period: int) -> list[float | None]:
        if self._atr is None:
            self._atr = mi.atr(self.h, self.l, self.c, period)
        return self._atr


def _need(series: list, n: int, what: str) -> dict | None:
    return None if len(series) >= n else _none(f"needs {n} bars for {what}, has {len(series)}")


# price structure ---------------------------------------------------------------------------------------------------
def _orb(b: _Bars, inp: Inputs, t: dict) -> dict:
    if not b.session:
        return _none("no bar of today's session yet")
    start = b.session[0].ts
    end = start + timedelta(minutes=t["orb_minutes"])
    if b.session[-1].ts + timedelta(minutes=b.minutes) <= end:
        return _none(f"the {t['orb_minutes']}-min opening range is not complete yet")
    rng = [x for x in b.session if x.ts < end]
    hi, lo, close = max(x.high for x in rng), min(x.low for x in rng), b.c[-1]
    side = 1 if close > hi else -1 if close < lo else 0
    where = (f"above the opening-range high {_fmt(hi)}" if side > 0 else f"below the opening-range low {_fmt(lo)}"
             if side < 0 else f"inside the opening range {_fmt(lo)}-{_fmt(hi)}")
    return _read(side * inp.direction, f"close {_fmt(close)} {where}{_or_note(inp)}", round(close, 2))


def _prev_levels(b: _Bars, inp: Inputs, t: dict) -> dict:
    prev = inp.prev
    if prev is None or getattr(prev, "high", None) is None:
        return _none("the previous session's high and low are not loaded")
    close = b.c[-1]
    side = 1 if close > prev.high else -1 if close < prev.low else 0
    where = (f"above the previous day high {_fmt(prev.high)}" if side > 0 else
             f"below the previous day low {_fmt(prev.low)}" if side < 0 else
             f"between the previous day low {_fmt(prev.low)} and high {_fmt(prev.high)}")
    return _read(side * inp.direction, f"close {where}", round(close, 2))


def _swings(b: _Bars, t: dict) -> tuple[list[float], list[float]]:
    n = min(len(b.bars), t["swing_lookback_bars"])
    h, lo = b.h[-n:], b.l[-n:]
    highs = [h[i] for i in range(1, n - 1) if h[i] > h[i - 1] and h[i] > h[i + 1]]
    lows = [lo[i] for i in range(1, n - 1) if lo[i] < lo[i - 1] and lo[i] < lo[i + 1]]
    return highs, lows


def _swing_structure(b: _Bars, inp: Inputs, t: dict) -> dict:
    highs, lows = _swings(b, t)
    if len(highs) < 2 or len(lows) < 2:
        return _none(f"fewer than two swing highs and lows in the last {t['swing_lookback_bars']} bars")
    hh, hl = highs[-1] > highs[-2], lows[-1] > lows[-2]
    side = 1 if hh and hl else -1 if not hh and not hl else 0
    text = ("higher highs and higher lows" if side > 0 else "lower highs and lower lows" if side < 0 else
            "swings mixed (" + ("higher high, lower low" if hh else "lower high, higher low") + ")")
    return _read(side * inp.direction, text)


def _retest(b: _Bars, inp: Inputs, t: dict) -> dict:
    d = inp.direction
    atr = b.atr_values(t["atr_period"])[-1]
    if atr is None:
        return _none(f"needs {t['atr_period']} bars for the ATR")
    levels = []
    if b.session:
        start = b.session[0].ts + timedelta(minutes=t["orb_minutes"])
        rng = [x for x in b.session if x.ts < start]
        if rng and b.session[-1].ts >= start:
            levels.append(("opening-range " + ("high" if d > 0 else "low"),
                           max(x.high for x in rng) if d > 0 else min(x.low for x in rng)))
    if inp.prev is not None and getattr(inp.prev, "high", None) is not None:
        levels.append(("previous day " + ("high" if d > 0 else "low"), inp.prev.high if d > 0 else inp.prev.low))
    if not levels:
        return _none("no level to retest (opening range not complete, previous day not loaded)")
    close = b.c[-1]
    broken = [(name, lv) for name, lv in levels if d * (close - lv) > 0]
    if not broken:
        return _read(0, "no level broken in the card's direction yet")
    name, level = min(broken, key=lambda x: abs(close - x[1]))   # the nearest broken level
    note = _or_note(inp) if name.startswith("opening-range") else ""
    tol = t["retest_atr_fraction"] * atr
    crossed = False
    for bar in b.session:
        if not crossed:
            crossed = d * (bar.close - level) > 0
            continue
        touch = bar.low <= level + tol if d > 0 else bar.high >= level - tol
        if touch and d * (bar.close - level) > 0:
            when = ist_hhmm(bar.ts + timedelta(minutes=b.minutes))
            return _read(1, f"retested the {name} {_fmt(level)} at {when} and held{note}", round(level, 2))
    return _read(0, f"broke the {name} {_fmt(level)}, no retest yet{note}", round(level, 2))


# trend -------------------------------------------------------------------------------------------------------------
def _ema_alignment(b: _Bars, inp: Inputs, t: dict) -> dict:
    if (miss := _need(b.c, t["ema_slow"], f"EMA {t['ema_slow']}")) is not None:
        return miss
    fast, slow, close = mi.ema(b.c, t["ema_fast"])[-1], mi.ema(b.c, t["ema_slow"])[-1], b.c[-1]
    side = 1 if close > fast > slow else -1 if close < fast < slow else 0
    text = (f"close over EMA {t['ema_fast']} over EMA {t['ema_slow']}" if side > 0 else
            f"close under EMA {t['ema_fast']} under EMA {t['ema_slow']}" if side < 0 else
            f"EMAs not aligned (close {_fmt(close)}, EMA {t['ema_fast']} {_fmt(fast)}, EMA {t['ema_slow']} {_fmt(slow)})")
    return _read(side * inp.direction, text)


def _ema_slope(b: _Bars, inp: Inputs, t: dict) -> dict:
    if (miss := _need(b.c, t["ema_fast"] + t["ema_slope_bars"], f"the EMA {t['ema_fast']} slope")) is not None:
        return miss
    e = mi.ema(b.c, t["ema_fast"])
    now, then = e[-1], e[-1 - t["ema_slope_bars"]]
    pct = (now / then - 1) * 100 if then else 0.0
    side = _sign(pct, t["ema_slope_min_pct"])
    word = "rising" if side > 0 else "falling" if side < 0 else "flat"
    return _read(side * inp.direction, f"EMA {t['ema_fast']} {word} ({pct:+.2f}% over {t['ema_slope_bars']} bars)", pct)


def _supertrend(b: _Bars, inp: Inputs, t: dict) -> dict:
    from ideas.indicators import supertrend_params   # the one configured Supertrend (config/indicators.yaml)
    period, mult = supertrend_params()
    _, direction, _ = mi.supertrend(b.h, b.l, b.c, period, mult)
    if not direction or direction[-1] is None:
        return _none(f"needs more bars for Supertrend {period}/{mult:g}")
    side = int(direction[-1])
    return _read(side * inp.direction, f"Supertrend {'up' if side > 0 else 'down'}")


def _adx(b: _Bars, inp: Inputs, t: dict) -> dict:
    value = mi.adx(b.h, b.l, b.c, t["adx_period"])[-1] if b.c else None
    if value is None:
        return _none(f"needs {2 * t['adx_period']} bars for ADX")
    strong = value >= t["adx_min"]
    return _read(1 if strong else 0, f"ADX {value:.0f} ({'strong' if strong else 'weak'} trend; floor "
                                     f"{t['adx_min']:g})", value)


# momentum ----------------------------------------------------------------------------------------------------------
def _vote_rsi(b: _Bars, inp: Inputs, t: dict) -> dict:
    value = mi.rsi(b.c, t["rsi_period"])[-1] if b.c else None
    if value is None:
        return _none(f"needs {t['rsi_period'] + 1} bars for RSI")
    side = 1 if value >= t["rsi_bull"] else -1 if value <= t["rsi_bear"] else 0
    return _read(side * inp.direction, f"RSI {value:.0f}", value)


def _roc(b: _Bars, inp: Inputs, t: dict) -> dict:
    value = mi.roc(b.c, t["roc_period"])
    if value is None:
        return _none(f"needs {t['roc_period'] + 1} bars for the rate of change")
    return _read(_sign(value, t["roc_min_pct"]) * inp.direction,
                 f"{value:+.2f}% over {t['roc_period']} bars", value)


# volatility (not directional) --------------------------------------------------------------------------------------
def _atr_percentile(b: _Bars, inp: Inputs, t: dict) -> dict:
    values = [v for v in b.atr_values(t["atr_period"]) if v is not None]
    if len(values) < t["percentile_min_bars"]:
        return _none(f"needs {t['percentile_min_bars']} ATR values for a percentile, has {len(values)}")
    pct = percent_rank(values, values[-1])
    ok = pct >= t["atr_percentile_min"]
    return _read(1 if ok else -1, f"ATR at percentile {pct:.0f} of recent bars"
                                  f"{'' if ok else ' (too quiet to reach a target)'}", pct)


def _bb_width(b: _Bars, inp: Inputs, t: dict) -> dict:
    mid, up, lo = mi.bollinger(b.c, t["bb_period"], t["bb_k"])
    widths = [(u - lw) / m * 100 for m, u, lw in zip(mid, up, lo) if m not in (None, 0) and u is not None]
    if len(widths) < t["percentile_min_bars"]:
        return _none(f"needs {t['percentile_min_bars']} band widths for a percentile, has {len(widths)}")
    pct = percent_rank(widths, widths[-1])
    ok = pct >= t["bb_width_percentile_min"]
    return _read(1 if ok else -1, f"Bollinger width at percentile {pct:.0f}{'' if ok else ' (squeezed)'}", pct)


def _vix(b: _Bars | None, inp: Inputs, t: dict) -> dict:
    vix = inp.vix
    if not isinstance(vix, dict):
        return _none("India VIX not read")
    if vix.get("state") != "OK":
        why = str(vix.get("reason") or "India VIX unavailable")
        return _stale(why) if "stale" in why.lower() else _none(why)
    pct = float(vix["percentile_1y"])
    ok = pct < t["vix_percentile_max"]
    return _read(1 if ok else -1, f"India VIX {vix.get('close')} at percentile {pct:.0f} of a year (previous "
                                  f"close){'' if ok else ': premiums expensive'}", pct)


# participation -----------------------------------------------------------------------------------------------------
def _vwap_side(b: _Bars, inp: Inputs, t: dict) -> dict:
    s = b.session
    if not s:
        return _none("no bar of today's session yet")
    if sum(max(x.volume, 0) for x in s) <= 0:
        return _none("no traded volume (an index): no real VWAP")
    value = mi.vwap([x.high for x in s], [x.low for x in s], [x.close for x in s], [x.volume for x in s])
    close = b.c[-1]
    side = _sign(close - value)
    return _read(side * inp.direction, f"close {_fmt(close)} {'above' if side > 0 else 'below' if side < 0 else 'at'} "
                                       f"VWAP {_fmt(value)}", value)


def _relative_volume(b: _Bars, inp: Inputs, t: dict) -> dict:
    n = t["relative_volume_bars"]
    if len(b.v) < n + 1:
        return _none(f"needs {n + 1} bars for relative volume, has {len(b.v)}")
    base = [v for v in b.v[-n - 1:-1] if v > 0]
    if not base or b.v[-1] <= 0:
        return _none("no traded volume (an index): relative volume not real")
    rv = b.v[-1] / (sum(base) / len(base))
    last = b.bars[-1]
    if rv < t["relative_volume_min"]:
        return _read(0, f"volume {rv:.1f}x its {n}-bar average (ordinary)", rv)
    move = _sign(last.close - last.open)
    word = "with" if move * inp.direction > 0 else "against" if move * inp.direction < 0 else "on a flat bar, not"
    return _read(move * inp.direction, f"volume {rv:.1f}x its {n}-bar average, {word} the card's direction", rv)


def _breadth(b: _Bars | None, inp: Inputs, t: dict) -> dict:
    br = inp.breadth
    if not isinstance(br, dict) or br.get("vote") not in (1, -1, 0):
        return _none("market breadth is not recorded at signal time")
    return _read(int(br["vote"]) * inp.direction, str(br.get("text") or "market breadth"))


# derivatives (not directional; options only) -----------------------------------------------------------------------
def _option_facts(b: _Bars, inp: Inputs) -> dict | None:
    """{spot, strike, expiry, years, type, premium} of an option card, None when not an option / unreadable."""
    c = inp.contract or {}
    if inp.kind != "OPTION" or not c:
        return None
    try:
        expiry = date.fromisoformat(str(c.get("expiry"))[:10])
        strike, kind = float(c.get("strike")), str(c.get("option_type") or "").upper()
    except (TypeError, ValueError):
        return None
    if kind not in ("CE", "PE"):
        return None
    import shared.session
    from shared.contracts.kite_names import option_is_index
    index = option_is_index(c.get("underlying") or c.get("name"), c.get("tradingsymbol"))
    if index is None:   # T-3597: index or stock option unknown -> no expiry instant, no derivatives read
        return None
    close_at = shared.session.option_expiry_at(expiry, index=index)   # the schedule's expiry close (T-360 / T-3595)
    years = max((close_at - inp.at).total_seconds(), 0) / (365 * 86400)
    q = inp.quote or {}
    premium = q.get("ltp") if isinstance(q.get("ltp"), (int, float)) and q.get("ltp") > 0 else None
    if premium is None and isinstance(q.get("bid"), (int, float)) and isinstance(q.get("ask"), (int, float)):
        premium = (q["bid"] + q["ask"]) / 2 if q["bid"] > 0 and q["ask"] >= q["bid"] else None
    return {"spot": b.c[-1] if b and b.c else None, "strike": strike, "expiry": expiry, "years": years, "type": kind,
            "premium": premium}


def _iv(f: dict, inp: Inputs) -> float | None:
    from shared.contracts.option_facts import implied_vol
    if f["premium"] is None or f["spot"] is None or inp.rate is None or f["years"] <= 0 or inp.quote_state != "fresh":
        return None
    return implied_vol(f["premium"], f["spot"], f["strike"], f["years"], inp.rate, f["type"])


def _not_option(inp: Inputs) -> dict | None:
    return _none("not an option") if inp.kind != "OPTION" else None


def _open_interest(b: _Bars | None, inp: Inputs, t: dict) -> dict:
    return _not_option(inp) or _none("open-interest change is not recorded at signal time")


def _quote_miss(inp: Inputs) -> dict:
    if inp.quote_state == "stale":
        return _stale(f"the last live quote is {inp.quote_age_s:.0f} s old" if inp.quote_age_s is not None
                      else "the last live quote is too old")
    return _none("no live quote of the contract at the signal")


def _implied_volatility(b: _Bars, inp: Inputs, t: dict) -> dict:
    if (miss := _not_option(inp)) is not None:
        return miss
    f = _option_facts(b, inp)
    if f is None:
        return _none("the contract cannot be read")
    if inp.quote_state != "fresh" or f["premium"] is None:
        return _quote_miss(inp)
    iv = _iv(f, inp)
    if iv is None:
        return _none("implied volatility could not be solved from the premium")
    return _read(0, f"IV {iv * 100:.1f}% (information: no IV history to judge it against)", iv)


def _delta(b: _Bars, inp: Inputs, t: dict) -> dict:
    from shared.contracts.option_facts import bs_delta
    if (miss := _not_option(inp)) is not None:
        return miss
    f = _option_facts(b, inp)
    if f is None:
        return _none("the contract cannot be read")
    if inp.quote_state != "fresh" or f["premium"] is None:
        return _quote_miss(inp)
    iv = _iv(f, inp)
    if iv is None:
        return _none("delta needs the implied volatility, which could not be solved")
    value = abs(bs_delta(f["spot"], f["strike"], f["years"], iv, inp.rate, f["type"]))
    ok = t["delta_min_abs"] <= value <= t["delta_max_abs"]
    why = "" if ok else " (far out of the money)" if value < t["delta_min_abs"] else " (deep in the money)"
    return _read(1 if ok else -1, f"delta {value:.2f}{why}", value)


def _expiry_distance(b: _Bars | None, inp: Inputs, t: dict) -> dict:
    if (miss := _not_option(inp)) is not None:
        return miss
    try:
        expiry = date.fromisoformat(str((inp.contract or {}).get("expiry"))[:10])
    except (TypeError, ValueError):
        return _none("the contract's expiry cannot be read")
    if inp.sessions_to_expiry is None:
        return _none("the session calendar was not read")
    try:
        left = inp.sessions_to_expiry(inp.at.astimezone(IST).date(), expiry)
    except Exception:  # noqa: BLE001 - an unverified calendar: no reading, never a guess
        return _none("the session calendar could not count the sessions to expiry")
    ok = left >= t["expiry_min_sessions"]
    return _read(1 if ok else -1, f"{left} session{'' if left == 1 else 's'} to expiry"
                                  f"{'' if ok else ' (expiry decay against a buyer)'}", left)


# execution quality (not directional) -------------------------------------------------------------------------------
def _quote_ok(inp: Inputs) -> dict | None:
    if inp.kind != "OPTION":
        return _none("a stock: no option quote is judged at signal time")
    if inp.quote_state != "fresh" or not isinstance(inp.quote, dict):
        return _quote_miss(inp)
    return None


def _spread(b: _Bars | None, inp: Inputs, t: dict) -> dict:
    if (miss := _quote_ok(inp)) is not None:
        return miss
    pct, limit = inp.quote.get("spread_pct"), (inp.quote.get("limits") or {}).get("max_spread_pct")
    if pct is None:
        return _none("no two-sided bid/ask in the quote")
    if limit is None:
        return _none("no spread limit configured (risk.yaml option_quality)")
    ok = pct <= limit
    return _read(1 if ok else -1, f"spread {pct:g}% ({'within' if ok else 'above'} the {limit:g}% limit)", pct)


def _liquidity(b: _Bars | None, inp: Inputs, t: dict) -> dict:
    if (miss := _quote_ok(inp)) is not None:
        return miss
    q, lim = inp.quote, inp.quote.get("limits") or {}
    vol, oi = q.get("volume_lots"), q.get("oi_lots")
    if vol is None or oi is None:
        return _none("volume or open interest missing from the quote")
    if lim.get("min_volume_lots") is None or lim.get("min_oi_lots") is None:
        return _none("no volume / open-interest minimum configured (risk.yaml option_quality)")
    ok = vol >= lim["min_volume_lots"] and oi >= lim["min_oi_lots"]
    return _read(1 if ok else -1, f"volume {vol:,.0f} lots, open interest {oi:,.0f} lots"
                                  f"{'' if ok else ' (below the minimum)'}")


def _quote_freshness(b: _Bars | None, inp: Inputs, t: dict) -> dict:
    if inp.kind != "OPTION":
        return _none("a stock: no option quote is judged at signal time")
    if inp.quote_state == "fresh":
        age = f" ({inp.quote_age_s:.0f} s old)" if inp.quote_age_s is not None else ""
        return _read(1, f"live quote{age}", inp.quote_age_s)
    return _quote_miss(inp)


READERS: dict[str, tuple[Callable, bool]] = {   # name -> (reader, needs the underlying's bars)
    "orb": (_orb, True), "prev_day_levels": (_prev_levels, True), "swing_structure": (_swing_structure, True),
    "retest": (_retest, True), "ema_alignment": (_ema_alignment, True), "ema_slope": (_ema_slope, True),
    "supertrend": (_supertrend, True), "adx": (_adx, True), "rsi": (_vote_rsi, True), "roc": (_roc, True),
    "atr_percentile": (_atr_percentile, True), "bb_width_percentile": (_bb_width, True), "vix_regime": (_vix, False),
    "vwap_side": (_vwap_side, True), "relative_volume": (_relative_volume, True), "breadth": (_breadth, False),
    "open_interest": (_open_interest, False), "implied_volatility": (_implied_volatility, True),
    "delta": (_delta, True), "expiry_distance": (_expiry_distance, False), "spread": (_spread, False),
    "liquidity": (_liquidity, False), "quote_freshness": (_quote_freshness, False),
}
assert set(READERS) == set(INDICATORS)


def read_indicator(name: str, b: _Bars, inp: Inputs, t: dict) -> dict:
    reader, needs_bars = READERS[name]
    if needs_bars and b.why_missing is not None:
        return _stale(b.why_missing) if b.stale else _none(b.why_missing)
    try:
        return reader(b, inp, t)
    except (ArithmeticError, ValueError, TypeError) as exc:   # one unreadable value is that reading's no data
        return _none(f"could not be read ({type(exc).__name__})")


# ── one vote per group ─────────────────────────────────────────────────────────────────────────────────────────────
def group_verdict(readings: dict[str, dict], qualifiers: Iterable[str] = ()) -> tuple[str, str]:
    """(verdict, plain words) of one group from its indicators' readings: ONE vote, however many agree."""
    qual = set(qualifiers)
    votes = {k: r for k, r in readings.items() if r["state"] == OK and k not in qual}
    if not votes:
        states = [r["state"] for k, r in readings.items() if k not in qual]
        verdict = STALE if STALE in states else NO_DATA
        return verdict, "; ".join(f"{INDICATORS[k]}: {r['text']}" for k, r in readings.items() if k not in qual)
    pro = [k for k, r in votes.items() if r["vote"] > 0]
    con = [k for k, r in votes.items() if r["vote"] < 0]
    verdict = CONFIRMS if len(pro) > len(con) else CONTRADICTS if len(con) > len(pro) else MIXED
    weak = [k for k in qual if readings.get(k, {}).get("state") == OK and readings[k]["vote"] == 0]
    if verdict == CONFIRMS and weak:
        verdict = MIXED
    lead = con if verdict == CONTRADICTS else pro if verdict == CONFIRMS else pro + con
    words = [f"{INDICATORS[k]}: {votes[k]['text']}" for k in lead] or \
            [f"{INDICATORS[k]}: {r['text']}" for k, r in votes.items()]
    words += [f"{INDICATORS[k]}: {readings[k]['text']}" for k in qual if readings.get(k, {}).get("state") == OK]
    return verdict, "; ".join(words)


def entry_trigger(event_type: str, price: float | None, at: datetime, family: str | None, detail: dict | None) -> str:
    """'Entry trigger: activated at 110.55 on the 10:46 bar (staged breakout)'."""
    word = {"ACTIVATED": "activated", "NEW_IDEA": "entry", "IDEA": "idea card"}.get(event_type, event_type.lower())
    fam = str(family or "").replace("_", " ").lower()
    level = (detail or {}).get("level")
    lv = f", level {_fmt(float(level))}" if isinstance(level, (int, float)) and not isinstance(level, bool) else ""
    px = f" at {price:g}" if isinstance(price, (int, float)) else ""
    return f"Entry trigger: {word}{px} on the {ist_hhmm(at)} bar{f' ({fam}{lv})' if fam or lv else ''}"


def build(inp: Inputs, cfg: dict, trigger: str = "") -> dict:
    """The confirmation block of one entry: {version, as_of, direction, entry_trigger, groups {name: {label, verdict,
    text, indicators}}, confirms, contradicts, mixed, missing, stale, summary, watch?}."""
    t = cfg["thresholds"]
    out: dict = {"version": VERSION, "as_of": inp.at.isoformat(), "entry_trigger": trigger,
                 "direction": {1: "bullish", -1: "bearish"}.get(inp.direction)}
    if inp.direction not in (1, -1):
        out.update(groups={}, confirms=[], contradicts=[], mixed=[], missing=["the card's direction"], stale=[],
                   summary="Confirmation not judged: the card's direction could not be read")
        return out
    b = _Bars(inp, cfg)
    groups: dict[str, dict] = {}
    for name, g in cfg["groups"].items():
        readings = {k: read_indicator(k, b, inp, t) for k in g["indicators"]}
        verdict, text = group_verdict(readings, g["qualifiers"])
        groups[name] = {"label": g["label"], "verdict": verdict, "text": text, "indicators": readings}
    out["groups"] = groups
    pick = lambda v: [groups[n]["label"] for n in groups if groups[n]["verdict"] == v]   # noqa: E731
    out.update(confirms=pick(CONFIRMS), contradicts=pick(CONTRADICTS), mixed=pick(MIXED))
    out["missing"] = [f"{g['label']}: {INDICATORS[k]} ({r['text']})" for g in groups.values()
                      for k, r in g["indicators"].items() if r["state"] == NO_DATA]
    out["stale"] = [f"{g['label']}: {INDICATORS[k]} ({r['text']})" for g in groups.values()
                    for k, r in g["indicators"].items() if r["state"] == STALE]
    out["summary"] = summary(out, len(groups))
    for name in cfg["watch_on_contradiction"]:
        g = groups.get(name)
        if g and g["verdict"] == CONTRADICTS:
            out["watch"] = f"{WATCH_PREFIX.format(group=g['label'].lower())}: {g['text']}"
            break
    else:
        # T-3466 (live 13 Nov: 13 of 20 stock ideas confirmed with an empty Direction group, "the last bar closed 15:30,
        # 1095 min before the signal" / "no completed bar of the underlying"): a card whose underlying's bars are
        # missing or not today's has had no direction check, so it never counts as checked: held as Not ready with
        # the reason (fails closed, as for unreadable rules); stated on the card and its alert, never a silence
        for name in cfg["watch_on_contradiction"]:
            g = groups.get(name)
            if g and b.why_missing is not None and g["verdict"] in (NO_DATA, STALE):
                out["unchecked"] = f"{g['label']}: {b.why_missing}"
                out["watch"] = f"Not ready: the {g['label'].lower()} check could not be done ({b.why_missing})"
                break
    return out


def summary(block: dict, n: int) -> str:
    """'2 of 4 groups confirm (Direction, Execution quality); contradicts: Volatility; no data or stale: Derivatives'."""
    parts = [f"{len(block['confirms'])} of {n} groups confirm"
             + (f" ({', '.join(block['confirms'])})" if block["confirms"] else "")]
    if block["contradicts"]:
        parts.append("contradicts: " + ", ".join(block["contradicts"]))
    gone = [g["label"] for g in (block.get("groups") or {}).values() if g["verdict"] in (NO_DATA, STALE)]
    if gone:
        parts.append("no data or stale: " + ", ".join(gone))
    return "; ".join(parts)


def unreadable(why: str) -> dict:
    """The block when the rules could not be read: the card is held (fails closed)."""
    return {"version": VERSION, "unreadable": why, "groups": {},
            "watch": f"Not ready: the direction check could not be done ({why})"}


def watch_reason(detail: dict | None) -> str | None:
    """The stored block's watch reason (direction contradicts, or rules unreadable at signal time), else None."""
    block = (detail or {}).get(KEY) if isinstance(detail, dict) else None
    return str(block["watch"]) if isinstance(block, dict) and block.get("watch") else None


def stamp(ideas: Iterable, known: set, cfg: dict | None, inputs_for: Callable[[Any, Any], Inputs],
          unreadable_why: str | None = None) -> int:
    """Put the confirmation block on every NEW entry event (IDEA / ACTIVATED / NEW_IDEA not in ``known``):
    ``event.detail[KEY]``. ``cfg`` None and no ``unreadable_why``: the rule is off, nothing is stamped. A card whose
    inputs cannot be built gets a block whose groups say no data (never a guess). Returns events stamped."""
    if cfg is None and unreadable_why is None:
        return 0
    n = 0
    for idea in ideas:
        for event in idea.events:
            if event.type not in ENTRY_EVENTS or event.event_id in known or KEY in event.detail:
                continue
            if unreadable_why is not None:
                event.detail[KEY] = unreadable(unreadable_why)
            else:
                try:
                    trigger = entry_trigger(event.type, event.price, event.at, idea.family, event.detail)
                    event.detail[KEY] = build(inputs_for(idea, event), cfg, trigger)
                except Exception as exc:  # noqa: BLE001 - this card's check failed: it is held, the pass goes on
                    import logging
                    logging.getLogger(__name__).warning("confirmation_build_failed idea=%s", idea.idea_id,
                                                        exc_info=True)
                    event.detail[KEY] = unreadable(f"it failed: {type(exc).__name__}")
            n += 1
    return n
