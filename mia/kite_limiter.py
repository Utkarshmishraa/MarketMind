"""One shared request budget per Kite endpoint family (T-374, M-005).

Kite Connect limits are per API key, and one key is shared by every process here (Orchestrator, Athena, Insight data,
the signal engine, batch jobs). Documented limits (https://kite.trade/docs/connect/v3/exceptions/, read 6 Oct 2026):
historical candles 3 req/s, quote 1 req/s, orders 10 req/s, everything else 10 req/s; HTTP 429 on excess.
This module spaces calls to a TARGET below each limit. The next-free slot of each family lives in a small file guarded by
an exclusive lock (POSIX flock), so separate processes share it; without the lock facility it degrades to one budget per
process.
T-413 (8 Oct 2026): the state directory must be the SAME for every service. The temp directory is not: every unit has
PrivateTmp=true, so each service had its own budget. Directory, first that is usable: MIA_KITE_LIMITER_DIR (set to
/run/mia/kite-limiter in every MIA unit; created by /etc/tmpfiles.d/mia.conf), KITE_LIMITER_DIR (older name),
/run/mia/kite-limiter when it exists and is writable (manual runs as the service user), else the temp directory
(dev machines and tests). No network and no credentials here. Hooks: `await acquire(family)` for async clients, `acquire_sync(family)` for
threads and scripts; `family_for_path(path)` maps a Kite URL path to its family.
"""
from __future__ import annotations

import asyncio
import os
import tempfile
import threading
import time
from pathlib import Path

# family -> (documented limit per second, target per second used here)
LIMITS = {"quote": (1.0, 0.8), "historical": (3.0, 2.5), "other": (10.0, 8.0)}
_local = threading.Lock()
_local_next: dict[str, float] = {}


def family_for_path(path: str) -> str:
    path = str(path)
    if "/quote" in path or path.rstrip("/").endswith(("/ltp", "/ohlc")):
        return "quote"
    if "/instruments/historical" in path:
        return "historical"
    return "other"


def interval(family: str) -> float:
    target = LIMITS.get(family, LIMITS["other"])[1]
    try:
        target = float(os.getenv(f"KITE_LIMIT_{family.upper()}_PER_SECOND", "") or target)
    except ValueError:
        pass
    return 1.0 / max(target, 0.01)


SHARED_DIR = Path("/run/mia/kite-limiter")


def _fallback_dir() -> Path:
    return Path(tempfile.gettempdir()) / "marketmind-kite-limit"


def state_dir() -> Path:
    """The directory whose files hold each family's next-free slot (see the module note, T-413)."""
    for name in ("MIA_KITE_LIMITER_DIR", "KITE_LIMITER_DIR"):
        value = os.getenv(name, "").strip()
        if value:
            return Path(value)
    try:   # a user outside the service group (a developer, the release gate) may not even see inside /run/mia
        if SHARED_DIR.is_dir() and os.access(SHARED_DIR, os.W_OK | os.X_OK):
            return SHARED_DIR
    except OSError:
        pass
    return _fallback_dir()


def _state_file(family: str) -> Path:
    return state_dir() / f"{family}.next"


def _reserve_in(path: Path, step: float, now) -> float:
    import fcntl
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0)
            try:
                nxt = float(handle.read().strip() or 0)
            except ValueError:
                nxt = 0.0
            current = now()
            slot = max(current, nxt)
            handle.seek(0)
            handle.truncate()
            handle.write(repr(slot + step))
            handle.flush()
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    return max(0.0, slot - current)


def reserve(family: str, now=time.time) -> float:
    """Claim the next slot of `family`; returns the seconds the caller must wait before using it (0 = go now)."""
    step = interval(family)
    path = _state_file(family)
    try:
        try:
            return _reserve_in(path, step, now)
        except OSError:
            # The configured directory is missing or not writable (e.g. tmpfiles not applied yet): the temp
            # directory still shares the budget with every process that sees the same /tmp.
            fallback = _fallback_dir() / path.name
            if fallback == path:
                raise
            return _reserve_in(fallback, step, now)
    except (ImportError, OSError):
        with _local:
            current = now()
            slot = max(current, _local_next.get(family, 0.0))
            _local_next[family] = slot + step
            return max(0.0, slot - current)


async def acquire(family: str) -> None:
    # Grant in the worker while holding the shared lock. Scheduling a future
    # reservation then sleeping outside the lock can compress grants after a
    # delayed wakeup, despite correctly spaced reservation timestamps.
    await asyncio.to_thread(acquire_sync, family)


def _grant_in(path: Path, step: float) -> float:
    import fcntl
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0)
            try:
                next_at = float(handle.read().strip() or 0)
            except ValueError:
                next_at = 0.0
            while True:
                delay = next_at - time.time()
                if delay <= 0:
                    break
                time.sleep(delay)
            granted = time.time()
            handle.seek(0)
            handle.truncate()
            handle.write(repr(granted + step))
            handle.flush()
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    return granted   # T-994: the instant this grant was decided under the lock (what the spacing is measured from)


def acquire_sync(family: str) -> float:
    """Wait for this family's next slot; returns the grant time (T-994: a caller that reads the clock itself after this
    returns can be paused in between under load, so spacing is measured from the returned grant)."""
    step, path = interval(family), _state_file(family)
    try:
        try:
            return _grant_in(path, step)
        except OSError:
            fallback = _fallback_dir() / path.name
            if fallback == path:
                raise
            return _grant_in(fallback, step)
    except (ImportError, OSError):
        with _local:
            next_at = _local_next.get(family, 0.0)
            while True:
                delay = next_at - time.time()
                if delay <= 0:
                    break
                time.sleep(delay)
            granted = time.time()
            _local_next[family] = granted + step
            return granted
