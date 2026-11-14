"""Replay S01-S03 over stored 1-minute history (master prompt 8.1-8.4): UNDERLYING-ONLY research results.

    python -m strategy_lab.replay --history-dir replay_lab/data/minute_history/minute --from 2026-09-01 --to 2026-10-14

Same path as live: 1m -> complete 5m/15m bars (collector.bars.aggregate), the engine's own IndicatorSeries, and
``evaluate_bar`` on every closed 5m bar with only that day's bars up to it (causal). The first CANDIDATE per strategy,
symbol, direction and day is traded on the NEXT 5m bar's open (realistic order timing); it exits at the first target
(1R), the invalidation (checked first when both fall in one bar), or the close of the bar ending at ``last_exit``.
Results are gross R on the underlying: no option premium, spread, theta or cost is modelled, so nothing here is option
P&L or evidence that buying the option is profitable. The 95% interval is a session-clustered bootstrap.

T-3113: the same replay runs every night in the after-close chain (config/batches.yaml ``lab_strategies_replay``):

    python -m strategy_lab.replay --night 2026-11-12      (the jobs container)

over the DEVELOPMENT sessions only of the newest research_strategies.yaml ``user_strategies.night_job.history_sessions``
sessions (backtest.splits.embargoed_split: the holdout and the embargo never reach it), from the stored 1-minute history
(shared.data_dirs.minute_history_dir), refused inside the market-hours blackout (jobs.blackout). It writes
``<backtest data>/strategy_lab/lab_replay-latest.json`` and ``lab_replay-<night>.json`` (each strategy's result with
its CURRENT spec version, so a cell is never read against an older rule) and one trial-ledger row per strategy (scope
RESEARCH, family ``LAB:<id>``): every try is counted. Local data only, no Kite call, never an idea, an alert or an order.
"""
from __future__ import annotations

import argparse
import json
import os
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import mean
from typing import Iterable, Optional

from collector.bars import aggregate
from collector.indicators import IndicatorSeries
from collector.warmup import load_minute_history

from strategy_lab.spec import load_specs
from strategy_lab.stats import bootstrap_ci  # noqa: F401  (re-exported: the one session bootstrap)
from strategy_lab.strategies import Bar5, BarView, Decision, _hhmm, evaluate_bar

LABEL = "UNDERLYING ONLY · gross R · no option premium, spread, theta or costs · research"


@dataclass(frozen=True)
class Trade:
    strategy_id: str
    symbol: str
    session: str
    direction: str
    entry: float
    stop: float
    exit: float
    r: float
    outcome: str          # TARGET | STOP | TIME | GAP_THROUGH


def _kind(path: Path) -> Optional[str]:
    try:
        head = path.read_text(encoding="utf-8")[:400]
        return "INDEX" if '"kind": "INDEX"' in head or '"kind":"INDEX"' in head else "STOCK"
    except OSError:
        return None


def walk(decision: Decision, after: list, last_exit: str) -> Optional[Trade]:
    """Enter at the next bar's open; first target 1R; invalidation first on an ambiguous bar."""
    if not after or decision.invalidation is None:
        return None
    entry = after[0].o
    stop = decision.invalidation
    long = decision.direction == "LONG"
    risk = (entry - stop) if long else (stop - entry)
    if risk <= 0:
        return Trade(decision.strategy_id, decision.symbol, decision.at.date().isoformat(), decision.direction,
                     entry, stop, entry, -1.0, "GAP_THROUGH")
    target = entry + risk if long else entry - risk
    cutoff = _hhmm(last_exit)
    for bar in after:
        hit_stop = bar.l <= stop if long else bar.h >= stop
        hit_target = bar.h >= target if long else bar.l <= target
        if hit_stop:
            return Trade(decision.strategy_id, decision.symbol, decision.at.date().isoformat(), decision.direction,
                         entry, stop, stop, -1.0, "STOP")
        if hit_target:
            return Trade(decision.strategy_id, decision.symbol, decision.at.date().isoformat(), decision.direction,
                         entry, stop, target, 1.0, "TARGET")
        if (bar.ts_open + timedelta(minutes=5)).time() >= cutoff:
            r = ((bar.c - entry) if long else (entry - bar.c)) / risk
            return Trade(decision.strategy_id, decision.symbol, decision.at.date().isoformat(), decision.direction,
                         entry, stop, bar.c, round(r, 4), "TIME")
    last = after[-1]
    r = ((last.c - entry) if long else (entry - last.c)) / risk
    return Trade(decision.strategy_id, decision.symbol, decision.at.date().isoformat(), decision.direction,
                 entry, stop, last.c, round(r, 4), "TIME")


def replay_symbol(path: Path, specs, first: date, last: date) -> tuple[list[Trade], dict]:
    kind = _kind(path)
    bars_1m = load_minute_history(path, last + timedelta(days=1))
    five, fifteen = aggregate(bars_1m, "5m"), aggregate(bars_1m, "15m")
    ind5, ind15 = IndicatorSeries("5m"), IndicatorSeries("15m", ema_periods=(9, 21, 44, 200))
    by15 = {b.ts_open: b for b in fifteen}
    snaps15: dict = {}
    trades: list[Trade] = []
    rejections: dict = defaultdict(int)
    sessions: dict = defaultdict(list)
    for b in five:
        sessions[b.ts_open.date()].append(b)
    taken: set = set()
    last15 = None
    for day in sorted(sessions):
        today = sessions[day]
        for i, bar in enumerate(today):
            snap = ind5.push(bar)
            close = bar.ts_open + timedelta(minutes=5)
            b15 = by15.get(bar.ts_open - timedelta(minutes=10)) if (close.minute - 15) % 15 == 0 else None
            if b15 is not None:
                last15 = ind15.push(b15)
            if not (first <= day <= last):
                continue
            snaps = ind5.snapshots(12)
            view = BarView(symbol=path.stem, kind=kind,
                           bars=tuple(Bar5(x.ts_open, x.o, x.h, x.l, x.c, x.v) for x in today[:i + 1]),
                           atr=snap.atr14, ema9=snap.ema9, ema21=snap.ema21, ema44=snap.ema44, rsi=snap.rsi14,
                           vol_mean=snap.vol_ma20_prev,
                           trend15=({"close": last15.close, "ema21": last15.ema21, "ema44": last15.ema44}
                                    if last15 is not None else None),
                           ema21_history=tuple(s.ema21 for s in snaps), warm=snap.warm, gap_open=False,
                           volume_known=kind != "INDEX")
            for d in evaluate_bar(specs, view, close):
                if d.status != "CANDIDATE":
                    rejections[(d.strategy_id, d.reasons[0].split(":")[0][:40])] += 1
                    continue
                key = (d.strategy_id, d.direction, day)
                if key in taken:
                    continue
                taken.add(key)
                trade = walk(d, today[i + 1:], specs[d.strategy_id].params["last_exit"])
                if trade is not None:
                    trades.append(trade)
    return trades, dict(rejections)


def summarise(trades: Iterable[Trade]) -> dict:
    out = {}
    groups = defaultdict(list)
    for t in trades:
        groups[t.strategy_id].append(t)
    for sid, ts in sorted(groups.items()):
        lo, hi = bootstrap_ci(ts)
        out[sid] = {"n": len(ts), "sessions": len({t.session for t in ts}),
                    "target_first_rate": round(sum(t.outcome == "TARGET" for t in ts) / len(ts), 4),
                    "mean_r": round(mean(t.r for t in ts), 4), "mean_r_ci95": [lo, hi],
                    "outcomes": {o: sum(t.outcome == o for t in ts) for o in ("TARGET", "STOP", "TIME", "GAP_THROUGH")}}
    return out


def night_sessions(night: date, keep: int) -> list[str]:
    """The newest ``keep`` trading sessions up to and including ``night`` (shared.session), oldest first."""
    import shared.session
    out, day = [], night
    if shared.session.load().is_trading_day(night) is not True:
        day = shared.session.previous_session(night)
    while len(out) < keep:
        out.append(day.isoformat())
        day = shared.session.previous_session(day)
    return sorted(out)


def run_night(night: date, *, paths: list[Path] | None = None, out_dir: Path | None = None, ledger: Path | None = None,
              now: datetime | None = None, split=None, keep: int | None = None) -> dict:
    """T-3113: one night's replay of every research strategy on the development sessions (module docstring)."""
    from datetime import timezone
    import yaml
    from backtest import trial_ledger
    from backtest.splits import embargoed_split
    from jobs import blackout
    from shared.data_dirs import BACKTEST_DATA_DIR, minute_history_dir
    from strategy_lab.spec import CONFIG_PATH
    if blackout.active_now(now or datetime.now(timezone.utc)):
        return {"night": night.isoformat(), "status": "DEFERRED",
                "reason": "never run in market hours: inside the market-hours blackout (config/backtest.yaml fetch.blackout_ist)"}
    if keep is None:   # the same window as the user strategies' night run (research_strategies.yaml)
        raw = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
        keep = int(((raw.get("user_strategies") or {}).get("night_job") or {}).get("history_sessions", 250))
    result = (split or embargoed_split)(night_sessions(night, keep))
    dev = sorted(result["development"])
    split_info = {"rule": result.get("rule"), "development": [dev[0], dev[-1]] if dev else None,
                  "development_sessions": len(dev), "holdout_sessions_excluded": len(result.get("holdout") or []),
                  "embargo_sessions_excluded": len(result.get("embargo") or [])}
    specs, _ = load_specs()
    paths = sorted((minute_history_dir() / "minute").glob("*.json")) if paths is None else paths
    trades, rejections = [], defaultdict(int)
    if dev:
        first, last, kept = date.fromisoformat(dev[0]), date.fromisoformat(dev[-1]), set(dev)
        from shared.observability.progress import Progress
        progress = Progress("lab strategies replay", len(paths), unit="symbol")
        progress.start(f"{len(specs)} strategies, sessions {dev[0]} to {dev[-1]}")
        for n, path in enumerate(paths, 1):
            t, rej = replay_symbol(path, specs, first, last)
            trades += [x for x in t if x.session in kept]
            for k, v in rej.items():
                rejections[k] += v
            progress.step(n, path.stem, [f"{len(trades):,} trades"])
        progress.finish(f"{len(trades):,} trades")
    results = summarise(trades)
    report = {"label": LABEL, "night": night.isoformat(), "status": "OK" if dev else "NO_DATA",
              "split": split_info, "symbols": len(paths), "specs": {sid: s.version for sid, s in specs.items()},
              "results": {sid: {**results.get(sid, {"n": 0}), "version": s.version} for sid, s in specs.items()},
              "rejections": {f"{k[0]}|{k[1]}": v for k, v in sorted(rejections.items())}}
    out_dir = out_dir or BACKTEST_DATA_DIR / "strategy_lab"
    out_dir.mkdir(parents=True, exist_ok=True)
    text = json.dumps(report, indent=1)
    for name in (f"lab_replay-{night.isoformat()}.json", "lab_replay-latest.json"):
        (out_dir / name).write_text(text, encoding="utf-8")
    ledger = ledger or trial_ledger.ledger_path()
    stamp = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    for sid, row in report["results"].items():
        trial_ledger.append_numbered(ledger, {"evaluated_at": stamp, "scope": "RESEARCH", "family": f"LAB:{sid}",
                                              "config_version": row["version"], "side": "BOTH", "layer": "UNDERLYING",
                                              "market_regime": "ALL", "status": report["status"],
                                              "development": {k: row.get(k) for k in ("n", "sessions", "mean_r")}})
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--night", type=date.fromisoformat, help="T-3113: the nightly development-only run")
    ap.add_argument("--history-dir")
    ap.add_argument("--from", dest="first", type=date.fromisoformat)
    ap.add_argument("--to", dest="last", type=date.fromisoformat)
    ap.add_argument("--symbols", nargs="*")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    if args.night:
        try:
            os.nice(10)                     # low CPU priority beside the live services
        except (AttributeError, OSError):
            pass
        report = run_night(args.night)
        from shared.contracts.batch_result import report as batch_report
        done = report["status"] != "DEFERRED"
        batch_report(produced=len(report.get("results") or {}) if done else 0,
                     present=len(report.get("results") or {}) if done else 0, expected=None,
                     detail=json.dumps({k: report.get(k) for k in ("status", "split", "reason")})[:400],
                     deferred=not done)
        print(json.dumps(report, indent=1))
        return 0
    if not (args.history_dir and args.first and args.last):
        ap.error("--history-dir, --from and --to are required without --night")
    specs, _ = load_specs()
    paths = sorted(Path(args.history_dir).glob("*.json"))
    if args.symbols:
        paths = [p for p in paths if p.stem in set(args.symbols)]
    trades, rejections = [], defaultdict(int)
    for path in paths:
        t, rej = replay_symbol(path, specs, args.first, args.last)
        trades += t
        for k, v in rej.items():
            rejections[k] += v
    report = {"label": LABEL, "from": args.first.isoformat(), "to": args.last.isoformat(), "symbols": len(paths),
              "specs": {sid: s.version for sid, s in specs.items()}, "results": summarise(trades),
              "rejections": {f"{k[0]}|{k[1]}": v for k, v in sorted(rejections.items())}}
    text = json.dumps(report, indent=1)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
