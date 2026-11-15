"""T-3569 / T-3587: pre-registered research variants of the live idea families as rows of the nightly research rule library
(backtest/studies/research_rules.yaml, backtest/research_rules.py). ONE tool for every family: the family is a field of the variant, its
signals come from the family's own live code. RESEARCH ONLY, NOT CERTIFIED: no idea, no alert, no order, and no live family's rule
(config/signal_engine.yaml, ideas.yaml, strategies.yaml) is ever changed.

Signal sources (``SOURCES``, one per family; the signals are the ones the nightly backtest's family trades):

* ``INTRADAY_44EMA_PULLBACK``  ``backtest.core.ema44.signals_by_session`` (the live rule on the shipped signal_engine.yaml), 5-minute bars,
                               lines "ce" (long) / "pe" (short), the rule's invalidation as the stop, flat by the plan exit the same day;
* ``BREAKOUT`` / ``PULLBACK``   ``backtest.core.engine.equity_signals`` (the EQUITY layer's ``simulate_equity``, SELL kept), on the layer's
                               15-minute bars (backtest.yaml engine.equity.bar_minutes, resampled from the 5-minute bars), lines "buy" /
                               "sell", the card's stop, its first target, and the idea's own time limit (FLASH buy 10 sessions, flat at the
                               last session's close; intraday cash short: the plan exit the same day).

What a row varies is pre-registered (``PREREGS``; ``variants``: one registry row and one detector function each, named by the variant in lower
case, its ``family`` given by the variant or the file; the knobs and neighbours are read from the file, never tuned after a run):

* ``skip_open_minutes``  entry filter: no signal in the first N minutes after the session's open (shared.session.fetch_start);
* ``target_r``           exit: the target in R (R = |entry - stop|); null = no R target;
* ``target_scale``       exit: the family's own first target, its distance from the entry times this; null = not used;
* ``time_stop_minutes``  exit: flat at the close of the last bar inside N minutes from the entry when neither stop nor target was hit;
* ``trail`` (T-3389)     exit: a trailing stop (``trail_walk``): "r" (``trail_step_r`` / ``trail_lock_r`` / ``trail_max``, the live option
                         trail's shape on the underlying) or "atr" (``trail_atr`` x ATR(14) of the bars closed by the signal, from the best
                         price; ``trail_atr_range`` when NIFTY's intraday regime at the signal on ``regime_bars`` closed 5-minute bars is RANGE:
                         regime_report.RegimeAt, the lane's live classifier; such a row reads NIFTY, params nifty_bars); ``trail_after_minutes``:
                         no move before N minutes from the entry. null = no trail (held_exit, unchanged).

A row is scored on the instrument its registry row's ``costs`` charges (futures: the stock future, the contract-choice variant against the
family's own instrument; delivery: cash, the family's own cost, as the like-for-like baseline). Entry at the open of the bar after the
signal (the backtest's MARKET fill); a signal whose entry open is already through the stop is skipped (no defined risk); a signal while
the previous trade of the same reading is still open is skipped (the backtest's BUSY rule).
"""
from __future__ import annotations

import hashlib
import json
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import shared.session
from shared.session import IST
from backtest import research_rules as rr
from backtest.core import ema44
from shared.contracts.setup_evaluator import held_exit

KNOBS = ("skip_open_minutes", "target_r", "target_scale", "time_stop_minutes",
         "trail", "trail_step_r", "trail_lock_r", "trail_max", "trail_atr", "trail_atr_range", "trail_after_minutes", "regime_bars")
NO_ADDS = {"enabled": False, "max_adds": 0, "after_atr": 0.0}
STUDIES = Path(__file__).resolve().parents[1] / "studies"
PREREGS = ("t3569_ema44_variants_preregistration.json", "t3587_family_variants_preregistration.json", "t3389_ema44_trail_preregistration.json")


@dataclass(frozen=True)
class Signal:
    """One family signal: the trade opens at the first bar at or after ``at``; ``sessions`` 1 = flat by the plan exit the same day."""
    line: str
    side: int
    at: datetime
    stop: float
    target: float | None = None
    sessions: int = 1


def _load() -> dict:
    out = {}
    for name in PREREGS:
        doc = json.loads((STUDIES / name).read_text(encoding="utf-8"))
        for variant, spec in doc["variants"].items():
            family = spec.get("family") or doc.get("family")
            if variant in out or not family:
                raise ValueError(f"{name}: {variant} is registered twice or names no family")
            out[variant] = {**spec, "family": family, "prereg": name}
    return out


VARIANTS: dict = _load()
_SIGNALS: dict = {}   # one symbol's signals per process: every row of one night reads the same symbol's development bars


def readings(variant: str) -> list[tuple[str, dict]]:
    """(reading name, its knobs) of a registered variant: the primary, then each neighbour (one knob moved)."""
    spec = VARIANTS[variant]
    base = {k: spec["knobs"].get(k) for k in KNOBS}
    return [(rr.PRIMARY, base)] + [(f"{n['knob']}={n['value']}", {**base, n["knob"]: n["value"]}) for n in spec["neighbours"]]


def lines_of(variant: str) -> tuple[str, ...]:
    """The lines a variant scores: the family's (``SOURCES``), or the pre-registered subset (``lines``: e.g. cash is long only)."""
    family_lines = SOURCES[VARIANTS[variant]["family"]][1]
    wanted = VARIANTS[variant].get("lines")
    if wanted is None:
        return family_lines
    if not wanted or any(line not in family_lines for line in wanted):
        raise ValueError(f"{variant}: lines must be a subset of {family_lines}")
    return tuple(wanted)


def check_row(row: dict) -> None:
    """The row is one registered variant: its name is a key of a pre-registration, its detector that variant's function and its
    preregistration that file."""
    name = row.get("name")
    if name not in VARIANTS:
        raise ValueError(f"not a variant of {', '.join(PREREGS)}")
    if str(row.get("detector")).split(":", 1)[-1] != name.lower():
        raise ValueError(f"detector must be backtest.tools.family_variants:{name.lower()}")
    if row.get("preregistration") != VARIANTS[name]["prereg"]:
        raise ValueError(f"preregistration must be {VARIANTS[name]['prereg']}")
    if VARIANTS[name]["knobs"].get("trail_atr_range") and not (row.get("params") or {}).get("nifty_bars"):
        raise ValueError("a chop-aware trail reads NIFTY's 5-minute bars: params nifty_bars: true")


# ------------------------------------------------------------------------------------------------- the family's own signals

def _ema44(symbol: str, intraday: dict, daily: list) -> tuple[dict, dict, int]:
    bars = [b for d in sorted(intraday) for b in intraday[d]]
    words = {"CE": ("ce", 1), "PE": ("pe", -1)}
    out: dict = {}
    for day, sigs in ema44.signals_by_session(symbol, bars, 5).items():
        out[day] = [Signal(*words[s.side], s.confirmed_at, float(s.invalidation)) for s in sigs if s.side in words]
    return out, intraday, 5


def _equity(family: str):
    def source(symbol: str, intraday: dict, daily: list) -> tuple[dict, dict, int]:
        from backtest.core import load_config
        from backtest.core.data import by_session, resample
        from backtest.core.engine import equity_signals
        minutes = int(((load_config().get("engine") or {}).get("equity") or {}).get("bar_minutes", 15))
        bars = resample([b for d in sorted(intraday) for b in intraday[d]], minutes)
        out: dict = {}
        for s in equity_signals(symbol, daily, bars, minutes):
            if s["family"] == family:
                line = "buy" if s["side"] > 0 else "sell"
                out.setdefault(s["session"], []).append(Signal(line, s["side"], s["entry_at"], s["stop"], s["target"], s["sessions"]))
        return out, by_session(bars), minutes
    return source


SOURCES = {"INTRADAY_44EMA_PULLBACK": (_ema44, ("ce", "pe")),
           "BREAKOUT": (_equity("BREAKOUT"), ("buy", "sell")),
           "PULLBACK": (_equity("PULLBACK"), ("buy", "sell"))}
# the live code each family's signals come from: a change to it is a new version (new tries, development re-run)
RULE_FILES = {"INTRADAY_44EMA_PULLBACK": lambda: (Path(ema44.DEFAULT_CONFIG), Path(ema44.__file__)),
              "BREAKOUT": lambda: _equity_files(), "PULLBACK": lambda: _equity_files()}


def _equity_files() -> tuple[Path, ...]:
    from backtest.core import CONFIG_PATH, MIA_ROOT
    return (CONFIG_PATH, MIA_ROOT / "config" / "ideas.yaml", MIA_ROOT / "ideas" / "ideas" / "simulate.py",
            MIA_ROOT / "ideas" / "ideas" / "equity.py", MIA_ROOT / "shared" / "contracts" / "daily_context.py")


def version_of(row: dict) -> str:
    """The live rule of the row's family (its config and code), hashed into the row's version."""
    digest = hashlib.sha256()
    family = VARIANTS[row["name"]]["family"] if row.get("name") in VARIANTS else "INTRADAY_44EMA_PULLBACK"
    for path in RULE_FILES[family]():
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


def _signals(family: str, symbol: str, intraday: dict, daily: list) -> tuple[dict, dict, int]:
    sessions = sorted(intraday)
    key = (family, symbol, sessions[0], sessions[-1], len(sessions))
    if _SIGNALS.get("key") != key:
        _SIGNALS.clear()
        _SIGNALS.update(key=key, value=SOURCES[family][0](symbol, intraday, daily))
    return _SIGNALS["value"]


# ------------------------------------------------------------------------------------------------- the walk

def _window(intraday: dict, day: date, sessions: int, bar_minutes: int) -> tuple[list, bool]:
    """The bars a trade of ``sessions`` held from ``day`` can read, and whether the window is complete. One session: the day's bars up to
    the plan exit (``my_strategy_rules.exit_series``, the one plan exit); the day is complete when stored bars run past the plan exit or a
    later session is stored (a plan exit at the session close leaves no bar past it: T-3569 read such a day as OPEN for ever, so one
    signal held the symbol busy for the rest of the span). More: the bars of that many stored sessions from ``day`` (the last session's
    close ends it); fewer stored sessions = not complete."""
    if sessions <= 1:
        from backtest.tools.my_strategy_rules import _route_params, exit_series
        bars = intraday[day]
        kept = exit_series("same_day", {day: bars}, _route_params(), bar_minutes)
        return kept, len(kept) < len(bars) or max(intraday) > day
    days = sorted(d for d in intraday if d >= day)[:sessions]
    return [b for d in days for b in intraday[d]], len(days) == sessions


def trail_walk(entry: float, side: int, stop: float, target: float | None, walk: list, knobs: dict, risk: float, atr: float | None,
               chop: str | None, bar_minutes: int) -> dict | None:
    """T-3389: the walk of a trailed trade over ``walk`` (from the entry bar): {price, reason, exit_at} at the stop (an open through it at
    the open; reason TRAIL_STOP once the stop has moved) or the target; None when the bars run out first. Fills as held_exit (stop first in
    a bar that reaches both); the trail moves at a bar's close, only tighter, so it is in force from the next bar."""
    initial, best, level, moves = stop, entry, entry, 0
    after = walk[0].ts + timedelta(minutes=knobs["trail_after_minutes"]) if knobs["trail_after_minutes"] else None
    k = knobs["trail_atr_range"] if chop == "RANGE" and knobs["trail_atr_range"] else knobs["trail_atr"]
    for bar in walk:
        word = "TRAIL_STOP" if stop != initial else "STOP"
        if side * (bar.open - stop) <= 0:
            return {"price": bar.open, "reason": f"{word}_GAP", "exit_at": bar.ts}
        if target is not None and side * (bar.open - target) >= 0:
            return {"price": bar.open, "reason": "TARGET_GAP", "exit_at": bar.ts}
        worst, extreme = (bar.low, bar.high) if side > 0 else (bar.high, bar.low)
        if side * (worst - stop) <= 0:
            return {"price": stop, "reason": word, "exit_at": bar.ts}
        if target is not None and side * (extreme - target) >= 0:
            return {"price": target, "reason": "TARGET", "exit_at": bar.ts}
        peak = side * (extreme - best) >= 0
        best = extreme if peak else best
        if after is not None and bar.ts + timedelta(minutes=bar_minutes) < after:
            continue
        new = None
        if knobs["trail"] == "r":
            if peak and moves < int(knobs["trail_max"]) and side * (best - level) >= knobs["trail_step_r"] * risk:
                new, level, moves = best - side * knobs["trail_lock_r"] * risk, best, moves + 1
        elif knobs["trail"] == "atr" and atr:
            new = best - side * k * atr
        if new is not None and side * (new - stop) > 0:
            stop = new
    return None


def trade(sig: Signal, knobs: dict, bars: list, complete: bool, bar_minutes: int, atr: float | None = None,
          chop: str | None = None) -> tuple[dict | None, float | None, float | None]:
    """One signal under ``knobs`` on its window ``bars``: (the exit {price, reason, exit_at}, reason OPEN while the window is not
    complete; the entry price; the target), or (None, None, None) when it is skipped (no bar after the signal, or the entry open already
    through the stop). A trailed reading (``trail``) walks :func:`trail_walk` with ``atr`` (ATR at the signal) and ``chop`` (the regime
    label at the signal)."""
    k = bisect_left(bars, sig.at, key=lambda b: b.ts)
    if k >= len(bars):
        return None, None, None
    entry_bar = bars[k]
    entry, side = float(entry_bar.open), sig.side
    risk = side * (entry - sig.stop)
    if risk <= 0:
        return None, None, None
    target_r = float(knobs["target_r"] or 0.0)
    if knobs["target_scale"] and sig.target is not None:
        target_r = max(knobs["target_scale"] * side * (sig.target - entry), 0.0) / risk
    target = entry + side * target_r * risk if target_r else None
    walk = bars[k:]
    timed = False
    if knobs["time_stop_minutes"]:
        until = entry_bar.ts + timedelta(minutes=knobs["time_stop_minutes"])
        cut = [b for b in walk if b.ts + timedelta(minutes=bar_minutes) <= until]
        timed, walk = len(cut) < len(walk), cut
    if not walk:
        return None, None, None
    if knobs.get("trail"):
        got = trail_walk(entry, side, sig.stop, target, walk, knobs, risk, atr, chop, bar_minutes)
        if got is not None:
            return got, entry, target
    else:
        hold = {"horizon": "same_day" if sig.sessions <= 1 else "sessions", "sessions": max(sig.sessions - 1, 0), "stop_atr": 1.0,
                "target_atr": target_r, "add_on_strength": NO_ADDS}
        done = held_exit(entry, side, risk, entry_bar.ts, walk, hold, None)
        if done["complete"]:
            return done, entry, target
    last = walk[-1]
    if timed:
        return {"price": last.close, "reason": "TIME_STOP", "exit_at": last.ts}, entry, target
    if complete:
        return {"price": last.close, "reason": "HORIZON", "exit_at": last.ts}, entry, target
    return {"price": None, "reason": "OPEN", "exit_at": None}, entry, target


def run(inp: rr.RuleInput, variant: str) -> list[dict]:
    """The family's live signals of ``inp`` under each reading of ``variant``, scored on the underlying."""
    if not inp.intraday or inp.bar_minutes != 5:
        return []
    family = VARIANTS[variant]["family"]
    lines = lines_of(variant)
    signals, walk_bars, minutes = _signals(family, inp.symbol, inp.intraday, inp.daily)
    atr_at = _atr_at(walk_bars, minutes) if any(k.get("trail") == "atr" for _, k in readings(variant)) else None
    chop_of = None
    if any(k.get("trail_atr_range") for _, k in readings(variant)):
        from backtest.tools.sideways_day_filter import regime_of
        chop_of = regime_of(inp.nifty)
    out = []
    for reading, knobs in readings(variant):
        if not inp.wants(reading):
            continue
        busy_until: datetime | None = None
        for day in sorted(signals):
            if not inp.scored(day) or day not in walk_bars:
                continue
            opened = shared.session.fetch_start(day).astimezone(IST)
            for sig in signals[day]:
                if sig.line not in lines:
                    continue
                if knobs["skip_open_minutes"] and sig.at < opened + timedelta(minutes=knobs["skip_open_minutes"]):
                    continue
                if busy_until is not None and sig.at <= busy_until:
                    continue
                bars, complete = _window(walk_bars, day, sig.sessions, minutes)
                chop = None
                if knobs["trail_atr_range"]:
                    chop = chop_of(sig.at, knobs["regime_bars"]) if chop_of is not None else "unknown"
                done, entry, target = trade(sig, knobs, bars, complete, minutes, atr_at(sig.at) if atr_at else None, chop)
                if done is None:
                    continue
                if done["reason"] == "OPEN":
                    out.append(rr.event(sig.line, reading, sig.side, day, day, entry, sig.stop, target, None, "OPEN", entry, None))
                    busy_until = datetime.max.replace(tzinfo=IST)
                    continue
                gross = sig.side * (float(done["price"]) / entry - 1) * 100
                out.append(rr.event(sig.line, reading, sig.side, day, day, entry, sig.stop, target, gross, done["reason"], entry,
                                    float(done["price"])))
                busy_until = done["exit_at"]
    return out


def _atr_at(walk_bars: dict, minutes: int):
    """at -> ATR(14) of the bars CLOSED by ``at`` (the one ATR, shared.contracts.indicators); None while it warms up."""
    from shared.contracts import indicators as ind
    bars = [b for d in sorted(walk_bars) for b in walk_bars[d]]
    series = ind.atr([b.high for b in bars], [b.low for b in bars], [b.close for b in bars], 14)
    closes = [b.ts + timedelta(minutes=minutes) for b in bars]

    def at(when: datetime) -> float | None:
        i = bisect_right(closes, when) - 1
        return series[i] if i >= 0 else None
    return at


def _detector(variant: str):
    def research_rule(inp: rr.RuleInput) -> list[dict]:
        return run(inp, variant)
    research_rule.__name__ = research_rule.__qualname__ = variant.lower()
    research_rule.tries = [(line, name) for line in lines_of(variant) for name, _ in readings(variant)]
    return research_rule


for _variant in VARIANTS:   # one detector per registered variant (the registry row names it): its own tries
    globals()[_variant.lower()] = _detector(_variant)
