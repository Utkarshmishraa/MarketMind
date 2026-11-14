"""T-2642 (owner mandate Part 4.2): how much the confirmation indicators overlap, measured on stored bars. Offline
research helper: reads stored 1-minute history files, writes a plain-text report; changes no rule, no config, no store.

For a sample of stored stocks and sessions it judges the confirmation block (ideas/ideas/confirmation.py, the same
code and config/confirmation.yaml the live stamp uses) every ``--every`` minutes, as a bullish card would see it, and
measures the Pearson correlation of every pair of indicator votes (+1 / 0 / -1) and of the group verdicts. Pairs inside
one group should overlap (that is why a group casts one vote); pairs across groups should not (otherwise two groups
are one dimension counted twice). Quotes, VIX and breadth are not in stored minute files, so derivatives and execution
quality are not measured here (the report says so).

    python -m ideas.confirmation_overlap --history <dir of SYMBOL.json minute files> --out <report.txt>
        [--symbols 30] [--sessions 20] [--every 15]
Input files: {"symbol", "candles": [[iso time, open, high, low, close, volume], ...]} (the replay minute history).
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from ideas.ideas import confirmation as cf
from shared.session import IST
from shared.contracts.bar import Bar

VERDICT_SCORE = {cf.CONFIRMS: 1, cf.CONTRADICTS: -1, cf.MIXED: 0}


def load_minutes(path: Path) -> list[Bar]:
    rows = json.loads(path.read_text(encoding="utf-8")).get("candles") or []
    out = []
    for r in rows:
        ts = datetime.fromisoformat(str(r[0]).replace("+0530", "+05:30"))
        out.append(Bar(ts.astimezone(IST), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5] or 0)))
    return out


def pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if sx == 0 or sy == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy)


def samples(minutes: list[Bar], sessions: int, every: int, cfg: dict):
    """(Inputs, at) of the last ``sessions`` sessions, every ``every`` minutes from 45 minutes after the session's first
    stored bar to 30 minutes before its last (the stored bars say when the session traded; no clock rule here)."""
    by_day: dict = {}
    for b in minutes:
        by_day.setdefault(b.session, []).append(b)
    days = sorted(by_day)
    for k, day in enumerate(days):
        if k == 0 or k < len(days) - sessions:
            continue
        prev = by_day[days[k - 1]]
        prev_ctx = SimpleNamespace(high=max(b.high for b in prev), low=min(b.low for b in prev))
        end = by_day[day][0].ts
        history = cf.bucket_bars([b for b in minutes if b.ts < end and b.ts >= end - timedelta(days=12)], end,
                                 cfg["bar_minutes"])[-cfg["history_bars"]:]
        at, last = end + timedelta(minutes=45), by_day[day][-1].ts - timedelta(minutes=30)
        while at <= last:
            yield cf.Inputs(direction=1, at=at, bars=cf.merge_bars(history, by_day[day], at, cfg["bar_minutes"],
                                                                   cfg["history_bars"]),
                            prev=prev_ctx, kind="EQUITY"), at
            at += timedelta(minutes=every)


def measure(files: list[Path], sessions: int, every: int, cfg: dict) -> dict:
    votes: dict[str, list] = {}
    groups: dict[str, list] = {}
    n = 0
    for path in files:
        minutes = load_minutes(path)
        for inp, _ in samples(minutes, sessions, every, cfg):
            block = cf.build(inp, cfg)
            for gname, g in block["groups"].items():
                groups.setdefault(gname, []).append(VERDICT_SCORE.get(g["verdict"]))
                for ind, r in g["indicators"].items():
                    votes.setdefault(ind, []).append(r["vote"] if r["state"] == cf.OK else None)
            n += 1
    return {"n": n, "votes": votes, "groups": groups}


def _pairs(series: dict[str, list], min_pairs: int) -> list[tuple[str, str, float, int]]:
    """(a, b, r, joint readings) of every pair with at least ``min_pairs`` joint readings."""
    out = []
    for a, b in itertools.combinations(sorted(series), 2):
        joint = [(x, y) for x, y in zip(series[a], series[b]) if x is not None and y is not None]
        if len(joint) < min_pairs:
            continue
        r = pearson([float(x) for x, _ in joint], [float(y) for _, y in joint])
        if r is not None:
            out.append((a, b, r, len(joint)))
    return out


def report(m: dict, cfg: dict, meta: dict) -> str:
    group_of = {ind: g for g, block in cfg["groups"].items() for ind in block["indicators"]}
    lines = ["Indicator overlap of the confirmation groups (T-2642, owner mandate Part 4.2)",
             f"Built {meta['built']} from {meta['files']} stored stock minute files ({meta['source']}), last "
             f"{meta['sessions']} sessions each, judged every {meta['every']} min from 45 min after the open to 30 "
             f"min before the close, as a bullish card: {m['n']} blocks.",
             "Votes: +1 for the card, -1 against, 0 neutral; no data / stale readings left out. Pearson r over joint "
             f"readings (pairs with fewer than {meta['min_pairs']} joint readings are not shown). No simulated data: "
             "stored Kite history bars only; research, not a rule.", ""]
    coverage = [(ind, sum(v is not None for v in vs), len(vs)) for ind, vs in sorted(m["votes"].items())]
    lines.append("Coverage (readings with data / blocks):")
    lines += [f"  {group_of.get(ind, '?'):16} {ind:22} {k:6d} / {n}" for ind, k, n in coverage]
    pairs = _pairs(m["votes"], meta["min_pairs"])
    within = [p for p in pairs if group_of.get(p[0]) == group_of.get(p[1])]
    between = [p for p in pairs if group_of.get(p[0]) != group_of.get(p[1])]

    def mean_abs(ps):
        return sum(abs(p[2]) for p in ps) / len(ps) if ps else float("nan")
    lines += ["", f"Mean |r| of indicator pairs WITHIN a group: {mean_abs(within):.2f} ({len(within)} pairs)",
              f"Mean |r| of indicator pairs BETWEEN groups: {mean_abs(between):.2f} ({len(between)} pairs)", "",
              "Within-group pairs (high r = the same dimension; the group counts it once):"]
    lines += [f"  {group_of[a]:16} {a:22} ~ {b:22} r={r:+.2f} n={k}" for a, b, r, k in
              sorted(within, key=lambda p: -abs(p[2]))]
    lines += ["", "Between-group pairs with |r| >= 0.40 (two groups that may be one dimension):"]
    strong = [p for p in sorted(between, key=lambda p: -abs(p[2])) if abs(p[2]) >= 0.40]
    lines += [f"  {group_of[a]}/{a} ~ {group_of[b]}/{b}: r={r:+.2f} n={k}" for a, b, r, k in strong] or ["  none"]
    lines += ["", "Group verdict correlations (+1 confirms / -1 contradicts / 0 mixed):"]
    group_pairs = sorted(_pairs(m["groups"], meta["min_pairs"]), key=lambda p: -abs(p[2]))
    lines += [f"  {a:16} ~ {b:16} r={r:+.2f} n={k}" for a, b, r, k in group_pairs] or ["  none"]
    tied = [p for p in group_pairs if abs(p[2]) >= 0.50]
    lines += ["", "Reading:"]
    if tied:
        names = sorted({n for a, b, _, _ in tied for n in (a, b)})
        lines.append(f"  The groups {', '.join(names)} move together (group verdict |r| >= 0.50 for "
                     f"{len(tied)} pairs): on these bars they are close to ONE direction dimension, so several of them "
                     "agreeing is not several independent confirmations. Only the trend group can hold a card; the "
                     "others stay information until the performance matrix shows each adds value of its own.")
    else:
        lines.append("  No two groups' verdicts correlate at |r| >= 0.50: the groups behave as separate dimensions.")
    lines += ["", "Not measured here: derivatives (open interest change, IV, delta, expiry) and execution quality "
                  "(spread, liquidity, quote age) need the option quote at signal time, which stored minute files do "
                  "not hold; India VIX and breadth likewise. The outcome records hold them per live idea, and the "
                  "performance matrix measures each group's incremental value."]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--history", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--symbols", type=int, default=30)
    ap.add_argument("--sessions", type=int, default=20)
    ap.add_argument("--every", type=int, default=15)
    ap.add_argument("--min-pairs", type=int, default=200, help="fewer joint readings: a pair is not reported")
    args = ap.parse_args(argv)
    cfg = cf.settings()
    if cfg is None:
        print("config/confirmation.yaml is disabled", file=sys.stderr)
        return 2
    files = sorted(args.history.glob("*.json"))[: args.symbols]
    if not files:
        print(f"no minute history files in {args.history}", file=sys.stderr)
        return 2
    m = measure(files, args.sessions, args.every, cfg)
    from ideas import clock as clk
    meta = {"built": clk.now().astimezone(IST).strftime("%Y-%m-%d %H:%M IST"), "files": len(files),
            "source": args.history.name,
            "sessions": args.sessions, "every": args.every, "min_pairs": args.min_pairs}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report(m, cfg, meta), encoding="utf-8")
    print(f"wrote {args.out} ({m['n']} blocks)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
