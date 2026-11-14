"""T-3371: live minute bars built from Kite stream SNAPSHOT ticks vs Kite's all-trade historical minute candles, for the
same instruments and sessions. RESEARCH, a measurement on read-only stored data: no setting changes, no Kite call.

Live alerts run on the collector's bars (``market_minds/bars_1m``, source TICKS: O/H/L/C from each packet's last
price, so a print between packets never reaches H/L). Backtests and research run on Kite historical candles
(``minute_history/minute`` for stocks and indices, ``backtest/options_minute`` for options). Only TICKS bars are
compared (HIST_BACKFILL bars are Kite's own candle). Per class (STOCK / INDEX / OPTION):

- price: per matched minute the open / high / low / close difference in basis points of the Kite close (Kite - live;
  a high that live missed shows as > 0, a low as < 0), share over ``CLOSE_BP`` / ``RANGE_BP`` (the 7 Nov capture
  audit's thresholds), median and p90 of the absolute difference.
- triggers, each computed on both bar sets with the same code (pure functions below, the same minutes only):
  ``ORB60`` the 09:15-10:14 opening range and the first later close beyond it (same side and same minute?);
  ``CLOSE_BREAK20`` a close above the highest high (or below the lowest low) of the prior 20 bars;
  ``WICK_BREAK20`` the same with the bar's high / low (a wick trigger, as a staged breakdown's level touch);
  ``EMA44_CROSS`` the close crossing its 44-bar EMA. Agreement = events on both at the same minute / events on
  either (Jaccard), and the share of Kite events live also had (recall), live events Kite also had (precision).

    python -m backtest.tools.bar_parity --data <volume copy replay-data/data> --from 2026-11-02 --to 2026-11-12
        --out parity.json
"""
from __future__ import annotations

import argparse
import gzip
import json
from collections import defaultdict
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from statistics import median

IST = timezone(timedelta(hours=5, minutes=30))
CLOSE_BP = 5.0      # 7 Nov capture audit: a close more than 5 bp from Kite's
RANGE_BP = 20.0     # and an open / high / low more than 20 bp
ORB_END = "10:15"   # the opening range is the bars opening before this minute (09:15 session open)
LOOKBACK = 20
EMA_N = 44

Bar = tuple  # (minute "HH:MM", o, h, l, c)


def _bp(kite: float, live: float, ref: float) -> float:
    return 10_000 * (kite - live) / ref if ref else 0.0


def price_diffs(kite: dict[str, Bar], live: dict[str, Bar]) -> list[tuple[float, float, float, float]]:
    """(open, high, low, close, minute) differences in bp of the Kite close, on the minutes both hold."""
    out = []
    for m in sorted(set(kite) & set(live)):
        k, l = kite[m], live[m]
        out.append((*(_bp(k[i], l[i], k[4]) for i in (1, 2, 3, 4)), m))
    return out


def orb60(bars: list[Bar]) -> tuple | None:
    """(range high, range low, first break minute, side) or None without a range; side None when no break."""
    rng = [b for b in bars if b[0] < ORB_END]
    if not rng:
        return None
    hi, lo = max(b[2] for b in rng), min(b[3] for b in rng)
    for b in bars:
        if b[0] >= ORB_END and (b[4] > hi or b[4] < lo):
            return hi, lo, b[0], "UP" if b[4] > hi else "DOWN"
    return hi, lo, None, None


def break_events(bars: list[Bar], wick: bool) -> set[tuple[str, str]]:
    """{(minute, UP|DOWN)}: a close (``wick``: the high / low) beyond the prior LOOKBACK bars' highest high / lowest low."""
    out = set()
    for i in range(LOOKBACK, len(bars)):
        prior = bars[i - LOOKBACK:i]
        hi, lo = max(b[2] for b in prior), min(b[3] for b in prior)
        b = bars[i]
        if (b[2] if wick else b[4]) > hi:
            out.add((b[0], "UP"))
        if (b[3] if wick else b[4]) < lo:
            out.add((b[0], "DOWN"))
    return out


def ema_cross_events(bars: list[Bar]) -> set[tuple[str, str]]:
    """{(minute, UP|DOWN)} where the close crosses its EMA_N EMA (seeded with the first close)."""
    out, ema, prev = set(), None, None
    k = 2 / (EMA_N + 1)
    for i, b in enumerate(bars):
        ema = b[4] if ema is None else ema + k * (b[4] - ema)
        side = b[4] > ema
        if prev is not None and i >= EMA_N and side != prev:
            out.add((b[0], "UP" if side else "DOWN"))
        prev = side
    return out


def agreement(kite: set, live: set) -> dict:
    both = len(kite & live)
    either = len(kite | live)
    return {"kite": len(kite), "live": len(live), "both": both,
            "jaccard": round(both / either, 3) if either else None,
            "recall": round(both / len(kite), 3) if kite else None,
            "precision": round(both / len(live), 3) if live else None}


def compare_day(kite: dict[str, Bar], live: dict[str, Bar], session: str = "") -> dict:
    """One instrument-session: price diffs and the trigger events on the minutes both hold."""
    common = sorted(set(kite) & set(live))
    kb, lb = [kite[m] for m in common], [live[m] for m in common]
    ko, lo = orb60(kb), orb60(lb)
    return {"session": session, "diffs": price_diffs(kite, live), "orb": (ko, lo),
            "CLOSE_BREAK20": (break_events(kb, False), break_events(lb, False)),
            "WICK_BREAK20": (break_events(kb, True), break_events(lb, True)),
            "EMA44_CROSS": (ema_cross_events(kb), ema_cross_events(lb))}


def _pcts(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    a = sorted(abs(v) for v in values)
    return {"n": len(a), "median_abs_bp": round(median(a), 2), "p90_abs_bp": round(a[int(0.9 * (len(a) - 1))], 2),
            "mean_signed_bp": round(sum(values) / len(values), 2)}


def summarize(days: list[dict]) -> dict:
    diffs = [d for day in days for d in day["diffs"]]
    out = {"instrument_days": len(days), "minutes": len(diffs),
           "open": _pcts([d[0] for d in diffs]), "high": _pcts([d[1] for d in diffs]),
           "low": _pcts([d[2] for d in diffs]), "close": _pcts([d[3] for d in diffs]),
           "share_close_over_5bp": round(sum(abs(d[3]) > CLOSE_BP for d in diffs) / len(diffs), 4) if diffs else None,
           "share_ohl_over_20bp": round(sum(max(abs(d[0]), abs(d[1]), abs(d[2])) > RANGE_BP for d in diffs)
                                        / len(diffs), 4) if diffs else None,
           "share_live_high_below_kite": round(sum(d[1] > 0 for d in diffs) / len(diffs), 4) if diffs else None,
           "share_live_low_above_kite": round(sum(d[2] < 0 for d in diffs) / len(diffs), 4) if diffs else None}
    def off(d):   # any field beyond its threshold
        return abs(d[3]) > CLOSE_BP or max(abs(d[0]), abs(d[1]), abs(d[2])) > RANGE_BP

    first = [d for d in diffs if d[4] == "09:15"]
    rest = [d for d in diffs if d[4] != "09:15"]
    out["share_off_at_0915"] = round(sum(map(off, first)) / len(first), 4) if first else None
    out["share_off_after_0915"] = round(sum(map(off, rest)) / len(rest), 4) if rest else None
    by_session: dict[str, list] = defaultdict(list)
    for day in days:
        by_session[day["session"]].extend(day["diffs"])
    out["off_minutes_by_session"] = {s: [sum(map(off, v)), len(v)] for s, v in sorted(by_session.items())}
    orbs = [day["orb"] for day in days if day["orb"][0] and day["orb"][1]]
    same_side = sum(1 for k, l in orbs if k[3] == l[3])
    same_minute = sum(1 for k, l in orbs if k[3] == l[3] and k[2] == l[2])
    hi_bp = [_bp(k[0], l[0], k[0]) for k, l in orbs]
    lo_bp = [_bp(k[1], l[1], k[1]) for k, l in orbs]
    out["ORB60"] = {"days": len(orbs), "same_break_side": same_side, "same_break_minute": same_minute,
                    "range_high": _pcts(hi_bp), "range_low": _pcts(lo_bp)}
    for name in ("CLOSE_BREAK20", "WICK_BREAK20", "EMA44_CROSS"):
        k = {(i, e) for i, day in enumerate(days) for e in day[name][0]}
        l = {(i, e) for i, day in enumerate(days) for e in day[name][1]}
        out[name] = agreement(k, l)
    return out


# ── IO: the stored data of a volume copy ──

def _ist_minute(ts: str) -> tuple[str, str]:
    t = datetime.fromisoformat(ts.replace("+0530", "+05:30"))
    t = t.astimezone(IST)
    return t.date().isoformat(), t.strftime("%H:%M")


def kite_bars(path: Path, sessions: set[str]) -> dict[str, dict[str, Bar]]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        body = json.load(handle)
    out: dict[str, dict[str, Bar]] = defaultdict(dict)
    for row in body.get("candles") or []:
        day, m = _ist_minute(row[0])
        if day in sessions:
            out[day][m] = (m, float(row[1]), float(row[2]), float(row[3]), float(row[4]))
    return out


def live_bars(folder: Path, day: str, until: str) -> dict[str, Bar]:
    import pyarrow.parquet as pq
    path = folder / f"date={day}" / "part.parquet"
    if not path.exists():
        return {}
    out = {}
    for r in pq.read_table(path).to_pylist():
        if r.get("source") != "TICKS":
            continue
        m = r["ts_open"].astimezone(IST).strftime("%H:%M")
        if "09:15" <= m < until:
            out[m] = (m, float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"]))
    return out


def run(data: Path, first: date, last: date) -> dict:
    bars_root = data / "market_minds" / "bars_1m"
    hist, opts = data / "minute_history" / "minute", data / "backtest" / "options_minute"
    days_by_class: dict[str, list[dict]] = defaultdict(list)
    for folder in sorted(bars_root.iterdir()):
        symbol = folder.name.split("=", 1)[1]
        sessions = {p.name.split("=", 1)[1] for p in folder.iterdir()}
        sessions = {s for s in sessions if first.isoformat() <= s <= last.isoformat()}
        if not sessions:
            continue
        option = symbol.endswith(("CE", "PE")) and any(c.isdigit() for c in symbol)
        source = opts / f"{symbol}.json.gz" if option else hist / f"{symbol}.json.gz"
        if not source.exists():
            continue
        cls = "OPTION" if option else ("INDEX" if symbol.startswith("NIFTY") else "STOCK")
        until = "15:30" if option else "15:15"   # stocks / indices compared over the CAS-era 09:15-15:15 window
        kite = kite_bars(source, sessions)
        for day in sorted(sessions):
            live = live_bars(folder, day, until)
            k = {m: b for m, b in kite.get(day, {}).items() if "09:15" <= m < until}
            if len(set(k) & set(live)) < 30:
                continue
            days_by_class[cls].append(compare_day(k, live, day))
    return {"label": "RESEARCH: collector TICKS bars vs Kite historical candles (T-3371); nothing changed",
            "from": first.isoformat(), "to": last.isoformat(),
            "classes": {c: summarize(v) for c, v in sorted(days_by_class.items())}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", required=True)
    parser.add_argument("--from", dest="first", type=date.fromisoformat, required=True)
    parser.add_argument("--to", dest="last", type=date.fromisoformat, required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    report = run(Path(args.data), args.first, args.last)
    Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({c: {"days": v["instrument_days"], "minutes": v["minutes"]}
                      for c, v in report["classes"].items()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
