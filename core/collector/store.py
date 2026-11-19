"""Hive-partitioned Parquet store (design D5): ``<root>/bars_1m|ticks/symbol=X/date=YYYY-MM-DD/part.parquet``.

* Writers use tmp file + fsync + ``os.replace`` in the same directory: a reader sees the old or the new
  file, never a partial one. Leftover ``*.tmp-*`` files from a crash are ignored by readers (not ``*.parquet``).
* pyarrow is imported lazily; without it every write raises ``StoreUnavailable`` (the engine is DISABLED then,
  design D3). DuckDB is used for reading only, through an in-memory connection (no database file is opened,
  so no write lock can exist or block a live session) over ``read_parquet(..., hive_partitioning=true)``.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

from shared.contracts.kite_names import INDEX_SPOT_NAMES
from .bars import IST, to_ist
from .spool import ReplayStats, day_dir, mark_compacted, replay_spool_seq
from .types import Bar
from .telemetry import emitter

log = logging.getLogger("collector.store")
UTC = timezone.utc
PART_NAME = "part.parquet"
# T-1066 (owner 19 Oct: one full copy of the data on D:, archived nightly to the external drive): ticks and 1-minute
# bars are kept (None = never deleted; they were deleted after 30 / 400 days). A caller may still pass a limit.
DEFAULT_RETENTION_DAYS = {"ticks": None, "bars_1m": None}   # no config key exists (config.py is strict)
# T-3002 (6 Nov trace): an index trades no volume (its ticks carry none, Kite's candles say 0), but the rules' relative volume
# needs one, so an index's stored and served ``v`` is its nearest future's (service._release_join, _overlay_index_volume;
# 0 when the future's minute is missing). It stays, and says so: the bars_1m file's Parquet metadata and /bars body.
TRADED_VOLUME = "TRADED"
INDEX_FUTURE_VOLUME = "INDEX_FUTURE"
_VOLUME_SOURCE_KEY = b"volume_source"
_INDEX_SYMBOLS = frozenset(INDEX_SPOT_NAMES.values())
_UNSAFE = re.compile(r"[^A-Za-z0-9_.&-]")


class StoreUnavailable(RuntimeError):
    """pyarrow (or duckdb for views) is not installed."""


_emit = emitter(log)


def safe_symbol(symbol: str) -> str:
    """Filesystem/Hive-safe symbol: spaces become ``_`` (as fetch_minute_history does), anything else odd too."""
    return _UNSAFE.sub("_", symbol.replace(" ", "_"))


def _pa():
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as exc:                          # pragma: no cover - depends on the environment
        raise StoreUnavailable("MISSING_PACKAGE: pyarrow") from exc
    return pa, pq


def _bars_schema(pa):
    return pa.schema([("ts_open", pa.timestamp("us", tz="UTC")), ("o", pa.float64()), ("h", pa.float64()),
                      ("l", pa.float64()), ("c", pa.float64()), ("v", pa.int64()), ("source", pa.string()),
                      ("n_ticks", pa.int32())])


def _ticks_schema(pa):
    return pa.schema([("seq", pa.int64()), ("token", pa.int64()), ("ts_exchange", pa.timestamp("us", tz="UTC")),
                      ("ts_recv", pa.timestamp("us", tz="UTC")), ("ltp", pa.float64()),
                      ("volume_cum", pa.int64()), ("ltq", pa.int64()), ("prev_close", pa.float64()),
                      # T-2275: nullable, last; a part file written before it has no such column (readers: null)
                      ("last_trade_time", pa.timestamp("us", tz="UTC"))])


def _fsync_file(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class ParquetStore:
    def __init__(self, root: Path, retention_days: Optional[Dict[str, int]] = None,
                 preserve_candle_symbols: Sequence[str] = ("NIFTY 50",)):
        self.root = Path(root)
        self.retention_days = {**DEFAULT_RETENTION_DAYS, **(retention_days or {})}
        self.preserve_candle_symbols = {safe_symbol(symbol) for symbol in preserve_candle_symbols}

    # -- paths
    def part_path(self, kind: str, symbol: str, day: date) -> Path:
        return self.root / kind / f"symbol={safe_symbol(symbol)}" / f"date={day.isoformat()}" / PART_NAME

    def _atomic_table(self, table, path: Path) -> None:
        _pa_, pq = _pa()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.tmp-{os.getpid()}")
        try:
            pq.write_table(table, tmp, compression="zstd")
            _fsync_file(tmp)
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)

    # -- bars
    @staticmethod
    def _rows(bars: Sequence[Bar]) -> Dict[str, list]:
        ordered = sorted({to_ist(b.ts_open): b for b in bars}.items())     # dedupe by minute, last wins
        return {
            "ts_open": [k.astimezone(UTC) for k, _ in ordered],
            "o": [b.o for _, b in ordered], "h": [b.h for _, b in ordered],
            "l": [b.l for _, b in ordered], "c": [b.c for _, b in ordered],
            "v": [int(b.v) for _, b in ordered], "source": [b.source for _, b in ordered],
            "n_ticks": [int(b.n_ticks) for _, b in ordered]}

    def write_bars(self, symbol: str, day: date, bars: Sequence[Bar], volume_source: Optional[str] = None) -> Path:
        """(Re)write the day's 1m bars for one symbol atomically (zstd). Idempotent: same bars, same file.
        ``volume_source``: what ``v`` is; None = by symbol (an index: its future's, T-3002). T-3709: a stream-only index
        has no future joined, so its writer says TRADED (its own zero volume)."""
        if any(b.tf != "1m" or not b.complete for b in bars):
            raise ValueError("minute archive accepts completed 1m bars only")
        pa, _pq = _pa()
        schema = _bars_schema(pa)
        label = volume_source or (INDEX_FUTURE_VOLUME if symbol in _INDEX_SYMBOLS else None)
        if label:   # T-3002: a reader of the file can tell whether this volume is the index's own
            schema = schema.with_metadata({_VOLUME_SOURCE_KEY: label.encode()})
        table = pa.Table.from_pydict(self._rows(bars), schema=schema)
        path = self.part_path("bars_1m", symbol, day)
        self._atomic_table(table, path)
        return path

    def bars_volume_source(self, symbol: str, day: date) -> Optional[str]:
        """T-3002: what ``v`` means in a stored day (None: no file). A file from before the label is read by its symbol."""
        _pa_, pq = _pa()
        path = self.part_path("bars_1m", symbol, day)
        if not path.exists():
            return None
        label = (pq.read_schema(path).metadata or {}).get(_VOLUME_SOURCE_KEY)
        return label.decode() if label else INDEX_FUTURE_VOLUME if symbol in _INDEX_SYMBOLS else TRADED_VOLUME

    def read_bars(self, symbol: str, day: date) -> List[Bar]:
        _pa_, pq = _pa()
        path = self.part_path("bars_1m", symbol, day)
        if not path.exists():
            return []
        t = pq.read_table(path).to_pydict()
        return [Bar(symbol, "1m", t["ts_open"][i].astimezone(IST), t["o"][i], t["h"][i], t["l"][i], t["c"][i],
                    t["v"][i], t["source"][i], t["n_ticks"][i]) for i in range(len(t["o"]))]

    def replace_bars(self, symbol: str, day: date, fresh: Sequence[Bar]) -> int:
        """Reconciliation: overwrite/insert ``fresh`` bars (by minute) into the stored day; returns how many
        stored rows changed or were added. The file is rewritten atomically only when something changed."""
        current = {to_ist(b.ts_open): b for b in self.read_bars(symbol, day)}
        changed = 0
        for b in fresh:
            k = to_ist(b.ts_open)
            old = current.get(k)
            if old is None or (old.o, old.h, old.l, old.c, old.v, old.source) != (b.o, b.h, b.l, b.c, b.v, b.source):
                current[k] = b
                changed += 1
        if changed:
            self.write_bars(symbol, day, list(current.values()))
            _emit("bars_replaced", symbol=symbol, day=day.isoformat(), rows=changed)
        return changed

    # -- ticks
    def compact_ticks(self, day: date, buffer_rows: int = 20000, total_buffer_rows: int = 200000,
                      spool_root: Optional[Path] = None) -> Dict[str, int]:
        """Spool -> ``ticks/symbol=/date=/part.parquet`` (one file per symbol-day), streaming with bounded
        memory. After every file is closed, atomically moved and its row count verified against the count
        read from the spool, the spool day gets a ``.compacted`` marker (only then may it be pruned).
        Returns ``{symbol: rows}``; raises (leaving the spool untouched) on any mismatch."""
        pa, pq = _pa()
        schema = _ticks_schema(pa)
        stats = ReplayStats()
        buffers: Dict[str, Dict[str, list]] = {}
        writers: Dict[str, object] = {}
        tmps: Dict[str, Path] = {}
        counts: Dict[str, int] = {}
        buffered = 0

        def cols():
            return {n: [] for n in schema.names}

        def flush(sym: str) -> None:
            buf = buffers.get(sym)
            if not buf or not buf["seq"]:
                return
            if sym not in writers:
                final = self.part_path("ticks", sym, day)
                final.parent.mkdir(parents=True, exist_ok=True)
                tmps[sym] = final.with_name(f"{final.name}.tmp-{os.getpid()}")
                writers[sym] = pq.ParquetWriter(tmps[sym], schema, compression="zstd")
            writers[sym].write_table(pa.Table.from_pydict(buf, schema=schema))
            buffers[sym] = cols()

        try:
            for seq, t in replay_spool_seq(spool_root or self.root, day, 0, stats):
                key = safe_symbol(t.symbol)
                buf = buffers.setdefault(key, cols())
                buf["seq"].append(seq)
                buf["token"].append(t.token)
                buf["ts_exchange"].append(t.ts_exchange)
                buf["ts_recv"].append(t.ts_recv)
                buf["ltp"].append(t.ltp)
                buf["volume_cum"].append(t.volume_cum)
                buf["ltq"].append(t.ltq)
                buf["prev_close"].append(t.prev_close)
                buf["last_trade_time"].append(t.last_trade_time)
                counts[key] = counts.get(key, 0) + 1
                buffered += 1
                if len(buf["seq"]) >= buffer_rows:
                    buffered -= len(buf["seq"])
                    flush(key)
                elif buffered >= total_buffer_rows:
                    big = max(buffers, key=lambda k: len(buffers[k]["seq"]))
                    buffered -= len(buffers[big]["seq"])
                    flush(big)
            for sym in list(buffers):
                flush(sym)
            for w in writers.values():
                w.close()
            writers.clear()
            for sym, tmp in tmps.items():              # verify BEFORE publishing any file
                rows = pq.ParquetFile(tmp).metadata.num_rows
                if rows != counts[sym]:
                    raise RuntimeError(f"tick compaction mismatch for {sym}: {rows} != {counts[sym]}")
            for sym, tmp in tmps.items():
                _fsync_file(tmp)
                os.replace(tmp, self.part_path("ticks", sym, day))
            tmps.clear()
        finally:
            for w in writers.values():
                try:
                    w.close()
                except Exception:                      # pragma: no cover
                    pass
            for tmp in tmps.values():
                tmp.unlink(missing_ok=True)
        if sum(counts.values()) != stats.yielded:
            raise RuntimeError("tick compaction count mismatch")
        if stats.yielded:
            mark_compacted(spool_root or self.root, day)
        _emit("ticks_compacted", day=day.isoformat(), symbols=len(counts), rows=stats.yielded, corrupt=stats.corrupt)
        return counts

    # -- retention
    def prune(self, today: date) -> List[str]:
        """Retain underlying-index research candles; prune other kinds by policy.

        No deletion is reported until it succeeds. Never follow a symbol/date
        alias outside the configured storage root.
        """
        removed: List[str] = []
        root = self.root.resolve()
        for kind, keep in self.retention_days.items():
            if keep is None:
                continue
            base = self.root / kind
            if not base.is_dir():
                continue
            for sym in base.iterdir():
                if sym.is_symlink() or not sym.resolve().is_relative_to(root):
                    raise ValueError("unsafe retention target")
                if kind == "bars_1m" and sym.name.removeprefix("symbol=") in self.preserve_candle_symbols:
                    continue
                for d in sym.glob("date=*"):
                    try:
                        dd = date.fromisoformat(d.name.split("=", 1)[1])
                    except ValueError:
                        continue
                    if (today - dd).days > keep:
                        if d.is_symlink() or not d.resolve().is_relative_to(root):
                            raise ValueError("unsafe retention target")
                        shutil.rmtree(d)
                        removed.append(f"{kind}/{sym.name}/{d.name}")
                if sym.is_dir() and not any(sym.iterdir()):
                    sym.rmdir()
        if removed:
            _emit("store_pruned", partitions=len(removed))
        return removed

    def day_rows(self, kind: str, day: date) -> tuple[int, List[Path]]:
        """(rows, partition folders) of one recorded day of ``kind`` over every symbol (Parquet footers only)."""
        _pa_, pq = _pa()
        folders = sorted(p for p in (self.root / kind).glob(f"symbol=*/date={day.isoformat()}") if p.is_dir())
        rows = sum(pq.ParquetFile(f).metadata.num_rows for d in folders for f in sorted(d.glob("*.parquet")))
        return rows, folders

    def prune_ticks_archived(self, today: date, keep_sessions: int, outbox: Optional[Path] = None,
                             now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> dict:
        """T-3028 (owner 6 Nov 2026: raw data stays 5 TRADING days in the live stores; "data on D drive only to be
        deleted once a copy is done on external drive"): the one tick keep rule. A recorded tick day older than the
        ``keep_sessions`` sessions before ``today`` (shared.session) is deleted only when its Kite archive day holds at
        least as many ticks, verifies on D: and has the external-drive receipt (shared.contracts.archive_copy); any
        other old day stays with its reason. Written atomically to ``ticks/cleanup.json`` (System > Storage) and
        returned. 0 = keep every day."""
        import json

        import shared.session
        from shared.contracts.archive_copy import external_copy_blocker
        removed: List[str] = []
        kept: Dict[str, str] = {}
        base = self.root / "ticks"
        cutoff = shared.session.oldest_kept_session(today, keep_sessions) if keep_sessions else None
        days = sorted({d.name.split("=", 1)[1] for d in base.glob("symbol=*/date=*") if d.is_dir()}) if base.is_dir() else []
        root = self.root.resolve()
        for iso in days:
            try:
                day = date.fromisoformat(iso)
            except ValueError:
                continue
            if cutoff is None or day >= cutoff:
                continue
            rows, folders = self.day_rows("ticks", day)
            reason = external_copy_blocker(day, {"ticks": rows}, outbox)
            if reason:
                # owner log Sat 14 Nov 2026: a weekend or holiday holding ticks (Kite's snapshot on subscribe, from
                # before the stream kept to market time) is said as such: the nightly archive copies it like a session
                # (kite_archive.off_session_tick_days), then it leaves like any other day. Never deleted unarchived.
                if not shared.session.may_be_session(day):
                    reason = (f"not a session ({day.strftime('%a')} {iso}): {rows} ticks recorded off-session, kept "
                              f"until the nightly archive copies the day to E: ({reason})")
                kept[iso] = reason
                continue
            for d in folders:
                if d.is_symlink() or not d.resolve().is_relative_to(root):
                    raise ValueError("unsafe retention target")
                shutil.rmtree(d)
                if not any(d.parent.iterdir()):
                    d.parent.rmdir()
            removed.append(iso)
        record = {"schema": "mm.ticks_cleanup.v1", "at": now().astimezone(UTC).isoformat(), "day": today.isoformat(),
                  "keep_sessions": int(keep_sessions), "oldest_kept": cutoff.isoformat() if cutoff else None,
                  "removed": removed, "kept": kept, "ok": not kept,
                  # System > Storage shows these lines (storage_survey last_cleanup reads "failed")
                  "failed": [{"day": d, "error": f"kept: {r}"} for d, r in kept.items()]}
        base.mkdir(parents=True, exist_ok=True)
        tmp = base / "cleanup.json.tmp"
        tmp.write_text(json.dumps(record, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, base / "cleanup.json")
        if removed:
            _emit("ticks_pruned", days=removed)
        if kept:
            log.warning("tick prune kept %d day(s) older than %d sessions: %s", len(kept), keep_sessions,
                        "; ".join(f"{d}: {r}" for d, r in kept.items()),
                        extra={"log_event": "ticks_prune_kept", "log_fields": {"kept_days": kept}})
        return record


def duckdb_views(root: Path, symbol: Optional[str] = None):
    """In-memory DuckDB connection with views ``bars_1m`` and ``ticks`` over the Hive layout. No database
    file is opened, so a live session can never hit a write-lock conflict; call again to see new partitions
    of a kind that had none. Caller closes the connection.
    ``symbol`` (live 19 Nov 2026: a warm-up or refill of ONE symbol opened every stored file of every symbol and day,
    because ``union_by_name`` reads each file's schema): the views cover only that symbol's partition folder
    (``symbol=<safe name>``); the rows and columns of that symbol are the same as through the whole-store view."""
    try:
        import duckdb
    except ImportError as exc:
        raise StoreUnavailable("MISSING_PACKAGE: duckdb") from exc
    con = duckdb.connect(":memory:")
    empty = {
        "bars_1m": "SELECT CAST(NULL AS VARCHAR) AS symbol, CAST(NULL AS DATE) AS date, "
                   "CAST(NULL AS TIMESTAMPTZ) AS ts_open, CAST(NULL AS DOUBLE) AS o, CAST(NULL AS DOUBLE) AS h, "
                   "CAST(NULL AS DOUBLE) AS l, CAST(NULL AS DOUBLE) AS c, CAST(NULL AS BIGINT) AS v, "
                   "CAST(NULL AS VARCHAR) AS source, CAST(NULL AS INTEGER) AS n_ticks WHERE false",
        "ticks": "SELECT CAST(NULL AS VARCHAR) AS symbol, CAST(NULL AS DATE) AS date, CAST(NULL AS BIGINT) AS seq, "
                 "CAST(NULL AS BIGINT) AS token, CAST(NULL AS TIMESTAMPTZ) AS ts_exchange, "
                 "CAST(NULL AS TIMESTAMPTZ) AS ts_recv, CAST(NULL AS DOUBLE) AS ltp, CAST(NULL AS BIGINT) AS volume_cum, "
                 "CAST(NULL AS BIGINT) AS ltq, CAST(NULL AS DOUBLE) AS prev_close, "
                 "CAST(NULL AS TIMESTAMPTZ) AS last_trade_time WHERE false"}
    # a safe symbol holds no glob character (_UNSAFE), so the folder name is its own pattern
    folder = "symbol=*" if symbol is None else f"symbol={safe_symbol(symbol)}"
    for kind in ("bars_1m", "ticks"):
        base = Path(root) / kind
        if base.is_dir() and any(base.glob(f"{folder}/date=*/{PART_NAME}")):
            glob = (base / folder / "date=*" / PART_NAME).as_posix().replace("'", "''")
            con.execute(f"CREATE VIEW {kind} AS SELECT * FROM read_parquet('{glob}', hive_partitioning=true, "
                        "union_by_name=true)")   # T-2275: older tick parts lack last_trade_time (null)
        else:
            con.execute(f"CREATE VIEW {kind} AS {empty[kind]}")
    return con
