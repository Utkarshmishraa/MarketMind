"""Crash-safe local tick spool (design 3.2 / D5): ``spool/YYYY-MM-DD/ticks-HH.ndjson`` under the data root.

Every tick is appended (and flushed to the OS) BEFORE the engine processes it; ``fsync`` runs at most every
``fsync_every_s`` seconds (0 = every append). Each line is a JSON array with a per-day sequence number so a
replay after a crash never yields a tick twice and ``ack`` marks how far the consumer got:

    [seq, token, symbol, ts_exchange_us|null, ts_recv_us, ltp, volume_cum|null, ltq|null, prev_close|null,
     last_trade_time_us|null]

T-2275 added the 10th field; a 9-field line (written before it) still reads, with ``last_trade_time`` None.

A process crash can leave a truncated last line: replay skips it (counted) and the writer starts the next
record on a fresh line. The spool holds market data, not logs.

T-3536 (review 14 Nov 2026): the writer refuses a batch when the data disk has less than ``min_free_mb`` free (the
engine's ``data.disk.min_free_mb``, the same floor as the health block's DISK line; checked at most every
DISK_CHECK_EVERY_S), like the raw capture spool's own floor. A refused tick is counted (``refused_disk``), logged once a
minute (``tick_spool_disk_low``) and shown by the collector's health (DEGRADED ``SPOOL_DISK_REFUSED``); it never raises
into capture and never deletes anything: the clean-up still deletes only compacted days (``prune_spool``).
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable, Iterator, List, Optional, Tuple

from .bars import IST, current_schedule
# T-3536: the raw capture spool's own disk check interval, act-now window and free-space reader (one copy each)
from .raw_capture import DISK_CHECK_EVERY_S, RECENT_FAILURE_S, _disk_free_mb
from .types import Tick
from .telemetry import emitter

log = logging.getLogger("collector.spool")
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
ACK_NAME = "ack"
COMPACTED_MARKER = ".compacted"


_emit = emitter(log)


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
                       t.ltq, t.prev_close, _us(t.last_trade_time)], separators=(",", ":"), allow_nan=False)


def decode(line: str) -> Tuple[int, Tick]:
    a = json.loads(line)
    if not isinstance(a, list) or not 9 <= len(a) <= 10:     # 9: a line written before T-2275 (no last_trade_time)
        raise ValueError("bad spool record")
    seq = int(a[0])
    return seq, Tick(token=int(a[1]), symbol=str(a[2]), ts_exchange=_dt(a[3]), ts_recv=_dt(a[4]),
                     ltp=float(a[5]), volume_cum=a[6], ltq=a[7], prev_close=a[8],
                     last_trade_time=_dt(a[9]) if len(a) == 10 else None)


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


def _seq_prefix(raw: bytes) -> Optional[int]:
    """The sequence number of one record from its ``[seq,`` prefix, without decoding the rest (cheap skip)."""
    try:
        return int(raw[1:raw.index(b",")]) if raw[:1] == b"[" else None
    except ValueError:
        return None


class SpoolCursor:
    """Reads one day's spool forward in batches and remembers where it stopped (file + byte offset), so a reader can
    follow a spool that is still being written (T-2067: restart recovery reads the tail while live ticks are appended).
    Corrupt lines and duplicate/rewound sequence numbers are skipped (a record is kept only if its seq is greater than
    every seq already yielded, and greater than ``after_seq``). A last line without its newline is not consumed yet:
    the writer may be mid-write; a later ``read`` picks it up whole."""

    def __init__(self, root: Path, day: date, after_seq: int = 0, stats: Optional[ReplayStats] = None):
        self.root, self.day, self.after = Path(root), day, int(after_seq)
        self.last = int(after_seq)
        self.stats = stats if stats is not None else ReplayStats()
        self._idx, self._pos = 0, 0

    def read(self, limit: int, final: bool = False) -> List[Tuple[int, Tick]]:
        """Up to ``limit`` records after the last one returned. ``final``: the spool is complete (one-shot readers), so
        a last line without its newline is a crash-truncated record and is counted corrupt instead of waited for."""
        out: List[Tuple[int, Tick]] = []
        st = self.stats
        files = _day_files(self.root, self.day)
        while len(out) < limit and self._idx < len(files):
            with open(files[self._idx], "rb") as fh:
                fh.seek(self._pos)
                while len(out) < limit:
                    raw = fh.readline()
                    if not raw or not raw.endswith(b"\n") and not final:
                        break                                  # end of file, or a line still being written
                    self._pos += len(raw)
                    st.lines += 1
                    seq = _seq_prefix(raw)
                    if seq is not None and seq <= self.last:   # already yielded / before the checkpoint: no decode
                        st.duplicates += 1 if seq > self.after else 0
                        continue
                    try:
                        seq, tick = decode(raw.decode("utf-8"))
                    except (ValueError, TypeError, UnicodeDecodeError, OverflowError):
                        st.corrupt += 1
                        continue
                    if seq <= self.last:
                        st.duplicates += 1 if seq > self.after else 0
                        continue
                    self.last = seq
                    st.yielded += 1
                    out.append((seq, tick))
            if len(out) < limit and self._idx < len(files) - 1:
                self._idx, self._pos = self._idx + 1, 0         # an older hour file is complete: move on
            else:
                break
        return out


def replay_spool_seq(root: Path, day: date, after_seq: int = 0, stats: Optional[ReplayStats] = None
                     ) -> Iterator[Tuple[int, Tick]]:
    """Yield ``(seq, Tick)`` in file order through ``SpoolCursor`` (same skip rules)."""
    cursor = SpoolCursor(root, day, after_seq, stats)
    while True:
        chunk = cursor.read(10_000, final=True)
        if not chunk:
            break
        yield from chunk
    if cursor.stats.corrupt:
        _emit("spool_corrupt", day=day.isoformat(), lines=cursor.stats.corrupt)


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


MINUTES_NAME = "minutes.json"
MINUTES_WRITE_EVERY_S = 30.0
FSYNC_SLOW_MS = 100.0            # T-3864: an fsync over this is counted as slow in /health (reported only; UNCALIBRATED)


def read_minutes(root: Path, day: date) -> dict:
    """``{"HH:MM": {"ticks": n, "bars": m}}`` of ``day`` from its spool folder (empty when none was written)."""
    try:
        body = json.loads((day_dir(root, day) / MINUTES_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): {"ticks": int(v.get("ticks") or 0), "bars": int(v.get("bars") or 0)}
            for k, v in (body.get("minutes") or {}).items() if isinstance(v, dict)} if isinstance(body, dict) else {}


class MinuteCounts:
    """T-2457 part 2: per IST minute of one day, the ticks the spool took (by receive time) and the 1-minute bars the
    engine closed (by the bar's minute), kept in that day's spool folder (``minutes.json``, atomic replace, written at
    most every MINUTES_WRITE_EVERY_S and on flush), so the daily reliability read can say which session minutes had no
    tick or no bar. A restart continues the day's counts from the file. Counting only: nothing reads it on the tick
    path, and a failed write is counted, never raised into capture."""

    def __init__(self, root: Path, clock: Callable[[], float] = time.monotonic):
        self.root = Path(root)
        self._clock = clock
        self._lock = threading.Lock()
        self._day: Optional[date] = None
        self._minutes: dict = {}
        self._dirty = False
        self._written = clock()
        self.write_errors = 0

    def _switch(self, day: date) -> None:
        if day != self._day:
            self._write()
            self._day, self._minutes = day, read_minutes(self.root, day)

    def add(self, ts: datetime, kind: str, n: int = 1) -> None:
        """Count ``n`` of ``kind`` ('ticks' or 'bars') in the IST minute of ``ts``."""
        local = ts.astimezone(IST)
        with self._lock:
            self._switch(local.date())
            row = self._minutes.setdefault(f"{local:%H:%M}", {"ticks": 0, "bars": 0})
            row[kind] += n
            self._dirty = True
            if self._clock() - self._written >= MINUTES_WRITE_EVERY_S:
                self._write()

    def flush(self) -> None:
        with self._lock:
            self._write()

    def _write(self) -> None:
        self._written = self._clock()
        if not self._dirty or self._day is None:
            return
        try:
            d = day_dir(self.root, self._day)
            d.mkdir(parents=True, exist_ok=True)
            tmp = d / (MINUTES_NAME + ".tmp")
            tmp.write_text(json.dumps({"day": self._day.isoformat(), "minutes": self._minutes}, separators=(",", ":")),
                           encoding="utf-8")
            os.replace(tmp, d / MINUTES_NAME)
            self._dirty = False
        except OSError:
            self.write_errors += 1   # counting never stops capture; the next write tries again


class SpoolWriter:
    """Append-only, thread-safe, one file per IST hour of receive time. T-3536: below ``min_free_mb`` free on the data
    disk a batch is refused and counted (``refused_disk``), never written half and never raised."""

    def __init__(self, root: Path, fsync_every_s: float = 1.0, clock: Callable[[], float] = time.time,
                 counts: Optional[MinuteCounts] = None, min_free_mb: float = 0.0,
                 free_mb: Optional[Callable[[Path], Optional[float]]] = None, background_sync: bool = False):
        """``background_sync`` (T-3864, the live engine): the periodic fsync runs in this writer's own thread, never in
        the caller's. Measured 19 Nov 2026 10:09 IST on this machine's WSL disk, in session: a 2 KB append + fsync took
        3 ms at the median but 268 ms at the 95th percentile and 452 ms at the 99th (17 of 400 over 300 ms), and the
        engine made that call once a second on the event loop that answers /ticks/latest (market-data gives up after
        0.3 s) and feeds every tick. The policy is the same: every append is written and flushed to the OS before it
        returns (a crash of this process loses nothing), and the file is fsynced about every ``fsync_every_s``. Only
        who waits for the disk changes. ``fsync_every_s`` 0 (every append) always syncs in the caller, as before."""
        self.root = Path(root)
        self.min_free_mb = float(min_free_mb)
        self._free_mb = free_mb or _disk_free_mb
        self._disk_checked = -1e18
        self._disk_ok = True
        self._refused_logged = -1e18
        self.free_mb: Optional[float] = None
        self.refused_disk = 0                     # ticks refused for a nearly full disk (T-3536)
        self.last_refused_epoch: Optional[float] = None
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
        self.counts = counts   # T-2457: ticks per IST minute of the day (MinuteCounts), or None
        self.background_sync = bool(background_sync) and self.fsync_every_s > 0
        self._syncer: Optional[threading.Thread] = None
        self._stop_sync = threading.Event()
        self._retired: list = []                  # hour files replaced by a newer one: fsynced and closed by the syncer
        self.fsyncs = 0
        self.fsync_errors = 0
        self.fsync_last_ms: Optional[float] = None
        self.fsync_max_ms = 0.0
        self.fsync_slow = 0                       # fsyncs over FSYNC_SLOW_MS (reported, never acted on)

    @property
    def last_seq(self) -> int:
        return self._seq

    # -- T-3864: the periodic fsync off the caller's thread ---------------------------------------------------------
    def _ensure_syncer(self) -> None:
        """Lock held. Start the fsync thread once (a daemon: it never holds the process open)."""
        if self.background_sync and (self._syncer is None or not self._syncer.is_alive()):
            self._stop_sync.clear()
            self._syncer = threading.Thread(target=self._sync_loop, name="spool-fsync", daemon=True)
            self._syncer.start()

    def _sync_loop(self) -> None:
        while not self._stop_sync.wait(self.fsync_every_s):
            self.sync_now()

    def sync_now(self) -> int:
        """One background pass: fsync what was written since the last pass and every retired hour file, WITHOUT holding
        the writer's lock while the disk works (appends go on meanwhile; what they add is covered by the next pass).
        The open file is synced through a duplicate descriptor, so a rotation that closes it meanwhile cannot hurt.
        A failed fsync is counted and the data stays marked unsynced for the next pass. Returns the files synced."""
        with self._lock:
            retired, self._retired = self._retired, []
            fd = None
            if self._fh is not None and self._dirty:
                self._fh.flush()
                fd = os.dup(self._fh.fileno())
                self._dirty = False
        done = 0
        if fd is not None:
            try:
                self._timed_fsync(fd)
                done += 1
            except OSError:
                self.fsync_errors += 1
                with self._lock:
                    self._dirty = True
            finally:
                os.close(fd)
        for fh in retired:
            try:
                self._timed_fsync(fh.fileno())
                done += 1
            except (OSError, ValueError):
                self.fsync_errors += 1
            finally:
                fh.close()
        self._last_fsync = self._clock()
        return done

    def _timed_fsync(self, fd: int) -> None:
        began = time.perf_counter()
        os.fsync(fd)
        ms = (time.perf_counter() - began) * 1000.0
        self.fsyncs += 1
        self.fsync_last_ms = round(ms, 1)
        self.fsync_max_ms = max(self.fsync_max_ms, round(ms, 1))
        if ms > FSYNC_SLOW_MS:
            self.fsync_slow += 1

    def sync_view(self) -> dict:
        """The fsync record for /health (disk.spool_fsync): how long the disk took, so a slow disk is seen."""
        return {"background": self.background_sync, "every_s": self.fsync_every_s, "count": self.fsyncs,
                "last_ms": self.fsync_last_ms, "max_ms": self.fsync_max_ms, "slow_over_ms": FSYNC_SLOW_MS,
                "slow": self.fsync_slow, "errors": self.fsync_errors}

    def _open(self, ts_recv: datetime) -> None:
        local = ts_recv.astimezone(IST)
        path = day_dir(self.root, local.date()) / f"ticks-{local:%H}.ndjson"
        if path == self._path and self._fh is not None:
            return
        if self._fh is not None and self.background_sync:
            self._fh.flush()
            self._retired.append(self._fh)       # T-3864: the syncer fsyncs and closes the finished hour file
            self._fh, self._path, self._dirty = None, None, False   # owned by the syncer now: a failed open below must
            #                                                       not leave this handle to be retired a second time
        elif self._fh is not None:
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

    def _disk_allows(self) -> bool:
        if self.min_free_mb <= 0:
            return True
        now = self._clock()
        if now - self._disk_checked >= DISK_CHECK_EVERY_S:
            self._disk_checked = now
            self.free_mb = self._free_mb(self.root)
            self._disk_ok = self.free_mb is None or self.free_mb >= self.min_free_mb
        return self._disk_ok

    def refusing(self, now: Optional[float] = None) -> bool:
        """T-3536: a batch was refused for a nearly full disk within RECENT_FAILURE_S (the health's act-now window)."""
        at = self.last_refused_epoch
        return at is not None and (self._clock() if now is None else now) - at <= RECENT_FAILURE_S

    def append_many(self, ticks: Iterable[Tick]) -> int:
        """Write a batch, flush to the OS, fsync per policy. Returns the last sequence number (unchanged when the batch
        was refused for a nearly full disk: T-3536, counted in ``refused_disk``)."""
        with self._lock:
            if not self._disk_allows():
                batch = list(ticks)
                if batch:
                    self.refused_disk += len(batch)
                    now = self._clock()
                    self.last_refused_epoch = now
                    if now - self._refused_logged >= 60:
                        self._refused_logged = now
                        log.warning("tick_spool_disk_low", extra={"log_event": "tick_spool_disk_low", "log_fields": {
                            "free_mb": self.free_mb, "min_free_mb": self.min_free_mb, "refused": self.refused_disk}})
                return self._seq
            for t in ticks:
                self._open(t.ts_recv)
                self._seq += 1
                self._fh.write(encode(self._seq, t).encode("utf-8") + b"\n")
                self.appended += 1
                self._dirty = True
                if self.counts is not None:
                    self.counts.add(t.ts_recv, "ticks")
            if self._fh is not None:
                self._fh.flush()
                self._maybe_fsync()
            return self._seq

    def _maybe_fsync(self) -> None:
        if self.background_sync:
            self._ensure_syncer()                # the syncer's own thread waits for the disk, not this caller
            return
        now = self._clock()
        if self._dirty and now - self._last_fsync >= self.fsync_every_s:
            self._sync()

    def _sync(self) -> None:
        """Lock held: everything written so far is on disk when this returns (the caller waits for the disk)."""
        for fh in self._retired:
            try:
                self._timed_fsync(fh.fileno())
            except (OSError, ValueError):
                self.fsync_errors += 1
            finally:
                fh.close()
        self._retired = []
        if self._fh is not None and self._dirty:
            self._fh.flush()
            self._timed_fsync(self._fh.fileno())
            self._dirty = False
        self._last_fsync = self._clock()

    def sync(self) -> None:
        with self._lock:
            self._sync()

    def tip(self, day: date) -> int:
        """The highest sequence number of ``day`` on disk: this writer's own when it writes that day, else read from the
        day's files (a restarted process that has not appended yet)."""
        with self._lock:
            if self._day == day:
                return self._seq
        return max((_last_seq_in(f) for f in _day_files(self.root, day)), default=0)

    def ack(self, seq: int, day: Optional[date] = None) -> None:
        """Record that every tick up to ``seq`` was processed (atomic replace). ``day``: the spool day the seq belongs
        to (restart recovery acks before this writer has opened the day); default the day being written."""
        with self._lock:
            day = day or self._day
            if day is None:
                return
            d = day_dir(self.root, day)
            d.mkdir(parents=True, exist_ok=True)
            tmp = d / (ACK_NAME + ".tmp")
            tmp.write_text(str(int(seq)), encoding="ascii")
            os.replace(tmp, d / ACK_NAME)

    def close(self) -> None:
        syncer, self._syncer = self._syncer, None
        self._stop_sync.set()
        if syncer is not None and syncer is not threading.current_thread():
            syncer.join(timeout=5.0)             # a stop stays inside the container's stop timeout
        with self._lock:
            self._sync()                         # retired hour files too; the caller waits for the disk here, on purpose
            if self._fh is not None:
                self._fh.close()
                self._fh = None
                self._path = None
        if self.counts is not None:
            self.counts.flush()


# --- when ticks are spooled (T-1606) -----------------------------------------------------------------------------------
def tape_window(day: date, schedule=None) -> Optional[Tuple[dtime, dtime]]:
    """[earliest phase start, latest phase end) of ``day``'s schedule era over every segment and phase (pre-open,
    continuous, closing auction, post-close: 09:00-16:00 IST in the CAS era), or None when the day is no session.

    A session day is a verified trading day (``Schedule.is_trading_day``) or, when the calendar does not know the day
    (UNKNOWN), a weekday that is not a known closed day (``may_be_session``): ticks of a day that may be a session are
    evidence and are kept. Weekends, holidays and special sessions with pending timings spool nothing."""
    sched = schedule if schedule is not None else current_schedule()
    answer = sched.is_trading_day(day)
    if answer is False or (answer is None and not sched.may_be_session(day)):
        return None
    era = sched.era_of(day)
    if era is None:
        return None
    windows = [w for seg in era.segments.values() for w in seg.values()
               if isinstance(w, tuple) and len(w) == 2 and all(isinstance(x, dtime) for x in w)]
    return (min(w[0] for w in windows), max(w[1] for w in windows)) if windows else None


def tape_open(epoch: float, schedule=None) -> bool:
    """T-1606: a tick received at ``epoch`` belongs to the day's tick tape (inside that IST day's ``tape_window``).
    Before, every tick the socket delivered was spooled: folders for weekends and files for 00-01 h and 22-23 h."""
    local = datetime.fromtimestamp(epoch, IST)
    w = tape_window(local.date(), schedule)
    return w is not None and w[0] <= local.time().replace(tzinfo=None) < w[1]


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


def prune_spool(root: Path, today: date, keep_days: int, max_mb: Optional[float] = None) -> dict:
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


# --- the one daily clean-up (T-1551) -----------------------------------------------------------------------------------
CLEANUP_NAME = "cleanup.json"
CLEANUP_SCHEMA = "mm.spool_cleanup.v1"


def cleanup_path(root: Path) -> Path:
    """The record of the last clean-up: ``spool/cleanup.json`` (not a day folder, so pruning never touches it). The
    storage survey reads it read-only for System > Storage (core/config/storage_stores.json ``cleanup``)."""
    return Path(root) / "spool" / CLEANUP_NAME


def clean_spool(root: Path, today: date, keep_days: int, compact: Callable[[date], object],
                now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> dict:
    """T-1551: enforce ``data.spool_keep_days`` (the one setting) on every past day, not only on the day a session ended.

    A past day older than the rule without a ``.compacted`` marker (ticks spooled on a weekend, a day the engine was not
    running at the close, a failed end of day) is first compacted to Parquet through ``compact`` (the store's verified
    compaction); only then may ``prune_spool`` delete it. A day whose compaction fails stays, with its error in the
    record. A compaction that verified no valid tick marks the day. Today is never touched. The result is written
    atomically to ``cleanup.json`` and returned."""
    base = Path(root) / "spool"
    compacted: List[str] = []
    failed: List[dict] = []
    if base.is_dir():
        for d in sorted(base.iterdir()):
            try:
                day = date.fromisoformat(d.name)
            except ValueError:
                continue
            if not d.is_dir() or (today - day).days <= keep_days or (d / COMPACTED_MARKER).exists():
                continue
            try:
                compact(day)
                if not (d / COMPACTED_MARKER).exists():
                    mark_compacted(root, day)        # the verified compaction found no valid tick to keep
                compacted.append(d.name)
            except Exception as exc:                 # one day's failure never stops the others
                failed.append({"day": d.name, "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
    pruned = prune_spool(root, today, keep_days)
    record = {"schema": CLEANUP_SCHEMA, "at": now().astimezone(timezone.utc).isoformat(), "day": today.isoformat(),
              "keep_days": int(keep_days), "removed": pruned["removed"], "compacted_late": compacted,
              "kept_uncompacted": pruned["kept_uncompacted"], "failed": failed, "ok": not failed,
              "spool_mb": round(spool_size_mb(root), 1)}
    base.mkdir(parents=True, exist_ok=True)
    tmp = base / (CLEANUP_NAME + ".tmp")
    tmp.write_text(json.dumps(record, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, cleanup_path(root))
    _emit("spool_cleaned", day=today.isoformat(), removed=len(pruned["removed"]), compacted_late=len(compacted),
          failed=len(failed))
    return record
