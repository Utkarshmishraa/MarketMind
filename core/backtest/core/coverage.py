"""T-1738 (audit 24 Oct, docs/designs/backtest-data-freshness.md P1): which session each data layer the backtest
read actually holds, per source.

Before this, the Backtest page said "current (through Fri 23 Oct)" from the time the run FINISHED, while the index
5-minute bars and the option strike ladder stopped at Thu 22 Oct and the index 1-minute bars of 23 Oct were short.
``build`` reads the same files ``data.Cache.candles`` merges (the existing replay caches and the backtest's own Kite
cache) and records, per layer:

- ``newest_session``: the newest session any series of the layer holds; ``as_of_session``: the session the layer holds
  as a whole (index and VIX layers: every series, the oldest newest-session; stock layers: the lower median series);
- ``behind``: the series whose newest session is older than the layer's newest (count and names);
- ``partial``: series whose newest session has fewer bars than their own previous session (23 Oct: NIFTY 1-minute
  360 bars, 09:15-15:14, after 375 on 22 Oct: the evening cache keeps index minutes only to 15:14);
- ``sources``: per store (``backtest`` = the night Kite fetch, ``universe`` / ``minute_history`` = the evening Kite
  jobs) the newest session and how many series it gave;
- T-2124 (System > Data collection): ``recent_sessions`` (how many series hold each of the layer's newest 21 sessions,
  so a session missing within the last 20 trading sessions is found) and ``first_session`` (the oldest session any
  file of the layer holds, from the head of each file).

Layers: index daily / 5-minute / 1-minute (fetch.index_symbols), INDIA VIX daily (fetch.vix_symbol), stock daily /
5-minute / 15-minute (the EQUITY layer's bars, built from 5-minute plus resampled 1-minute: engine.equity_bars), and
option prices (the backtest's strike ladder; the evening idea contracts are a second source).

Only the newest sessions are read (the tail of a plain JSON file, the newest yearly partition); no candle is changed,
nothing is fetched, no Kite call. The record is written next to the statistics when a gate run completes
(``cli run --gate``, ``source: gate_run``) and read by ideas/backtest_freshness.py. It changes no cell or verdict
(gate_store.NOT_RESULT_INPUTS).

T-2148 (28 Oct: System > Data collection said "Unknown gaps" for all 8 Kite-history layers after the chain): the gate
run was the only writer, so the record was as old as the newest gate run (28 Oct 17:03 IST, written by the code from
before T-2124 added ``recent_sessions`` / ``first_session``) and a deferred or failed night run left the card with no
gaps at all. The after-close chain now runs ``python -m backtest.core.coverage`` (job ``data_coverage``) right
after the last data job, so the card shows the day's real gaps; that record is ``source: data_jobs`` and the Backtest
page never takes it as a gate run's own data dates (backtest_freshness.coverage_for).
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from backtest.core import file_name
from backtest.core.data import (INTERVAL_MINUTES, KITE_EVENING_CACHE, KITE_RESAMPLED_1M, Cache, _read_candles,
                                      full_session_bars, kind_symbols, nse_symbol)

KITE_HISTORICAL, KITE_REPLAY_CACHE = "KITE_HISTORICAL", "KITE_REPLAY_CACHE"
SOURCE_GATE_RUN, SOURCE_DATA_JOBS = "gate_run", "data_jobs"   # T-2148: who wrote the record
_SESSION = re.compile(rb'\[\s*"(\d{4}-\d{2}-\d{2})T')
# (layer, plain words, interval, which series, how the layer's own session is taken)
LAYERS = (
    ("index_day", "index daily bars", "day", "index", "all"),
    ("vix_day", "INDIA VIX", "day", "vix", "all"),
    ("stock_day", "stock daily bars", "day", "stock", "median"),
    ("index_5minute", "index 5-minute bars", "5minute", "index", "all"),
    ("stock_5minute", "stock 5-minute bars", "5minute", "stock", "median"),
    ("stock_15minute", "stock 15-minute bars", "15minute", "stock", "median"),
    ("index_minute", "index 1-minute bars", "minute", "index", "all"),
    ("options", "option prices", "options_minute", "option", "ladder"),
)


def path(root: Path, config: dict) -> Path:
    return Path(root) / (config.get("data") or {}).get("coverage_file", "backtest/data_coverage.json")


def _last_sessions(dates: list[str], keep: int) -> list[tuple[str, int]]:
    """[(session, bars)] of the last ``keep`` sessions of an ascending list of candle dates, newest first."""
    counts: dict[str, int] = {}
    for day in dates:
        counts[day] = counts.get(day, 0) + 1
    return sorted(counts.items(), reverse=True)[:keep]


def tail_sessions(path: Path, keep: int = 2) -> list[tuple[str, int]]:
    """The last ``keep`` sessions of a cache file and their bar counts, newest first. A plain JSON file is read from
    its end only (candles are stored in time order), widening the window until it holds one session more than asked
    (so the oldest kept one is complete) or the whole file; a gzip file is read whole."""
    if path.suffix == ".gz":
        return _last_sessions([str(r[0])[:10] for r in _read_candles(path)], keep)
    try:
        size = path.stat().st_size
        window = 1 << 16
        while True:
            with open(path, "rb") as handle:
                handle.seek(max(0, size - window))
                found = [m.decode() for m in _SESSION.findall(handle.read())]
            if window >= size or len(set(found)) > keep:
                return _last_sessions(found, keep)
            window *= 4
    except OSError:
        return []


def _store(path: Path, root: Path, own: Path) -> tuple[str, str]:
    """(store name, source kind) of a cache file: the backtest's own Kite fetch, or an existing replay cache."""
    try:
        path.relative_to(own)
        return "backtest", KITE_HISTORICAL
    except ValueError:
        pass
    try:
        return path.relative_to(root).parts[0], KITE_REPLAY_CACHE
    except ValueError:
        return path.parent.name, KITE_REPLAY_CACHE


def _series_files(cache: Cache, kind: str, symbol: str) -> tuple[list[Path], list[Path]]:
    """(plain cache files, the backtest's yearly partitions oldest first) of one series."""
    files = [p for p in cache.existing_paths(kind, symbol) if p.is_file()]
    legacy = cache.own / kind / f"{file_name(symbol)}.json"
    if legacy.is_file():
        files.append(legacy)
    return files, sorted(cache.partition_dir(kind, symbol).glob("*.json.gz"))


def series_sessions(cache: Cache, kind: str, symbol: str, keep: int = 2) -> dict[str, list[tuple[str, int]]]:
    """Per store: the last ``keep`` sessions (and bars) of one series, from every file ``Cache.candles`` merges."""
    out: dict[str, list[tuple[str, int]]] = {}
    files, parts = _series_files(cache, kind, symbol)
    for path in files:
        _merge(out, _store(path, cache.root, cache.own)[0], tail_sessions(path, keep), keep)
    got: list[tuple[str, int]] = []
    for path in reversed(parts):   # newest year first; older years while the newer ones hold fewer than ``keep``
        got += tail_sessions(path, keep)
        if len({d for d, _ in got}) >= keep:
            break
    if got:
        _merge(out, "backtest", got, keep)
    return out


def holds_session(cache: Cache, kind: str, symbol: str, session: str) -> bool:
    """T-2891: does the series hold bars of ``session`` (YYYY-MM-DD)? Only the session year's partition and the plain files
    are read, searched as text; the whole history (eight yearly gzip files per symbol) is never parsed for this."""
    files, parts = _series_files(cache, kind, symbol)
    needle = f'"{session}T'.encode()
    for path in [*(p for p in parts if p.name.startswith(session[:4])), *files]:
        try:
            with (gzip.open(path, "rb") if path.suffix == ".gz" else open(path, "rb")) as handle:
                if needle in handle.read():
                    return True
        except (OSError, EOFError):
            continue
    return False


def _head_session(path: Path) -> str | None:
    """The first session of a cache file (candles are stored in time order): its first 4 KB, at most 64 KB when a
    header comes first."""
    try:
        with (gzip.open(path, "rb") if path.suffix == ".gz" else open(path, "rb")) as handle:
            head = handle.read(1 << 12)
            found = _SESSION.search(head)
            if found is None:
                head += handle.read((1 << 16) - len(head))
                found = _SESSION.search(head)
    except (OSError, EOFError):
        return None
    return found.group(1).decode() if found else None


def series_first(cache: Cache, kind: str, symbol: str) -> str | None:
    """T-2124: the oldest session any file of one series holds (the head of each plain file and the oldest partition)."""
    files, parts = _series_files(cache, kind, symbol)
    firsts = [d for d in (_head_session(p) for p in files + parts[:1]) if d]
    return min(firsts) if firsts else None


def _merge(out: dict, store: str, sessions: list[tuple[str, int]], keep: int = 2) -> None:
    if not sessions:
        return
    have = dict(out.get(store) or [])
    for day, bars in sessions:
        have[day] = max(bars, have.get(day, 0))
    out[store] = sorted(have.items(), reverse=True)[:keep]


# T-2124 (System > Data collection): per layer, how many of its series hold each of the newest sessions, so a missing
# session within the last 20 trading sessions is found from the record; one more than 20 so the window's oldest is whole
RECENT_SESSIONS = 21


def _recent(per_series: dict[str, dict[str, list[tuple[str, int]]]]) -> dict[str, int]:
    """{session: how many series hold it} over the layer's newest RECENT_SESSIONS sessions (any store counts)."""
    counts: dict[str, int] = {}
    for per_store in per_series.values():
        for day in {d for sessions in per_store.values() for d, _ in sessions}:
            counts[day] = counts.get(day, 0) + 1
    return dict(sorted(counts.items(), reverse=True)[:RECENT_SESSIONS])


def _summary(per_store: dict[str, list[tuple[str, int]]]) -> dict | None:
    """Newest session of the merged series, its bars (the fullest store), the previous session's bars, and which
    stores hold the newest session."""
    bars: dict[str, int] = {}
    for sessions in per_store.values():
        for day, n in sessions:
            bars[day] = max(n, bars.get(day, 0))
    if not bars:
        return None
    days = sorted(bars, reverse=True)
    newest = days[0]
    return {"newest": newest, "bars": bars[newest], "previous_bars": bars[days[1]] if len(days) > 1 else None,
            "stores": sorted(s for s, sessions in per_store.items() if sessions and sessions[0][0] == newest)}


# T-1751: the sessions data.intraday_bars fills for a 5-minute series from other Kite data on disk (T-1741): the
# 1-minute archive resampled, and for the EQUITY layer the evening 15-minute cache, each only with a full session's bars
# (data.full_session_bars). Before, a session the backtest had from those was counted as missing ("behind").
FILLED_1M, FILLED_EVENING = "1-minute archive (resampled)", "evening 15-minute cache"
FILLED_SOURCES = {FILLED_1M: KITE_RESAMPLED_1M, FILLED_EVENING: KITE_EVENING_CACHE}


def _full_sessions(sessions: list[tuple[str, int]], step: int, index: bool) -> list[tuple[str, int]]:
    """(session, full 5-minute bar count) of the sessions whose ``step``-minute bars cover the whole session."""
    out = []
    for day, n in sessions:
        full = full_session_bars(date.fromisoformat(day), "5minute", index)
        if full is not None and n * step >= full * INTERVAL_MINUTES["5minute"]:
            out.append((day, full))
    return out


def filled_stores(cache: Cache, symbol: str, minute_stores: dict[str, list[tuple[str, int]]], index: bool,
                  evening: bool = False) -> dict[str, list[tuple[str, int]]]:
    """The filled-session stores of one 5-minute series: newest first, at most two sessions each."""
    merged: dict[str, int] = {}
    for sessions in minute_stores.values():
        for day, n in sessions:
            merged[day] = max(n, merged.get(day, 0))
    out = {}
    if one := _full_sessions(sorted(merged.items(), reverse=True), 1, index)[:2]:
        out[FILLED_1M] = one
    pattern = cache.fill.get("stock_15minute") if evening else None
    if pattern:
        tail = cache.root / str(pattern).format(symbol=symbol, file=file_name(symbol))
        if tail.is_file() and (ev := _full_sessions(tail_sessions(tail), 15, False)):
            out[FILLED_EVENING] = ev
    return out


def _layer(label: str, interval: str, rule: str, summaries: dict[str, dict | None],
           stores: dict[str, dict]) -> dict:
    present = {s: v for s, v in summaries.items() if v}
    newest_by = {s: v["newest"] for s, v in present.items()}
    newest = max(newest_by.values()) if newest_by else None
    if not newest_by:
        as_of = None
    elif rule == "all":
        as_of = min(newest_by.values())
    else:   # the lower median series: the session most of the layer holds
        ordered = sorted(newest_by.values())
        as_of = ordered[(len(ordered) - 1) // 2]
    behind = sorted(s for s, d in newest_by.items() if d < newest)
    partial = sorted(({"symbol": s, "session": v["newest"], "bars": v["bars"], "expected": v["previous_bars"]}
                      for s, v in present.items()
                      if interval != "day" and v["previous_bars"] and v["bars"] < v["previous_bars"]),
                     key=lambda r: r["symbol"])
    return {"label": label, "interval": interval, "rule": rule, "series": len(summaries), "with_data": len(present),
            "newest_session": newest, "as_of_session": as_of,
            "at_newest": sum(1 for d in newest_by.values() if d == newest),
            "behind": {"count": len(behind), "names": behind},
            "missing": sorted(s for s, v in summaries.items() if not v),
            "partial": {"count": len(partial), "series": partial}, "sources": stores}


def _store_totals(per_series: dict[str, dict]) -> dict[str, dict]:
    """Per store: how many series it gave, its newest session and how many series hold that session."""
    totals: dict[str, dict] = {}
    for symbol, per_store in per_series.items():
        for store, sessions in per_store.items():
            if not sessions:
                continue
            row = totals.setdefault(store, {"source": FILLED_SOURCES.get(store) or (KITE_HISTORICAL if store == "backtest" else KITE_REPLAY_CACHE),
                                            "newest_session": None, "series": 0, "at_newest": 0})
            row["series"] += 1
            day = sessions[0][0]
            if row["newest_session"] is None or day > row["newest_session"]:
                row["newest_session"], row["at_newest"] = day, 1
            elif day == row["newest_session"]:
                row["at_newest"] += 1
    return totals


def _option_files(cache: Cache) -> dict[str, list[Path]]:
    """Option contract files per store: the backtest's strike ladder and the existing option caches."""
    out: dict[str, list[Path]] = {"backtest": sorted((cache.own / "options_minute").glob("*.json"))}
    for pattern in cache.existing.get("options_minute") or []:
        glob = re.sub(r"\{[a-z]+\}", "*", pattern)
        for path in sorted(cache.root.glob(glob)):
            out.setdefault(_store(path, cache.root, cache.own)[0], []).append(path)
    return out


def _options_layer(cache: Cache) -> dict:
    """Option prices: the session the backtest's own strike ladder holds (the option layer's main data); the other
    stores (the evening idea contracts) are listed as sources with their own newest session."""
    stores: dict[str, dict] = {}
    held: dict[str, dict[str, list[tuple[str, int]]]] = {}   # T-2124: per contract file, its newest sessions
    heads: list[str] = []
    for store, paths in _option_files(cache).items():
        newest: dict[str, int] = {}
        for path in paths:
            sessions = tail_sessions(path, keep=RECENT_SESSIONS)
            if sessions:
                newest[sessions[0][0]] = newest.get(sessions[0][0], 0) + 1
                held[f"{store}/{path.name}"] = {store: sessions}
                heads += [d for d in (_head_session(path),) if d]
        if newest:
            top = max(newest)
            stores[store] = {"source": KITE_HISTORICAL if store == "backtest" else KITE_REPLAY_CACHE,
                             "newest_session": top, "series": sum(newest.values()), "at_newest": newest[top]}
    newest_all = max((s["newest_session"] for s in stores.values()), default=None)
    ladder = stores.get("backtest")
    as_of = ladder["newest_session"] if ladder else newest_all
    return {"label": "option prices", "interval": "options_minute", "rule": "ladder",
            "series": sum(s["series"] for s in stores.values()), "with_data": sum(s["series"] for s in stores.values()),
            "newest_session": newest_all, "as_of_session": as_of,
            "at_newest": sum(s["at_newest"] for s in stores.values() if s["newest_session"] == newest_all),
            "behind": {"count": 0, "names": []}, "missing": [], "partial": {"count": 0, "series": []},
            "sources": stores, "recent_sessions": _recent(held), "first_session": min(heads) if heads else None}


def build(root: Path, config: dict, now: datetime | None = None) -> dict:
    """The per-layer coverage record of the data under ``root`` (read-only)."""
    cache = Cache(Path(root), config)
    fetch = config.get("fetch") or {}
    indices = set((fetch.get("index_symbols") or {}).values())
    vix = str(fetch.get("vix_symbol") or "")
    underlyings = cache.underlyings()
    group = lambda s: "vix" if s == vix else "index" if s in indices else "stock"   # noqa: E731
    per_kind: dict[str, dict[str, dict]] = {}
    firsts: dict[str, dict[str, str | None]] = {}
    for kind in ("day", "5minute", "minute"):
        pairs = kind_symbols(Path(root), config, kind, underlyings)
        per_kind[kind] = {s: series_sessions(cache, kind, s, RECENT_SESSIONS) for s, _ in pairs}
        firsts[kind] = {s: series_first(cache, kind, s) for s, _ in pairs}
    # the EQUITY layer also resamples 1-minute bars of stocks the 1-minute fetch covers (F&O stocks)
    stock_minutes = {s: series_sessions(cache, "minute", s, RECENT_SESSIONS) for s in per_kind["5minute"]
                     if group(s) == "stock" and s not in per_kind["minute"]}
    stock_minutes.update({s: v for s, v in per_kind["minute"].items() if group(s) == "stock"})
    layers: dict[str, dict] = {}
    for name, label, interval, kind_group, rule in LAYERS:
        if interval == "options_minute":
            layers[name] = _options_layer(cache)
            continue
        if interval == "15minute":   # the EQUITY layer: 5-minute bars plus the filled sessions (data.intraday_bars)
            series = {s: {**v, **filled_stores(cache, s, stock_minutes.get(s) or {}, False, evening=True)}
                      for s, v in per_kind["5minute"].items() if group(s) == "stock"}
        elif interval == "5minute":
            minutes = stock_minutes if kind_group == "stock" else per_kind["minute"]
            series = {s: {**v, **filled_stores(cache, s, minutes.get(s) or {}, kind_group == "index")}
                      for s, v in per_kind["5minute"].items() if group(s) == kind_group}
        else:
            series = {s: v for s, v in per_kind[interval].items() if group(s) == kind_group}
        summaries = {s: _summary(v) for s, v in series.items()}
        stores = _store_totals(series)
        layers[name] = _layer(label, interval, rule, summaries, stores)
        heads = [d for d in (firsts["5minute" if interval == "15minute" else interval].get(s) for s in series) if d]
        layers[name].update(recent_sessions=_recent(series), first_session=min(heads) if heads else None)
    sessions = [v["newest_session"] for v in layers.values() if v["newest_session"]]
    held = [v["as_of_session"] for v in layers.values() if v["as_of_session"]]
    return {"generated_at": (now or datetime.now(timezone.utc)).isoformat(), "data_root": str(root),
            "newest_session": max(sessions) if sessions else None, "as_of_session": min(held) if held else None,
            "index_symbols": sorted(indices), "vix_symbol": vix or None, "layers": layers,
            "note": "per layer: the newest session any series holds and the session the layer holds as a whole; "
                    "read from the cache files the backtest merges, no Kite call"}


def write(record: dict, target: Path, source: str = SOURCE_GATE_RUN) -> None:
    """Write the record: by the gate run once it completed (so ``written_at`` is after that run's start), or by the
    after-close chain's ``data_coverage`` job once the day's data jobs ended (T-2148, ``source: data_jobs``)."""
    payload = {**record, "source": source, "written_at": datetime.now(timezone.utc).isoformat()}
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    tmp.replace(target)


def read(source: Path) -> dict | None:
    try:
        payload = json.loads(Path(source).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) and isinstance(payload.get("layers"), dict) else None


def main(argv: list[str] | None = None) -> int:
    """T-2148: the after-close chain's ``data_coverage`` job: build and write the record from the data on disk now."""
    argparse.ArgumentParser(description="T-2148: write the data coverage record after the day's data jobs").parse_args(argv)
    from shared.contracts.batch_result import report
    from backtest.core import data_root, load_config
    config = load_config()
    root = data_root(config)
    if root is None:
        print("no replay data root found (MIA_BACKTEST_DATA_DIR or config/backtest.yaml data.roots)", file=sys.stderr)
        return 2
    record = build(root, config)
    write(record, path(root, config), SOURCE_DATA_JOBS)
    layers = record["layers"]
    held = sum(1 for layer in layers.values() if layer.get("recent_sessions"))
    detail = (f"data coverage written: {held} of {len(layers)} layers hold recent sessions, newest session "
              f"{record['newest_session']}, as of {record['as_of_session']}")
    report(held, held, len(layers), detail=detail)
    print(detail, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
