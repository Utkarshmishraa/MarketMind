"""T-3302 (owner decision, 12 Nov 2026: "keep only what is required, or discard after, the data that is not needed"): the
retention policy of the raw capture day (``raw/date=<day>/raw-*.parquet``, collector.raw_capture).

Kept forever, never deleted by anything here:

* the raw ticks of every contract the lane picked, watched or alerted, and of every position: the collector's keep
  ledger (``capture/keep-<day>.json``: every token a position, an idea or Desk card, or a lane pick leased into the
  stream that day; collector.want tiers D, C, P) plus the contracts the day's signals, ideas and lane picks named and the
  day's positions (passed in by the job, backtest.tools.raw_retention);
* the raw ticks of every index (spot) and index future, and of every index option whose strike lies within
  ``near_money_pct`` of the underlying's traded range that day (the low-high of its futures and spot rows of the same
  raw day; an underlying with no such row keeps every option of it);
* the raw ticks of any row that cannot be judged: no instrument token, or a token the day's instrument list did not
  resolve;
* the 1-minute bars of everything captured (the engine's own bar builder, collector.raw_candles.candles_from_raw);
* the per-minute bid / ask / OI summary of everything captured (``minute_summary``);
* the instrument-master snapshots (market-data's daily lists; nothing here reads or writes them).

Everything else is raw ticks of the other contracts. They stay whole for ``keep_raw_sessions`` trading sessions
(shared.session.oldest_kept_session, the T-3028 counting rule). After that the day is REDUCED: the kept raw rows, the
bars and the summary are written to ``raw/date=<day>/reduced/`` and verified (each file re-read: rows as counted,
SHA-256 recorded; the kept rows equal the source rows of the kept tokens; every instrument with a valid row inside its bar builder's session has bars (a contract whose valid rows all lie before the
open, in an auction or after the close has none by design, counted in reduced.json), every instrument with a row has a summary). The original raw files are deleted only when BOTH hold:

1. the reduced copy re-verifies (every file matches its SHA-256 and row count in ``reduced.json``), and
2. the day's Kite archive (backtest.tools.kite_archive, the D: outbox) holds every original raw file with the same
   SHA-256 and the three reduced datasets with the same SHA-256, and Mirror-Archive.ps1's receipt says that manifest
   verified on the external drive (shared.contracts.archive_copy.mirrored_blocker): the owner's rule "data on D drive
   only to be deleted once a copy is done on external drive" (6 Nov 2026, T-3028).

A day whose keep list is incomplete (no keep ledger, an unreadable ideas or tracker store) is never reduced; it stays
whole and the record says why. Every run writes ``raw/retention.json`` (System > Storage shows it).
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

from shared.contracts.kite_names import INDEX_SPOT_NAMES

from .bars import IST
from .raw_capture import MANIFEST, RAW_DIR, _arrow_schema, _disk_free_mb, raw_day_dir, raw_day_files
from .telemetry import emitter
from shared.contracts.archive_copy import sha256_file

log = logging.getLogger("collector.raw_retention")
_emit = emitter(log)
UTC = timezone.utc

SCHEMA = "mm.raw_retention.v1"
REDUCED_SCHEMA = "mm.raw_reduced.v1"
KEEP_SCHEMA = "mm.raw_keep.v1"
REDUCED_DIR = "reduced"
RECORD = "retention.json"
KEPT_FILE = "kept-ticks.parquet"
BARS_FILE = "bars_1m.parquet"
SUMMARY_FILE = "minute_summary.parquet"
REDUCED_MANIFEST = "reduced.json"
# the archive dataset of each reduced file (backtest.tools.kite_archive copies them as they are)
ARCHIVE_DATASETS = {"kept": "raw_kept", "bars": "raw_bars_1m", "summary": "raw_minute_summary"}
FILES = {"kept": KEPT_FILE, "bars": BARS_FILE, "summary": SUMMARY_FILE}
KEEP_TIERS = ("D", "C", "P")      # collector.want tiers: D positions, C ideas and Desk cards, P lane (fast-pass) picks
GROUP_ROWS = 150_000              # raw rows held in memory at once while bars and summaries are built
BATCH_ROWS = 50_000               # rows per Parquet read batch
BUDGET_DAYS = 5                   # the disk budget's growth = the mean raw bytes of this many newest captured days
INDEX_ROOTS = frozenset(INDEX_SPOT_NAMES)
SPOT_TO_ROOT = {spot: root for root, spot in INDEX_SPOT_NAMES.items()}
_SCAN = ("token", "instrument_id", "tradingsymbol", "kind", "underlying", "strike", "ltp", "reject_reason")
_GROUP = ("seq", "token", "instrument_id", "kind", "recv_ts", "exchange_ts", "last_trade_ts", "ltp", "ltq", "volume", "close",
          "oi", "buy_qty", "sell_qty", "bid_px_1", "bid_qty_1", "ask_px_1", "ask_qty_1", "reject_reason")


# --- the keep ledger (written by the live collector) ------------------------------------------------------------------
def keep_path(root: Path, day: date) -> Path:
    return Path(root) / "capture" / f"keep-{day.isoformat()}.json"


class KeepLedger:
    """Every token leased into the stream for a position, an idea or Desk card, or a lane pick, per IST day. ``note``
    is memory only (it runs on the event loop inside ``Collector.want``); ``flush`` writes ``capture/keep-<day>.json``
    atomically (off the loop), merged with what an earlier process wrote that day."""

    def __init__(self, root: Path, clock: Callable[[], float] = time.time):
        self.root = Path(root)
        self._clock = clock
        self._lock = threading.Lock()
        self._days: Dict[str, Dict[int, Set[str]]] = {}
        self._dirty: Set[str] = set()

    def note(self, tokens: Iterable, tier: str, epoch: Optional[float] = None) -> None:
        tier = str(tier or "").upper()
        if tier not in KEEP_TIERS:
            return
        day = datetime.fromtimestamp(self._clock() if epoch is None else epoch, IST).date().isoformat()
        with self._lock:
            held = self._days.setdefault(day, {})
            for t in tokens:
                try:
                    t = int(t)
                except (TypeError, ValueError):
                    continue
                tiers = held.setdefault(t, set())
                if tier not in tiers:
                    tiers.add(tier)
                    self._dirty.add(day)

    def tokens(self, day: date, tier: str) -> Set[int]:
        """T-3531: the tokens noted under ``tier`` on ``day`` (memory and that day's written ledger together)."""
        tier = str(tier or "").upper()
        with self._lock:
            out = {t for t, tiers in self._days.get(day.isoformat(), {}).items() if tier in tiers}
        held, _why = load_keep(self.root, day)
        return out | {t for t, tiers in (held or {}).items() if tier in tiers}

    def flush(self) -> List[Path]:
        with self._lock:
            todo = {d: {t: set(v) for t, v in self._days[d].items()} for d in self._dirty}
            self._dirty.clear()
            today = datetime.fromtimestamp(self._clock(), IST).date().isoformat()
            for d in [d for d in self._days if d != today and d not in todo]:
                del self._days[d]
        written = []
        for day, tokens in todo.items():
            path = keep_path(self.root, date.fromisoformat(day))
            try:
                old = json.loads(path.read_text(encoding="utf-8")).get("tokens") or {}
            except (OSError, ValueError, AttributeError):
                old = {}
            for t, tiers in old.items():
                try:
                    tokens.setdefault(int(t), set()).update(str(x) for x in tiers)
                except (TypeError, ValueError):
                    continue
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps({"schema": KEEP_SCHEMA, "day": day, "tiers": list(KEEP_TIERS),
                                           "tokens": {str(t): sorted(v) for t, v in sorted(tokens.items())}},
                                          separators=(",", ":")), encoding="utf-8")
                os.replace(tmp, path)
                written.append(path)
            except OSError as exc:
                with self._lock:
                    self._dirty.add(day)                  # written again on the next flush
                log.warning("raw_keep_ledger_write_failed", extra={"log_event": "raw_keep_ledger_write_failed",
                                                                   "log_fields": {"error": type(exc).__name__}})
        return written


def load_keep(root: Path, day: date) -> Tuple[Optional[Dict[int, List[str]]], Optional[str]]:
    """({token: tiers}, None), or (None, why the day's keep ledger cannot be used)."""
    path = keep_path(root, day)
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
        return {int(t): list(v) for t, v in (body.get("tokens") or {}).items()}, None
    except FileNotFoundError:
        return None, f"no keep ledger for {day.isoformat()} ({path.name}): the watched contracts are unknown"
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        return None, f"the keep ledger {path.name} is unreadable ({type(exc).__name__})"


# --- which raw rows are kept forever ----------------------------------------------------------------------------------
def scan(files: List[Path]) -> Tuple[Dict[Optional[int], dict], Dict[str, Tuple[float, float]]]:
    """Per token: rows and identity; per index root: the (low, high) traded that day by its futures and spot rows."""
    import pyarrow.parquet as pq
    stats: Dict[Optional[int], dict] = {}
    ranges: Dict[str, List[float]] = {}
    for path in files:
        for batch in pq.ParquetFile(path).iter_batches(batch_size=BATCH_ROWS, columns=list(_SCAN)):
            cols = {n: batch.column(n).to_pylist() for n in _SCAN}
            for i, tok in enumerate(cols["token"]):
                s = stats.get(tok)
                if s is None:
                    s = stats[tok] = {"rows": 0, "instrument_id": None, "tradingsymbol": None, "kind": None,
                                      "underlying": None, "strike": None}
                s["rows"] += 1
                if s["instrument_id"] is None and cols["instrument_id"][i] is not None:
                    for k in ("instrument_id", "tradingsymbol", "kind", "underlying", "strike"):
                        s[k] = cols[k][i]
                kind, ltp = cols["kind"][i], cols["ltp"][i]
                if kind in ("FUT", "INDEX") and not cols["reject_reason"][i] and isinstance(ltp, (int, float)) and ltp > 0:
                    under = cols["underlying"][i] if kind == "FUT" else SPOT_TO_ROOT.get(cols["tradingsymbol"][i] or "")
                    if under in INDEX_ROOTS:
                        lo_hi = ranges.setdefault(under, [ltp, ltp])
                        lo_hi[0], lo_hi[1] = min(lo_hi[0], ltp), max(lo_hi[1], ltp)
    return stats, {k: (v[0], v[1]) for k, v in ranges.items()}


def keep_reasons(stats: Dict[Optional[int], dict], ranges: Dict[str, Tuple[float, float]],
                 ledger: Dict[int, List[str]], named: Set[str], near_money_pct: float) -> Dict[Optional[int], str]:
    """{token: why its raw rows are kept forever} (None = the rows with no token). A token not here is reduced."""
    keep: Dict[Optional[int], str] = {}
    named = {str(n).upper() for n in named}
    pct = float(near_money_pct) / 100.0
    for tok, s in stats.items():
        sym = (s.get("tradingsymbol") or "").upper()
        if tok is None:
            keep[tok] = "no instrument token: cannot be judged"
        elif s.get("instrument_id") is None:
            keep[tok] = "not in the day's instrument list: cannot be judged"
        elif tok in ledger:
            keep[tok] = "leased for a position, an idea or Desk card, or a lane pick (" + ",".join(ledger[tok]) + ")"
        elif sym in named:
            keep[tok] = "named by a signal, an idea, a lane pick or a position"
        elif s.get("kind") == "INDEX":
            keep[tok] = "index"
        elif s.get("underlying") in INDEX_ROOTS and s.get("kind") == "FUT":
            keep[tok] = "index future"
        elif s.get("underlying") in INDEX_ROOTS and s.get("kind") == "OPT":
            span = ranges.get(s["underlying"])
            strike = s.get("strike")
            if span is None or strike is None:
                keep[tok] = "index option: no underlying price that day, so every strike is kept"
            elif span[0] * (1 - pct) <= float(strike) <= span[1] * (1 + pct):
                keep[tok] = f"index option within {near_money_pct:g}% of the day's range"
    return keep


# --- reduction ------------------------------------------------------------------------------------------------------


def _bars_schema(pa):
    return pa.schema([("instrument", pa.string()), ("token", pa.int64()), ("ts_open", pa.timestamp("us", tz="UTC")),
                      ("o", pa.float64()), ("h", pa.float64()), ("l", pa.float64()), ("c", pa.float64()),
                      ("v", pa.int64()), ("n_ticks", pa.int64()), ("complete", pa.bool_())])


SUMMARY_LAST = ("ltp", "volume", "oi", "bid_px_1", "bid_qty_1", "ask_px_1", "ask_qty_1", "buy_qty", "sell_qty")


def _summary_schema(pa):
    cols = [("instrument", pa.string()), ("token", pa.int64()), ("minute", pa.timestamp("us", tz="UTC")),
            ("packets", pa.int64()), ("valid", pa.int64())]
    types = {"ltp": pa.float64(), "bid_px_1": pa.float64(), "ask_px_1": pa.float64()}
    cols += [(f"{k}_last", types.get(k, pa.int64())) for k in SUMMARY_LAST]
    cols += [("oi_min", pa.int64()), ("oi_max", pa.int64()), ("spread_min", pa.float64()), ("spread_max", pa.float64())]
    return pa.schema(cols)


def _ts(v) -> Optional[datetime]:
    from .raw_candles import _dt
    return _dt(v)


def minute_summary(rows: List[dict]) -> List[dict]:
    """Per instrument and exchange minute (receive time when the packet had none): packets, valid packets, the last
    value of each quote field, the OI low / high and the best bid-offer spread low / high. One order: exchange time,
    receive time, sequence, so the same raw rows always give the same summary."""
    keyed = []
    for r in rows:
        if r.get("token") is None:
            continue
        at = _ts(r.get("exchange_ts")) or _ts(r.get("recv_ts"))
        if at is None:
            continue
        keyed.append((int(r["token"]), at, _ts(r.get("recv_ts")) or at, int(r.get("seq") or 0), r))
    keyed.sort(key=lambda x: x[:4])
    out: Dict[Tuple[int, datetime], dict] = {}
    for tok, at, _recv, _seq, r in keyed:
        minute = at.replace(second=0, microsecond=0)
        row = out.get((tok, minute))
        if row is None:
            row = out[(tok, minute)] = {"instrument": r.get("instrument_id") or f"token:{tok}", "token": tok,
                                        "minute": minute, "packets": 0, "valid": 0, "oi_min": None, "oi_max": None,
                                        "spread_min": None, "spread_max": None,
                                        **{f"{k}_last": None for k in SUMMARY_LAST}}
        row["packets"] += 1
        ltp = r.get("ltp")
        if not r.get("reject_reason") and isinstance(ltp, (int, float)) and ltp > 0:
            row["valid"] += 1
        for k in SUMMARY_LAST:
            if r.get(k) is not None:
                row[f"{k}_last"] = r[k]
        oi = r.get("oi")
        if oi is not None:
            row["oi_min"] = oi if row["oi_min"] is None else min(row["oi_min"], oi)
            row["oi_max"] = oi if row["oi_max"] is None else max(row["oi_max"], oi)
        bid, ask = r.get("bid_px_1"), r.get("ask_px_1")
        if isinstance(bid, (int, float)) and isinstance(ask, (int, float)) and bid > 0 and ask > 0:
            spread = round(ask - bid, 6)
            row["spread_min"] = spread if row["spread_min"] is None else min(row["spread_min"], spread)
            row["spread_max"] = spread if row["spread_max"] is None else max(row["spread_max"], spread)
    return [out[k] for k in sorted(out)]


def _groups(stats: Dict[Optional[int], dict], limit: int) -> List[Set[int]]:
    groups: List[Set[int]] = []
    current: Set[int] = set()
    held = 0
    for tok in sorted(t for t in stats if t is not None):
        n = stats[tok]["rows"]
        if current and held + n > limit:
            groups.append(current)
            current, held = set(), 0
        current.add(tok)
        held += n
    if current:
        groups.append(current)
    return groups


def _filtered(files: List[Path], tokens: Set[int], columns, keep_null: bool = False):
    """The record batches of ``files`` whose token is in ``tokens`` (and the rows with no token when ``keep_null``)."""
    import pyarrow as pa
    import pyarrow.compute as pc
    values = pa.array(sorted(tokens), type=pa.int64())
    for path in files:
        for batch in pq_file(path).iter_batches(batch_size=BATCH_ROWS, columns=columns):
            mask = pc.is_in(batch.column("token"), value_set=values)
            if keep_null:
                mask = pc.or_kleene(mask, pc.is_null(batch.column("token")))
            mask = pc.fill_null(mask, False)
            part = batch.filter(mask)
            if part.num_rows:
                yield part


def pq_file(path: Path):
    import pyarrow.parquet as pq
    return pq.ParquetFile(path)


def reduce_day(root: Path, day: date, keep: Dict[Optional[int], str], stats: Dict[Optional[int], dict],
               files: List[Path], policy: dict, group_rows: int = GROUP_ROWS) -> dict:
    """Write and verify ``raw/date=<day>/reduced/`` (kept raw rows, 1-minute bars, per-minute summary, reduced.json).
    Written into a temporary folder and renamed only once every check passed; raises ValueError on a failed check (the
    temporary folder is removed and the original raw files are untouched)."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    from .raw_candles import candles_from_raw, instruments_that_can_form_a_bar
    day_dir = raw_day_dir(root, day)
    tmp = day_dir / f".{REDUCED_DIR}.tmp"
    final = day_dir / REDUCED_DIR
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        source = [{"file": p.name, "rows": pq.ParquetFile(p).metadata.num_rows, "bytes": p.stat().st_size,
                   "sha256": sha256_file(p)} for p in files]
        source_rows = sum(s["rows"] for s in source)
        if source_rows != sum(s["rows"] for s in stats.values()):
            raise ValueError(f"raw day {day}: {source_rows} rows in the files, {sum(s['rows'] for s in stats.values())} scanned")
        # 1. the kept raw rows, every column as stored
        schema = _arrow_schema(pa)
        kept_tokens = {t for t in keep if t is not None}
        kept_rows = 0
        with pq.ParquetWriter(tmp / KEPT_FILE, schema, compression="zstd") as writer:
            for part in _filtered(files, kept_tokens, None, keep_null=None in keep):
                writer.write_table(pa.Table.from_batches([part]).cast(schema))
                kept_rows += part.num_rows
        expected_kept = sum(stats[t]["rows"] for t in keep)
        if kept_rows != expected_kept:
            raise ValueError(f"raw day {day}: {kept_rows} kept rows written, {expected_kept} expected")
        # 2. bars and summary of every instrument, a group of tokens at a time (bounded memory)
        bars_schema, summary_schema = _bars_schema(pa), _summary_schema(pa)
        bar_rows = summary_rows = 0
        bar_instruments: Set[str] = set()
        valid_instruments: Set[str] = set()
        can_bar: Set[str] = set()
        summary_tokens: Set[int] = set()
        with pq.ParquetWriter(tmp / BARS_FILE, bars_schema, compression="zstd") as bw, \
                pq.ParquetWriter(tmp / SUMMARY_FILE, summary_schema, compression="zstd") as sw:
            for group in _groups(stats, group_rows):
                rows: List[dict] = []
                for part in _filtered(files, group, list(_GROUP)):
                    rows.extend(part.to_pylist())
                token_of = {}
                for r in rows:
                    key = r.get("instrument_id") or f"token:{int(r['token'])}"
                    token_of.setdefault(key, int(r["token"]))
                    ltp = r.get("ltp")
                    if not r.get("reject_reason") and ltp and r.get("recv_ts") is not None:
                        valid_instruments.add(key)
                can_bar |= instruments_that_can_form_a_bar(rows)
                out = []
                for key, series in candles_from_raw(rows, ("1m",)).items():
                    for b in series["1m"]:
                        out.append({"instrument": key, "token": token_of.get(key), "ts_open": b.ts_open.astimezone(UTC),
                                    "o": b.o, "h": b.h, "l": b.l, "c": b.c,
                                    "v": int(b.v) if b.v is not None else None, "n_ticks": int(b.n_ticks),
                                    "complete": bool(b.complete)})
                    if series["1m"]:
                        bar_instruments.add(key)
                if out:
                    bw.write_table(pa.Table.from_pylist(out, schema=bars_schema))
                    bar_rows += len(out)
                summary = minute_summary(rows)
                if summary:
                    sw.write_table(pa.Table.from_pylist(summary, schema=summary_schema))
                    summary_rows += len(summary)
                    summary_tokens |= {r["token"] for r in summary}
                del rows
        no_bars = sorted(valid_instruments - bar_instruments)
        # T-4245: a contract whose valid rows lie all outside the bar builder's session (before the open, in an auction,
        # after the close, or with an exchange time that is no session time) has no bar BY DESIGN: it is recorded, and
        # it does not stop the day. One that could form a bar (a valid row inside its session) and has none is a real
        # failure and stops the day, as before.
        missing = [k for k in no_bars if k in can_bar]
        if missing:
            raise ValueError(f"raw day {day}: {len(missing)} instruments with valid rows have no bar ({missing[:3]})")
        by_design = [k for k in no_bars if k not in can_bar]
        no_summary = sorted(t for t in stats if t is not None and t not in summary_tokens)
        if no_summary:
            raise ValueError(f"raw day {day}: {len(no_summary)} instruments have no minute summary ({no_summary[:3]})")
        counted = {"kept": kept_rows, "bars": bar_rows, "summary": summary_rows}
        written = {}
        for name, fname in FILES.items():
            path = tmp / fname
            held = pq.ParquetFile(path).metadata.num_rows
            if held != counted[name]:
                raise ValueError(f"raw day {day}: {fname} re-reads {held} rows, {counted[name]} written")
            written[name] = {"file": fname, "dataset": ARCHIVE_DATASETS[name], "rows": held,
                             "bytes": path.stat().st_size, "sha256": sha256_file(path)}
        record = {"schema": REDUCED_SCHEMA, "day": day.isoformat(), "policy": policy, "source": source,
                  "source_rows": source_rows, "files": written,
                  "kept": {"tokens": len(keep), "rows": kept_rows,
                           "reasons": {("none" if t is None else str(t)): r for t, r in sorted(
                               keep.items(), key=lambda kv: (kv[0] is not None, kv[0] or 0))}},
                  "reduced": {"tokens": sum(1 for t in stats if t not in keep),
                              "rows": source_rows - kept_rows},
                  "instruments": {"with_rows": sum(1 for t in stats if t is not None),
                                  "with_bars": len(bar_instruments), "no_bar_by_design": len(by_design),
                                  "no_bar_by_design_sample": by_design[:20]},
                  "checks": "every file re-read with its rows; kept rows = the kept tokens' source rows; every "
                            "instrument with a valid row inside its bar session has bars (one with valid rows only outside "
                            "it is no bar by design, counted); every instrument with a row has a minute summary",
                  "written_at": datetime.now(UTC).isoformat()}
        (tmp / REDUCED_MANIFEST).write_text(json.dumps(record, indent=1), encoding="utf-8")
        shutil.rmtree(final, ignore_errors=True)
        os.replace(tmp, final)
        return record
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def read_reduced(root: Path, day: date) -> Optional[dict]:
    try:
        return json.loads((raw_day_dir(root, day) / REDUCED_DIR / REDUCED_MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def reduced_blocker(root: Path, day: date, record: Optional[dict]) -> Optional[str]:
    """Why the day's reduced copy cannot stand in for the original now, or None (every file matches its SHA-256 and
    rows, and every original raw file of the day is one the reduced copy was made from, unchanged in size)."""
    import pyarrow.parquet as pq
    if not record or record.get("schema") != REDUCED_SCHEMA:
        return "no verified reduced copy"
    folder = raw_day_dir(root, day) / REDUCED_DIR
    for name, entry in (record.get("files") or {}).items():
        path = folder / str(entry.get("file") or "")
        if not path.is_file():
            return f"the reduced {name} file is missing"
        if sha256_file(path) != entry.get("sha256") or pq.ParquetFile(path).metadata.num_rows != entry.get("rows"):
            return f"the reduced {name} file does not match its checksum or rows"
    if set(record.get("files") or {}) != set(FILES):
        return "the reduced copy lacks a dataset"
    made_from = {s["file"]: s for s in record.get("source") or []}
    for path in raw_day_files(root, day):
        src = made_from.get(path.name)
        if src is None:
            return f"{path.name} is not in the reduced copy (written after it): reduce the day again"
        if path.stat().st_size != src.get("bytes"):
            return f"{path.name} changed after the reduced copy was made"
    return None


def archive_blocker(day: date, record: dict, outbox: Optional[Path] = None) -> Optional[str]:
    """Why the day's originals may not leave the live store yet, or None: the Kite archive day on D: holds every
    original raw file and every reduced file with the same SHA-256, and its external-drive receipt verifies that
    manifest (shared.contracts.archive_copy.mirrored_blocker)."""
    from shared.contracts.archive_copy import day_folder, mirrored_blocker
    folder = day_folder(day, outbox)
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return f"no archive of {folder.name} on D: yet"
    listed = [f for f in manifest.get("files") or [] if isinstance(f, dict)]
    external = [f for f in manifest.get("external_only") or [] if isinstance(f, dict)]
    raw = {Path(str(f.get("file") or "")).name: f.get("sha256") for f in listed + external
           if f.get("dataset") == "raw_ticks"}
    for src in record.get("source") or []:
        if raw.get(src["file"]) != src["sha256"]:
            return f"the archive of {folder.name} does not hold {src['file']} unchanged"
    by_set = {f.get("dataset"): f for f in listed}
    for name, entry in (record.get("files") or {}).items():
        held = by_set.get(entry.get("dataset"))
        if not held or held.get("sha256") != entry.get("sha256"):
            return f"the archive of {folder.name} does not hold the reduced {name} copy yet"
    return mirrored_blocker(folder, manifest)


# --- the nightly run --------------------------------------------------------------------------------------------------
def raw_days(root: Path) -> List[date]:
    base = Path(root) / RAW_DIR
    out = []
    for d in sorted(base.glob("date=*")) if base.is_dir() else []:
        try:
            out.append(date.fromisoformat(d.name.split("=", 1)[1]))
        except ValueError:
            continue
    return out


def apply(root: Path, today: date, keep_sessions: int, near_money_pct: float,
          sources: Callable[[date], Tuple[Optional[Set[str]], Optional[str]]], *, outbox: Optional[Path] = None,
          now: Callable[[], datetime] = lambda: datetime.now(UTC), group_rows: int = GROUP_ROWS,
          dry_run: bool = False) -> dict:
    """The retention run. ``sources(day)`` -> (tradingsymbols the day's signals, ideas, lane picks and positions named,
    None) or (None, why they cannot be read). A day older than ``keep_sessions`` trading sessions is reduced (once),
    then its originals are deleted only behind the two checks of the module docstring. 0 = keep everything whole.
    T-4339 ``dry_run``: read-only report of the same run: nothing is reduced, deleted or recorded; ``would_reduce`` holds
    per day the tokens and raw rows kept forever versus reduced, ``would_remove`` the days whose originals would go."""
    import shared.session
    root = Path(root)
    cutoff = shared.session.oldest_kept_session(today, keep_sessions) if keep_sessions else None
    reduced, removed, kept, failed = [], [], {}, []
    would_reduce: Dict[str, dict] = {}
    for day in raw_days(root):
        if cutoff is None or day >= cutoff:
            continue
        iso = day.isoformat()
        files = raw_day_files(root, day)
        record = read_reduced(root, day)
        try:
            if files and (record is None or reduced_blocker(root, day, record)):
                ledger, why = load_keep(root, day)
                named, why_named = sources(day)
                if ledger is None or named is None:
                    kept[iso] = f"kept whole: {why or why_named}"
                    continue
                stats, ranges = scan(files)
                keep = keep_reasons(stats, ranges, ledger, named, near_money_pct)
                if dry_run:
                    would_reduce[iso] = {
                        "kept_tokens": sum(1 for t in stats if t in keep), "reduced_tokens": sum(1 for t in stats if t not in keep),
                        "kept_rows": sum(v["rows"] for t, v in stats.items() if t in keep),
                        "reduced_rows": sum(v["rows"] for t, v in stats.items() if t not in keep),
                        "raw_bytes": sum(f.stat().st_size for f in files)}
                    continue
                record = reduce_day(root, day, keep, stats, files,
                                    {"keep_raw_sessions": int(keep_sessions), "near_money_pct": float(near_money_pct),
                                     "keep_tiers": list(KEEP_TIERS)}, group_rows)
                reduced.append(iso)
            if not files:
                continue
            reason = reduced_blocker(root, day, record) or archive_blocker(day, record, outbox)
            if reason:
                kept[iso] = f"originals kept: {reason}"
                continue
            if dry_run:
                removed.append(iso)
                continue
            safe = raw_day_dir(root, day).resolve()
            for path in files:
                if path.is_symlink() or not path.resolve().is_relative_to(safe):
                    raise ValueError("unsafe retention target")
                path.unlink()
            _note_manifest(root, day, record)
            removed.append(iso)
        except Exception as exc:
            failed.append({"day": iso, "error": f"{type(exc).__name__}: {str(exc)[:200]}"})
    if dry_run:
        return {"schema": SCHEMA, "dry_run": True, "day": today.isoformat(), "keep_raw_sessions": int(keep_sessions),
                "near_money_pct": float(near_money_pct), "oldest_kept": cutoff.isoformat() if cutoff else None,
                "would_reduce": would_reduce, "would_remove": removed, "kept": kept, "failed": failed}
    record_out = {"schema": SCHEMA, "at": now().astimezone(UTC).isoformat(), "day": today.isoformat(),
                  "keep_raw_sessions": int(keep_sessions), "near_money_pct": float(near_money_pct),
                  "oldest_kept": cutoff.isoformat() if cutoff else None, "reduced": reduced, "removed": removed,
                  "kept": kept, "ok": not failed,
                  # System > Storage shows these lines (storage_survey last_cleanup reads "failed")
                  "failed": failed}
    base = root / RAW_DIR
    base.mkdir(parents=True, exist_ok=True)
    tmp = base / (RECORD + ".tmp")
    tmp.write_text(json.dumps(record_out, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, base / RECORD)
    _emit("raw_retention_run", reduced=len(reduced), removed=len(removed), kept=len(kept), failed=len(failed))
    return record_out


def _note_manifest(root: Path, day: date, record: dict) -> None:
    path = raw_day_dir(root, day) / MANIFEST
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        manifest = {"day": day.isoformat(), "files": []}
    manifest["retention"] = (f"reduced (T-3302): the original raw files were removed after the reduced copy verified and "
                             f"the archive held both on D: and the external drive; kept raw rows, 1-minute bars and "
                             f"the per-minute summary are in {REDUCED_DIR}/")
    manifest["originals_removed_at"] = datetime.now(UTC).isoformat()
    manifest["originals"] = record.get("source") or []
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    os.replace(tmp, path)


# --- the disk budget (System warning) ---------------------------------------------------------------------------------
def day_bytes(root: Path, days: int = BUDGET_DAYS) -> Optional[float]:
    """Mean raw Parquet bytes of the newest ``days`` captured days (their _manifest.json), or None when none."""
    sizes = []
    for day in reversed(raw_days(root)):
        try:
            manifest = json.loads((raw_day_dir(root, day) / MANIFEST).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        total = sum(int(f.get("bytes") or 0) for f in manifest.get("originals") or manifest.get("files") or [])
        if total:
            sizes.append(total)
        if len(sizes) >= days:
            break
    return sum(sizes) / len(sizes) if sizes else None


def disk_budget(root: Path, *, outbox: Optional[Path], keep_sessions: int, warn_days: int, act_days: int,
                floor_mb: float, free_mb: Callable[[Path], Optional[float]] = _disk_free_mb) -> dict:
    """How many trading days of raw capture the disks still hold at the measured growth. The data disk (the Docker
    volume) holds the live raw days and the D: outbox their archive copy; the external drive (E:) is read from
    Mirror-Archive.ps1's ``mirror_status.json`` (``target_free_gb``). ``level``: act when a disk holds fewer than
    ``act_days`` days, check under ``warn_days``, else ok; ``lines`` say it in plain words."""
    per_day = day_bytes(root)
    disks = {"data disk": free_mb(Path(root))}
    status_at = None
    if outbox is not None:
        disks["D: archive"] = free_mb(Path(outbox))
        try:
            status = json.loads((Path(outbox) / "mirror_status.json").read_text(encoding="utf-8-sig"))
            gb = status.get("target_free_gb")
            disks["external drive"] = float(gb) * 1024 if isinstance(gb, (int, float)) else None
            status_at = status.get("at")
        except (OSError, ValueError, AttributeError):
            disks["external drive"] = None
    level, lines, rows = "ok", [], {}
    for name, free in disks.items():
        if free is None or not per_day:
            rows[name] = {"free_mb": free, "days_left": None}
            continue
        usable = max(0.0, free - (float(floor_mb) if name == "data disk" else 0.0))
        days_left = int(usable // (per_day / 1_048_576))
        rows[name] = {"free_mb": round(free, 1), "days_left": days_left}
        if days_left < act_days:
            level = "act"
            lines.append(f"the {name} holds only about {days_left} more days of raw capture: free space now")
        elif days_left < warn_days:
            level = "check" if level == "ok" else level
            lines.append(f"the {name} holds about {days_left} more days of raw capture")
    return {"schema": "mm.raw_disk_budget.v1", "level": level, "lines": lines, "disks": rows,
            "per_day_mb": None if not per_day else round(per_day / 1_048_576, 1), "keep_raw_sessions": int(keep_sessions),
            "warn_days": int(warn_days), "act_days": int(act_days), "external_status_at": status_at,
            "basis": f"the mean raw Parquet size of the newest {BUDGET_DAYS} captured days; each day is also archived "
                     "once on D: and once on the external drive"}
