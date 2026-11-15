"""T-3442 (owner 13 Nov 2026: "we should not drop the one which is not working... they should be tuned and tried again with another parameter
and timeframes"): retune, never drop. Every losing or flat rule of the 13 Nov full research run, and the runs that did not finish there (stock
5-60 minute crossovers, the research-status My strategy rows, the watchlist rows' grids, the owner's 5-session rows), gets a new search as
rows of the nightly research library (studies/research_rules_t3442_retune.yaml, backtest/research_rules.py). RESEARCH ONLY, NOT CERTIFIED:
no Kite call, no idea, no alert, no order; the live rules stay ON and unchanged.

The grids, the stock sample, the pick rule and the windows are the pre-registration ``studies/t3442_retune_preregistration.json`` (written
14 Nov 2026 before any figure of them existed); this module only reads it out. One detector per pre-registered row is built from it at import
(``<row name lower>``), each with its declared ``tries``: every grid point x hold reading is a try of the library's trial ledger, so the
whole-search correction (T-3446) discounts the larger search by itself.

Windows (``phase``):
  selection     the library's development run sees every development bar, but a retune detector emits only signals up to SELECTION_END
                (2021-12-31): the library's figure and grade of a retune row are the selection span's.
  forward       the library's forward run (readings primary): every signal from the first forward session, as for any row.
  confirmation  ``confirm`` (CLI below): the pre-registered picks (``pick``) on the development sessions from OOS_FROM (2022-01-01) to the
                embargo, ONCE per rule: the READ event is written to the holdout ledger first (``holdout_once.record_read``, window
                ``T3442_CONFIRM|<rule>``) and a second confirm of the rule is refused. Its tries go to the trial ledger. The holdout is never read.

Four grids:
  candles   crossover / oscillator / control rows: ``oscillator_rules.signals`` on 5-60 minute candles (the one resampler) and day candles,
            a stop of k x ATR(14) of the candles or none, out at the hold-th candle; lines ``<tf>|stop <k>|<side>|<market type>``, readings
            the holds. CONTROL_RETUNE_* (no signal: every 3rd candle, both sides) has the same lines, so every rule line shows its edge over it.
  my        a My strategy's live pass (``ideas.ideas.my_strategies.scan``) with its MA pair replaced; the stop and hold
            through ``setup_evaluator.held_exit``; lines ``<pair>|stop <k>|<market type>`` on the row's own candle length (the live pass costs
            about 5 ms a candle; the 5-60 minute sweep of the same pairs is the candles grid), readings the holds (research
            rows too, so a 5-session hold runs: the live file refuses it only for a live row). One signal per cross and session; trades
            overlap (the live pass's HELD check is not applied: every signal is scored).
  pattern   a day pattern rule's own primary signals (flag pole, cup and handle, trend pullback) re-exited: next open in, k x ATR stop, out at
            the hold-th close; lines ``<pattern line>|stop <k>|<market type>``.
  down_day  the BANKNIFTY down-day filter's own entries (T-3318) under its stop and hold grid; lines ``stop <k>|<market type>``.

    python -m backtest.tools.retune_search confirm --rule RETUNE_XO_EMA_9_20_INDEX --session 2026-11-20
    python -m backtest.tools.retune_search tries      # tries each row declares, and the total
"""
from __future__ import annotations

import argparse
import copy
import dataclasses
import hashlib
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from backtest import research_rules as rr
from backtest.tools import oscillator_rules as osc
from shared.contracts import indicators as ind

PREREG_FILE = "t3442_retune_preregistration.json"
PREREG = json.loads((rr.STUDIES / PREREG_FILE).read_text(encoding="utf-8"))
SPECS = {s["name"]: s for s in PREREG["rules"]}
SELECTION_END, OOS_FROM = "2021-12-31", "2022-01-01"   # backtest.tools.index_study_common SELECTION_END / OOS_FROM
MARKET_TYPES = tuple(PREREG["market_types"])
SIDES = {1: "long", -1: "short"}
CONFIRM_KEY = "_confirm"          # params key the confirm run adds: the picked lines
WINDOW = "T3442_CONFIRM"
INDEXES = ("NIFTY 50", "NIFTY BANK")
MODULE = "backtest.tools.retune_search"   # the registry's detector prefix (also when this file runs as __main__)
CONFIRM_LAYER = "UNDERLYING_CONFIRMATION"


def _stop_word(k) -> str:
    return "stop none" if k is None else f"stop {k:g}"


def sampled(spec: dict, symbol: str) -> bool:
    """The pre-registered stock sample: an index always; a stock when sha256(symbol) falls in 1/sample (stable whatever the list holds)."""
    n = spec.get("sample")
    if not n or symbol in INDEXES:
        return True
    return int(hashlib.sha256(symbol.encode()).hexdigest()[:8], 16) % int(n) == 0


# ------------------------------------------------------------------------------------------------- the window a run reads

def phase(inp: rr.RuleInput) -> tuple[str, set | None]:
    """("selection" | "forward" | "confirmation", the picked lines of a confirmation run, else None). Read on ``readings``, not on
    ``first_signal`` (T-3620): the development run (readings "all") sets first_signal too, after its warm-up (T-3456), and must still keep
    the selection span only; the forward run reads the primary only."""
    picks = (inp.params or {}).get(CONFIRM_KEY)
    if picks is not None:
        return "confirmation", set(picks)
    return ("selection", None) if inp.readings == "all" else ("forward", None)


def keeps(inp: rr.RuleInput, day: date) -> bool:
    """Whether a signal on ``day`` belongs to this run's window."""
    kind, _ = phase(inp)
    iso = day.isoformat()
    if kind == "selection":
        return iso <= SELECTION_END and inp.scored(day)   # T-3620: a warm-up signal is look-back only
    if kind == "confirmation":
        return iso >= OOS_FROM
    return inp.scored(day)


def wanted_line(inp: rr.RuleInput, line: str) -> bool:
    _, picks = phase(inp)
    return picks is None or line in picks


def _readings(inp: rr.RuleInput, holds: dict) -> dict:
    kind, _ = phase(inp)
    return {k: v for k, v in holds.items() if (k == rr.PRIMARY if kind == "confirmation" else inp.wants(k))}


# ------------------------------------------------------------------------------------------------- candles grid

def walk(bars, i: int, side: int, k, hold: int, atr: list):
    """(gross % on its side, outcome) of a signal on candle ``i``: in at candle i+1's open, a stop k x ATR at the signal (an open through it
    fills at the open), else out at the close of candle i+hold; (None, "OPEN") when the bars end first."""
    e = i + 1
    if e >= len(bars):
        return None, "OPEN", None
    entry = float(bars[e].open)
    stop = entry - side * k * atr[i] if k and atr[i] else None
    last = i + hold
    for j in range(e, min(last, len(bars) - 1) + 1):
        b = bars[j]
        if stop is not None:
            if side * (float(b.open) - stop) <= 0:
                return side * (float(b.open) / entry - 1) * 100, "STOP_GAP", entry
            worst = float(b.low) if side > 0 else float(b.high)
            if side * (worst - stop) <= 0:
                return side * (stop / entry - 1) * 100, "STOP", entry
    if last >= len(bars):
        return None, "OPEN", entry
    return side * (float(bars[last].close) / entry - 1) * 100, "TIME", entry


def candle_trades(inp: rr.RuleInput, spec: dict, timeframe: str, bars) -> list[dict]:
    grid = PREREG["grids"]["candles"]
    holds = _readings(inp, grid["holds"] if spec["signal"]["signal"] != "control" else {rr.PRIMARY: grid["holds"][rr.PRIMARY]})
    if not bars or not holds:
        return []
    atr = ind.atr(*osc._cols(bars), grid["atr_period"])   # the one ATR (shared.contracts.indicators)
    out = []
    for i, side in osc.signals(spec["signal"], bars):
        day = bars[i].session
        if not keeps(inp, day):
            continue
        kind = inp.market_type(day) if inp.market_type else None
        if kind not in MARKET_TYPES:
            continue
        for k in grid["stops_atr"]:
            line = f"{timeframe}|{_stop_word(k)}|{SIDES[side]}|{kind}"
            if not wanted_line(inp, line):
                continue
            for reading, hold in holds.items():
                gross, outcome, entry = walk(bars, i, side, k, int(hold), atr)
                entry_day = bars[i + 1].session if i + 1 < len(bars) else None
                out.append(rr.event(line, reading, side, day, entry_day, float(bars[i].close), None, None, gross, outcome, entry,
                                    None if gross is None else entry * (1 + side * gross / 100)))
    return out


def candles_rule(spec: dict):
    def detect(inp: rr.RuleInput) -> list[dict]:
        out = []
        for timeframe, bars in osc._intraday(inp).items():
            out += candle_trades(inp, spec, timeframe, bars)
        return out + candle_trades(inp, spec, osc.DAY, inp.daily)
    grid = PREREG["grids"]["candles"]
    control = spec["signal"]["signal"] == "control"
    detect.tries = [(f"{tf}|{_stop_word(k)}|{side}|{kind}", reading) for tf in grid["timeframes"] for k in grid["stops_atr"]
                    for side in SIDES.values() for kind in MARKET_TYPES for reading in (grid["holds"] if not control else [rr.PRIMARY])]
    detect.cell_fields = ("timeframe", "stop", "side", "market_type")
    detect.control_group = "t3442|" + "+".join(grid["timeframes"]) + "|" + ",".join(_stop_word(k) for k in grid["stops_atr"])
    detect.control = control
    return detect


# ------------------------------------------------------------------------------------------------- my grid

def _hold(value) -> dict:
    """setup_evaluator's hold block for a pre-registered hold: a horizon word or a number of sessions."""
    from shared.contracts import setup_evaluator as af
    plan = {"horizon": "sessions", "sessions": int(value)} if isinstance(value, int) else {"horizon": str(value)}
    return af.validate_config({"hold": plan})["hold"]


_FILE: dict = {}


def _my_file() -> tuple[dict, object]:
    """my_strategies.yaml as raw rows and as the live pass's Settings, read once per process and path."""
    import os
    from config_cache import load_yaml
    from ideas.ideas import my_strategies as my
    path = Path(os.environ.get(my.CONFIG_ENV) or my.DEFAULT_CONFIG)
    if _FILE.get("path") != path:
        _FILE.update(path=path, raw=load_yaml(path) or {}, settings=my.parse_file(path))
    return _FILE["raw"], _FILE["settings"]


def _my_raw(key: str) -> dict:
    body, _ = _my_file()
    for raw in body.get("strategies") or []:
        if raw.get("id") == key:
            return raw
    raise ValueError(f"{key}: not a row of my_strategies.yaml")


def variant(spec: dict, pair: str, minutes: int | None = None):
    """(settings, Strategy): the row's live settings with the MA pair (and ``minutes``, the candle length, when given) replaced and the primary hold; a research row
    builds too (its 5-session hold included); ``side`` names the direction of a row whose file gives none."""
    from ideas.ideas import my_strategies as my
    raw = copy.deepcopy(_my_raw(spec["my_strategy"]))
    over: dict = {} if minutes is None else {"timeframe_minutes": int(minutes)}
    fast_slow = PREREG["grids"]["my"]["pairs"][pair]
    if fast_slow:
        over["ema"] = {"fast": int(fast_slow[0]), "slow": int(fast_slow[1])}
    if spec.get("side"):
        over["extras"] = {"direction": {"enabled": True, "side": spec["side"]}}
    primary = spec["holds"][rr.PRIMARY]
    over["hold"] = {"horizon": "sessions", "sessions": int(primary)} if isinstance(primary, int) else {"horizon": str(primary)}
    raw["settings"] = my._over(my._over(raw.get("settings") or {}, raw.get("live_settings") or {}), over)
    raw.pop("live_settings", None)
    raw["status"] = "research"
    strategy = dataclasses.replace(my._strategy(raw), enabled=True)
    return dataclasses.replace(_my_file()[1], enabled=True, strategies=(strategy,)), strategy


def my_rule(spec: dict):
    grid = PREREG["grids"]["my"]

    def detect(inp: rr.RuleInput) -> list[dict]:
        from backtest.tools import my_strategy_rules as msr
        from ideas.ideas import my_strategies as my
        from shared.contracts.setup_evaluator import held_exit
        from shared.contracts.kite_names import index_root
        if not inp.intraday or not inp.bar_minutes:
            return []
        holds = _readings(inp, spec["holds"])
        params = msr._route_params()
        root, is_index = msr.root_of(inp.symbol), index_root(inp.symbol) is not None
        sessions = sorted(inp.intraday)
        closes = [(b.session, float(b.close)) for b in inp.daily]
        exits = {name: (_hold(h), msr.exit_series(_hold(h)["horizon"], inp.intraday, params, inp.bar_minutes)) for name, h in holds.items()}
        out = []
        for pair in grid["pairs"]:
            settings, strategy = variant(spec, pair)
            if strategy.watchlist is not None and root not in strategy.watchlist:
                continue
            warm, history, said = timedelta(days=settings.warm_days), {}, set()
            for i, day in enumerate(sessions):
                if not keeps(inp, day):
                    continue
                kind = inp.market_type(day) if inp.market_type else None
                if kind not in MARKET_TYPES:
                    continue
                ats = msr.candle_closes(settings, strategy, params, day)
                if not ats:
                    continue
                row = my.Row(root, is_index, msr.live_series(inp.intraday, sessions, i, warm, history), None, None, closes)
                nifty = (inp.nifty or {}).get(day)
                for at in ats:
                    signals, _ = my.scan(settings, [row], nifty, at, {})
                    for signal in signals:
                        if signal["signal_id"] in said:
                            continue
                        said.add(signal["signal_id"])
                        side, entry = strategy.direction, float(signal["trigger_close"])
                        atr = abs(entry - float(signal["invalidation"])) / (strategy.stop_atr or settings.stop_atr)
                        for k in grid["stops_atr"]:
                            line = f"{pair}|{_stop_word(k)}|{kind}"
                            if not wanted_line(inp, line):
                                continue
                            for reading, (hold, bars) in exits.items():
                                done = held_exit(entry, side, atr, at, bars, {**hold, "stop_atr": k, "target_atr": strategy.target_atr or 0.0}, None)
                                if not done["complete"]:
                                    out.append(rr.event(line, reading, side, day, day, entry, None, None, None, "OPEN", entry, None))
                                    continue
                                gross = side * (float(done["price"]) / entry - 1) * 100
                                out.append(rr.event(line, reading, side, day, day, entry, None, None, gross, done["reason"], entry,
                                                    float(done["price"])))
        return out
    detect.tries = [(f"{p}|{_stop_word(k)}|{kind}", reading) for p in grid["pairs"]
                    for k in grid["stops_atr"] for kind in MARKET_TYPES for reading in spec["holds"]]
    detect.cell_fields = ("pair", "stop", "market_type")
    return detect


# ------------------------------------------------------------------------------------------------- pattern grid

def pattern_rule(spec: dict):
    grid = PREREG["grids"]["pattern"]

    def detect(inp: rr.RuleInput) -> list[dict]:
        import importlib
        module, fn = spec["base"].split(":", 1)
        base = getattr(importlib.import_module(module), fn)
        primaries = [ev for ev in base(dataclasses.replace(inp, readings=rr.PRIMARY, params=dict(spec["base_params"])))
                     if ev["reading"] == rr.PRIMARY and ev["line"] in spec["pattern_lines"]]
        daily = inp.daily
        at = {b.session.isoformat(): i for i, b in enumerate(daily)}
        atr = ind.atr(*osc._cols(daily), PREREG["grids"]["candles"]["atr_period"])
        holds = _readings(inp, grid["holds"])
        out = []
        for ev in primaries:
            i = at.get(ev["signal_day"])
            day = date.fromisoformat(ev["signal_day"])
            if i is None or not keeps(inp, day):
                continue
            kind = inp.market_type(day) if inp.market_type else None
            if kind not in MARKET_TYPES:
                continue
            side = int(spec["pattern_lines"][ev["line"]])
            for k in grid["stops_atr"]:
                line = f"{ev['line']}|{_stop_word(k)}|{kind}"
                if not wanted_line(inp, line):
                    continue
                for reading, hold in holds.items():
                    gross, outcome, entry = walk(daily, i, side, k, int(hold), atr)
                    entry_day = daily[i + 1].session if i + 1 < len(daily) else None
                    out.append(rr.event(line, reading, side, day, entry_day, float(daily[i].close), None, None, gross, outcome, entry,
                                        None if gross is None else entry * (1 + side * gross / 100)))
        return out
    detect.tries = [(f"{word}|{_stop_word(k)}|{kind}", reading) for word in spec["pattern_lines"] for k in grid["stops_atr"]
                    for kind in MARKET_TYPES for reading in grid["holds"]]
    detect.cell_fields = ("pattern", "stop", "market_type")
    return detect


# ------------------------------------------------------------------------------------------------- down-day grid

def down_day_rule(spec: dict):
    grid = PREREG["grids"]["down_day"]

    def detect(inp: rr.RuleInput) -> list[dict]:
        from backtest.tools import banknifty_down_day_filter as bdd
        from backtest.tools import my_strategy_rules as msr
        from shared.contracts import indicators as ind
        from shared.contracts import setup_evaluator as af
        if msr.root_of(inp.symbol) != bdd.SYMBOL or not inp.intraday or not inp.bar_minutes:
            return []
        holds = _readings(inp, grid["holds"])
        params = msr._route_params()
        exits = {name: (_hold(h), msr.exit_series(_hold(h)["horizon"], inp.intraday, params, inp.bar_minutes)) for name, h in holds.items()}
        sessions, warm, history, out = sorted(inp.intraday), timedelta(days=msr.warm_days()), {}, []
        side, target_atr = bdd.SIDE, bdd.CONFIG["hold"]["target_atr"]
        for i, day in enumerate(sessions):
            if not keeps(inp, day):
                continue
            kind = inp.market_type(day) if inp.market_type else None
            if kind not in MARKET_TYPES:
                continue
            bars = msr.live_series(inp.intraday, sessions, i, warm, history)
            nifty, memo = (inp.nifty or {}).get(day), {}
            for at in bdd.candle_closes(day):
                if not bdd.holds(inp.symbol, bars, nifty, at, memo):
                    continue
                candles = af.KnownBars(inp.symbol, bars, at, memo).candles(bdd.MINUTES)
                atr = ind.atr(*af.hlc(candles), msr.ATR_PERIOD)[-1]
                if atr is None or atr <= 0:
                    break
                entry = float(candles[-1].close)
                for k in grid["stops_atr"]:
                    line = f"{_stop_word(k)}|{kind}"
                    if not wanted_line(inp, line):
                        continue
                    for reading, (hold, series) in exits.items():
                        done = af.held_exit(entry, side, atr, at, series, {**hold, "stop_atr": k, "target_atr": target_atr}, None)
                        if not done["complete"]:
                            out.append(rr.event(line, reading, side, day, day, entry, None, None, None, "OPEN", entry, None))
                            continue
                        gross = side * (float(done["price"]) / entry - 1) * 100
                        out.append(rr.event(line, reading, side, day, day, entry, None, None, gross, done["reason"], entry, float(done["price"])))
                break   # one trade a session (the T-3318 rule)
        return out
    detect.tries = [(f"{_stop_word(k)}|{kind}", reading) for k in grid["stops_atr"] for kind in MARKET_TYPES for reading in grid["holds"]]
    detect.cell_fields = ("stop", "market_type")
    return detect


BUILDERS = {"candles": candles_rule, "my": my_rule, "pattern": pattern_rule, "down_day": down_day_rule}
for _spec in PREREG["rules"]:
    globals()[_spec["name"].lower()] = BUILDERS[_spec["grid"]](_spec)


def spec_of(row: dict) -> dict:
    name = str(row["detector"]).rsplit(":", 1)[-1].upper()
    if name not in SPECS or name != row["name"]:
        raise ValueError(f"detector {row['detector']} is not the pre-registered T-3442 row {row['name']}")
    return SPECS[name]


def check_row(row: dict) -> None:
    spec = spec_of(row)
    if sorted(spec["universe"]) != sorted(row["universe"]):
        raise ValueError(f"universe {row['universe']} is not the pre-registration's {spec['universe']}")
    if spec["grid"] == "my":
        variant(spec, "base")
    if spec["grid"] == "candles" and row["params"] != spec["signal"]:
        raise ValueError(f"params {row['params']} are not the pre-registration's signal {spec['signal']}")
    if spec["grid"] == "candles" and spec["signal"]["signal"] != "control":
        osc.check_row({"params": spec["signal"], "detector": "backtest.tools.oscillator_rules:research_rule"})


def wants_symbol(row: dict, symbol: str) -> bool:
    """The pre-registered stock sample; a My row's watchlist (the live one) too."""
    spec = spec_of(row)
    if not sampled(spec, symbol):
        return False
    if spec["grid"] == "my":
        from backtest.tools import my_strategy_rules as msr
        _, strategy = variant(spec, "base")
        return strategy.watchlist is None or msr.root_of(symbol) in strategy.watchlist
    return True


def version_of(row: dict) -> str:
    """A My row's base setting in my_strategies.yaml is part of its rule: a tuned value there is a new version (new tries)."""
    spec = spec_of(row)
    return json.dumps(_my_raw(spec["my_strategy"]), sort_keys=True, default=str) if spec["grid"] == "my" else ""


# ------------------------------------------------------------------------------------------------- the once-only confirmation

def pick(lines: dict, top: int | None = None, min_n: int | None = None) -> list[str]:
    """The pre-registered picks of a rule's selection result (``development.lines``): primary n >= min_n, mean > 0, every neighbour
    reading's mean > 0; the ``top`` by t."""
    rule = PREREG["pick"]
    top, min_n = top or int(rule["top"]), min_n or int(rule["min_n"])
    ranked = []
    for line, readings in (lines or {}).items():
        a = (readings.get(rr.PRIMARY) or {}).get("all") or {}
        others = [(v.get("all") or {}).get("mean") for k, v in readings.items() if k != rr.PRIMARY]
        if (a.get("n") or 0) < min_n or (a.get("mean") or 0) <= 0 or a.get("t") is None:
            continue
        if not others or any(m is None or m <= 0 for m in others):
            continue
        ranked.append((-float(a["t"]), line))
    return [line for _, line in sorted(ranked)[:top]]


def confirmed(line: dict) -> bool:
    a = (line or {}).get("all") or {}
    return (a.get("n") or 0) >= int(PREREG["pick"]["min_n"]) and (a.get("mean") or 0) > 0 and (a.get("t") or 0) >= 2


def confirm(row: dict, data, costs: dict, selection: dict, session: date, out: Path, ledger: Path, holdout_ledger: Path | None = None) -> dict:
    """The rule's picks on the confirmation span, once. The READ event is written first; a rule already confirmed is refused."""
    from backtest import trial_ledger
    from backtest.core import holdout_once
    window = f"{WINDOW}|{row['name']}"
    if holdout_once.window_spent(window, OOS_FROM, holdout_ledger):
        reads = holdout_once.window_reads(window, OOS_FROM, holdout_ledger)
        return {"name": row["name"], "state": "REFUSED", "reason": holdout_once.spent_words(reads)}
    picks = pick(selection)
    if not picks:
        return {"name": row["name"], "state": "NO_PICK", "reason": "no selection line passed the pre-registered pick rule; nothing was read"}
    holdout_once.record_read(window, OOS_FROM, "T-3442 backtest.tools.retune_search confirm", session.isoformat(),
                             "owner 13 Nov 2026 07:58 (T-3442: retune on development, confirm once)", f"{row['name']}: {', '.join(picks)}",
                             holdout_ledger)
    run = {**row, "params": {**row["params"], CONFIRM_KEY: picks}}
    events = []
    for s in rr.rule_symbols(row, data):
        events += rr._members(data, s, rr.run_events(run, [rr.development_input(run, data, s)]))
    trades = [t for t in rr.priced(row, events, costs) if t["reading"] == rr.PRIMARY]
    market = rr.market_of([b for b in data.nifty_daily() if rr._iso(b) in data.development])
    lines = {line: rr.score([t for t in trades if t["line"] == line], None, market) for line in picks}
    trial_ledger.register([{**r, "source": "RESEARCH_RULE"} for r in trial_ledger.study_rows_for(
        row["ticket"], f"backtest.research_rules:{row['name']}", [CONFIRM_LAYER], session.isoformat(), rr.rule_version(row), row["name"],
        [f"{line} · {rr.PRIMARY}" for line in picks])], ledger)
    body = {"name": row["name"], "state": "OK", "status": rr.STATUS, "window": [OOS_FROM, max(data.development)], "picks": picks,
            "lines": lines, "confirmed": [line for line in picks if confirmed(lines[line])], "rule": PREREG["pick"]["confirmed_when"]}
    rr._write_json(out / "retune_confirm" / f"{row['name']}.json", body)
    return body


def total_tries(registry: dict | None = None) -> dict:
    rows = [r for r in (registry or rr.load_registry())["rules"] if r["detector"].startswith(MODULE + ":")]
    per = {r["name"]: len(rr.declared_tries(r)) for r in rows if not rr.is_control(r)}
    forward = {r["name"]: sum(1 for _, reading in rr.declared_tries(r) if reading == rr.PRIMARY) for r in rows if not rr.is_control(r)}
    confirm_tries = len(per) * int(PREREG["pick"]["top"])
    return {"rows": len(rows), "development": sum(per.values()), "forward": sum(forward.values()), "confirmation_max": confirm_tries,
            "total": sum(per.values()) + sum(forward.values()) + confirm_tries}


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - process entry; confirm() carries the logic
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("confirm")
    c.add_argument("--rule", required=True)
    c.add_argument("--session", required=True, type=date.fromisoformat)
    sub.add_parser("tries")
    args = parser.parse_args(argv)
    registry = rr.load_registry()
    if args.cmd == "tries":
        print(json.dumps(total_tries(registry)))
        return 0
    from backtest import trial_ledger
    from backtest.core import data_root, load_config
    from option_charges import load_costs
    root = data_root(load_config())
    if root is None:
        print("no replay data root found", file=sys.stderr)
        return 2
    row = next((r for r in registry["rules"] if r["name"] == args.rule), None)
    if row is None or not row["detector"].startswith(MODULE + ":"):
        print(f"{args.rule}: not a T-3442 retune row", file=sys.stderr)
        return 2
    out = rr.out_dir(root)
    latest = next((r for r in ((rr._read_json(out / "latest.json") or {}).get("rules") or []) if r.get("name") == args.rule), {})
    if latest.get("state") != "OK":
        print(f"{args.rule}: no scored selection result yet (state {latest.get('state')}); nothing was read", file=sys.stderr)
        return 3
    body = confirm(row, rr.Data.load(root), load_costs(), (latest.get("development") or {}).get("lines") or {}, args.session, out,
                   trial_ledger.ledger_path(root))
    print(json.dumps(body, default=str)[:4000])
    return 0 if body["state"] in ("OK", "NO_PICK") else 3


if __name__ == "__main__":
    sys.exit(main())
