"""Crash-safe local tick spool (design 3.2 / D5): ``spool/YYYY-MM-DD/ticks-HH.ndjson`` under the data root.

Every tick is appended (and flushed to the OS) BEFORE the engine processes it; ``fsync`` runs at most every
``fsync_every_s`` seconds (0 = every append). Each line is a JSON array with a per-day sequence number so a
replay after a crash never yields a tick twice and ``ack`` marks how far the consumer got:

    [seq, token, symbol, ts_exchange_us|null, ts_recv_us, ltp, volume_cum|null, ltq|null, prev_close|null]

A process crash can leave a truncated last line: replay skips it (counted) and the writer starts the next
record on a fresh line. The spool holds market data, not logs.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable, Iterator, List, Optional, Tuple

from .bars import IST
from .types import Tick

log = logging.getLogger("signal_engine.spool")
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
ACK_NAME = "ack"
COMPACTED_MARKER = ".compacted"


def _emit(event: str, **fields) -> None:
    log.info(event, extra={"athena_event": event, "athena_fields": fields})


def _us(dt: Optional[datetime]) -> Optional[int]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.astimezone(timezone.utc)
    return (dt - _EPOCH) // timedelta(microseconds=1)


def _dt(us: Optional[int]) -> Optional[datetime]:
    return None if us is None else _EPOCH + timedelta(microseconds=us)


def encode(seq: int, t: Tick) -> str:
    return json.dumps([seq, t.token, t.symbol, _us(t.ts_exchange), _us(t.ts_recv), t.ltp, t.volume_cum,
                       t.ltq, t.prev_close], separators=(",", ":"), allow_nan=False)


def decode(line: str) -> Tuple[int, Tick]:
    a = json.loads(line)
    if not isinstance(a, list) or len(a) != 9:
        raise ValueError("bad spool record")
    seq = int(a[0])
    return seq, Tick(token=int(a[1]), symbol=str(a[2]), ts_exchange=_dt(a[3]), ts_recv=_dt(a[4]),
                     ltp=float(a[5]), volume_cum=a[6], ltq=a[7], prev_close=a[8])


def day_dir(root: Path, day: date) -> Path:
    return Path(root) / "spool" / day.isoformat()


def _day_files(root: Path, day: date) -> List[Path]:
    d = day_dir(root, day)
    return sorted(d.glob("ticks-*.ndjson")) if d.is_dir() else []


@dataclass
class ReplayStats:
    lines: int = 0
    corrupt: int = 0
    duplicates: int = 0
    yielded: int = 0


def replay_spool_seq(root: Path, day: date, after_seq: int = 0, stats: Optional[ReplayStats] = None
                     ) -> Iterator[Tuple[int, Tick]]:
    """Yield ``(seq, Tick)`` in file order, skipping corrupt lines and duplicate/rewound sequence numbers
    (a record is kept only if its seq is greater than every seq already yielded) and those <= ``after_seq``."""
    st = stats if stats is not None else ReplayStats()
    last = after_seq
    for path in _day_files(root, day):
        with open(path, "rb") as fh:
            for raw in fh:
                st.lines += 1
                try:
                    seq, tick = decode(raw.decode("utf-8"))
                except (ValueError, TypeError, UnicodeDecodeError, OverflowError):
                    st.corrupt += 1
                    continue
                if seq <= last:
                    st.duplicates += 1 if seq > after_seq else 0
                    continue
                last = seq
                st.yielded += 1
                yield seq, tick
    if st.corrupt:
        _emit("spool_corrupt", day=day.isoformat(), lines=st.corrupt)


def replay_spool(root: Path, day: date, stats: Optional[ReplayStats] = None) -> Iterator[Tick]:
    for _seq, tick in replay_spool_seq(root, day, 0, stats):
        yield tick


def read_ack(root: Path, day: date) -> int:
    try:
        return int((day_dir(root, day) / ACK_NAME).read_text(encoding="ascii").strip() or 0)
    except (OSError, ValueError):
        return 0


def _last_seq_in(path: Path) -> int:
    """Highest valid sequence number in one file (scans back from the end, then the whole file)."""
    try:
        size = path.stat().st_size
        with open(path, "rb") as fh:
            fh.seek(max(0, size - 65536))
            lines = fh.read().splitlines()
            for raw in reversed(lines):
                try:
                    return decode(raw.decode("utf-8"))[0]
                except (ValueError, TypeError, UnicodeDecodeError):
                    continue
            if size > 65536:
                best = 0
                fh.seek(0)
                for raw in fh:
                    try:
                        best = max(best, decode(raw.decode("utf-8"))[0])
                    except (ValueError, TypeError, UnicodeDecodeError):
                        continue
                return best
    except OSError:
        pass
    return 0


class SpoolWriter:
    """Append-only, thread-safe, one file per IST hour of receive time."""

    def __init__(self, root: Path, fsync_every_s: float = 1.0, clock: Callable[[], float] = time.time):
        self.root = Path(root)
        self.fsync_every_s = float(fsync_every_s)
        self._clock = clock
        self._lock = threading.Lock()
        self._fh = None
        self._path: Optional[Path] = None
        self._day: Optional[date] = None
        self._seq = 0
        self._last_fsync = clock()
        self._dirty = False
        self.appended = 0
        self.errors = 0

    @property
    def last_seq(self) -> int:
        return self._seq

    def _open(self, ts_recv: datetime) -> None:
        local = ts_recv.astimezone(IST)
        path = day_dir(self.root, local.date()) / f"ticks-{local:%H}.ndjson"
        if path == self._path and self._fh is not None:
            return
        if self._fh is not None:
            self._sync()
            self._fh.close()
        if local.date() != self._day:
            self._day = local.date()
            files = _day_files(self.root, self._day)
            self._seq = max((_last_seq_in(f) for f in files), default=0)     # resume after restart
        path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(path, "ab")
        self._path = path
        if path.stat().st_size and not _ends_with_newline(path):
            self._fh.write(b"\n")                    # truncated last line from a crash: isolate it
            self._fh.flush()

    def append(self, t: Tick) -> int:
        return self.append_many([t])

    def append_many(self, ticks: Iterable[Tick]) -> int:
        """Write a batch, flush to the OS, fsync per policy. Returns the last sequence number."""
        with self._lock:
            for t in ticks:
                self._open(t.ts_recv)
                self._seq += 1
                self._fh.write(encode(self._seq, t).encode("utf-8") + b"\n")
                self.appended += 1
                self._dirty = True
            if self._fh is not None:
                self._fh.flush()
                self._maybe_fsync()
            return self._seq

    def _maybe_fsync(self) -> None:
        now = self._clock()
        if self._dirty and now - self._last_fsync >= self.fsync_every_s:
            self._sync()

    def _sync(self) -> None:
        if self._fh is not None and self._dirty:
            self._fh.flush()
            os.fsync(self._fh.fileno())
            self._dirty = False
        self._last_fsync = self._clock()

    def sync(self) -> None:
        with self._lock:
            self._sync()

    def ack(self, seq: int) -> None:
        """Record that every tick up to ``seq`` was processed (atomic replace)."""
        with self._lock:
            if self._day is None:
                return
            d = day_dir(self.root, self._day)
            tmp = d / (ACK_NAME + ".tmp")
            tmp.write_text(str(int(seq)), encoding="ascii")
            os.replace(tmp, d / ACK_NAME)

    def close(self) -> None:
        with self._lock:
            if self._fh is not None:
                self._sync()
                self._fh.close()
                self._fh = None
                self._path = None


def _ends_with_newline(path: Path) -> bool:
    with open(path, "rb") as fh:
        fh.seek(-1, os.SEEK_END)
        return fh.read(1) == b"\n"


# --- caps -------------------------------------------------------------------------------------
def spool_size_mb(root: Path) -> float:
    base = Path(root) / "spool"
    if not base.is_dir():
        return 0.0
    return sum(f.stat().st_size for f in base.rglob("*") if f.is_file()) / 1_048_576


def mark_compacted(root: Path, day: date) -> None:
    d = day_dir(root, day)
    d.mkdir(parents=True, exist_ok=True)
    (d / COMPACTED_MARKER).write_text("ok", encoding="ascii")


def prune_spool(root: Path, today: date, keep_days: int = 3, max_mb: Optional[float] = None) -> dict:
    """Age and size caps. Only days that are verified-compacted (marker) and older than ``keep_days`` are
    deleted; if the spool is still above ``max_mb`` the oldest compacted days go next. A day that was never
    compacted is evidence and is NEVER deleted (``over_cap`` / ``kept_uncompacted`` report it instead)."""
    base = Path(root) / "spool"
    removed: List[str] = []
    kept_uncompacted: List[str] = []
    if not base.is_dir():
        return {"removed": removed, "kept_uncompacted": kept_uncompacted, "over_cap": False}
    days = []
    for d in sorted(base.iterdir()):
        try:
            days.append((date.fromisoformat(d.name), d))
        except ValueError:
            continue
    for day, d in days:
        if (today - day).days > keep_days:
            if (d / COMPACTED_MARKER).exists():
                shutil.rmtree(d, ignore_errors=True)
                removed.append(d.name)
            else:
                kept_uncompacted.append(d.name)
    over = False
    if max_mb is not None:
        for day, d in days:
            if spool_size_mb(root) <= max_mb:
                break
            if d.exists() and day != today and (d / COMPACTED_MARKER).exists():
                shutil.rmtree(d, ignore_errors=True)
                removed.append(d.name)
        over = spool_size_mb(root) > max_mb
    if removed:
        _emit("spool_pruned", days=removed)
    return {"removed": removed, "kept_uncompacted": kept_uncompacted, "over_cap": over}
