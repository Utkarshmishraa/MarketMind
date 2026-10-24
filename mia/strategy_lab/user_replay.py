"""Night research replay of the user's own strategies (T-1243). RESEARCH / USER; never an alert, idea or order.

    python -m strategy_lab.user_replay --night 2026-10-21      (the jobs container, config/batches.yaml)

For each ACTIVE user strategy (latest version), at most once per night:

1. Stored 1-minute history of its index (``replay_lab/data/minute_history/minute``) -> complete bars of its timeframe.
2. The sessions are split by ``replay_lab.splits.embargoed_split`` (validation.yaml). Only the DEVELOPMENT sessions
   are loaded into the evaluation at all: holdout and embargo bars are dropped before any indicator is computed, so a
   user strategy never looks at the holdout (T-1155).
3. On every closed bar inside the entry window where every condition holds (indicators from
   ``market_contracts.indicators``, causal), the first signal of a session enters at the NEXT bar's open; stop =
   ``stop_atr`` x ATR(14) = 1R, target = ``target_r`` R, stop checked first on an ambiguous bar, else exit at the
   close of the bar ending at ``exit_by``. Gross R on the underlying index: no option premium, spread, theta or cost.
4. The run is stored in the user store and appended to the trial ledger (``backtest/trials.jsonl``, scope USER), so
   every attempt counts in the multiple-testing record. Results are never ranked against the approved families.

Limits: refuses to start inside the Kite / market-hours blackout (batch_scheduler.blackout: backtest.yaml
fetch.blackout_ist, 08:45-15:45 IST, on a day that is or may be a session, UNKNOWN included; G8 item 7: the one rule
the night jobs obey, no clock of its own) and stops when it would begin; a per-strategy
and a per-night time budget (research_strategies.yaml ``user_strategies.night_job``); low CPU priority (nice 10).
"""
from __future__ import annotations

import argparse
import json
import os
import time as _time
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from statistics import mean
from typing import Callable, Optional, Sequence

from market_contracts import indicators as ind

from strategy_lab.stats import bootstrap_ci
from strategy_lab.user_spec import (LABEL, IndicatorCondition, Operand, UserStrategySpec, ValueCondition,
                                    load_bounds, parse_spec)
from strategy_lab.user_store import UserStrategyStore

TF_MIN = {"1m": 1, "5m": 5, "15m": 15}
ATR_LEN = 14
BASIS = "UNDERLYING ONLY · gross R · development sessions only · no option premium, spread, theta or costs"


@dataclass(frozen=True)
class Candle:
    ts_open: datetime
    o: float
    h: float
    l: float
    c: float
    v: float


@dataclass(frozen=True)
class UserTrade:
    session: str
    entry_at: str
    entry: float
    stop: float
    target: float
    exit: float
    r: float
    outcome: str        # TARGET | STOP | TIME


def hold_reason(now: datetime) -> str | None:
    """Why no user strategy may run at ``now`` (the one Kite / market-hours blackout rule, market_schedule's tri-state
    day answer), or None. batch_scheduler.blackout imports no live module."""
    from batch_scheduler import blackout
    return "inside the market-hours blackout (config/backtest.yaml fetch.blackout_ist)" if blackout.active_now(now) else None


def history_dir() -> Path:
    env = os.getenv("MIA_MINUTE_HISTORY_DIR", "").strip()
    base = Path(env) if env else Path(__file__).resolve().parents[1] / "replay_lab" / "data" / "minute_history"
    return base / "minute"


def load_bars(path: Path, timeframe: str) -> list[Candle]:
    """Complete bars of ``timeframe`` (09:15-anchored) from a stored Kite 1-minute file; [] when missing.

    Reads the file itself (``candles`` = ``[[ts, o, h, l, c, v]]``) instead of signal_engine.warmup, whose module also
    holds the Kite REST client: a user strategy has no path to Kite code (T-1244)."""
    from data_quality.validate import parse_kite_ts
    from signal_engine.bars import aggregate, in_session      # the one 1m -> tf aggregation (pure data helpers)
    from signal_engine.types import Bar
    try:
        meta = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    symbol, bars = str(meta.get("symbol") or Path(path).stem), []
    for c in meta.get("candles") or []:
        try:
            ts = parse_kite_ts(c[0])
            if in_session(ts):
                bars.append(Bar(symbol, "1m", ts, float(c[1]), float(c[2]), float(c[3]), float(c[4]),
                                int(c[5]) if len(c) > 5 and c[5] is not None else 0, "HIST", 0))
        except (ValueError, TypeError, IndexError):
            continue
    bars.sort(key=lambda b: b.ts_open)
    if timeframe != "1m":
        bars = aggregate(bars, timeframe)
    return [Candle(b.ts_open, b.o, b.h, b.l, b.c, float(b.v or 0)) for b in bars]


def development_only(bars: Sequence[Candle], split: Callable | None = None) -> tuple[list[Candle], dict]:
    """Drop every bar outside the development split BEFORE evaluation (holdout and embargo never reach it)."""
    from replay_lab.splits import embargoed_split
    sessions = sorted({b.ts_open.date().isoformat() for b in bars})
    result = (split or embargoed_split)(sessions)
    dev = set(result["development"])
    info = {"rule": result.get("rule"), "development": [min(dev), max(dev)] if dev else None,
            "development_sessions": len(dev), "holdout_sessions_excluded": len(result.get("holdout") or []),
            "embargo_sessions_excluded": len(result.get("embargo") or [])}
    return [b for b in bars if b.ts_open.date().isoformat() in dev], info


def _series(op: Operand, bars: Sequence[Candle]) -> list[Optional[float]]:
    h, l, c = [b.h for b in bars], [b.l for b in bars], [b.c for b in bars]
    if op.indicator == "close":
        return list(c)
    if op.indicator == "ema":
        return ind.ema(c, op.length)
    if op.indicator == "sma":
        return ind.sma(c, op.length)
    if op.indicator == "rsi":
        return ind.rsi(c, op.length)
    if op.indicator == "atr":
        return ind.atr(h, l, c, op.length)
    if op.indicator == "vwap":
        return ind.session_vwap(h, l, c, [b.v for b in bars], [b.ts_open.date() for b in bars])
    if op.indicator == "supertrend":
        return ind.supertrend(h, l, c, op.period, op.multiplier)[0]
    raise ValueError(op.indicator)


def _holds(op: str, a: Optional[float], b: Optional[float], pa: Optional[float], pb: Optional[float]) -> bool:
    if a is None or b is None:
        return False
    if op == ">":
        return a > b
    if op == "<":
        return a < b
    if op == ">=":
        return a >= b
    if op == "<=":
        return a <= b
    if pa is None or pb is None:
        return False
    if op == "crosses_above":
        return pa <= pb and a > b
    if op == "crosses_below":
        return pa >= pb and a < b
    return False


def _hm(text: str) -> time:
    hh, mm = text.split(":")
    return time(int(hh), int(mm))


def evaluate(spec: UserStrategySpec, bars: Sequence[Candle]) -> list[UserTrade]:
    """Causal replay: indicator values at bar i use bars 0..i only; one trade per session."""
    step = timedelta(minutes=TF_MIN[spec.timeframe])
    cache = {op.key: _series(op, bars) for op in spec.operands()}
    atr = ind.atr([b.h for b in bars], [b.l for b in bars], [b.c for b in bars], ATR_LEN)
    start, until, exit_by = _hm(spec.entry_from), _hm(spec.entry_until), _hm(spec.exit_by)
    long = spec.direction == "CE"
    trades: list[UserTrade] = []
    taken: set = set()
    for i in range(1, len(bars) - 1):
        bar, day = bars[i], bars[i].ts_open.date()
        close_t = (bar.ts_open + step).time()
        if day in taken or not start <= close_t <= until or bars[i - 1].ts_open.date() != day:
            continue
        ok = True
        for cond in spec.conditions:
            left = cache[cond.left.key]
            if isinstance(cond, ValueCondition):
                ok = _holds(cond.op, left[i], cond.value, left[i - 1], cond.value)
            else:
                right = cache[cond.right.key]
                ok = _holds(cond.op, left[i], right[i], left[i - 1], right[i - 1])
            if not ok:
                break
        if not ok or atr[i] is None or atr[i] <= 0 or bars[i + 1].ts_open.date() != day:
            continue
        taken.add(day)
        trades.append(_walk(bars, i + 1, day, atr[i] * spec.stop_atr, spec.target_r, long, exit_by, step))
    return trades


def _walk(bars, j, day, risk, target_r, long, exit_by, step) -> UserTrade:
    entry = bars[j].o
    stop = entry - risk if long else entry + risk
    target = entry + target_r * risk if long else entry - target_r * risk
    last = bars[j]
    for k in range(j, len(bars)):
        b = bars[k]
        if b.ts_open.date() != day:
            break
        last = b
        if (b.l <= stop) if long else (b.h >= stop):
            return UserTrade(day.isoformat(), bars[j].ts_open.isoformat(), entry, stop, target, stop, -1.0, "STOP")
        if (b.h >= target) if long else (b.l <= target):
            return UserTrade(day.isoformat(), bars[j].ts_open.isoformat(), entry, stop, target, target,
                             round(target_r, 4), "TARGET")
        if (b.ts_open + step).time() >= exit_by:
            break
    r = ((last.c - entry) if long else (entry - last.c)) / risk
    return UserTrade(day.isoformat(), bars[j].ts_open.isoformat(), entry, stop, target, last.c, round(r, 4), "TIME")


def summarise(trades: Sequence[UserTrade]) -> dict:
    """Every number the UI shows is computed here (server side)."""
    if not trades:
        return {"trades": 0, "sessions": 0, "target_rate": None, "mean_r": None, "mean_r_ci95": [None, None],
                "outcomes": {"TARGET": 0, "STOP": 0, "TIME": 0}, "examples": []}
    lo, hi = bootstrap_ci(trades)
    return {"trades": len(trades), "sessions": len({t.session for t in trades}),
            "target_rate": round(sum(t.outcome == "TARGET" for t in trades) / len(trades), 4),
            "mean_r": round(mean(t.r for t in trades), 4), "mean_r_ci95": [lo, hi],
            "outcomes": {o: sum(t.outcome == o for t in trades) for o in ("TARGET", "STOP", "TIME")},
            "examples": [t.__dict__ for t in list(trades)[-5:]]}


def _trial_ledger_path() -> Path:
    from replay_lab.splits import load_validation
    root = os.getenv("MIA_BACKTEST_DATA_DIR", "").strip()
    base = Path(root) if root else Path(__file__).resolve().parents[1] / "replay_lab" / "data"
    rel = (load_validation().get("backtest_gate") or {}).get("trial_ledger", "backtest/trials.jsonl")
    return base / rel


def append_trial(path: Path, row: dict) -> None:
    """Append one attempt to the shared trial ledger: same file, line format and numbering as
    replay_lab.backtest.certify (``_ledger_append`` / ``_ledger_rows``). Not imported from there on purpose: certify
    imports the live idea pipeline (orchestrator.ideas.risk_gate), and a user strategy has no path to it (T-1244)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    if path.is_file():
        with path.open("r", encoding="utf-8") as handle:
            count = sum(1 for line in handle if line.strip())
    with open(path, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps({**row, "trial_number": count + 1}, sort_keys=True, separators=(",", ":"),
                                default=str) + "\n")


def run_night(night: str, store: UserStrategyStore | None = None, *, clock: Callable[[], datetime] | None = None,
              loader: Callable[[str, str], list[Candle]] | None = None, split: Callable | None = None,
              ledger: Path | None = None, budget: dict | None = None) -> dict:
    clock = clock or (lambda: datetime.now(timezone.utc))
    store = store or UserStrategyStore()
    bounds = load_bounds()
    budget = budget or bounds.night_job
    per_strategy = float(budget.get("minutes_per_strategy", 5)) * 60
    total = float(budget.get("minutes_total", 30)) * 60
    keep = int(budget.get("history_sessions", 250))
    held = hold_reason(clock())
    if held:
        return {"night": night, "status": "DEFERRED", "reason": f"user strategies never run in market hours: {held}",
                "runs": []}
    loader = loader or (lambda symbol, tf: load_bars(history_dir() / f"{symbol.replace(' ', '_')}.json", tf))
    ledger = ledger or _trial_ledger_path()
    began, runs = _time.monotonic(), []
    for item in store.active()[: bounds.max_active]:
        sid, latest = item["strategy_id"], item["latest"]
        if store.has_run(sid, night):
            runs.append({"strategy_id": sid, "status": "ALREADY_RUN"})
            continue
        if hold_reason(clock()) or _time.monotonic() - began > total:
            runs.append({"strategy_id": sid, "status": "DEFERRED"})
            continue
        started, t0 = clock().isoformat(timespec="seconds"), _time.monotonic()
        try:
            spec = parse_spec(latest["spec"], bounds)        # re-validated: a stored spec is never trusted blindly
            bars = loader(spec.instrument, spec.timeframe)
            days = sorted({b.ts_open.date() for b in bars})[-keep:]
            bars = [b for b in bars if days and b.ts_open.date() >= days[0]]
            dev_bars, split_info = development_only(bars, split)
            if not dev_bars:
                status, result = "NO_DATA", {"reason": f"no stored development sessions for {spec.instrument}"}
            else:
                trades = evaluate(spec, dev_bars)
                status = "TIMED_OUT" if _time.monotonic() - t0 > per_strategy else "COMPLETE"
                result = summarise(trades)
            result.update(split=split_info if dev_bars else None, basis=BASIS, label=LABEL, scope="RESEARCH/USER")
        except Exception as exc:  # one bad strategy never stops the others
            status, result = "FAILED", {"reason": type(exc).__name__, "label": LABEL, "scope": "RESEARCH/USER"}
        if store.record_run(sid, latest["version"], latest["fingerprint"], night, started, status, result):
            append_trial(ledger, {"evaluated_at": started, "scope": "USER", "family": f"USER:{sid}",
                                  "config_version": f"v{latest['version']}:{latest['fingerprint']}",
                                  "side": item["latest"]["spec"].get("direction"), "layer": "UNDERLYING",
                                  "market_regime": "ALL", "status": status,
                                  "development": {k: result.get(k) for k in ("trades", "sessions", "mean_r")}})
        runs.append({"strategy_id": sid, "version": latest["version"], "status": status})
    return {"night": night, "status": "OK", "runs": runs}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--night", required=True, type=date.fromisoformat, help="session the night belongs to")
    args = ap.parse_args(argv)
    try:
        os.nice(10)                     # low CPU priority beside the live services
    except (AttributeError, OSError):
        pass
    report = run_night(args.night.isoformat())
    from batch_scheduler.result import report as batch_report
    done = [r for r in report["runs"] if r["status"] not in ("DEFERRED",)]
    batch_report(produced=sum(r["status"] in ("COMPLETE", "NO_DATA", "TIMED_OUT", "FAILED") for r in done),
                 present=len(done), expected=None, detail=json.dumps(report["runs"])[:400],
                 deferred=report["status"] == "DEFERRED")
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
