"""T-2204: do option-contract candles built from the recorded stream match Kite history? (report only)

    python -m backtest.tools.option_bar_shadow --session 2026-10-29 [--out /tmp/option_bar_shadow]

The proof for the default-off switch ``ideas.option_bars_source`` (ideas.bar_source, T-1552 stage 3), from
data already on disk; it makes NO Kite call, writes nothing but its report and changes no setting.

* **Stream side:** each option contract the fast pass leased into the signal engine (tier C/D: the contracts of open
  positions and active / waiting option ideas) has a recorded tick tape ``<data>/market_minds/ticks/symbol=<name>/
  date=<session>``. Its 1m bars are rebuilt by the engine's own lease code (backtest.sandbox.ports.tape_minutes:
  collector.leases.ContractRuntime, the minute of the first tick dropped as partial) and its 5m bars by the one
  resampler (ideas.bar_source.resample, 09:15-anchored, a bucket only when it ended).
* **Kite side:** the bars market-data held for the same tokens and day in ``history_days.sqlite3`` (the Kite
  ``minute`` / ``5minute`` reads the ideas made that day, market_data.history_days.read_day_pieces, read-only). A
  piece covers bar opens [lo, hi]; only that range is Kite's answer.
* **Compared:** per contract and interval, the overlap of the two (per lease of the day: from its stream start, minus
  the minute of its last tick, inside the piece's range; T-2265: Kite minutes between two leases are counted as
  ``outside_lease``, never as missing: live had no lease there and served Kite history), bar by bar on open time: identical bars, OHLC mismatches (count, largest absolute
  and % difference, how many within the configured number of ticks), volume mismatches, bars missing on either side,
  the worst contracts. The bar comparison is bar_source.price_diff (one definition with the decisions measurement).
* **T-2275 minute-boundary diagnostic (1m, a count only, no rule change):** of the OHLC mismatches, how many have a
  tick whose exchange stamp is at second :59 of that minute or of the minute before (the ticks a "move :59 to the next
  minute" rule would shift into or out of the bar, T-2265), and of those how many such ticks carry a Kite
  ``last_trade_time`` in the minute BEFORE their exchange stamp's (``ltt_previous_minute``), only some other minute
  (``ltt_other_minute``: the same one, or a trade older than the minute before), or none (``ltt_unknown``: tapes
  written before T-2275, or a packet without it).
* **Verdict:** per interval MATCH / DIFFERENT / NO_DATA against ``option_bar_shadow`` in config/ideas.yaml (T-2527),
  UNCALIBRATED; the owner decides the switch.

Report ``<out>/option_bar_shadow-<session>.json``; exit 0 when written, 2 when an input is missing (status
UNAVAILABLE says which). Decision support only: nothing here places, modifies or cancels an order.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

import backtest
from market_data.history_days import bar_open, naive_ist, read_day_pieces
from ideas.bar_source import price_diff, resample, shadow_verdict
from ideas.candles import UTC, Candle
from backtest.sandbox.ports import TICKS, tape_minutes
from shared.data_dirs import BACKTEST_DATA_DIR, MARKET_DATA_CACHE_DIR   # T-2519: the one list of the data folders

SCHEMA = "option_bar_shadow/1"
LABEL = "REPORT ONLY: recorded stream candles vs Kite history held by market-data (no Kite call, nothing changed)"
CORE = Path(backtest.__file__).resolve().parents[1]   # also when the module is piped in (python - ...)
SETTINGS = CORE / "config" / "ideas.yaml"   # T-2527: the one threshold block (ideas status too)
KITE_INTERVAL = {"1m": "minute", "5m": "5minute"}
STEP = {"1m": timedelta(minutes=1), "5m": timedelta(minutes=5)}
EXAMPLES = 3
EPS = 1e-9


def settings(path: Path = SETTINGS) -> dict:
    return dict(yaml.safe_load(Path(path).read_text(encoding="utf-8"))["option_bar_shadow"])


def taped_names(data_dir: Path, session: date) -> list[str]:
    base = Path(data_dir) / TICKS
    day = f"date={session.isoformat()}"
    return sorted(f.name.removeprefix("symbol=") for f in base.glob("symbol=*") if (f / day).is_dir()) \
        if base.is_dir() else []


def nfo_list(cache_dir: Path, session: date) -> tuple[dict[str, tuple[str, float | None]], str | None]:
    """token -> (tradingsymbol, Kite tick_size) of the NFO options in the newest instrument list on or before
    ``session`` (market-data's dumps), and that list's file name; ({}, None) when there is none."""
    import csv
    import gzip
    import io
    found = []
    for path in Path(cache_dir).glob("instruments-NFO-*.csv*"):
        day = path.name.removeprefix("instruments-NFO-").split(".")[0]
        if day <= session.isoformat():
            found.append((day, path.suffix != ".gz", path))
    if not found:
        return {}, None
    path = max(found)[2]
    out = {}
    for row in csv.DictReader(io.StringIO(gzip.decompress(path.read_bytes()).decode("utf-8")
                                          if path.suffix == ".gz" else path.read_text(encoding="utf-8"))):
        if row.get("instrument_type") in ("CE", "PE") and row.get("instrument_token"):
            try:
                tick = float(row.get("tick_size") or 0) or None
            except ValueError:
                tick = None
            out[str(row["instrument_token"])] = (row.get("tradingsymbol") or "", tick)
    return out, path.name


def held(db: Path, session: date, interval: str) -> dict[str, dict]:
    """token -> {"lo", "hi", "bars": {open (naive IST): Candle}} of market-data's held Kite pieces (an oi=0 piece
    first; an oi=1 read carries the same OHLCV)."""
    out: dict[str, dict] = {}
    for token, oi, piece in sorted(read_day_pieces(db, session, KITE_INTERVAL[interval]), key=lambda r: r[1]):
        if token in out:
            continue
        bars = {}
        for opened, row in zip(piece.opens, piece.candles):
            at = opened
            bars[at] = Candle(at, at + STEP[interval], float(row[1]), float(row[2]), float(row[3]), float(row[4]),
                              int(float(row[5] or 0)), True, interval)
        out[token] = {"lo": piece.lo, "hi": piece.hi, "bars": bars}
    return out


def stream_bars(tape: dict, interval: str) -> tuple[dict, list[tuple[datetime, datetime]]]:
    """({open (naive IST): Candle}, [(first open, last open)] per lease) the stream proves for ``interval``: per lease
    (T-2265: a contract can be leased more than once a day), the bars opening at or after its ``stream_from`` that
    ended by the minute of its last tick (that minute may be cut by the lease end). A bucket never spans two leases."""
    kept, windows = {}, []
    for lease in tape["leases"]:
        last_minute = lease["last_tick"].replace(second=0, microsecond=0)
        mine = [c for c in tape["bars"] if lease["stream_from"] <= c.open_time and c.close_time <= last_minute]
        bars = mine if interval == "1m" else resample(mine, interval, last_minute)
        kept.update({naive_ist(c.open_time): c for c in bars if c.open_time >= lease["stream_from"]})
        first, last = naive_ist(lease["stream_from"]), naive_ist(last_minute) - STEP[interval]
        if first <= last:
            windows.append((first, last))
    return kept, windows


BOUNDARY_KEYS = ("mismatches", "with_59_stamp", "ltt_previous_minute", "ltt_other_minute", "ltt_unknown")
BOUNDARY_LABEL = "DIAGNOSTIC (T-2275): a count only; bars are built and compared exactly as without it"


def boundary_stamps(tape: dict) -> dict[datetime, list]:
    """{exchange-stamp minute (naive IST): [last_trade_time (naive IST) | None]} of the tape's ticks stamped at
    second :59 (T-2265 / T-2275). Ticks without an exchange stamp are bucketed by receive time live and left out."""
    out: dict[datetime, list] = {}
    for t in tape.get("tape") or ():
        if t.ts_exchange is not None and t.ts_exchange.second == 59:
            at = naive_ist(t.ts_exchange)
            out.setdefault(at.replace(second=0, microsecond=0), []).append(
                naive_ist(t.last_trade_time) if t.last_trade_time is not None else None)
    return out


def boundary_class(at: datetime, stamps: dict[datetime, list]) -> str | None:
    """How a mismatched 1m bar opening ``at`` relates to the :59 boundary: None (no :59 tick in it or the minute
    before), else "ltt_previous_minute" when one of those ticks' last trade lies in the minute before its exchange
    stamp's, "ltt_other_minute" when some carry one but none there, "ltt_unknown" when none carries one."""
    found = [(minute, ltt) for minute in (at - STEP["1m"], at) for ltt in stamps.get(minute, ())]
    if not found:
        return None
    if any(ltt is not None and minute - STEP["1m"] <= ltt < minute for minute, ltt in found):
        return "ltt_previous_minute"
    return "ltt_other_minute" if any(ltt is not None for _, ltt in found) else "ltt_unknown"


def compare_contract(stream: dict, windows: list[tuple[datetime, datetime]], kite: dict, tick: float,
                     cfg: dict, stamps: dict | None = None) -> dict | None:
    """One contract: the stream's and Kite's bars on the overlap of Kite's piece with the stream's lease windows (a
    minute between two leases is no stream minute: live served Kite history there, T-2265). None when they do not
    overlap."""
    spans = [(max(a, kite["lo"]), min(b, kite["hi"])) for a, b in windows]
    spans = [(a, b) for a, b in spans if a <= b]
    if not spans:
        return None
    lo, hi = spans[0][0], spans[-1][1]

    def inside(t: datetime) -> bool:
        return any(a <= t <= b for a, b in spans)
    mine = {t: c for t, c in stream.items() if inside(t)}
    theirs = {t: c for t, c in kite["bars"].items() if inside(t)}
    row = {"overlap_from": lo.isoformat(), "overlap_to": hi.isoformat(), "leases": len(spans),
           "outside_lease": sum(1 for t in kite["bars"] if lo <= t <= hi and not inside(t)), "bars_compared": 0,
           "identical": 0,
           "ohlc_mismatch": 0, "within_tolerance": 0, "volume_mismatch": 0, "missing_in_stream": 0,
           "missing_in_kite": 0, "max_abs": 0.0, "max_pct": 0.0, "max_volume_abs": 0, "max_volume_pct": 0.0,
           "largest": []}
    if stamps is not None:
        row["minute_boundary"] = dict.fromkeys(BOUNDARY_KEYS, 0)
    tolerance = cfg["within_ticks"] * tick + EPS
    for at in sorted(set(mine) | set(theirs)):
        k, s = theirs.get(at), mine.get(at)
        if k is None:
            row["missing_in_kite"] += 1
            continue
        if s is None:
            row["missing_in_stream"] += 1
            continue
        row["bars_compared"] += 1
        diff = round(price_diff(k, s), 4)
        pct = max(abs(a - b) / a * 100 for a, b in ((k.open, s.open), (k.high, s.high), (k.low, s.low),
                                                     (k.close, s.close)) if a > 0) if k.low > 0 else 0.0
        volume = abs(int(k.volume) - int(s.volume))
        row["within_tolerance"] += diff <= tolerance
        if diff > EPS:
            row["ohlc_mismatch"] += 1
            row["max_abs"] = max(row["max_abs"], diff)
            row["max_pct"] = max(row["max_pct"], round(pct, 3))
            row["largest"].append({"at": at.isoformat(), "kite": [k.open, k.high, k.low, k.close, k.volume],
                                   "stream": [s.open, s.high, s.low, s.close, s.volume], "max_abs": diff})
            if stamps is not None:
                mb = row["minute_boundary"]
                mb["mismatches"] += 1
                if (kind := boundary_class(at, stamps)) is not None:
                    mb["with_59_stamp"] += 1
                    mb[kind] += 1
        if volume:
            row["volume_mismatch"] += 1
            row["max_volume_abs"] = max(row["max_volume_abs"], volume)
            if k.volume > 0:
                row["max_volume_pct"] = max(row["max_volume_pct"], round(volume / k.volume * 100, 2))
        if diff <= EPS and not volume:
            row["identical"] += 1
    row["largest"] = sorted(row["largest"], key=lambda r: -r["max_abs"])[:EXAMPLES]
    return row


def verdict(totals: dict, cfg: dict) -> str:
    overlap = totals["bars_compared"] + totals["missing_in_stream"] + totals["missing_in_kite"]
    if not totals["bars_compared"]:
        return "NO_DATA"
    within = totals["within_tolerance"] / totals["bars_compared"] * 100
    missing = (totals["missing_in_stream"] + totals["missing_in_kite"]) / overlap * 100
    return shadow_verdict(within, missing, cfg)   # T-2527: the one rule (the live status uses it too)


def summarise(rows: dict[str, dict], cfg: dict) -> dict:
    keys = ("bars_compared", "identical", "ohlc_mismatch", "within_tolerance", "volume_mismatch", "missing_in_stream",
            "missing_in_kite")
    totals = {k: sum(r[k] for r in rows.values()) for k in keys}
    totals["outside_lease"] = sum(r.get("outside_lease", 0) for r in rows.values())   # not compared (T-2265)
    totals["re_leased_contracts"] = sum(1 for r in rows.values() if r.get("leases", 1) > 1)
    if any("minute_boundary" in r for r in rows.values()):
        totals["minute_boundary"] = {"label": BOUNDARY_LABEL, **{k: sum(r.get("minute_boundary", {}).get(k, 0)
                                                                        for r in rows.values()) for k in BOUNDARY_KEYS}}
    overlap = totals["bars_compared"] + totals["missing_in_stream"] + totals["missing_in_kite"]
    totals.update(
        windows=len(rows), windows_identical=sum(1 for r in rows.values() if r["identical"] == r["bars_compared"]
                                                 and not r["missing_in_stream"] and not r["missing_in_kite"]),
        max_abs=max((r["max_abs"] for r in rows.values()), default=0.0),
        max_pct=max((r["max_pct"] for r in rows.values()), default=0.0),
        max_volume_abs=max((r["max_volume_abs"] for r in rows.values()), default=0),
        max_volume_pct=max((r["max_volume_pct"] for r in rows.values()), default=0.0),
        within_share_pct=round(totals["within_tolerance"] / totals["bars_compared"] * 100, 3)
        if totals["bars_compared"] else None,
        missing_share_pct=round((totals["missing_in_stream"] + totals["missing_in_kite"]) / overlap * 100, 3)
        if overlap else None)
    worst = sorted(rows.items(), key=lambda kv: (-(kv[1]["bars_compared"] - kv[1]["within_tolerance"]
                                                   + kv[1]["missing_in_stream"] + kv[1]["missing_in_kite"]),
                                                  -kv[1]["max_abs"], kv[0]))
    totals["worst_contracts"] = [{"contract": name, **{k: r[k] for k in keys + ("max_abs", "max_pct")},
                                  "largest": r["largest"]} for name, r in worst[:int(cfg["worst_contracts"])]
                                 if r["ohlc_mismatch"] or r["missing_in_stream"] or r["missing_in_kite"]
                                 or r["volume_mismatch"]]
    totals["verdict"] = verdict(totals, cfg)
    return totals


def shadow(session: date, data_dir: Path, cache_dir: Path, cfg: dict) -> dict:
    """The report body. Pure apart from reading the two inputs."""
    db = Path(cache_dir) / "history_days.sqlite3"
    report: dict = {"schema": SCHEMA, "label": LABEL, "session": session.isoformat(),
                    "inputs": {"ticks": str(Path(data_dir) / TICKS), "kite_history": str(db)},
                    "threshold": {**cfg, "status": cfg.get("status", "UNCALIBRATED")}}
    missing = [p for p in (db, Path(data_dir) / TICKS) if not p.exists()]
    if missing:
        return {**report, "status": "UNAVAILABLE", "reason": f"input missing: {', '.join(map(str, missing))}",
                "verdict": "NO_DATA"}
    names = taped_names(data_dir, session)
    nfo, nfo_file = nfo_list(cache_dir, session)
    kite = {iv: held(db, session, iv) for iv in KITE_INTERVAL}
    contracts: dict = {"taped": len(names), "instrument_list": nfo_file, "not_an_option": [], "no_kite_bars": [],
                       "no_overlap": {iv: [] for iv in KITE_INTERVAL}}
    rows: dict[str, dict] = {iv: {} for iv in KITE_INTERVAL}
    taped_tokens = set()
    for name in names:
        tape = tape_minutes(data_dir, session, name)
        if tape is None:
            continue
        token = str(tape["token"])
        taped_tokens.add(token)
        if (token not in nfo) if nfo else not name.endswith(("CE", "PE")):
            contracts["not_an_option"].append(name)     # an engine universe symbol (index / stock), not a lease
            continue
        tick = (nfo.get(token) or ("", None))[1]
        stamps = boundary_stamps(tape)
        if not any(token in kite[iv] for iv in KITE_INTERVAL):
            contracts["no_kite_bars"].append(name)
            continue
        for iv in KITE_INTERVAL:
            if token not in kite[iv]:
                continue
            bars, windows = stream_bars(tape, iv)
            row = compare_contract(bars, windows, kite[iv][token], tick or cfg["tick_fallback"], cfg,
                                   stamps if iv == "1m" else None)
            if row is None:
                contracts["no_overlap"][iv].append(name)
                continue
            rows[iv][name] = {"token": int(token), "tick": tick or cfg["tick_fallback"],
                              "tick_source": "kite tick_size" if tick else "fallback (UNCALIBRATED)",
                              "stream_from": tape["stream_from"].isoformat(), "ticks": tape["ticks"], **row}
    held_options = {t for iv in KITE_INTERVAL for t in kite[iv] if t in nfo}
    contracts["kite_option_tokens_held"] = len(held_options) if nfo else None
    contracts["kite_option_tokens_without_tape"] = len(held_options - taped_tokens) if nfo else None
    intervals = {iv: {"totals": summarise(rows[iv], cfg), "contracts": rows[iv]} for iv in KITE_INTERVAL}
    verdicts = {iv: body["totals"]["verdict"] for iv, body in intervals.items()}
    overall = ("NO_DATA" if all(v == "NO_DATA" for v in verdicts.values()) else
               "MATCH" if all(v in ("MATCH", "NO_DATA") for v in verdicts.values()) else "DIFFERENT")
    return {**report, "status": "OK" if overall != "NO_DATA" else "UNAVAILABLE",
            **({"reason": "no taped option contract has Kite bars held by market-data for this day"}
               if overall == "NO_DATA" else {}),
            "contracts": contracts, "intervals": intervals, "verdict": overall}


def verdict_line(report: dict) -> str:
    cfg = report["threshold"]
    parts = []
    for iv, body in (report.get("intervals") or {}).items():
        t = body["totals"]
        parts.append(f"{iv} {t['verdict']}: {t['bars_compared']} bars in {t['windows']} windows, "
                     f"{t['within_share_pct']}% within {cfg['within_ticks']} tick, identical {t['identical']}, "
                     f"OHLC diff {t['ohlc_mismatch']} (max {t['max_abs']} / {t['max_pct']}%), "
                     f"volume diff {t['volume_mismatch']}, missing stream {t['missing_in_stream']} / "
                     f"kite {t['missing_in_kite']}")
    rule = (f"threshold {cfg['status']}: >= {cfg['min_within_share_pct']}% of bars within {cfg['within_ticks']} tick, "
            f"<= {cfg['max_missing_share_pct']}% missing")
    mb = ((report.get("intervals") or {}).get("1m") or {}).get("totals", {}).get("minute_boundary")
    if mb:
        parts.append(f"1m :59 boundary (diagnostic): {mb['with_59_stamp']} of {mb['mismatches']} OHLC diffs have a :59 "
                     f"stamp, {mb['ltt_previous_minute']} with last_trade_time in the previous minute, "
                     f"{mb['ltt_unknown']} without last_trade_time")
    return f"VERDICT {report['verdict']} ({rule}) " + ("; ".join(parts) if parts else report.get("reason", ""))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--session", type=date.fromisoformat, required=True)
    ap.add_argument("--data-dir", default=os.getenv("MIA_BACKTEST_DATA_DIR") or str(BACKTEST_DATA_DIR))
    ap.add_argument("--cache-dir", default=os.getenv("INSIGHT_DATA_CACHE") or str(MARKET_DATA_CACHE_DIR))
    ap.add_argument("--out", default="/tmp/option_bar_shadow")
    args = ap.parse_args(argv)
    report = shadow(args.session, Path(args.data_dir), Path(args.cache_dir), settings())
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"option_bar_shadow-{args.session.isoformat()}.json"
    path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(verdict_line(report))
    print(f"report: {path}")
    return 2 if report["status"] == "UNAVAILABLE" and "input missing" in report.get("reason", "") else 0


if __name__ == "__main__":
    sys.exit(main())
