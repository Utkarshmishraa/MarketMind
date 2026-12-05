"""MVP-004 / 005 / 007 / 008 (owner 11 Nov 2026): every Kite WebSocket packet stored raw, before any transformation,
then made a normalised, identity-resolved Parquet day; and the capture health that tells a data failure from a quiet
market.

Raw spool. Each packet the ticker hands over (every token, every mode, a packet the engine rejects too) is appended as
one NDJSON line ``[seq, recv_us, conn, packet]`` to ``<data root>/raw_spool/<IST day>/raw-<HH>-g<gen>.ndjson.gz``
(gzip level 1, flushed with a sync point after every batch, so a crash keeps every line written before it):
``packet`` is pykiteconnect's dict as received, its datetimes written as UTC epoch microseconds (keys in
``TIME_KEYS``); nothing is dropped, renamed or validated. Kite's packet modes and their fields: "ltp: Packet contains
only the last traded price (8 bytes)", "quote: ... several fields excluding market depth (44 bytes)", "full: ... several
fields including market depth (184 bytes)", indices "have fewer fields"; full-mode depth is "five [64 - 124] bid
entries and five [124 - 184] offer entries" (Kite Connect v3 WebSocket, https://kite.trade/docs/connect/v3/websocket/,
retrieved 11 Nov 2026); the dict keys are pykiteconnect's (``KiteTicker._parse_binary``).

Raw day. ``compact_day`` turns each closed spool file into ``raw/date=<day>/<same stem>.parquet`` (zstd) with the
normalised schema ``RAW_SCHEMA`` (one column per Kite field, the five depth levels flattened, the canonical identity of
the token resolved against THAT day's instrument list, the feed mode and the fields the packet carried; any key this
code does not know goes whole into ``extra``, so the row is lossless: ``to_packet`` rebuilds the packet). The spool file
is removed only after its Parquet file re-reads with exactly as many rows as the spool had valid lines (a format move,
not a deletion of data). The only rule that removes anything from ``raw/`` is the T-3302 retention policy
(collector.raw_retention, run by the jobs chain): no other clean-up, prune or keep rule touches it
(tests: test_mvp_raw_capture.py, test_t3302_raw_retention.py).

Health. ``CaptureHealth`` counts per token and per minute what arrived: expected vs subscribed vs received instruments,
last update per instrument, the update rate, session minutes with no packet at all, reconnects, storage lag, write
failures, duplicates and out-of-order exchange times, and says in plain words whether this is a data failure (act) or
a quiet market (fine).
"""
from __future__ import annotations

import gzip
import json
import logging
import math
import os
import shutil
import threading
import time
import zlib
from collections import deque
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .bars import IST
from .telemetry import emitter

log = logging.getLogger("collector.raw_capture")
_emit = emitter(log)
UTC = timezone.utc
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

SCHEMA = "mm.raw_tick.v1"
SPOOL_DIR = "raw_spool"
RAW_DIR = "raw"
MANIFEST = "_manifest.json"
TIME_KEYS = ("exchange_timestamp", "last_trade_time")
DEPTH_LEVELS = 5                      # Kite full mode: five bid and five offer entries (doc above)
SEQ_BLOCK = 1_000_000_000             # seq = writer generation (epoch seconds) x SEQ_BLOCK + n: unique, rising
COMPACT_BATCH = 20_000                # spool records per Parquet row group while compacting (the collector has 1 GB)
RATE_WINDOW_S = 60.0                  # the update rate is packets over this trailing window
RECENT_FAILURE_S = 600.0              # a write failure / refusal / drop this recent is a data failure now (act)
DISK_CHECK_EVERY_S = 30.0             # how often the writer re-reads the free disk space

# Kite packet key -> (column, arrow type). Order = column order. Unknown keys go to ``extra``.
SCALARS = (("tradable", "tradable", "bool"), ("mode", "mode", "string"), ("last_price", "ltp", "float64"),
           ("last_traded_quantity", "ltq", "int64"), ("average_traded_price", "atp", "float64"),
           ("volume_traded", "volume", "int64"), ("total_buy_quantity", "buy_qty", "int64"),
           ("total_sell_quantity", "sell_qty", "int64"), ("change", "change", "float64"),
           ("oi", "oi", "int64"), ("oi_day_high", "oi_day_high", "int64"), ("oi_day_low", "oi_day_low", "int64"))
OHLC = ("open", "high", "low", "close")
IDENTITY = (("instrument_id", "string"), ("exchange", "string"), ("segment", "string"), ("tradingsymbol", "string"),
            ("underlying", "string"), ("kind", "string"), ("expiry", "string"), ("strike", "float64"),
            ("option_type", "string"))
_KNOWN = {"instrument_token", "depth", "ohlc", *TIME_KEYS, *(k for k, _c, _t in SCALARS)}


def _us(value) -> Optional[int]:
    if not isinstance(value, datetime):
        return None
    dt = value.astimezone(UTC)          # naive = host local, as KiteTicker hands it (collector._utc does the same)
    return (dt - _EPOCH) // timedelta(microseconds=1)


def _jsonable(v):
    if isinstance(v, datetime):
        return _us(v)
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, (str, int, float, bool, type(None))):
        return v
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    return str(v)


def payload(packet) -> str:
    """The packet as JSON (its datetimes as UTC epoch microseconds); encoded once per packet and reused for the line
    and the duplicate check. A packet that is not a dict is kept too (as received, stringified where it must be)."""
    return json.dumps(_jsonable(packet), separators=(",", ":"), allow_nan=False)


def encode(seq: int, recv_us: int, conn: int, packet, body: Optional[str] = None) -> str:
    """One spool line ``[seq, recv_us, conn, packet]``."""
    return f"[{int(seq)},{int(recv_us)},{int(conn)},{payload(packet) if body is None else body}]"


def decode(line: str) -> Tuple[int, int, int, object]:
    a = json.loads(line)
    if not isinstance(a, list) or len(a) != 4:
        raise ValueError("bad raw spool record")
    return int(a[0]), int(a[1]), int(a[2]), a[3]


def fields_of(packet) -> str:
    """Which Kite fields the packet carried ('|'-joined, sorted; depth as depth.buy/depth.sell)."""
    if not isinstance(packet, dict):
        return ""
    keys = set(packet) - {"depth", "ohlc"}
    keys |= {f"ohlc.{k}" for k in (packet.get("ohlc") or {})} if isinstance(packet.get("ohlc"), dict) else set()
    depth = packet.get("depth") if isinstance(packet.get("depth"), dict) else {}
    keys |= {f"depth.{side}" for side in depth}
    return "|".join(sorted(keys))


# --- the normalised row ----------------------------------------------------------------------------------------------
def columns() -> List[Tuple[str, str]]:
    """(name, arrow type) of RAW_SCHEMA, in order."""
    cols = [("seq", "int64"), ("conn", "int8"), ("token", "int64"), *IDENTITY, ("recv_ts", "ts"),
            ("exchange_ts", "ts"), ("last_trade_ts", "ts")]
    cols += [(c, t) for _k, c, t in SCALARS]
    cols += [(k, "float64") for k in OHLC]
    for side in ("bid", "ask"):
        for n in range(1, DEPTH_LEVELS + 1):
            cols += [(f"{side}_px_{n}", "float64"), (f"{side}_qty_{n}", "int64"), (f"{side}_orders_{n}", "int64")]
    cols += [("fields", "string"), ("extra", "string"), ("reject_reason", "string")]
    return cols


def _int(v) -> Optional[int]:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v == int(v) else None


def _flt(v) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def normalise(seq: int, recv_us: int, conn: int, packet, identity=None) -> dict:
    """One RAW_SCHEMA row. ``identity``: the day's IdentityBook (collector.instruments) or None. Values that do not fit
    their column (a string price, a 6th depth level, an unknown key) go to ``extra`` unchanged: nothing is lost."""
    from .collector import tick_reject_reason
    p = packet if isinstance(packet, dict) else {}
    extra: dict = {} if isinstance(packet, dict) else {"_packet": packet}
    row: dict = {"seq": seq, "conn": conn, "token": _int(p.get("instrument_token")),
                 "recv_ts": recv_us}
    if p.get("instrument_token") is not None and row["token"] is None:
        extra["instrument_token"] = p.get("instrument_token")
    inst = identity.get(row["token"]) if identity is not None and row["token"] is not None else None
    for name, _t in IDENTITY:
        row[name] = getattr(inst, name) if inst is not None else None
    for key, col in (("exchange_timestamp", "exchange_ts"), ("last_trade_time", "last_trade_ts")):
        v = p.get(key)
        row[col] = _int(v)
        if v is not None and row[col] is None:
            extra[key] = v
    for key, col, typ in SCALARS:
        v = p.get(key)
        if typ == "bool":
            row[col] = v if isinstance(v, bool) else None
        elif typ == "string":
            row[col] = v if isinstance(v, str) else None
        elif typ == "int64":
            row[col] = _int(v)
        else:
            row[col] = _flt(v)
        if v is not None and row[col] is None:
            extra[key] = v
    ohlc = p.get("ohlc")
    for k in OHLC:
        row[k] = _flt(ohlc.get(k)) if isinstance(ohlc, dict) else None
    if ohlc is not None and (not isinstance(ohlc, dict) or any(
            (k not in OHLC) or (v is not None and _flt(v) is None) for k, v in ohlc.items())):
        extra["ohlc"] = ohlc
    depth = p.get("depth")
    clean = isinstance(depth, dict) and set(depth) <= {"buy", "sell"}
    for kite_side, side in (("buy", "bid"), ("sell", "ask")):
        levels = depth.get(kite_side) if isinstance(depth, dict) else None
        if levels is not None and (not isinstance(levels, list) or len(levels) > DEPTH_LEVELS):
            clean = False
        for n in range(1, DEPTH_LEVELS + 1):
            lv = levels[n - 1] if isinstance(levels, list) and len(levels) >= n and isinstance(levels[n - 1], dict) else {}
            if lv and (set(lv) - {"price", "quantity", "orders"} or _flt(lv.get("price")) is None
                       or _int(lv.get("quantity")) is None or _int(lv.get("orders")) is None):
                clean = False
            row[f"{side}_px_{n}"] = _flt(lv.get("price"))
            row[f"{side}_qty_{n}"] = _int(lv.get("quantity"))
            row[f"{side}_orders_{n}"] = _int(lv.get("orders"))
    if depth is not None and not clean:
        extra["depth"] = depth
        for side in ("bid", "ask"):
            for n in range(1, DEPTH_LEVELS + 1):
                row[f"{side}_px_{n}"] = row[f"{side}_qty_{n}"] = row[f"{side}_orders_{n}"] = None
    if isinstance(depth, dict) and not depth:
        extra["depth"] = depth                       # an empty depth leaves no field name: kept as it came
    if isinstance(ohlc, dict) and not ohlc:
        extra["ohlc"] = ohlc
    for k, v in p.items():
        if k not in _KNOWN:
            extra[k] = v
    row["fields"] = fields_of(packet)
    row["extra"] = json.dumps(_jsonable(extra), separators=(",", ":"), sort_keys=True) if extra else None
    row["reject_reason"] = tick_reject_reason(packet)
    return row


def to_packet(row: dict) -> object:
    """The packet a normalised row came from (the losslessness check of the tests and of ``verify_day``)."""
    extra = json.loads(row["extra"]) if row.get("extra") else {}
    if "_packet" in extra:
        return extra["_packet"]
    fields = set((row.get("fields") or "").split("|")) - {""}
    out: dict = {}
    if "instrument_token" in fields:
        out["instrument_token"] = row.get("token")
    for key, col in (("exchange_timestamp", "exchange_ts"), ("last_trade_time", "last_trade_ts")):
        if key in fields:
            out[key] = row.get(col)
    for key, col, _t in SCALARS:
        if key in fields:
            out[key] = row.get(col)
    ohlc_keys = [f.split(".", 1)[1] for f in fields if f.startswith("ohlc.")]
    if "ohlc" not in extra and ("ohlc" in fields or ohlc_keys):
        out["ohlc"] = {k: row.get(k) for k in sorted(ohlc_keys)}
    sides = [f.split(".", 1)[1] for f in fields if f.startswith("depth.")]
    if "depth" not in extra and sides:
        depth = {}
        for kite_side, side in (("buy", "bid"), ("sell", "ask")):
            if kite_side not in sides:
                continue
            levels = []
            for n in range(1, DEPTH_LEVELS + 1):
                if row.get(f"{side}_px_{n}") is None and row.get(f"{side}_qty_{n}") is None:
                    continue
                levels.append({"quantity": row[f"{side}_qty_{n}"], "price": row[f"{side}_px_{n}"],
                               "orders": row[f"{side}_orders_{n}"]})
            depth[kite_side] = levels
        out["depth"] = depth
    out.update(extra)
    return out


# --- the raw spool writer -----------------------------------------------------------------------------------------------
class RawSpool:
    """Append-only, thread-safe raw packet spool: one file per IST hour of receive time and writer generation. A write
    failure or a disk below ``min_free_mb`` is counted (``write_failures`` / ``refused_disk``), never raised into
    capture: the health block turns it into an act-now line."""

    def __init__(self, root: Path, *, min_free_mb: float = 0.0, fsync_every_s: float = 1.0,
                 clock: Callable[[], float] = time.time, free_mb: Optional[Callable[[Path], Optional[float]]] = None):
        self.root = Path(root)
        self.min_free_mb = float(min_free_mb)
        self.fsync_every_s = float(fsync_every_s)
        self._clock = clock
        self._free_mb = free_mb or raw_disk_free_mb   # 16 Nov 2026: the host drive counts too (raw_disk_free_mb)
        self._lock = threading.Lock()
        self._fh = None
        self._gz = None
        self._path: Optional[Path] = None
        self._day: Optional[date] = None
        self._gen = 0
        self._seq = 0
        self._dirty = False
        self._last_fsync = clock()
        self._disk_checked = -1e18
        self._disk_ok = True
        self.free_mb: Optional[float] = None
        self.appended = 0
        self.write_failures = 0
        self.refused_disk = 0
        self.last_write_epoch: Optional[float] = None
        self.last_failure_epoch: Optional[float] = None   # the newest write failure or disk refusal (clock time)

    def day_dir(self, day: date) -> Path:
        return self.root / SPOOL_DIR / day.isoformat()

    def earlier_write(self, day: date) -> Optional[float]:
        """When an earlier writer (a process before a restart) last wrote ``day``'s spool: the newest modification
        time of the day's files other than the one this spool has open (fsynced every ``fsync_every_s``, so within
        about a second of its last packet; no file is read). None when nothing else wrote the day."""
        try:
            times = [p.stat().st_mtime for p in self.day_dir(day).glob("raw-*.ndjson.gz") if p != self._path]
        except OSError:
            return None
        return max(times) if times else None

    def _open(self, recv_epoch: float) -> None:
        local = datetime.fromtimestamp(recv_epoch, IST)
        if self._fh is not None and self._day == local.date() and self._path is not None \
                and self._path.name.startswith(f"raw-{local:%H}-"):
            return
        self._close()
        self._day = local.date()
        # a new file per IST hour and writer generation (never appended to after a close or crash); the sequence is
        # generation x SEQ_BLOCK + n, so it rises across hours and restarts with no scan of earlier files
        self._gen = max(self._gen + 1, int(self._clock()))
        self._seq = self._gen * SEQ_BLOCK
        path = self.day_dir(self._day) / f"raw-{local:%H}-g{self._gen}.ndjson.gz"
        path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(path, "xb")
        self._gz = gzip.GzipFile(filename="", mode="wb", fileobj=self._fh, compresslevel=1, mtime=0)
        self._path = path

    def _close(self) -> None:
        if self._fh is not None:
            try:
                self._gz.close()                          # the gzip trailer: the file is complete
                self._fh.flush()
                os.fsync(self._fh.fileno())
            finally:
                self._fh.close()
                self._fh, self._gz, self._path = None, None, None

    def _disk_allows(self) -> bool:
        now = self._clock()
        if now - self._disk_checked >= DISK_CHECK_EVERY_S:
            self._disk_checked = now
            self.free_mb = self._free_mb(self.root)
            self._disk_ok = self.free_mb is None or self.free_mb >= self.min_free_mb
            if not self._disk_ok:
                log.warning("raw_capture_disk_low", extra={"log_event": "raw_capture_disk_low", "log_fields": {
                    "free_mb": self.free_mb, "min_free_mb": self.min_free_mb}})
        return self._disk_ok

    def append(self, recv_epoch: float, conn: int, packets: Sequence, bodies: Optional[Sequence[str]] = None) -> int:
        """Write one received batch; returns how many packets reached the file (0 on a refused or failed write)."""
        if not packets:
            return 0
        with self._lock:
            if not self._disk_allows():
                self.refused_disk += len(packets)
                self.last_failure_epoch = self._clock()
                return 0
            try:
                self._open(recv_epoch)
                recv_us = int(round(recv_epoch * 1_000_000))
                lines = []
                for n, p in enumerate(packets):
                    self._seq += 1
                    lines.append(encode(self._seq, recv_us, conn, p, bodies[n] if bodies is not None else None))
                self._gz.write(("\n".join(lines) + "\n").encode("utf-8"))
                self._gz.flush(zlib.Z_SYNC_FLUSH)         # readable up to here even if the process dies next
                self._fh.flush()
                self._dirty = True
                if self._clock() - self._last_fsync >= self.fsync_every_s:
                    os.fsync(self._fh.fileno())
                    self._last_fsync, self._dirty = self._clock(), False
            except Exception as exc:                                  # disk / encoding failure: counted, never raised
                self.write_failures += len(packets)
                self.last_failure_epoch = self._clock()
                now = self._clock()
                if now - getattr(self, "_failed_logged", -1e18) >= 60:
                    self._failed_logged = now
                    log.warning("raw_capture_write_failed", extra={"log_event": "raw_capture_write_failed",
                                                                   "log_fields": {"error": type(exc).__name__,
                                                                                  "failures": self.write_failures}})
                return 0
            self.appended += len(packets)
            self.last_write_epoch = recv_epoch
            return len(packets)

    def close_day(self, day: date) -> None:
        """Close the open file if it belongs to ``day`` (compaction of that day may then take every file)."""
        with self._lock:
            if self._day == day:
                self._close()

    def open_path(self) -> Optional[Path]:
        with self._lock:
            return self._path

    def close(self) -> None:
        with self._lock:
            self._close()


def _disk_free_mb(path: Path) -> Optional[float]:
    try:
        probe = Path(path)
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        return round(shutil.disk_usage(probe).free / 1_048_576, 1)
    except OSError:
        return None


# 16 Nov 2026 (storage audit): the raw capture's floor (capture.min_free_mb) could never fire: inside the container
# the data volume is the Docker disk (891 GB free as the VM sees it) while the drive that really fills is the Windows
# drive that holds that disk file (D:). The host watchdog writes that drive's free space every run into the archive
# outbox (deploy/docker/watchdog.py host_disk_facts), the one host folder the collector already binds read-only; the
# raw spool takes the SMALLER of the two. A missing, unreadable or stale file (older than HOST_DISK_MAX_AGE_S) is
# ignored: the container's own view decides, as before. Only the raw capture uses this, never the tick spool or bars.
HOST_DISK_FILE_ENV = "MARKETMIND_HOST_DISK_FILE"
HOST_DISK_FILE = Path("/var/lib/core/archive-outbox/host-disk.json")
HOST_DISK_MAX_AGE_S = 1800.0


def host_drive_free_mb(facts_file: Optional[Path] = None, now: Callable[[], float] = time.time) -> Optional[float]:
    """The host data drive's free MB from the watchdog's facts file, or None (no file, unreadable, stale)."""
    path = Path(facts_file or os.environ.get(HOST_DISK_FILE_ENV) or HOST_DISK_FILE)
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
        at, free_gb = float(body["at_epoch"]), float(body["free_gb"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    # review 17 Nov 2026 (B1): the container clock may run a little behind the host (WSL after sleep): up to 5 min ahead ok
    if not -300 <= now() - at <= HOST_DISK_MAX_AGE_S:
        return None
    return round(free_gb * 1024, 1)


def raw_disk_free_mb(path: Path, facts_file: Optional[Path] = None, now: Callable[[], float] = time.time) -> Optional[float]:
    """The free MB the raw capture's floor is judged on: the smaller of the container's own disk and the host drive."""
    seen = [v for v in (_disk_free_mb(path), host_drive_free_mb(facts_file, now)) if v is not None]
    return min(seen) if seen else None


def spool_lines(path: Path):
    """The lines of one spool file (gzip). A file cut off by a crash yields every line before the cut, then stops:
    ``(line, None)`` per line and a final ``(None, reason)`` when the end was missing."""
    try:
        with gzip.open(path, "rb") as fh:
            for raw in fh:
                yield raw, None
    except (EOFError, OSError, zlib.error) as exc:
        yield None, type(exc).__name__


# --- compaction to the raw day ------------------------------------------------------------------------------------------
def _arrow_schema(pa):
    types = {"int64": pa.int64(), "int8": pa.int8(), "float64": pa.float64(), "string": pa.string(),
             "bool": pa.bool_(), "ts": pa.timestamp("us", tz="UTC")}
    return pa.schema([(name, types[t]) for name, t in columns()])


def raw_day_dir(root: Path, day: date) -> Path:
    return Path(root) / RAW_DIR / f"date={day.isoformat()}"


def compact_file(root: Path, day: date, src: Path, identity=None, batch: int = COMPACT_BATCH) -> dict:
    """One closed spool file -> ``raw/date=<day>/<stem>.parquet`` (zstd), written to a temp name, re-read, then renamed;
    the spool file is removed only when the Parquet file holds exactly its valid records. Returns the file's record."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    schema = _arrow_schema(pa)
    names = [n for n, _t in columns()]
    out_dir = raw_day_dir(root, day)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = src.name.split(".", 1)[0]
    target = out_dir / f"{stem}.parquet"
    tmp = out_dir / f".{stem}.parquet.tmp"
    rows = corrupt = 0
    first_seq = last = None
    writer = pq.ParquetWriter(tmp, schema, compression="zstd")
    try:
        buf: Dict[str, list] = {n: [] for n in names}

        def flush() -> None:
            if buf["seq"]:
                writer.write_table(pa.table({n: pa.array(buf[n], type=schema.field(n).type) for n in names},
                                            schema=schema))
                for n in names:
                    buf[n].clear()
        for raw, cut in spool_lines(src):
            if raw is None:
                corrupt += 1                                  # the file ended without its trailer (a crash)
                continue
            if not raw.strip():
                continue
            try:
                seq, recv_us, conn, packet = decode(raw.decode("utf-8"))
            except (ValueError, TypeError, UnicodeDecodeError):
                corrupt += 1                                  # a line cut off by a crash: counted, not data
                continue
            row = normalise(seq, recv_us, conn, packet, identity)
            for n in names:
                buf[n].append(row.get(n))
            rows += 1
            first_seq = seq if first_seq is None else min(first_seq, seq)
            last = seq if last is None else max(last, seq)
            if len(buf["seq"]) >= batch:
                flush()
        flush()
    finally:
        writer.close()
    held = pq.ParquetFile(tmp).metadata.num_rows
    if held != rows:
        tmp.unlink(missing_ok=True)
        raise ValueError(f"raw compaction of {src.name}: {held} rows written for {rows} records")
    os.replace(tmp, target)
    record = {"source": src.name, "file": target.name, "rows": rows, "corrupt": corrupt, "first_seq": first_seq,
              "last_seq": last, "bytes": target.stat().st_size}
    src.unlink()
    return record


def compact_day(root: Path, day: date, identity=None, spool: Optional[RawSpool] = None) -> dict:
    """Every closed spool file of ``day`` (the open one is closed first when ``spool`` writes that day) into the raw
    day; the day's ``_manifest.json`` lists every Parquet file with its rows. A failing file stays in the spool and is
    named; the others go on."""
    if spool is not None:
        spool.close_day(day)
    src_dir = Path(root) / SPOOL_DIR / day.isoformat()
    out_dir = raw_day_dir(root, day)
    manifest_path = out_dir / MANIFEST
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        manifest = {"schema": SCHEMA, "day": day.isoformat(), "files": []}
    open_now = spool.open_path() if spool is not None else None
    failed = []
    for src in sorted(src_dir.glob("raw-*.ndjson.gz")) if src_dir.is_dir() else []:
        if open_now is not None and src == open_now:
            continue
        try:
            manifest["files"].append(compact_file(root, day, src, identity))
        except Exception as exc:
            failed.append({"file": src.name, "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
    manifest["rows"] = sum(int(f.get("rows") or 0) for f in manifest["files"])
    manifest["identity"] = ({"source": identity.source, "missing": identity.missing} if identity is not None
                            else {"source": {}, "missing": ["no instrument list"]})
    manifest["compacted_at"] = datetime.now(UTC).isoformat()
    manifest["failed"] = failed
    manifest["retention"] = ("T-3302 (owner 12 Nov 2026): whole for capture.keep_raw_sessions trading sessions, then "
                             "reduced by collector.raw_retention; an original goes only after its reduced copy verified "
                             "and the archive holds both on D: and on the external drive")
    if manifest["files"] or failed:
        out_dir.mkdir(parents=True, exist_ok=True)
        tmp = out_dir / (MANIFEST + ".tmp")
        tmp.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        os.replace(tmp, manifest_path)
    remaining = list(src_dir.glob("raw-*.ndjson.gz")) if src_dir.is_dir() else []
    _emit("raw_day_compacted", day=day.isoformat(), files=len(manifest["files"]), rows=manifest["rows"],
          failed=len(failed), spool_files_left=len(remaining))
    return manifest


def spool_days(root: Path) -> List[date]:
    base = Path(root) / SPOOL_DIR
    out = []
    for d in sorted(base.iterdir()) if base.is_dir() else []:
        try:
            out.append(date.fromisoformat(d.name))
        except ValueError:
            continue
    return out


def raw_day_files(root: Path, day: date) -> List[Path]:
    """The raw day's Parquet files (the archive copies them as they are)."""
    d = raw_day_dir(root, day)
    return sorted(d.glob("raw-*.parquet")) if d.is_dir() else []


# --- health ----------------------------------------------------------------------------------------------------------
class CaptureHealth:
    """Per-day counts of what arrived (fed on the event loop, after the spool write). ``in_session(epoch)`` is the one
    session owner's answer (collector.market_open). Pure bookkeeping: no I/O."""

    def __init__(self, clock: Callable[[], float] = time.time, in_session: Callable[[float], bool] = lambda _e: False,
                 silent_after_s: float = 600.0, stale_after_s: float = 30.0):
        self._clock, self._in_session = clock, in_session
        self.silent_after_s, self.stale_after_s = float(silent_after_s), float(stale_after_s)
        self._reset(None)

    def _reset(self, day: Optional[str]) -> None:
        self.day = day
        self.last_recv: Dict[int, float] = {}
        self.count: Dict[int, int] = {}
        self._last_exch: Dict[int, int] = {}
        self._last_payload: Dict[int, int] = {}
        self.packets = 0
        self.duplicates = 0
        self.out_of_order = 0
        self.no_token = 0
        self.minutes: Set[str] = set()
        self.first_epoch: Optional[float] = None
        self._rate: deque = deque()
        self.by_conn: Dict[int, int] = {}

    def note(self, recv_epoch: float, conn: int, packets: Sequence, bodies: Optional[Sequence[str]] = None) -> None:
        day = datetime.fromtimestamp(recv_epoch, IST).date().isoformat()
        if day != self.day:
            self._reset(day)
        if self.first_epoch is None:
            self.first_epoch = recv_epoch
        self.minutes.add(datetime.fromtimestamp(recv_epoch, IST).strftime("%H:%M"))
        self._rate.append((recv_epoch, len(packets)))
        self.by_conn[conn] = self.by_conn.get(conn, 0) + len(packets)
        for n, p in enumerate(packets):
            self.packets += 1
            tok = _int(p.get("instrument_token")) if isinstance(p, dict) else None
            if tok is None:
                self.no_token += 1
                continue
            self.last_recv[tok] = recv_epoch
            self.count[tok] = self.count.get(tok, 0) + 1
            ex = _us(p.get("exchange_timestamp"))
            if ex is not None:
                prev = self._last_exch.get(tok)
                if prev is not None and ex < prev:
                    self.out_of_order += 1
                else:
                    self._last_exch[tok] = ex
            try:
                h = hash(bodies[n] if bodies is not None else payload(p))
            except (TypeError, ValueError):
                continue
            if self._last_payload.get(tok) == h:
                self.duplicates += 1
            self._last_payload[tok] = h

    def rate(self, now: float) -> float:
        while self._rate and self._rate[0][0] < now - RATE_WINDOW_S:
            self._rate.popleft()
        return round(sum(n for _e, n in self._rate) / RATE_WINDOW_S, 1)

    def missing_minutes(self, now: float, since: Optional[float]) -> List[str]:
        """Session minutes (IST HH:MM) between ``since`` and the last closed minute with no packet on any connection."""
        if since is None:
            return []
        out = []
        t = datetime.fromtimestamp(since, IST).replace(second=0, microsecond=0)
        end = datetime.fromtimestamp(now, IST).replace(second=0, microsecond=0)
        if t.date() != end.date():
            t = end.replace(hour=0, minute=0)
        while t < end and len(out) < 1000:
            if self._in_session(t.timestamp()) and t.strftime("%H:%M") not in self.minutes:
                out.append(t.strftime("%H:%M"))
            t += timedelta(minutes=1)
        return out

    def view(self, now: float, *, expected: int, subscribed: Set[int], connections: List[dict], spool: dict,
             since: Optional[float], unjudged: Set[int] = frozenset()) -> dict:
        """The capture health block (``/health`` raw_capture) with one plain verdict: ``level`` act / check / ok.
        T-3515: ``unjudged`` tokens (BSE contracts outside a verified BSE session, T-3543) are never counted quiet."""
        today = datetime.fromtimestamp(now, IST).date().isoformat()
        current = self.day == today
        session = self._in_session(now)
        recv = self.last_recv if current else {}
        received = [t for t in subscribed if t in recv]
        silent = sorted(t for t in subscribed if t not in unjudged
                        and now - recv.get(t, -1e18) > self.silent_after_s) if session else []
        newest = max(recv.values()) if recv else None
        age = None if newest is None else round(now - newest, 1)
        connected = [c for c in connections if c.get("state") == "connected"]
        missing = self.missing_minutes(now, since) if session and current else []
        lag_s = spool.get("lag_s")
        problems: List[str] = []
        if session:
            if not connected:
                problems.append("no Kite connection is open")
            elif age is None or age > self.stale_after_s:
                problems.append("no market update arrived in the last "
                                f"{int(self.stale_after_s)} seconds on an open connection")
        lost, history = [], []
        if spool.get("write_failures"):
            lost.append(f"{spool['write_failures']:,} updates could not be written to disk")
        if spool.get("refused_disk"):
            free = spool.get("free_mb")
            left = f" ({free / 1024:.1f} GB free, floor {float(spool.get('min_free_mb') or 0) / 1024:g} GB)" if isinstance(free, (int, float)) else ""
            lost.append(f"{spool['refused_disk']:,} raw updates not stored: the data drive (D: or the Docker disk) is "
                        f"below the raw capture's free-space floor{left}; bars and alerts go on")
        if spool.get("dropped"):
            lost.append(f"{spool['dropped']:,} updates dropped: the capture queue was full")
        failed_at = spool.get("last_failure_epoch")
        if lost and failed_at is not None and now - failed_at <= RECENT_FAILURE_S:
            problems.extend(lost)                          # failing now: act
        else:
            history = [f"{x} (since the collector started)" for x in lost]
        if lag_s is not None and lag_s > 60:
            problems.append(f"storage is {int(lag_s)} seconds behind")
        down = [c for c in connections if c.get("state") not in ("connected", "idle")]
        checks: List[str] = []
        if session and down and connected:
            checks.append(f"{len(down)} of {len(connections)} connections down")
        if missing:
            checks.append(f"{len(missing)} session minutes with no update at all")
        if expected and len(subscribed) < expected:
            checks.append(f"{expected - len(subscribed):,} of {expected:,} intended contracts not subscribed "
                          "(Kite's limit)")
        checks.extend(history if not problems else [])
        # review 17 Nov 2026: without the watchdog's fresh D: reading the raw capture's disk guard sees only the Docker
        # disk (raw_disk_free_mb), so a filling D: would go unseen: say so, never silently
        blind = host_drive_free_mb(now=lambda: now) is None
        if blind:
            checks.append("the host watchdog's D: free-space reading is missing, old or unreadable: the raw capture's "
                          "disk guard sees only the Docker disk now, not D:")
        if problems:
            level, word = "act", "Data failure"
            text = "; ".join(problems)
        elif not session:
            level, word = ("check" if history or blind else "ok"), "Market closed"
            text = (f"{self.packets:,} updates stored on the last capture day" if self.packets
                    else "no updates since the market closed: nothing is expected")
        else:
            level = "check" if missing or history or blind else "ok"
            word = "Capturing"
            text = (f"{self.packets:,} updates today from {len(received):,} of {len(subscribed):,} subscribed "
                    f"instruments, {self.rate(now):,} a second; {len(silent):,} instruments quiet for "
                    f"{int(self.silent_after_s // 60)} minutes (a quiet contract, not a failure)")
        return {"schema": "mm.raw_capture_health.v1", "level": level, "word": word, "text": text,
                "checks": checks, "in_session": session, "day": self.day,
                "instruments": {"expected": int(expected), "subscribed": len(subscribed), "received": len(received),
                                "silent": len(silent), "silent_sample": silent[:10]},
                "updates": {"today": self.packets if current else 0, "rate_per_s": self.rate(now),
                            "by_connection": dict(self.by_conn) if current else {},
                            "last_update_age_s": age, "duplicates": self.duplicates if current else 0,
                            "out_of_order": self.out_of_order if current else 0,
                            "no_token": self.no_token if current else 0},
                "missing_minutes": {"count": len(missing), "sample": missing[:20]},
                "connections": connections, "storage": spool}

    def last_update(self, token: int) -> Optional[float]:
        return self.last_recv.get(int(token))
