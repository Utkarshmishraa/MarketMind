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
  ``ORB60`` the opening range of the first 60 bars and the first later close beyond it (same side and same minute?);
  ``CLOSE_BREAK20`` a close above the highest high (or below the lowest low) of the prior 20 bars;
  ``WICK_BREAK20`` the same with the bar's high / low (a wick trigger, as a staged breakdown's level touch);
  ``EMA44_CROSS`` the close crossing its 44-bar EMA. Agreement = events on both at the same minute / events on
  either (Jaccard), and the share of Kite events live also had (recall), live events Kite also had (precision).

    python -m backtest.tools.bar_parity --data <volume copy replay-data/data> --from 2026-11-02 --to 2026-11-12
        --out parity.json

T-3593, per live stock family, the family's OWN trigger code on both bar sets (the same common minutes):
``S01_ORB`` strategy_lab's s01_orb (the research family the engine runs on its 5-minute bars: the first 5-minute close
beyond the opening range) and ``SCANNER_ORB`` the scanner's ORB_UP / ORB_DOWN (collector.scanner.DayTracker: the first
closed 5-minute bar beyond the first ``orb_minutes`` 1-minute bars; the tag the 44 EMA pullback's pre-filter reads).
"fired live" = the trigger on the collector's tick bars, "fires on Kite bars" = on Kite's candles; the trigger only (the
indicator rejections, ATR and volume, are not applied: both sides alike). Nightly (jobs ``bar_parity``):

    python -m backtest.tools.bar_parity night --session YYYY-MM-DD

writes the session's figures to ``<replay data>/backtest/bar_parity/sessions/<session>.json`` and the last
``NIGHT_WINDOW`` sessions' per-family agreement to ``latest.json`` (Backtest > Results, the research card, reads it through
``view``). RESEARCH: a measurement, nothing is changed; no Kite call.
"""
from __future__ import annotations

import argparse
import gzip
import json
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median

CLOSE_BP = 5.0      # 7 Nov capture audit: a close more than 5 bp from Kite's
RANGE_BP = 20.0     # and an open / high / low more than 20 bp
ORB_BARS = 60       # the opening range: the session's first 60 one-minute bars both sets hold
LOOKBACK = 20
EMA_N = 44

Bar = tuple  # (minute "HH:MM", o, h, l, c)


def _bp(kite: float, live: float, ref: float) -> float:
    return 10_000 * (kite - live) / ref if ref else 0.0


def price_diffs(kite: dict[str, Bar], live: dict[str, Bar]) -> list[tuple[float, float, float, float]]:
    """(open, high, low, close, first) differences in bp of the Kite close on the minutes both hold; ``first``: the
    session's first common bar (the opening print)."""
    out = []
    for n, m in enumerate(sorted(set(kite) & set(live))):
        k, l = kite[m], live[m]
        out.append((*(_bp(k[i], l[i], k[4]) for i in (1, 2, 3, 4)), n == 0))
    return out


def orb60(bars: list[Bar]) -> tuple | None:
    """(range high, range low, first break minute, side) or None without a range; side None when no break."""
    rng = bars[:ORB_BARS]
    if not rng:
        return None
    hi, lo = max(b[2] for b in rng), min(b[3] for b in rng)
    for b in bars[ORB_BARS:]:
        if b[4] > hi or b[4] < lo:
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


def compare_day(kite: dict[str, Bar], live: dict[str, Bar], session: str = "", families: dict | None = None) -> dict:
    """One instrument-session: price diffs and the trigger events on the minutes both hold; ``families``
    (``family_triggers()``, a stock with a dated ``session``): also each live stock family's own trigger on both sets."""
    common = sorted(set(kite) & set(live))
    kb, lb = [kite[m] for m in common], [live[m] for m in common]
    ko, lo = orb60(kb), orb60(lb)
    out = {"session": session, "diffs": price_diffs(kite, live), "orb": (ko, lo),
           "CLOSE_BREAK20": (break_events(kb, False), break_events(lb, False)),
           "WICK_BREAK20": (break_events(kb, True), break_events(lb, True)),
           "EMA44_CROSS": (ema_cross_events(kb), ema_cross_events(lb))}
    if families and session:
        day = date.fromisoformat(session)
        out["families"] = {name: (fn(day, kb), fn(day, lb)) for name, fn in families.items()}
    return out


# -- T-3593: each live stock family's own trigger code --

def _engine_1m(day: date, bars: list[Bar]) -> list:
    """The bars as the engine's 1-minute ``collector.types.Bar`` (IST open times of ``day``)."""
    from backtest.core.engine import IST
    from collector.types import Bar as EngineBar
    out = []
    for m, o, h, l, c in bars:
        hh, mm = m.split(":")
        ts = datetime(day.year, day.month, day.day, int(hh), int(mm), tzinfo=IST)
        out.append(EngineBar("PARITY", "1m", ts, o, h, l, c, 0, "HIST"))
    return out


def s01_orb_events(day: date, bars: list[Bar], spec) -> set[tuple[str, str]]:
    """{(5m close "HH:MM", UP|DOWN)}: strategy_lab's s01_orb on each closed 5-minute bar of these 1-minute bars (its
    trigger: a decision of either status; the indicator rejections do not change whether it fired)."""
    from collector.bars import aggregate
    from strategy_lab.strategies import Bar5, BarView, s01_orb
    five = [Bar5(b.ts_open, b.o, b.h, b.l, b.c, b.v) for b in aggregate(_engine_1m(day, bars), "5m")]
    out = set()
    for i in range(len(five)):
        close = five[i].ts_open + timedelta(minutes=5)
        view = BarView(symbol="PARITY", kind="STOCK", bars=tuple(five[:i + 1]), atr=None, ema9=None, ema21=None,
                       ema44=None, rsi=None, vol_mean=None, trend15=None)
        d = s01_orb(spec, view, close)
        if d is not None:
            out.add((close.strftime("%H:%M"), "UP" if d.direction == "LONG" else "DOWN"))
    return out


def scanner_orb_events(day: date, bars: list[Bar], scfg) -> set[tuple[str, str]]:
    """{(5m close "HH:MM", UP|DOWN)}: the minute the scanner's ORB_UP / ORB_DOWN flag (DayTracker, fed as the engine
    feeds it: each closed 1-minute bar, then the 5-minute bar it closes) first turns on."""
    from collector.bars import aggregate
    from collector.scanner import DayTracker
    one = _engine_1m(day, bars)
    fives = {b.ts_open + timedelta(minutes=5): b for b in aggregate(one, "5m")}
    tr, out = DayTracker(scfg, day), set()
    for b in one:
        tr.on_1m(b)
        end = b.ts_open + timedelta(minutes=1)
        if end in fives:
            up, dn = tr.orb_up, tr.orb_dn
            tr.on_5m(fives[end])
            for was, now, side in ((up, tr.orb_up, "UP"), (dn, tr.orb_dn, "DOWN")):
                if now and not was:
                    out.add((end.strftime("%H:%M"), side))
    return out


def family_triggers(spec=None, scfg=None) -> dict:
    """{family: trigger(day, bars)} with the live configs (config/research_strategies.yaml S01_ORB, the engine's scanner
    block), read once."""
    if spec is None:
        from strategy_lab import load_specs
        spec = load_specs()[0]["S01_ORB"]
    if scfg is None:
        from collector.config import DEFAULT_CONFIG, load_config
        scfg = load_config(DEFAULT_CONFIG).scanner
    return {"S01_ORB": lambda d, b: s01_orb_events(d, b, spec), "SCANNER_ORB": lambda d, b: scanner_orb_events(d, b, scfg)}


FAMILY_WORDS = {"S01_ORB": "Opening-range breakout (S01_ORB, research family)",
                "SCANNER_ORB": "Scanner opening-range tag (ORB_UP / ORB_DOWN, read by the 44 EMA pullback's pre-filter)"}
COUNTS = ("fired_live", "fires_on_kite", "both")


def _shares(title: str, live: int, kite: int, both: int) -> dict:
    either = live + kite - both
    return {"title": title, "fired_live": live, "fires_on_kite": kite, "both": both,
            "agreement": round(both / either, 3) if either else None,
            "kite_also_live": round(both / kite, 3) if kite else None,
            "live_also_kite": round(both / live, 3) if live else None}


def family_agreement(days: list[dict]) -> dict:
    """Per family: fired live, fires on Kite bars, both (same minute and side) and the shares."""
    out = {}
    for name, title in FAMILY_WORDS.items():
        k = {(i, e) for i, day in enumerate(days) if "families" in day for e in day["families"][name][0]}
        l = {(i, e) for i, day in enumerate(days) if "families" in day for e in day["families"][name][1]}
        out[name] = _shares(title, len(l), len(k), len(k & l))
    return out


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

    first = [d for d in diffs if d[4]]
    rest = [d for d in diffs if not d[4]]
    out["share_off_first_bar"] = round(sum(map(off, first)) / len(first), 4) if first else None
    out["share_off_later_bars"] = round(sum(map(off, rest)) / len(rest), 4) if rest else None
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
    if any("families" in day for day in days):
        out["families"] = family_agreement(days)
    return out


# ── IO: the stored data of a volume copy ──

def _ist_minute(ts: str) -> tuple[str, str]:
    from backtest.core.engine import IST
    t = datetime.fromisoformat(ts.replace("+0530", "+05:30")).astimezone(IST)
    return t.date().isoformat(), t.strftime("%H:%M")


def kite_bars(path: Path, sessions: set[str]) -> dict[str, dict[str, Bar]]:
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            body = json.load(handle)
    else:
        body = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, dict[str, Bar]] = defaultdict(dict)
    for row in body.get("candles") or []:
        day, m = _ist_minute(row[0])
        if day in sessions:
            out[day][m] = (m, float(row[1]), float(row[2]), float(row[3]), float(row[4]))
    return out


def live_bars(folder: Path, day: str) -> dict[str, Bar]:
    import pyarrow.parquet as pq
    from backtest.core.engine import IST
    path = folder / f"date={day}" / "part.parquet"
    if not path.exists():
        return {}
    out = {}
    for r in pq.read_table(path).to_pylist():
        if r.get("source") != "TICKS":
            continue
        m = r["ts_open"].astimezone(IST).strftime("%H:%M")
        out[m] = (m, float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"]))
    return out


def _source(folder: Path, symbol: str) -> Path | None:
    """The Kite candles file of ``symbol``: the archive writes ``<SYMBOL>.json``, a volume copy may hold it gzipped."""
    for name in (f"{symbol}.json.gz", f"{symbol}.json"):
        if (folder / name).exists():
            return folder / name
    return None


def run(data: Path, first: date, last: date, store: Path | None = None, families: dict | None = None,
        classes: tuple[str, ...] | None = None) -> dict:
    bars_root = (store or data / "market_minds") / "bars_1m"
    hist, opts = data / "minute_history" / "minute", data / "backtest" / "options_minute"
    days_by_class: dict[str, list[dict]] = defaultdict(list)
    for folder in sorted(bars_root.iterdir()):
        symbol = folder.name.split("=", 1)[1]
        sessions = {p.name.split("=", 1)[1] for p in folder.iterdir()}
        sessions = {s for s in sessions if first.isoformat() <= s <= last.isoformat()}
        if not sessions:
            continue
        option = symbol.endswith(("CE", "PE")) and any(c.isdigit() for c in symbol)
        cls = "OPTION" if option else ("INDEX" if symbol.startswith("NIFTY") else "STOCK")
        if classes is not None and cls not in classes:
            continue
        source = _source(opts if option else hist, symbol)
        if source is None:
            continue
        kite = kite_bars(source, sessions)
        for day in sorted(sessions):
            live = live_bars(folder, day)
            k = kite.get(day, {})
            if len(set(k) & set(live)) < 30:
                continue
            days_by_class[cls].append(compare_day(k, live, day, families if cls == "STOCK" else None))
    return {"label": "RESEARCH: collector TICKS bars vs Kite historical candles (T-3371); nothing changed",
            "from": first.isoformat(), "to": last.isoformat(),
            "classes": {c: summarize(v) for c, v in sorted(days_by_class.items())}}


# -- T-3593: the nightly run and the Backtest page's read --
NIGHT_WINDOW = 10            # sessions in latest.json (UNCALIBRATED: about two weeks, the span T-3371 measured)
OUT = Path("backtest") / "bar_parity"
LABEL = ("RESEARCH: each live stock family's trigger on the collector's live tick bars vs on Kite's candles of the same "
         "minutes (fired live vs fires on Kite bars); a measurement, nothing changed")


def out_dir(root: Path | None = None) -> Path:
    if root is None:
        from backtest.tools.forward_paper_trial import default_root
        root = default_root()
    return Path(root) / OUT


def night_body(session: str, report: dict) -> dict:
    stock = (report.get("classes") or {}).get("STOCK") or {}
    return {"session": session, "instrument_days": stock.get("instrument_days", 0),
            "share_off_first_bar": stock.get("share_off_first_bar"), "share_off_later_bars": stock.get("share_off_later_bars"),
            "families": stock.get("families") or {}}


def window_totals(bodies: list[dict]) -> dict:
    """latest.json from the newest NIGHT_WINDOW session bodies: per family the summed counts and the shares again."""
    bodies = sorted(bodies, key=lambda b: b["session"])[-NIGHT_WINDOW:]
    fams = {}
    for name, title in FAMILY_WORDS.items():
        rows = [b["families"][name] for b in bodies if name in (b.get("families") or {})]
        fams[name] = _shares(title, *(sum(int(r.get(k) or 0) for r in rows) for k in COUNTS))
    return {"label": LABEL, "status": "RESEARCH", "sessions": [b["session"] for b in bodies],
            "instrument_days": sum(int(b.get("instrument_days") or 0) for b in bodies), "families": fams,
            "first_bar_off": {b["session"]: b.get("share_off_first_bar") for b in bodies}}


def _write(path: Path, body: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(body, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def night(session: date, data: Path, store: Path, root: Path | None = None, families: dict | None = None) -> dict:
    """One session's stock figures kept, then latest.json rolled up over the kept sessions."""
    report = run(data, session, session, store=store, families=families or family_triggers(), classes=("STOCK",))
    folder = out_dir(root)
    _write(folder / "sessions" / f"{session.isoformat()}.json", night_body(session.isoformat(), report))
    bodies = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((folder / "sessions").glob("*.json"))]
    latest = window_totals(bodies)
    _write(folder / "latest.json", latest)
    return latest


def view(root: Path | None = None) -> dict:
    """What the Backtest page shows (``live_vs_kite``): latest.json, or UNAVAILABLE with the reason. Read only."""
    path = out_dir(root) / "latest.json"
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": "UNAVAILABLE", "label": LABEL,
                "reason": "the live-vs-Kite bar check has not run yet (nightly job bar_parity)"}
    return {"state": "OK", **body}


def night_main(argv: list[str]) -> int:
    import os
    from backtest.tools.forward_paper_trial import default_root
    parser = argparse.ArgumentParser(description="T-3593 nightly: live vs Kite bars, per live stock family")
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--data", default=None, help="replay data root (default MIA_BACKTEST_DATA_DIR)")
    parser.add_argument("--store", default=None, help="collector store (default MIA_SIGNAL_DATA_DIR, else <data>/market_minds)")
    args = parser.parse_args(argv)
    data = Path(args.data) if args.data else default_root()
    store = Path(args.store or os.getenv("MIA_SIGNAL_DATA_DIR") or data / "market_minds")
    if not (store / "bars_1m").is_dir() or not (data / "minute_history" / "minute").is_dir():
        print(f"no live bars under {store} or no minute history under {data}")
        return 2
    latest = night(args.session, data, store, data)
    print(json.dumps({"sessions": len(latest["sessions"]),
                      "agreement": {k: v["agreement"] for k, v in latest["families"].items()}}))
    return 0


def main(argv: list[str] | None = None) -> int:
    import sys
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["night"]:
        return night_main(argv[1:])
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
