"""Replay S01-S03 over stored 1-minute history (master prompt 8.1-8.4): UNDERLYING-ONLY research results.

    python -m strategy_lab.replay --history-dir replay_lab/data/minute_history/minute --from 2026-09-01 --to 2026-10-14

Same path as live: 1m -> complete 5m/15m bars (signal_engine.bars.aggregate), the engine's own IndicatorSeries, and
``evaluate_bar`` on every closed 5m bar with only that day's bars up to it (causal). The first CANDIDATE per strategy,
symbol, direction and day is traded on the NEXT 5m bar's open (realistic order timing); it exits at the first target
(1R), the invalidation (checked first when both fall in one bar), or the close of the bar ending at ``last_exit``.
Results are gross R on the underlying: no option premium, spread, theta or cost is modelled, so nothing here is option
P&L or evidence that buying the option is profitable. The 95% interval is a session-clustered bootstrap.
"""
from __future__ import annotations

import argparse
import json
import random
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import mean
from typing import Iterable, Optional

from signal_engine.bars import aggregate
from signal_engine.indicators import IndicatorSeries
from signal_engine.warmup import load_minute_history

from strategy_lab.spec import load_specs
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


def bootstrap_ci(trades: list[Trade], samples: int = 2000, seed: int = 7) -> tuple[Optional[float], Optional[float]]:
    by_session = defaultdict(list)
    for t in trades:
        by_session[t.session].append(t.r)
    keys = list(by_session)
    if len(keys) < 2:
        return None, None
    rnd = random.Random(seed)
    means = []
    for _ in range(samples):
        pick = [r for k in (rnd.choice(keys) for _ in keys) for r in by_session[k]]
        means.append(mean(pick))
    means.sort()
    return round(means[int(0.025 * samples)], 4), round(means[int(0.975 * samples) - 1], 4)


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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--history-dir", required=True)
    ap.add_argument("--from", dest="first", required=True, type=date.fromisoformat)
    ap.add_argument("--to", dest="last", required=True, type=date.fromisoformat)
    ap.add_argument("--symbols", nargs="*")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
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
