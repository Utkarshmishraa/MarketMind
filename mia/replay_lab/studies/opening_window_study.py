"""T-928: the first 15 minutes after the open (09:15-09:30, the OPENING phase the NIFTY decision engine blocks) vs the
rest of the session, on recorded data. Pre-registration: docs/designs/T-928-study.md (metrics M1-M4).

REPLAY / RECORDED LIVE DATA, research only: reads a read-only COPY of the decisions database, the cached stock 1-minute
bars and the recorded option quote tapes. Never downloads, never writes a database, changes no rule.

    python -m replay_lab.studies.opening_window_study --db /var/tmp/a13/orch.sqlite3 --data-dir /var/tmp/a13/data \\
        --out /var/tmp/a13/opening.json
"""
from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import median

from orchestrator.clock import IST
from orchestrator.ideas.series import Bar, bars_from_kite
from replay_lab.baseline import expectancy_interval, wilson_interval
from replay_lab.studies.live_ideas import load
from replay_lab.tools.user_conditions_study import simulate

OPEN15, NEXT15, REST = "OPEN15", "NEXT15", "REST"
BUCKETS = (OPEN15, NEXT15, REST)
OPEN_MINUTE = 9 * 60 + 15       # the 09:15 continuous open (config/session_schedule.yaml)
MIN_N = 30                      # config/validation.yaml reporting.min_n
ATR_SCALE = math.sqrt(15)       # 1-minute mean true range -> a 15-minute ATR proxy (pre-registered, M2)
INDEX_PREFIXES = ("NIFTY", "INDIA", "SENSEX")


def bucket(at: datetime) -> str | None:
    """OPEN15 / NEXT15 / REST by IST minute of ``at``; None before the open."""
    t = at.astimezone(IST)
    m = t.hour * 60 + t.minute - OPEN_MINUTE
    if m < 0:
        return None
    return OPEN15 if m < 15 else NEXT15 if m < 30 else REST


def _quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, int(q * len(s)))]


# ── M1 live setups ─────────────────────────────────────────────────────────────────────────────────────────────────
def live_setups(lines: list[dict]) -> dict:
    out = {}
    for b in BUCKETS:
        rows = [r for r in lines if r["entered"] and bucket(r["entry_at"]) == b]
        res = [r for r in rows if r["realised_r"] is not None]
        t1 = sum(r["first_outcome"] == "T1" for r in rows)
        stop = sum(r["first_outcome"] == "STOP" for r in rows)
        out[b] = {"entries": len(rows), "with_result": len(res), "sessions": len({r["session"] for r in res}),
                  "families": dict(Counter(r["family"] for r in rows)),
                  "t1_rate": round(t1 / (t1 + stop), 4) if t1 + stop else None, "t1_wilson95": wilson_interval(t1, t1 + stop),
                  "mean_r": expectancy_interval([r["realised_r"] for r in res], [r["session"] for r in res]),
                  "small_sample": len(res) < MIN_N}
    return out


# ── stock 1-minute bars: M2 every-bar baseline and M4 data quality ─────────────────────────────────────────────────
def _sessions(bars: list[Bar]) -> dict:
    out: dict = {}
    for b in bars:
        out.setdefault(b.ts.astimezone(IST).date(), []).append(b)
    return dict(sorted(out.items()))


def _mirror(b: Bar) -> Bar:
    return Bar(b.ts, -b.open, -b.low, -b.high, -b.close, b.volume)


def _mean_tr(bars: list[Bar]) -> float:
    trs, prev = [], None
    for b in bars:
        trs.append(b.high - b.low if prev is None else max(b.high, prev) - min(b.low, prev))
        prev = b.close
    return sum(trs) / len(trs) if trs else 0.0


def every_bar(day_bars: list[Bar], dist: float) -> list[dict]:
    """M2: a long and a short at every 5-minute boundary open, stop and T1 at ``dist``, exit at the last bar."""
    rows = []
    mirrored = [_mirror(b) for b in day_bars]
    for i, b in enumerate(day_bars):
        t = b.ts.astimezone(IST)
        minute = t.hour * 60 + t.minute - OPEN_MINUTE
        if minute < 0 or minute % 5 or i == len(day_bars) - 1:
            continue
        where = bucket(b.ts)
        for side, path in (("long", day_bars), ("short", mirrored)):
            entry = path[i].open
            reason, exit_px, _ = simulate(path[i:], entry, entry - dist, entry + dist)
            rows.append({"bucket": where, "side": side, "t1": reason == "target", "r": (exit_px - entry) / dist})
    return rows


def quality(day_bars: list[Bar]) -> dict:
    """M4 per bucket for one stock-session: expected / present minutes, zero-volume bars, range / session median."""
    ranges = [b.high - b.low for b in day_bars]
    med = median(ranges) if ranges else 0.0
    last = day_bars[-1].ts.astimezone(IST)
    last_minute = last.hour * 60 + last.minute - OPEN_MINUTE
    expected = {OPEN15: 15, NEXT15: 15, REST: max(0, last_minute - 30 + 1)}
    out = {b: {"expected": expected[b], "present": 0, "zero_volume": 0, "noise": []} for b in BUCKETS}
    for b, rng in zip(day_bars, ranges):
        where = bucket(b.ts)
        if where is None:
            continue
        cell = out[where]
        cell["present"] += 1
        cell["zero_volume"] += b.volume <= 0
        if med > 0:
            cell["noise"].append(rng / med)
    return out


def stock_lens(minute_dir: Path, symbols: list[str] | None = None) -> dict:
    files = sorted(p for p in minute_dir.glob("*.json") if not p.stem.upper().startswith(INDEX_PREFIXES))
    if symbols:
        files = [p for p in files if p.stem in set(symbols)]
    trades: dict[tuple, list] = {}
    qual = {b: {"expected": 0, "present": 0, "zero_volume": 0, "noise": []} for b in BUCKETS}
    gaps, sessions_seen = [], set()
    for path in files:
        raw = json.loads(path.read_text(encoding="utf-8"))
        days = list(_sessions(bars_from_kite(raw["candles"] if isinstance(raw, dict) else raw)).items())
        for (_, prev), (day, bars) in zip(days, days[1:]):
            dist = _mean_tr(prev) * ATR_SCALE
            if dist <= 0 or not bars:
                continue
            sessions_seen.add(day.isoformat())
            for row in every_bar(bars, dist):
                trades.setdefault((row["bucket"], row["side"]), []).append((day.isoformat(), row["t1"], row["r"]))
            for b, cell in quality(bars).items():
                for k in ("expected", "present", "zero_volume"):
                    qual[b][k] += cell[k]
                qual[b]["noise"] += cell["noise"]
            prev_range = max(x.high for x in prev) - min(x.low for x in prev)
            first = bars[0]
            if prev_range > 0 and bucket(first.ts) == OPEN15:
                gaps.append(abs(first.open - prev[-1].close) / prev_range)
    baseline = {}
    for (b, side), items in sorted(trades.items()):
        n = len(items)
        t1 = sum(hit for _, hit, _ in items)
        baseline[f"{b} {side}"] = {"n": n, "t1_rate": round(t1 / n, 4), "t1_wilson95": wilson_interval(t1, n),
                                   "gross_mean_r": expectancy_interval([r for _, _, r in items], [s for s, _, _ in items])}
    dq = {b: {"missing_share": round(1 - c["present"] / c["expected"], 4) if c["expected"] else None,
              "zero_volume_share": round(c["zero_volume"] / c["present"], 4) if c["present"] else None,
              "noise_median": round(median(c["noise"]), 3) if c["noise"] else None,
              "noise_p90": round(_quantile(c["noise"], 0.9), 3) if c["noise"] else None, "bars": c["present"]}
          for b, c in qual.items()}
    return {"stocks": len(files), "sessions": sorted(sessions_seen), "baseline": baseline, "data_quality": dq,
            "opening_gap_over_prev_range": {"n": len(gaps), "median": round(median(gaps), 4) if gaps else None,
                                            "p90": round(_quantile(gaps, 0.9), 4) if gaps else None}}


# ── M3 option quote spreads ────────────────────────────────────────────────────────────────────────────────────────
def spread_rows(lines) -> dict[tuple[str, datetime], float]:
    """Latest spread % of mid per (contract, minute) from option_quotes.ndjson lines; invalid quotes dropped."""
    latest: dict[tuple[str, datetime], tuple[datetime, float]] = {}
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            q = json.loads(line)["q"]
        except (ValueError, KeyError, TypeError):
            continue
        leg = q.get("leg") or {}
        bid, ask, ts = leg.get("bidprice"), leg.get("askPrice"), q.get("timestamp")
        if not ts or not isinstance(bid, (int, float)) or not isinstance(ask, (int, float)) or bid <= 0 or ask < bid:
            continue
        at = datetime.fromisoformat(str(ts))
        key = (str(q.get("tradingsymbol")), at.replace(second=0, microsecond=0))
        spread = (ask - bid) / ((ask + bid) / 2) * 100
        if key not in latest or at >= latest[key][0]:
            latest[key] = (at, spread)
    return {k: v[1] for k, v in latest.items()}


def spread_lens(sessions_dir: Path) -> dict:
    per_session, pooled = {}, {b: [] for b in BUCKETS}
    for tape in sorted(sessions_dir.glob("*/option_quotes.ndjson")):
        with tape.open(encoding="utf-8") as fh:
            rows = spread_rows(fh)
        cells = {b: [] for b in BUCKETS}
        for (_, minute), spread in rows.items():
            where = bucket(minute)
            if where is not None:
                cells[where].append(spread)
        per_session[tape.parent.name] = {b: {"n": len(v), "median": _r(_quantile(v, 0.5)), "p90": _r(_quantile(v, 0.9))}
                                         for b, v in cells.items()}
        rest = _quantile(cells[REST], 0.5)
        per_session[tape.parent.name]["open15_over_rest"] = (
            round(_quantile(cells[OPEN15], 0.5) / rest, 3) if cells[OPEN15] and rest else None)
        for b in BUCKETS:
            pooled[b] += cells[b]
    return {"per_session": per_session,
            "pooled": {b: {"n": len(v), "median": _r(_quantile(v, 0.5)), "p90": _r(_quantile(v, 0.9))}
                       for b, v in pooled.items()}}


def _r(x):
    return None if x is None else round(x, 3)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", required=True, help="a read-only COPY of a decisions database backup")
    parser.add_argument("--data-dir", required=True, help="copied replay-data (universe/minute, live_sessions)")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    data = Path(args.data_dir)
    report = {"label": "REPLAY / RECORDED LIVE DATA, research only (T-928); no rule changed",
              "m1_live_setups": live_setups(load(args.db)),
              "m3_option_spreads": spread_lens(data / "live_sessions"),
              "m2_m4_stocks": stock_lens(data / "universe" / "minute")}
    Path(args.out).write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print(json.dumps(report, indent=1, default=str)[:6000])


if __name__ == "__main__":
    main()
