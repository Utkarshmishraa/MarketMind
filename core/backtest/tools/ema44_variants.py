"""T-3569: pre-registered research variants of the 44 EMA pullback (INTRADAY_44EMA_PULLBACK) as rows of the nightly research rule
library (backtest/studies/research_rules.yaml, backtest/research_rules.py). RESEARCH ONLY, NOT CERTIFIED: no idea, no alert, no order,
and the live family's rule (config/signal_engine.yaml, its strategies.yaml row) is never changed.

The signals are the live rule's own: ``backtest.core.ema44.signals_by_session`` (collector.replay_walk + collector.state.step on the shipped
signal_engine.yaml), so every row tests the same entries the nightly backtest's family trades. What a row varies is pre-registered in
``backtest/studies/t3569_ema44_variants_preregistration.json`` (``variants``: one registry row and one detector function each, named by the
variant in lower case; the knobs and neighbours are read from that file, never tuned after a run):

* ``skip_open_minutes``  entry filter: no signal confirmed in the first N minutes after the session's open (shared.session.fetch_start);
* ``target_r``           exit: the target in R (R = entry - the rule's invalidation); null = no target (stop or plan exit only);
* ``time_stop_minutes``  exit: flat at the close of the last bar inside N minutes from the entry when neither stop nor target was hit.

Each row is scored on the STOCK FUTURE (the registry's futures round trip): the contract-choice variant against the family's OTM monthly
option, whose modelled costs (paper ledger slippage) are most of its loss. Entry at the open of the bar after the signal bar (the
backtest's MARKET fill), stop at the rule's invalidation, flat by the plan exit the same day (``my_strategy_rules.exit_series``, the one
plan exit). A signal whose entry open is already through the invalidation is skipped (no defined risk); a signal while the previous
trade of the same reading is still open is skipped (the backtest's BUSY rule). Lines: "ce" (long) and "pe" (short).
"""
from __future__ import annotations

import hashlib
import json
from bisect import bisect_left
from datetime import datetime, timedelta
from pathlib import Path

import shared.session
from backtest import research_rules as rr
from backtest.core import ema44
from ideas.ideas.series import IST
from shared.contracts.setup_evaluator import held_exit

KNOBS = ("skip_open_minutes", "target_r", "time_stop_minutes")
LINES = (("ce", 1, "CE"), ("pe", -1, "PE"))
NO_ADDS = {"enabled": False, "max_adds": 0, "after_atr": 0.0}
PREREG = Path(__file__).resolve().parents[1] / "studies" / "t3569_ema44_variants_preregistration.json"
VARIANTS: dict = json.loads(PREREG.read_text(encoding="utf-8"))["variants"]
_SIGNALS: dict = {}   # one symbol's signals per process: every row of one night reads the same symbol's development bars


def readings(variant: str) -> list[tuple[str, dict]]:
    """(reading name, its knobs) of a registered variant: the primary, then each neighbour (one knob moved)."""
    spec = VARIANTS[variant]
    base = {k: spec["knobs"].get(k) for k in KNOBS}
    return [(rr.PRIMARY, base)] + [(f"{n['knob']}={n['value']}", {**base, n["knob"]: n["value"]}) for n in spec["neighbours"]]


def check_row(row: dict) -> None:
    """The row is one registered variant: its name is a key of the pre-registration and its detector that variant's function."""
    name = row.get("name")
    if name not in VARIANTS:
        raise ValueError(f"not a variant of {PREREG.name}")
    if str(row.get("detector")).split(":", 1)[-1] != name.lower():
        raise ValueError(f"detector must be backtest.tools.ema44_variants:{name.lower()}")


def version_of(row: dict) -> str:
    """The live rule the signals come from: a change to signal_engine.yaml or to ema44.py is a new version (new tries, development re-run)."""
    digest = hashlib.sha256()
    for path in (Path(ema44.DEFAULT_CONFIG), Path(ema44.__file__)):
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


def _signals(symbol: str, intraday: dict) -> dict:
    sessions = sorted(intraday)
    key = (symbol, sessions[0], sessions[-1], len(sessions))
    if _SIGNALS.get("key") != key:
        bars = [b for d in sessions for b in intraday[d]]
        _SIGNALS.clear()
        _SIGNALS.update(key=key, value=ema44.signals_by_session(symbol, bars, 5))
    return _SIGNALS["value"]


def _day_bars(intraday: dict, day, bar_minutes: int) -> tuple[list, bool]:
    """The day's bars up to the plan exit, and whether the day reached it (a complete day ends HORIZON, else the trade is OPEN)."""
    from backtest.tools.my_strategy_rules import _route_params
    from ideas.ideas.lifecycle import plan_exit_time
    bars = intraday[day]
    cut = plan_exit_time(_route_params(), day)
    if cut is None:
        return bars, True
    end = datetime.combine(day, cut, IST)
    kept = [b for b in bars if b.ts + timedelta(minutes=bar_minutes) <= end]
    return kept, bool(kept) and kept[-1].ts + timedelta(minutes=bar_minutes) >= end


def trade(sig, side: int, knobs: dict, bars: list, complete: bool, bar_minutes: int) -> tuple[dict | None, float | None]:
    """One signal under ``knobs`` on the day's ``bars``: (the exit {price, reason, exit_at}, reason OPEN while the day is not complete;
    the entry price), or (None, None) when it is skipped (no bar after the signal, or the entry open already through the invalidation)."""
    k = bisect_left(bars, sig.confirmed_at, key=lambda b: b.ts)
    if k >= len(bars):
        return None, None
    entry_bar = bars[k]
    entry, stop = float(entry_bar.open), float(sig.invalidation)
    risk = side * (entry - stop)
    if risk <= 0:
        return None, None
    walk = bars[k:]
    timed = False
    if knobs["time_stop_minutes"]:
        until = entry_bar.ts + timedelta(minutes=knobs["time_stop_minutes"])
        cut = [b for b in walk if b.ts + timedelta(minutes=bar_minutes) <= until]
        timed, walk = len(cut) < len(walk), cut
    if not walk:
        return None, None
    hold = {"horizon": "same_day", "sessions": 0, "stop_atr": 1.0, "target_atr": float(knobs["target_r"] or 0.0), "add_on_strength": NO_ADDS}
    done = held_exit(entry, side, risk, entry_bar.ts, walk, hold, None)
    if done["complete"]:
        return done, entry
    last = walk[-1]
    if timed:
        return {"price": last.close, "reason": "TIME_STOP", "exit_at": last.ts}, entry
    if complete:
        return {"price": last.close, "reason": "HORIZON", "exit_at": last.ts}, entry
    return {"price": None, "reason": "OPEN", "exit_at": None}, entry


def run(inp: rr.RuleInput, variant: str) -> list[dict]:
    """The live 44 EMA signals of ``inp`` under each reading of ``variant``, scored on the underlying."""
    if not inp.intraday or inp.bar_minutes != 5:
        return []
    signals = _signals(inp.symbol, inp.intraday)
    out = []
    for reading, knobs in readings(variant):
        if not inp.wants(reading):
            continue
        busy_until: datetime | None = None
        for day in sorted(signals):
            if not inp.scored(day) or day not in inp.intraday:
                continue
            bars, complete = _day_bars(inp.intraday, day, inp.bar_minutes)
            opened = shared.session.fetch_start(day).astimezone(IST)
            for sig in signals[day]:
                line, side = next(((name, s) for name, s, word in LINES if word == sig.side), (None, 0))
                if line is None:
                    continue
                if knobs["skip_open_minutes"] and sig.confirmed_at < opened + timedelta(minutes=knobs["skip_open_minutes"]):
                    continue
                if busy_until is not None and sig.confirmed_at <= busy_until:
                    continue
                done, entry = trade(sig, side, knobs, bars, complete, inp.bar_minutes)
                if done is None:
                    continue
                stop = float(sig.invalidation)
                target = entry + float(knobs["target_r"]) * (entry - stop) if knobs["target_r"] else None
                if done["reason"] == "OPEN":
                    out.append(rr.event(line, reading, side, day, day, entry, stop, target, None, "OPEN", entry, None))
                    busy_until = datetime.max.replace(tzinfo=IST)
                    continue
                gross = side * (float(done["price"]) / entry - 1) * 100
                out.append(rr.event(line, reading, side, day, day, entry, stop, target, gross, done["reason"], entry, float(done["price"])))
                busy_until = done["exit_at"]
    return out


def _detector(variant: str):
    def research_rule(inp: rr.RuleInput) -> list[dict]:
        return run(inp, variant)
    research_rule.__name__ = research_rule.__qualname__ = variant.lower()
    research_rule.tries = [(line, name) for line, _, _ in LINES for name, _ in readings(variant)]
    return research_rule


for _variant in VARIANTS:   # one detector per registered variant (the registry row names it): its own tries
    globals()[_variant.lower()] = _detector(_variant)
