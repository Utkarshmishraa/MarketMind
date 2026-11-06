"""T-1898 (design P6(a), docs/designs/backtest-data-freshness.md): our own live recordings as a labelled DISPLAY source.

The signal engine records 1-minute bars and ticks at ``<data root>/market_minds/<bars_1m|ticks>/symbol=X/date=D/
part.parquet`` (``collector.store``; X = ``backtest.core.file_name``, which its ``safe_symbol`` agrees with). Own bars are not Kite bars (design 1.4): nothing here feeds the backtest cache,
statistics, gate or certification. This module only says, per symbol and session, where the bars a screen could show
come from: Kite exchange history, the Kite data the backtest fills a missed session from (``data.intraday_bars``:
KITE_RESAMPLED_1M / KITE_EVENING_CACHE), our own recording (RECORDED_LIVE, "recorded live, not exchange history") or
nothing. Read only; cheap (file tails and one directory listing, never a whole history file for a recent session)."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from backtest.core import data_root, file_name, load_config
from backtest.core.coverage import FILLED_1M, FILLED_EVENING, filled_stores, holds_session, series_sessions
from backtest.core.data import KITE_EVENING_CACHE, KITE_RESAMPLED_1M, Cache, _is_index, nse_symbol

KITE, RECORDED_LIVE, MISSING = "KITE", "RECORDED_LIVE", "MISSING"
RECORDED_LABEL = "recorded live, not exchange history"
LIVE_DIRS = {"bars_1m_live": "market_minds/bars_1m", "ticks": "market_minds/ticks"}   # under the data root
SOURCE_WORDS = {KITE: "Kite exchange history",
                KITE_RESAMPLED_1M: "Kite 1-minute archive, resampled (the night fetch missed this session)",
                KITE_EVENING_CACHE: "Kite evening 15-minute cache (the night fetch missed this session)",
                RECORDED_LIVE: RECORDED_LABEL,
                MISSING: "no bars for this session"}


def day_files(root: Path, day: str) -> list[Path]:
    """The Parquet files of one recorded day under a partition root (``symbol=*/date=<day>/*.parquet``)."""
    return sorted(root.glob(f"symbol=*/date={day}/*.parquet")) if root.is_dir() else []


def partition_coverage(root: Path, day: str) -> dict:
    """Folder, symbol, file and row counts of one recorded day (rows None when pyarrow cannot read the footers)."""
    files = day_files(root, day)
    symbols = sorted({p.parent.parent.name.split("=", 1)[1] for p in files})
    try:
        import pyarrow.parquet as pq
        rows = sum(pq.ParquetFile(p).metadata.num_rows for p in files)
    except Exception:   # pyarrow absent / unreadable footer: counts by file only, said by rows = None
        rows = None
    return {"folder": str(root), "present": root.is_dir(), "symbols": len(symbols), "files": len(files), "rows": rows}


def recorded_symbols(root: Path, day: date) -> set[str]:
    """The (filesystem-safe) symbols with recorded 1-minute bars on ``day``."""
    return {p.parent.parent.name.split("=", 1)[1] for p in day_files(root / LIVE_DIRS["bars_1m_live"], day.isoformat())}


def session_source(cache: Cache, symbol: str, session: date, recorded: set[str]) -> str:
    """Where the session's bars of one NSE symbol come from, in the backtest's own order: the Kite 5-minute cache, the
    Kite data ``intraday_bars`` fills a session after the newest cached one from, then our own recording."""
    iso = session.isoformat()
    index = _is_index(cache.config, symbol)
    kite = {d for sessions in series_sessions(cache, "5minute", symbol).values() for d, _ in sessions}
    newest = max(kite) if kite else None
    if iso in kite:
        return KITE
    if newest is not None and iso > newest:
        filled = filled_stores(cache, symbol, series_sessions(cache, "minute", symbol), index, evening=not index)
        for store, source in ((FILLED_1M, KITE_RESAMPLED_1M), (FILLED_EVENING, KITE_EVENING_CACHE)):
            if iso in {d for d, _ in filled.get(store) or []}:
                return source
    # older than the file tails. T-2891 (6 Nov: first read of 3 and 4 Nov over 25 s): parsing the whole history for this,
    # 150 underlyings x 8 yearly files, was the slow part of a past session's Day review
    elif newest is not None and holds_session(cache, "5minute", symbol, iso):
        return KITE
    return RECORDED_LIVE if file_name(symbol) in recorded else MISSING   # the recorder's partition name (sandbox/ports)


def session_source_inputs(names, session: date, config: dict, root: Path) -> list[Path]:
    """Every file and folder ``session_sources`` reads for ``names`` on ``session`` (T-2918: next to the reader it
    describes, one owner; ideas.day_review keys its memo on their state): per series the other replay caches, the
    backtest's legacy file and its yearly-partition folder (written by an atomic replace, so the folder's mtime moves),
    the evening 15-minute tail, and the recorder's day folder. A superset is safe (a change anywhere only rebuilds); a
    missing path counts as its own state, so a file that appears later rebuilds too."""
    cache = Cache(root, config)
    live = root / LIVE_DIRS["bars_1m_live"]
    paths: list[Path] = [live]
    pattern = cache.fill.get("stock_15minute")
    for name in names:
        symbol = nse_symbol(name, config)
        for kind in ("5minute", "minute"):
            paths += [*cache.existing_paths(kind, symbol), cache.own / kind / f"{file_name(symbol)}.json",
                      cache.partition_dir(kind, symbol)]
        if pattern:
            paths.append(cache.root / str(pattern).format(symbol=symbol, file=file_name(symbol)))
        paths.append(live / f"symbol={file_name(symbol)}" / f"date={session.isoformat()}")
    return paths


def session_sources(underlyings: list[str], session: date, config: dict | None = None) -> dict:
    """Per underlying of a reviewed session: the bar source and its words. UNAVAILABLE when no data root exists."""
    config = config if config is not None else load_config()
    root = data_root(config)
    base = {"session": session.isoformat(), "recorded_label": RECORDED_LABEL, "words": SOURCE_WORDS,
            "basis": "display only: our own recordings never feed the backtest, statistics or gate"}
    if root is None or not root.is_dir():
        return {**base, "status": "UNAVAILABLE", "reason": "no replay data folder on this machine", "symbols": {}}
    cache, recorded = Cache(root, config), recorded_symbols(root, session)
    symbols = {}
    for name in sorted({u for u in underlyings if u}):
        source = session_source(cache, nse_symbol(name, config), session, recorded)
        symbols[name] = {"source": source, "words": SOURCE_WORDS[source]}
    return {**base, "status": "OK", "symbols": symbols}
