"""T-2645 (mandate W3, part A): what backtest history is really there, per symbol x dataset x interval. Read only.

    python -m backtest.tools.coverage_report --out <dir> [--root <data root>] [--symbols A,B] [--day 2026-11-05]

For every series the replay reads (``backtest.yaml`` data roots; the stores ``data.Cache`` merges: the backtest's own
night Kite cache ``backtest/<interval>/<SYMBOL>/<YYYY>.json.gz`` and the existing replay caches ``data.existing``) and
for the merged series the engine actually replays (``Cache.candles``), one row with:

- first / last bar, bars, sessions held;
- exchange sessions between the first and the last session from the one calendar owner (``shared.session``:
  OPEN days count, UNKNOWN days are counted apart, never guessed), the missing ones as gap ranges, and held sessions
  the calendar calls closed;
- duplicate bars (the same timestamp twice in one store; the merge keeps one), invalid OHLC bars, short intraday
  sessions (fewer bars than the schedule's full session, ``data.full_session_bars``);
- adjustment status (stocks): Kite's API documentation says nothing about corporate-action adjustment
  (https://kite.trade/docs/connect/v3/historical/, retrieved 2026-11-05); Zerodha's forum states historical candles
  are adjusted for splits, bonuses and similar actions and that past values change when a later action is applied
  (https://kite.trade/forum/discussion/16280, retrieved 2026-11-05). So adjustment is CHECKED in the data, never
  assumed: stores disagreeing at the same timestamp (MIXED_ACROSS_STORES), a ``readjusted`` header (T-820), or an
  overnight jump beyond ``JUMP_HEURISTIC`` (SUSPECT_UNADJUSTED_JUMP; a detection heuristic, not a market rule);
- provenance: the file headers' ``source`` plus the store (night Kite fetch, evening Kite jobs); the EQUITY layer's
  15-minute bars are DERIVED (resampled 5-minute plus full 1-minute sessions); NSE bhavcopy inputs are listed with the
  point-in-time catalogues the replay needs (``point_in_time``).

Option contract files (``options_minute``) get one row each (first / last, sessions, duplicates).
Writes ``<out>/<day>-backtest-coverage.json`` and ``.txt``; no Kite call, no file under the data root is changed.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import shared.session
from shared.contracts.session_date import ist_today
from backtest.core.coverage import _option_files, _store
from backtest.core.data import (Cache, _is_index, _read_json, full_session_bars, kind_symbols, liquidity_universe,
                                stored_universe,
                                merge_candles, snapshot_entries, valid_candles)

INTERVALS = ("day", "5minute", "minute")
# An overnight move (session open vs the previous session's last close) beyond this fraction is flagged as a possible
# unadjusted split / bonus. A detection heuristic (UNCALIBRATED), not a market rule: a real gap this large is rare,
# a 1:2 split or 1:1 bonus is a 50 % move.
JUMP_HEURISTIC = 0.25
# T-4180: an index has no corporate action, so a big overnight step in its series is a splice between two fetches (a
# different base or series joined at a fetch boundary, seen at 2016-01 and 2018-11 in old index stores), not a market
# move. A real index gap of this size is rare but possible (a circuit-day open), so a step is LISTED for review, never
# removed or called wrong: UNCALIBRATED detection heuristic, not a market rule.
INDEX_STEP_HEURISTIC = 0.10
CONFLICT_PCT = 1.0      # stores disagree when the same bar's close differs by more than this percent
LISTED = 8              # gap ranges / sessions listed per row (the counts are always complete)
MERGED = "merged"
DERIVED_15 = "derived_15minute"
FOREIGN_FIELDS = ("foreign_sessions", "foreign_bars", "foreign_first", "foreign_last", "foreign_sample")   # T-2811
NO_JUMP, JUMP, MIXED, READJUSTED, NOT_APPLICABLE = ("NO_UNEXPLAINED_JUMP", "SUSPECT_UNADJUSTED_JUMP",
                                                    "MIXED_ACROSS_STORES", "READJUSTED_BY_KITE", "NOT_APPLICABLE_INDEX")


class Calendar:
    """``shared.session`` trading-day answers, memoised per day (True open, False closed, None unknown)."""

    def __init__(self) -> None:
        self.schedule = shared.session.load()
        self.memo: dict[date, bool | None] = {}

    def state(self, day: date) -> bool | None:
        if day not in self.memo:
            self.memo[day] = self.schedule.is_trading_day(day)
        return self.memo[day]


def _runs(days: list[date], calendar: Calendar) -> list[dict]:
    """Missing trading days grouped into ranges: consecutive trading days (closed days in between do not split)."""
    out: list[dict] = []
    for day in days:
        if out:
            last = date.fromisoformat(out[-1]["to"])
            between = last + timedelta(days=1)
            while between < day and calendar.state(between) is not True:
                between += timedelta(days=1)
            if between == day:
                out[-1]["to"], out[-1]["sessions"] = day.isoformat(), out[-1]["sessions"] + 1
                continue
        out.append({"from": day.isoformat(), "to": day.isoformat(), "sessions": 1})
    return out


def series_stats(rows: list[list], interval: str, index: bool, calendar: Calendar, *, jumps: bool = False,
                 jump_limit: float = JUMP_HEURISTIC) -> dict:
    """Coverage of one series of Kite candles ``[ts, open, high, low, close, volume, ...]`` (any order, duplicates
    allowed). Session = the IST date of the timestamp (Kite stamps candles in IST)."""
    if not rows:
        return {"bars": 0}
    stamps = Counter(str(r[0]) for r in rows)
    duplicates = sum(n - 1 for n in stamps.values() if n > 1)
    unique = merge_candles(rows)
    sessions: dict[str, list[list]] = {}
    for row in unique:
        sessions.setdefault(str(row[0])[:10], []).append(row)
    held = sorted(sessions)
    first, last = date.fromisoformat(held[0]), date.fromisoformat(held[-1])
    held_set = set(held)
    expected = unknown = 0
    missing: list[date] = []
    day = first
    while day <= last:
        state = calendar.state(day)
        if state is None:
            unknown += 1
        elif state:
            expected += 1
            if day.isoformat() not in held_set:
                missing.append(day)
        day += timedelta(days=1)
    closed = [d for d in held if calendar.state(date.fromisoformat(d)) is False]
    held_unknown = sum(1 for d in held if calendar.state(date.fromisoformat(d)) is None)
    short: list[dict] = []
    if interval != "day":
        for d in held:
            full = full_session_bars(date.fromisoformat(d), interval, index)
            if full is not None and len(sessions[d]) < full:
                short.append({"session": d, "bars": len(sessions[d]), "full": full})
    gaps = _runs(missing, calendar)
    out = {"first_bar": str(unique[0][0]), "last_bar": str(unique[-1][0]), "bars": len(unique),
           "sessions_held": len(held), "exchange_sessions": expected, "unknown_calendar_days": unknown,
           "held_on_unknown_days": held_unknown,
           "missing_sessions": len(missing), "gap_ranges": len(gaps),
           "largest_gaps": sorted(gaps, key=lambda g: -g["sessions"])[:LISTED],
           "held_on_closed_days": len(closed), "closed_days_sample": closed[:LISTED],
           "duplicate_bars": duplicates, "invalid_bars": len(valid_candles(unique, interval, index)[1]),
           "short_sessions": len(short), "short_sample": short[-LISTED:]}
    if jumps:
        found = []
        for a, b in zip(held, held[1:]):
            prev_close, opened = float(sessions[a][-1][4]), float(sessions[b][0][1])
            if prev_close > 0 and abs(opened / prev_close - 1) > jump_limit:
                found.append({"session": b, "previous_close": prev_close, "open": opened,
                              "ratio": round(opened / prev_close, 4)})
        out["jumps"] = found
    return out


def conflicts(stores: dict[str, list[list]], interval: str, index: bool) -> list[dict]:
    """Pairs of stores whose closes differ by more than CONFLICT_PCT at the same timestamp (count and first case);
    valid bars only (``data.valid_candles``, the one check)."""
    closes = {s: {str(r[0]): float(r[4]) for r in valid_candles(merge_candles(rows), interval, index)[0]}
              for s, rows in stores.items()}
    names = sorted(closes)
    out = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            small, big = sorted((closes[a], closes[b]), key=len)
            bad = sorted(t for t in small if t in big and abs(small[t] / big[t] - 1) * 100 > CONFLICT_PCT)
            if bad:
                out.append({"stores": [a, b], "bars": len(bad), "first": bad[0], "last": bad[-1],
                            "closes": [closes[a][bad[0]], closes[b][bad[0]]]})
    return out


def adjustment(index: bool, stats: dict, mixed: list[dict], readjusted: str | None) -> str:
    if index:
        return NOT_APPLICABLE
    if mixed:
        return MIXED
    if stats.get("jumps"):
        return JUMP
    if readjusted is not None:
        return READJUSTED
    return NO_JUMP


def provenance(store: str, payloads: list[dict], meta: dict | None = None) -> str:
    """``meta``: the backtest cache's coverage record (its yearly partitions carry no header of their own)."""
    sources = sorted({str(p.get("source") or (meta or {}).get("source") or "UNLABELLED") for p in payloads})
    where = "night Kite fetch (backtest cache)" if store == "backtest" else f"evening Kite job cache ({store})"
    return f"{'+'.join(sources)}: {where}"


def symbol_rows(cache: Cache, symbol: str, kinds: list[str], calendar: Calendar) -> list[dict]:
    """Every row of one symbol: per interval each store and the merged series, plus the derived EQUITY 15-minute row."""
    index = _is_index(cache.config, symbol)
    rows: list[dict] = []
    held: dict[str, set[str]] = {}
    full_minute: set[str] = set()
    for kind in kinds:
        payloads = cache.payloads(kind, symbol)
        if not payloads:
            continue
        stores: dict[str, list[list]] = {}
        headers: dict[str, list[dict]] = {}
        for path, payload in payloads:
            store = _store(path, cache.root, cache.own)[0]
            stores.setdefault(store, []).extend(payload.get("candles") or [])
            headers.setdefault(store, []).append(payload)
        for store, candles in sorted(stores.items()):
            rows.append({"symbol": symbol, "interval": kind, "dataset": store,
                         "provenance": provenance(store, headers[store],
                                                  cache.own_meta(kind, symbol) if store == "backtest" else None),
                         **series_stats(candles, kind, index, calendar)})
        merged = cache.candles(kind, symbol, payloads)
        stats = series_stats(merged, kind, index, calendar, jumps=True,
                             jump_limit=INDEX_STEP_HEURISTIC if index else JUMP_HEURISTIC)
        if index:   # T-4180: an index's steps are a splice to review, not an adjustment verdict (adjustment stays N/A)
            stats["index_steps"] = stats.pop("jumps")
        mixed = conflicts(stores, kind, index) if len(stores) > 1 else []
        dropped = cache.refused.get((kind, symbol)) or {}
        readjusted = cache.readjusted_symbols.get((kind, symbol))
        filled = sorted(d.isoformat() for d in cache.filled.get((kind, symbol), {}))
        rows.append({"symbol": symbol, "interval": kind, "dataset": MERGED,
                     "provenance": "what the replay reads: " + " + ".join(sorted(stores))
                                   + (f" + evening fill ({len(filled)} sessions)" if filled else ""),
                     "adjustment": adjustment(index, stats, mixed, readjusted), "store_conflicts": mixed,
                     **({"readjusted_at": readjusted} if readjusted else {}), **stats,
                     # T-2799: bars the read path dropped (invalid; before the instrument's own series starts)
                     "refused_invalid": dropped.get("invalid", 0), "before_listing": dropped.get("before_listing", 0),
                     **({"series_start": dropped["series_start"]} if dropped.get("series_start") else {}),
                     **({"scheme_day": dropped["scheme_day"]} if dropped.get("scheme_day") else {}),   # T-4134
                     # T-2811: intraday sessions refused whole (another instrument's bars; a refetch is needed)
                     **({k: dropped[k] for k in FOREIGN_FIELDS} if dropped.get("foreign_sessions") else {})})
        days = {str(r[0])[:10] for r in merged}
        held[kind] = days
        if kind == "minute":
            per: Counter = Counter(str(r[0])[:10] for r in merged)
            full_minute = {d for d, n in per.items()
                           if (f := full_session_bars(date.fromisoformat(d), "5minute", index)) and n >= f * 5}
    if not index and "5minute" in held:
        sessions = sorted(held["5minute"] | full_minute)
        if sessions:
            extra = len(set(sessions) - held["5minute"])
            rows.append({"symbol": symbol, "interval": "15minute", "dataset": DERIVED_15,
                         "provenance": "DERIVED: merged 5-minute bars resampled to 15 minutes, plus full 1-minute "
                                       f"sessions resampled ({extra} sessions); the EQUITY layer's bars",
                         "first_session": sessions[0], "last_session": sessions[-1], "sessions_held": len(sessions)})
    return rows


def option_rows(cache: Cache, calendar: Calendar) -> list[dict]:
    rows = []
    for store, paths in sorted(_option_files(cache).items()):
        for path in paths:
            try:
                payload = _read_json(path)
            except (OSError, ValueError, EOFError):
                rows.append({"symbol": path.stem, "interval": "options_minute", "dataset": store, "bars": 0,
                             "error": "unreadable"})
                continue
            stats = series_stats(payload.get("candles") or [], "day", False, calendar)   # option minutes are sparse
            stats.pop("short_sessions", None), stats.pop("short_sample", None)
            rows.append({"symbol": str(payload.get("symbol") or path.stem), "interval": "options_minute",
                         "dataset": store, "underlying": payload.get("underlying"), "expiry": payload.get("expiry"),
                         "provenance": provenance(store, [payload]), **stats})
    return rows


def point_in_time(root: Path, config: dict) -> dict:
    """The point-in-time inputs the replay needs before it may use a session (NOT_EVALUATED otherwise)."""
    catalogue = root / "catalogue"
    def first(name: str) -> str | None:
        entries = snapshot_entries(catalogue, name)
        return min(e[0] for e in entries).isoformat() if entries else None
    pit = ((config.get("engine") or {}).get("equity") or {}).get("point_in_time_universe") or {}
    bhav = root / str(pit.get("bhavcopy_dir") or "cm_bhavcopy")
    liquid = liquidity_universe(root, config)
    survivors = stored_universe(root, config)
    from backtest.core import fo_eligibility
    elig = fo_eligibility.universe(root, config)
    return {"nfo_catalogue_first_snapshot": first("nfo_options"),
            # T-4128: the equity universe of each session from the NSE F&O bhavcopy (stock futures that day)
            "fo_eod_eligibility": (None if elig is None else
                                   {"file": str(elig.path), "first": str(elig.first), "last": str(elig.until),
                                    "stocks": len(elig.runs), "selected": fo_eligibility.selected(config),
                                    "basis": fo_eligibility.FO_EOD_FUTURES}),
            "total_market_first_snapshot": first(Path(str((config.get("fetch") or {}).get(
                "total_market_catalogue") or "catalogue/nifty_total_market.json")).stem),
            "cm_bhavcopy_files": len(list(bhav.glob("*"))) if bhav.is_dir() else 0,
            "cm_liquidity_universe": (None if liquid is None else
                                      {"file": str(liquid.path), "first": liquid.days[0].isoformat() if liquid.days else None,
                                       "last": liquid.days[-1].isoformat() if liquid.days else None}),
            "stored_daily_universe": (None if survivors is None else
                                      {"file": str(survivors.path), "first": str(survivors.first), "last": str(survivors.until),
                                       "basis": "STORED_DAILY_SURVIVORS"}),
            "note": "NSE bhavcopy (provenance NSE) is the only full point-in-time source for sessions before the first "
                    "snapshot. T-2756: from 1 Oct 2025 a monthly NSE F&O list (MODELLED, FO_LIST_MONTHLY) and a universe "
                    "from stored daily bars (EQUITY, STORED_DAILY_SURVIVORS: survivors only, never certifies); other "
                    "sessions are NOT_EVALUATED"}


def build(root: Path, config: dict, symbols: list[str] | None = None, *, options: bool = True,
          progress=None) -> dict:
    cache = Cache(Path(root), config)
    calendar = Calendar()
    underlyings = cache.underlyings()
    per_kind = {k: [s for s, _ in kind_symbols(Path(root), config, k, underlyings, symbols)] for k in INTERVALS}
    names = sorted({s for v in per_kind.values() for s in v})
    rows: list[dict] = []
    for n, symbol in enumerate(names, 1):
        rows += symbol_rows(cache, symbol, [k for k in INTERVALS if symbol in set(per_kind[k])], calendar)
        if progress is not None and n % 50 == 0:
            progress(f"{n}/{len(names)} symbols")
    if options and not symbols:
        rows += option_rows(cache, calendar)
    return {"generated_at": datetime.now(timezone.utc).isoformat(), "data_root": str(root),
            "rules": {"calendar": "shared.session (config/market_calendar.json, config/session_schedule.yaml)",
                      "jump_heuristic": JUMP_HEURISTIC, "index_step_heuristic": INDEX_STEP_HEURISTIC, "conflict_pct": CONFLICT_PCT,
                      "adjustment_sources": ["https://kite.trade/docs/connect/v3/historical/ (silent on adjustment, "
                                             "retrieved 2026-11-05)",
                                             "https://kite.trade/forum/discussion/16280 (Zerodha forum: candles "
                                             "adjusted for corporate actions, retrieved 2026-11-05)"]},
            "point_in_time": point_in_time(Path(root), config), "summary": summarise(rows), "rows": rows}


def summarise(rows: list[dict]) -> dict:
    """Per interval over the merged series (and option files per store): how much is really there."""
    out: dict[str, dict] = {}
    for row in rows:
        if row.get("dataset") not in (MERGED, DERIVED_15) and row["interval"] != "options_minute":
            continue
        key = f"{row['interval']}|{row['dataset']}"
        s = out.setdefault(key, {"series": 0, "first": None, "last": None, "missing_sessions": 0,
                                 "series_with_gaps": 0, "duplicate_bars": 0, "invalid_bars": 0,
                                 "short_sessions": 0, "refused_invalid": 0, "before_listing": 0, "index_steps": 0,
                                 "adjustment": Counter(), "median_sessions": []})
        s["series"] += 1
        first = row.get("first_bar", row.get("first_session"))
        last = row.get("last_bar", row.get("last_session"))
        if first:
            s["first"] = min(s["first"] or first, first)[:10]
        if last:
            s["last"] = max(s["last"] or last, last)[:10]
        s["missing_sessions"] += row.get("missing_sessions", 0)
        s["series_with_gaps"] += 1 if row.get("missing_sessions") else 0
        s["duplicate_bars"] += row.get("duplicate_bars", 0)
        s["invalid_bars"] += row.get("invalid_bars", 0)
        s["short_sessions"] += row.get("short_sessions", 0)
        s["refused_invalid"] += row.get("refused_invalid", 0)
        s["before_listing"] += row.get("before_listing", 0)
        s["index_steps"] += len(row.get("index_steps") or [])
        if row.get("adjustment"):
            s["adjustment"][row["adjustment"]] += 1
        s["median_sessions"].append(row.get("sessions_held", 0))
    for s in out.values():
        held = sorted(s.pop("median_sessions"))
        s["median_sessions_held"] = held[len(held) // 2] if held else 0
        s["adjustment"] = dict(s["adjustment"])
    return out


def text(report: dict) -> str:
    lines = [f"Backtest coverage report (T-2645), generated {report['generated_at']}",
             f"data root: {report['data_root']}", "",
             "Point-in-time inputs:"]
    lines += [f"  {k}: {v}" for k, v in report["point_in_time"].items()]
    lines += ["", "Summary (merged series = what the replay reads):",
              f"  {'interval|dataset':28} {'series':>6} {'first':>10} {'last':>10} {'med.sess':>8} {'gappy':>6} "
              f"{'missing':>8} {'dup':>6} {'invalid':>7} {'short':>7} {'dropped':>7} {'pre-list':>8}  adjustment"]
    for key, s in sorted(report["summary"].items()):
        lines.append(f"  {key:28} {s['series']:>6} {s['first'] or '-':>10} {s['last'] or '-':>10} "
                     f"{s['median_sessions_held']:>8} {s['series_with_gaps']:>6} {s['missing_sessions']:>8} "
                     f"{s['duplicate_bars']:>6} {s['invalid_bars']:>7} {s['short_sessions']:>7} "
                     f"{s['refused_invalid']:>7} {s['before_listing']:>8}  {s['adjustment']}")
    lines += ["", "Per series (symbol interval dataset: first..last, sessions held / exchange sessions, missing in gap "
              "ranges, duplicates, invalid, short sessions, adjustment, provenance):"]
    for row in report["rows"]:
        if row["interval"] == "options_minute":
            continue
        if row.get("dataset") == DERIVED_15:
            lines.append(f"  {row['symbol']} 15minute {DERIVED_15}: {row['first_session']}..{row['last_session']}, "
                         f"{row['sessions_held']} sessions; {row['provenance']}")
            continue
        if not row.get("bars"):
            lines.append(f"  {row['symbol']} {row['interval']} {row['dataset']}: no bars")
            continue
        gaps = "; ".join(f"{g['from']}..{g['to']} ({g['sessions']})" for g in row["largest_gaps"][:3])
        extra = ""
        if row.get("dataset") == MERGED:
            extra = f", adjustment {row['adjustment']}"
            if row.get("jumps"):
                extra += " [" + "; ".join(f"{j['session']} x{j['ratio']}" for j in row["jumps"][:3]) + "]"
            if row.get("index_steps"):
                extra += (f", {len(row['index_steps'])} overnight steps over {INDEX_STEP_HEURISTIC:.0%} to review ["
                          + "; ".join(f"{j['session']} x{j['ratio']}" for j in row["index_steps"][:3]) + "]")
            if row.get("refused_invalid") or row.get("before_listing"):
                extra += (f", dropped on read: {row.get('refused_invalid', 0)} invalid, {row.get('before_listing', 0)} "
                          f"before the series start {row.get('series_start') or '-'}")
                if row.get("scheme_day"):
                    extra += " (a recorded scheme-of-arrangement ex-date, config/stock_scheme_days.json)"
            if row.get("foreign_sessions"):
                extra += (f", refused as another instrument's bars: {row['foreign_sessions']} sessions "
                          f"({row['foreign_bars']} bars) {row['foreign_first']}..{row['foreign_last']}, "
                          f"e.g. {row['foreign_sample']}")
            if row.get("store_conflicts"):
                extra += " [" + "; ".join(f"{'/'.join(c['stores'])} {c['bars']} bars from {c['first'][:10]}"
                                          for c in row["store_conflicts"]) + "]"
        lines.append(f"  {row['symbol']} {row['interval']} {row['dataset']}: {row['first_bar'][:10]}..{row['last_bar'][:10]}, "
                     f"{row['sessions_held']}/{row['exchange_sessions']} sessions"
                     f"{' +' + str(row['unknown_calendar_days']) + ' unknown-calendar days' if row['unknown_calendar_days'] else ''}"
                     f", missing {row['missing_sessions']} in {row['gap_ranges']} ranges{' (' + gaps + ')' if gaps else ''}"
                     f", on closed days {row['held_on_closed_days']}"
                     f", dup {row['duplicate_bars']}, invalid {row['invalid_bars']}, short {row['short_sessions']}"
                     f"{extra}; {row['provenance']}")
    options = [r for r in report["rows"] if r["interval"] == "options_minute"]
    if options:
        by: dict[str, list[dict]] = {}
        for r in options:
            by.setdefault(f"{r['dataset']}|{r.get('underlying')}", []).append(r)
        lines += ["", "Option contract files (store|underlying: files, first..last session, median sessions held):"]
        for key, group in sorted(by.items()):
            firsts = [r["first_bar"][:10] for r in group if r.get("bars")]
            lasts = [r["last_bar"][:10] for r in group if r.get("bars")]
            held = sorted(r.get("sessions_held", 0) for r in group)
            lines.append(f"  {key}: {len(group)} files, {min(firsts, default='-')}..{max(lasts, default='-')}, "
                         f"median {held[len(held) // 2]} sessions, dup {sum(r.get('duplicate_bars', 0) for r in group)}")
    return "\n".join(lines) + "\n"


def write(report: dict, out_dir: Path, day: str) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    base = out_dir / f"{day}-backtest-coverage"
    js, txt = base.with_suffix(".json"), base.with_suffix(".txt")
    js.write_text(json.dumps(report, indent=1), encoding="utf-8")
    txt.write_text(text(report), encoding="utf-8")
    return js, txt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="T-2645: backtest coverage per symbol x dataset x interval")
    parser.add_argument("--out", required=True, help="folder for <day>-backtest-coverage.json / .txt")
    parser.add_argument("--root", help="data root (default: backtest.yaml data.roots / MIA_BACKTEST_DATA_DIR)")
    parser.add_argument("--symbols", help="comma-separated NSE symbols (default: every series the fetch covers)")
    parser.add_argument("--day", default=ist_today().isoformat(), help="file name date (default: today, IST)")
    parser.add_argument("--no-options", action="store_true")
    args = parser.parse_args(argv)
    from backtest.core import data_root, load_config
    config = load_config()
    root = Path(args.root) if args.root else data_root(config)
    if root is None or not Path(root).is_dir():
        print("no replay data root found (--root, MIA_BACKTEST_DATA_DIR or backtest.yaml data.roots)", file=sys.stderr)
        return 2
    symbols = [s.strip() for s in args.symbols.split(",")] if args.symbols else None
    report = build(Path(root), config, symbols, options=not args.no_options,
                   progress=lambda m: print(m, file=sys.stderr, flush=True))
    js, txt = write(report, Path(args.out), args.day)
    print(f"written {txt} and {js}: {len(report['rows'])} rows", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
