"""One shared request budget per Kite endpoint family (T-374, M-005).

Kite Connect limits are per API key, and one key is shared by every process here (Orchestrator, the server, Insight data,
the signal engine, batch jobs). T-3311: with a second Kite account (kite_limits.yaml ``accounts``) each account's key
has its own budget (``account=``); the primary account keeps the files it always had. The documented limits and the targets live in ONE place, core/config/kite_limits.yaml,
with their primary-source citation (T-1520). This module spaces calls to a TARGET below each limit; a caller waits
for its slot (queues). T-3506: the wait is bounded (kite_limits.yaml ``queue``): at most ``max_waiters`` callers wait in one
process's queue of a family (a newcomer of a higher lane takes the place of the last waiter of the lowest lane), and a
caller waits at most its lane's ``max_wait_seconds`` for its slot (the in-process queue and the shared slot together);
past either it is refused with KiteQueueFull / KiteQueueTimeout and spends no slot. A caller cancelled while its slot is
being waited for in the worker thread (``acquire``) takes no later grant: the worker gives the slot up unwritten. The next-free slot of each family lives in a small file guarded by
an exclusive lock (POSIX flock), so separate processes share it; without the lock facility it degrades to one budget per
process.
T-413 (8 Oct 2026): the state directory must be the SAME for every service. The temp directory is not: every unit has
PrivateTmp=true, so each service had its own budget. Directory, first that is usable: MIA_KITE_LIMITER_DIR (set to
/run/mia/kite-limiter in every core unit; created by /etc/tmpfiles.d/mia.conf), KITE_LIMITER_DIR (older name),
/run/mia/kite-limiter when it exists and is writable (manual runs as the service user), else the temp directory
(dev machines and tests). No network and no credentials here. Hooks: `await acquire(family)` for async clients, `acquire_sync(family)` for
threads and scripts; `family_for_path(path)` maps a Kite URL path to its family.
T-1976: callers of one family in one process queue in a `LaneGate` (urgent, normal, bulk lanes per caller tag from
kite_limits.yaml `lanes`), so capture gap repair and open-position quotes take the next slot before bulk candle refreshes.
T-3507: the lanes hold ACROSS processes too. A caller that must wait registers its lane and ask time in the family's
shared ``<budget>.waiters`` file (beside ``<budget>.next``, under the same flock), with the time it looks next; a slot
is granted only to the waiting caller first by (lane, ask time), so a bulk burst in one service (jobs and backtest reads
through market-data, or the broker's own reads) yields the next slot to an urgent waiter in another. The lock is held
only to decide, never while sleeping; a grant is made at the actual time, at or after the family's next slot, and the
next slot is written from it, so the spacing (below Kite's per-second limits) is unchanged.
"""
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import heapq
import json
import os
import tempfile
import threading
import time
from pathlib import Path

LIMITS_FILE = Path(__file__).resolve().parent / "config" / "kite_limits.yaml"


def _load_limits(path: Path = LIMITS_FILE) -> tuple[dict[str, tuple[float, float]], dict]:
    """T-1520: family -> (documented limit per second, target per second) from core/config/kite_limits.yaml, the one
    place the limits live (with its primary-source citation). A missing or malformed file is an error, never a guess."""
    import yaml
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    limits = {name: (float(row["limit_per_second"]), float(row["target_per_second"]))
              for name, row in (data.get("families") or {}).items()}
    if "other" not in limits or any(not 0 < target <= limit for limit, target in limits.values()):
        raise ValueError(f"{path}: every family needs 0 < target_per_second <= limit_per_second, and 'other' must exist")
    return limits, dict(data.get("source") or {})


# family -> (documented limit per second, target per second used here)
LIMITS, LIMITS_SOURCE = _load_limits()

# T-1976 (live 26 Oct: historical pinned at the target all session, ~59 s waited per minute, 1044 of 1271 calls from
# decisions' candle refreshes; capture gap repair and open-position quotes queued FIFO behind them). Priority lanes:
# within one family, a waiting caller of a higher lane takes the next slot before any waiting caller of a lower lane.
# The budget is unchanged (the same slot spacing per family, Kite's documented limits above); only the ORDER of the
# waiters changes. Lane per caller tag (X-MarketMind-Caller) from kite_limits.yaml `lanes`; any other tag is normal.
# T-3289: the lane rule lives in shared.contracts.kite_history (one reader of kite_limits.yaml), so the read-time
# measures (shared.observability) can leave the bulk lane out without loading this Kite module.
from shared.contracts.kite_history import CALLER_LANES, DEFAULT_LANE, LANES, lane_for  # noqa: E402,F401


class KiteQueueFull(RuntimeError):
    """T-3506: this process's queue for the family already holds ``max_waiters`` callers (or a higher lane took this
    caller's place): refused at once, no slot spent."""


class KiteQueueTimeout(RuntimeError):
    """T-3506: the caller would wait longer than its lane's ``max_wait_seconds`` for a slot: refused, no slot spent."""


class _Abandoned(RuntimeError):
    """The async caller was cancelled while its worker thread waited for the slot: the slot is given up unwritten."""


def _load_queue(path: Path = LIMITS_FILE) -> dict:
    """T-3506: kite_limits.yaml ``queue``: ``max_waiters`` (a whole number >= 1) and ``max_wait_seconds`` per lane (a
    positive number for each of LANES). A missing or malformed block is an error, never a guess."""
    import yaml
    block = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("queue")
    if not isinstance(block, dict):
        raise ValueError(f"{path}: queue needs max_waiters and max_wait_seconds")
    most, waits = block.get("max_waiters"), block.get("max_wait_seconds")
    if isinstance(most, bool) or not isinstance(most, int) or most < 1:
        raise ValueError(f"{path}: queue.max_waiters must be a whole number >= 1")
    if not isinstance(waits, dict) or set(waits) != set(LANES) or any(
            isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= 3600 for v in waits.values()):
        raise ValueError(f"{path}: queue.max_wait_seconds needs a number in (0, 3600] for each of {', '.join(LANES)}")
    return {"max_waiters": most, "max_wait_seconds": {lane: float(v) for lane, v in waits.items()}}


QUEUE = _load_queue()
_MAX_WAIT: contextvars.ContextVar[float | None] = contextvars.ContextVar("kite_limiter_max_wait", default=None)
_LANE: contextvars.ContextVar[str | None] = contextvars.ContextVar("kite_limiter_lane", default=None)
CANCEL_POLL_S = 0.05   # how often a worker waiting for an async caller's slot checks that the caller is still there


def max_wait(lane: str | None) -> float:
    """T-3506: the longest a caller of ``lane`` waits for a Kite slot (kite_limits.yaml queue.max_wait_seconds)."""
    return QUEUE["max_wait_seconds"][lane if lane in LANES else DEFAULT_LANE]


@contextlib.contextmanager
def in_lane(lane: str | None):
    """T-3507: within the block, ``acquire`` / ``acquire_sync`` wait for the shared slot as a caller of ``lane`` (None:
    normal) against every process's waiters. A context value, like ``wait_limit``."""
    token = _LANE.set(lane)
    try:
        yield
    finally:
        _LANE.reset(token)


@contextlib.contextmanager
def wait_limit(seconds: float | None):
    """T-3506: within the block, ``acquire`` / ``acquire_sync`` refuse (KiteQueueTimeout) a slot that would come later
    than ``seconds`` after they are asked (None: no limit). A context value, so a worker thread started by ``acquire``
    sees it and the callers' signatures stay as they are."""
    token = _MAX_WAIT.set(seconds)
    try:
        yield
    finally:
        _MAX_WAIT.reset(token)


class LaneGate:
    """One process's queue for one endpoint family (T-951: a queue per family, so a quote wait never holds back a
    candle read), ordered by lane, then by arrival (T-1976). ``async with gate.slot(lane):`` holds the family's turn;
    one holder at a time, and on release the earliest waiter of the highest lane goes next. A waiter that is cancelled
    leaves the queue (a turn handed to it just as it was cancelled is passed on).
    T-3506: at most ``max_waiters`` wait (default kite_limits.yaml queue.max_waiters): when full, a newcomer of a higher
    lane takes the place of the latest waiter of the lowest lane (that one gets KiteQueueFull), else the newcomer gets
    KiteQueueFull. ``slot(lane, max_wait)`` gives up after ``max_wait`` seconds in the queue (KiteQueueTimeout).
    ``refused`` / ``timed_out`` count both."""

    def __init__(self, max_waiters: int | None = None):
        self._busy = False
        self._waiting: list = []                 # heap of (lane rank, arrival, future)
        self._arrivals = 0
        self.max_waiters = QUEUE["max_waiters"] if max_waiters is None else int(max_waiters)
        self.refused = 0
        self.timed_out = 0

    def waiting(self) -> dict[str, int]:
        counts = {lane: 0 for lane in LANES}
        for rank, _, future in self._waiting:
            if not future.done():
                counts[LANES[rank]] += 1
        return counts

    def _release(self) -> None:
        while self._waiting:
            _, _, future = heapq.heappop(self._waiting)
            if not future.done():
                future.set_result(None)          # the turn passes straight to it (still busy)
                return
        self._busy = False

    async def _enter(self, lane: str, max_wait: float | None = None) -> None:
        if not self._busy and not self._waiting:
            self._busy = True
            return
        rank = LANES.index(lane if lane in LANES else DEFAULT_LANE)
        live = [entry for entry in self._waiting if not entry[2].done()]
        if len(live) != len(self._waiting):      # drop the entries of waiters already gone (bounded memory)
            self._waiting = live
            heapq.heapify(self._waiting)
        if len(live) >= self.max_waiters:
            worst = max(live, key=lambda entry: (entry[0], entry[1]))   # the lowest lane's latest arrival
            self.refused += 1
            if worst[0] <= rank:
                raise KiteQueueFull(f"{len(live)} Kite reads already wait in this queue (at most {self.max_waiters})")
            worst[2].set_exception(KiteQueueFull(f"a more urgent Kite read took this place in a full queue "
                                                 f"(at most {self.max_waiters} wait)"))
        future = asyncio.get_running_loop().create_future()
        self._arrivals += 1
        heapq.heappush(self._waiting, (rank, self._arrivals, future))
        try:
            if max_wait is None:
                await future
            else:
                await asyncio.wait_for(future, max_wait)
        except (asyncio.CancelledError, asyncio.TimeoutError) as exc:
            if future.done() and not future.cancelled() and future.exception() is None:
                self._release()                  # it was handed the turn as it was cancelled: hand it on
            if isinstance(exc, asyncio.TimeoutError):
                self.timed_out += 1
                raise KiteQueueTimeout(f"waited over {max_wait:g} s in the Kite queue") from None
            raise

    def slot(self, lane: str, max_wait: float | None = None):
        gate = self

        class _Slot:
            async def __aenter__(self):
                await gate._enter(lane, max_wait)

            async def __aexit__(self, *exc):
                gate._release()
                return False
        return _Slot()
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


SHARED_DIR = Path("/run/core/kite-limiter")


def _fallback_dir() -> Path:
    return Path(tempfile.gettempdir()) / "marketmind-kite-limit"


def state_dir() -> Path:
    """The directory whose files hold each family's next-free slot (see the module note, T-413)."""
    for name in ("MM_KITE_LIMITER_DIR", "KITE_LIMITER_DIR"):
        value = os.getenv(name, "").strip()
        if value:
            return Path(value)
    try:   # a user outside the service group (a developer, the release gate) may not even see inside /run/core
        if SHARED_DIR.is_dir() and os.access(SHARED_DIR, os.W_OK | os.X_OK):
            return SHARED_DIR
    except OSError:
        pass
    return _fallback_dir()


def _budget_name(family: str, account: str | None = None) -> str:
    """T-3311: Kite limits are per API key (https://kite.trade/docs/connect/v3/exceptions/, retrieved 2026-11-12), so
    each Kite account (kite_limits.yaml ``accounts``) spends its own budget. The primary account keeps the file names
    it always had (``<family>``), so one-account machines and every running process are unchanged; another account's
    files are ``<account>.<family>``."""
    from shared.contracts.kite_session import PRIMARY_ACCOUNT, session_env_var
    if not account or account == PRIMARY_ACCOUNT:
        return family
    session_env_var(account)                     # validates the id (it names a file)
    return f"{account}.{family}"


def _state_file(family: str, account: str | None = None) -> Path:
    return state_dir() / f"{_budget_name(family, account)}.next"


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


def reserve(family: str, now=time.time, account: str | None = None) -> float:
    """Claim the next slot of `family` (of ``account``'s API key, T-3311); returns the seconds the caller must wait
    before using it (0 = go now)."""
    step = interval(family)
    path = _state_file(family, account)
    local_key = _budget_name(family, account)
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
            slot = max(current, _local_next.get(local_key, 0.0))
            _local_next[local_key] = slot + step
            return max(0.0, slot - current)


# T-3441 (12 Nov 09:15 open, HTTP 429): the rest after a 429 is the KEY's, not one process's. Kite's limits are per API
# key (https://kite.trade/docs/connect/v3/exceptions/, retrieved 2026-11-12), and market-data, the server and the jobs
# all spend the same key through the slot files above, so a 429 pushes that key's family slot (``<family>.next`` of
# ``_budget_name``) to at least now + the rest: every process's next grant on that key waits it out. The read is never
# moved to another key because of a 429 or a busy budget (committee review 13 Nov 2026, Kite Connect terms 2(a)/(b),
# https://kite.trade/terms, retrieved 2026-11-13), except the quote and urgent / normal history reads the owner put on
# the key with the most free budget, retried once on the other key after a 429 (19 Nov 2026, T-3857, kite_limits.yaml
# ``read_spread``; each key still spends only its own budget). ARCHITECT choices (spacing margins, not Kite rules): the rest without
# Retry-After (T-3440: 1 s let the open burst hit 429 again at once) and the longest rest honoured.
RATE_LIMIT_COOL_S = 3.0
RATE_LIMIT_REST_MAX_S = 60.0


def rest_seconds(response) -> float:
    """The rest a 429 answer asks for: its Retry-After (delta seconds), else RATE_LIMIT_COOL_S; 1 .. RATE_LIMIT_REST_MAX_S."""
    from shared.contracts.kite_session import retry_after_seconds
    return retry_after_seconds(response, RATE_LIMIT_COOL_S, RATE_LIMIT_REST_MAX_S)


def _push_in(path: Path, until: float) -> float:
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
            nxt = max(nxt, until)
            handle.seek(0)
            handle.truncate()
            handle.write(repr(nxt))
            handle.flush()
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    return nxt


def rest_after_429(family: str, response=None, account: str | None = None, now=None) -> float:
    """Kite answered 429 on ``account``'s key (None = the primary) for ``family``: that key's family slot moves to
    max(next, now + rest), so every process waits the rest out on that key. Returns the rest in seconds. Never raises
    for a missing lock facility or directory (the process-local budget rests then)."""
    now = now or time.time
    rest = rest_seconds(response)
    until = now() + rest
    path = _state_file(family, account)
    try:
        try:
            _push_in(path, until)
        except OSError:
            fallback = _fallback_dir() / path.name
            if fallback == path:
                raise
            _push_in(fallback, until)
    except (ImportError, OSError):
        with _local:
            key = _budget_name(family, account)
            _local_next[key] = max(_local_next.get(key, 0.0), until)
    return rest


def rest_left(family: str, account: str | None = None, now=None) -> float:
    """Seconds until ``account``'s key may next be spent on ``family`` (the shared slot; 0 = now). Beyond one slot's
    spacing (``interval``) this is a rest after a 429, set by any process (``rest_after_429``)."""
    now = now or time.time
    path = _state_file(family, account)
    for candidate in (path, _fallback_dir() / path.name):
        try:
            text = candidate.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        try:
            return max(0.0, float(text or 0) - now())
        except ValueError:
            return 0.0
    with _local:
        return max(0.0, _local_next.get(_budget_name(family, account), 0.0) - now())


async def acquire(family: str, account: str | None = None) -> None:
    # The grant is decided under the shared lock at the actual time (never a reservation slept on outside the lock,
    # which compressed grants after a delayed wakeup, T-994). The caller's lane (in_lane) reaches the worker through the
    # copied context, as the wait limit does.
    # T-3506: a cancelled caller's worker would go on waiting and take a grant nobody uses; the event tells it to give
    # the slot up unwritten (checked every CANCEL_POLL_S while it waits). The wait limit (wait_limit) reaches the worker
    # through the copied context.
    abandoned = threading.Event()
    try:
        await asyncio.to_thread(acquire_sync, family, None, None, account, abandoned=abandoned)
    except asyncio.CancelledError:
        abandoned.set()
        raise


# T-1143 (owner 20 Oct: "keep check if we are not hitting limit on kite api"): every grant is counted here, the one place
# every service's Kite call passes through, per family and per minute, with the time the caller waited for its slot. The
# counts sit beside the family's slot file and are written while that family's lock is held, so no second lock is needed.
USAGE_MINUTES = 60


def _usage_file(family: str, base: Path | None = None, account: str | None = None) -> Path:
    return (base or state_dir()) / f"{_budget_name(family, account)}.usage"


def _record(path: Path, granted: float, waited: float) -> None:
    """Add one grant to the per-minute ring in `path` (caller holds the family lock). Never raises: counting must not
    stop a Kite call."""
    try:
        try:
            rows = json.loads(path.read_text(encoding="utf-8") or "[]")
        except (OSError, ValueError):
            rows = []
        minute = int(granted // 60) * 60
        keep = [r for r in rows if isinstance(r, list) and len(r) == 4 and r[0] > minute - USAGE_MINUTES * 60]
        if keep and keep[-1][0] == minute:
            keep[-1] = [minute, keep[-1][1] + 1, round(keep[-1][2] + waited, 3), round(max(keep[-1][3], waited), 3)]
        else:
            keep.append([minute, 1, round(waited, 3), round(waited, 3)])
        tmp = path.with_suffix(".usage.tmp")
        tmp.write_text(json.dumps(keep), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


_local_usage: dict[str, list] = {}


def _wait_for(next_at: float, asked: float, now, sleep, limit: float | None, abandoned) -> None:
    """Sleep until ``next_at`` (the family's next free slot). T-3506: refuse at once (KiteQueueTimeout, nothing written)
    when that slot is later than ``limit`` seconds after ``asked``; with ``abandoned`` (an async caller's event) sleep in
    CANCEL_POLL_S steps and give up (_Abandoned, nothing written) once it is set."""
    while True:
        if abandoned is not None and abandoned.is_set():
            raise _Abandoned("the caller is gone")
        delay = next_at - now()
        if delay <= 0:
            return
        if limit is not None and next_at - asked > limit:
            raise KiteQueueTimeout(f"the next Kite slot is {next_at - asked:.1f} s away (at most {limit:g} s)")
        sleep(delay if abandoned is None else min(delay, CANCEL_POLL_S))


# T-3507: the cross-process waiting list of one family budget: waiter id -> [lane rank, ask time, next look]. A waiter
# rewrites its row each time it looks; a row whose next look is more than WAITER_STALE_S past (its process died or was
# killed) is ignored and dropped, so a dead waiter holds no one back longer than that. Every service runs on one host
# and shares its wall clock. YIELD_S: how soon a caller that left a free slot to a better waiter looks again.
# ARCHITECT choices (engineering margins, not Kite rules).
WAITER_STALE_S = 3.0
YIELD_S = 0.01


def _rank(lane: str | None) -> int:
    return LANES.index(lane if lane in LANES else DEFAULT_LANE)


def _read_waiters(path: Path, current: float) -> dict:
    try:
        rows = json.loads(path.read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):
        return {}
    if not isinstance(rows, dict):
        return {}
    return {k: v for k, v in rows.items() if isinstance(v, list) and len(v) == 3 and current - v[2] <= WAITER_STALE_S}


def _write_waiters(path: Path, rows: dict) -> None:
    """Caller holds the family lock."""
    tmp = path.with_suffix(".waiters.tmp")
    tmp.write_text(json.dumps(rows), encoding="utf-8")
    os.replace(tmp, path)


def _grant_in(path: Path, step: float, now=None, sleep=None, limit: float | None = None, abandoned=None,
              lane: str | None = None) -> float:
    """Wait for the family's next slot and take it; T-3507: only once no waiter of any process is ahead of this caller
    by (lane, ask time). The lock is held to decide only; between looks the caller sleeps outside it (until the slot, or
    YIELD_S when a better waiter is taking a free slot), its row saying when it looks next."""
    import fcntl
    now, sleep = now or time.time, sleep or time.sleep   # read at call time (T-1541: a default bound at import ignores a patched clock)
    path.parent.mkdir(parents=True, exist_ok=True)
    waiters_path = path.with_suffix(".waiters")
    asked = now()
    me = (_rank(lane), asked, f"{os.getpid()}.{threading.get_ident()}.{time.perf_counter_ns()}")
    with open(path, "a+") as handle:
        while True:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                handle.seek(0)
                try:
                    next_at = float(handle.read().strip() or 0)
                except ValueError:
                    next_at = 0.0
                current = now()
                rows = _read_waiters(waiters_path, current)
                ahead = any((row[0], row[1], key) < me for key, row in rows.items() if key != me[2])
                refusal = None
                if abandoned is not None and abandoned.is_set():
                    refusal = _Abandoned("the caller is gone")
                elif limit is not None and max(next_at, current) - asked > limit:
                    refusal = KiteQueueTimeout(f"the next Kite slot is {max(next_at, current) - asked:.1f} s away "
                                               f"(at most {limit:g} s)")
                if refusal is not None or (not ahead and next_at <= current):
                    if rows.pop(me[2], None) is not None:
                        _write_waiters(waiters_path, rows)
                    if refusal is not None:
                        raise refusal                    # nothing written: the slot stays for the next caller
                    handle.seek(0)
                    handle.truncate()
                    handle.write(repr(current + step))
                    handle.flush()
                    _record(path.with_suffix(".usage"), current, max(0.0, current - asked))
                    return current   # T-994: the instant this grant was decided under the lock (what the spacing is measured from)
                pause = next_at - current if next_at > current else YIELD_S   # else a better waiter takes this free slot
                if abandoned is not None:
                    pause = min(pause, CANCEL_POLL_S)
                if limit is not None:
                    pause = min(pause, max(YIELD_S, asked + limit - current))
                rows[me[2]] = [me[0], me[1], current + pause]
                _write_waiters(waiters_path, rows)
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            sleep(pause)


def acquire_sync(family: str, now=None, sleep=None, account: str | None = None, *, abandoned=None,
                 lane: str | None = None) -> float:
    """Wait for this family's next slot; returns the grant time (T-994: a caller that reads the clock itself after this
    returns can be paused in between under load, so spacing is measured from the returned grant). ``now`` / ``sleep``
    are the clock (as for ``reserve``): tests pass a fixed one (T-1541), live uses the wall clock. ``account``
    (T-3311): whose API key the call spends; None = the primary account. T-3506: inside ``wait_limit(s)`` a slot more
    than ``s`` seconds away is refused (KiteQueueTimeout) without being taken; ``abandoned`` (set by ``acquire`` when its
    caller is cancelled) gives the slot up unwritten (_Abandoned). ``lane`` (T-3507; None = the ``in_lane`` value, else
    normal): this caller's place against every process's waiters for the family and key (``_grant_in``)."""
    now, sleep = now or time.time, sleep or time.sleep
    limit = _MAX_WAIT.get()
    lane = lane if lane is not None else _LANE.get()
    step, path = interval(family), _state_file(family, account)
    local_key = _budget_name(family, account)
    try:
        try:
            return _grant_in(path, step, now, sleep, limit, abandoned, lane)
        except OSError:
            fallback = _fallback_dir() / path.name
            if fallback == path:
                raise
            return _grant_in(fallback, step, now, sleep, limit, abandoned, lane)
    except (ImportError, OSError):
        with _local:
            asked = now()
            next_at = _local_next.get(local_key, 0.0)
            _wait_for(next_at, asked, now, sleep, limit, abandoned)
            granted = now()
            _local_next[local_key] = granted + step
            minute, waited = int(granted // 60) * 60, max(0.0, granted - asked)
            ring = [r for r in _local_usage.get(local_key, []) if r[0] > minute - USAGE_MINUTES * 60]
            if ring and ring[-1][0] == minute:
                ring[-1] = [minute, ring[-1][1] + 1, ring[-1][2] + waited, max(ring[-1][3], waited)]
            else:
                ring.append([minute, 1, waited, waited])
            _local_usage[local_key] = ring
            return granted


def _minute_view(row, family: str) -> dict:
    limit = LIMITS[family][0]
    per_s = row[1] / 60.0
    return {"minute_utc": time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(row[0])), "requests": row[1],
            "per_second": round(per_s, 2), "percent_of_limit": round(100.0 * per_s / limit, 1),
            "waited_s": round(row[2], 1), "longest_wait_s": round(row[3], 2)}


def usage(now: float | None = None, base: Path | None = None, account: str | None = None) -> dict:
    """T-1143: Kite request use per family from the shared counts: the last complete minute and the busiest minute of the
    last hour, each against the documented limit; `status` is OK below 80 % of the limit, NEAR_LIMIT from 80 % (the
    target this module spaces calls to) and AT_LIMIT from 95 % (a 429 is then one burst away). Waiting for a slot is
    reported separately: it is the cost of staying under the limit, not an error."""
    now = time.time() if now is None else now
    current = int(now // 60) * 60
    families = {}
    for family, (limit, target) in LIMITS.items():
        try:
            rows = json.loads(_usage_file(family, base, account).read_text(encoding="utf-8") or "[]")
        except (OSError, ValueError):
            rows = list(_local_usage.get(_budget_name(family, account), []))
        rows = [r for r in rows if isinstance(r, list) and len(r) == 4 and current - USAGE_MINUTES * 60 <= r[0] < current]
        last = next((r for r in rows if r[0] == current - 60), [current - 60, 0, 0.0, 0.0])
        peak = max(rows, key=lambda r: r[1], default=last)
        worst = max(_minute_view(last, family)["percent_of_limit"], _minute_view(peak, family)["percent_of_limit"])
        families[family] = {
            "limit_per_second": limit, "target_per_second": round(1.0 / interval(family), 2),
            "last_minute": _minute_view(last, family), "busiest_minute_last_hour": _minute_view(peak, family),
            "requests_last_hour": sum(r[1] for r in rows),
            "status": "AT_LIMIT" if worst >= 95 else "NEAR_LIMIT" if worst >= 80 else "OK",
        }
    return {"source": "kite_limiter (every service's Kite REST call)", "limits_source":
            f"{LIMITS_SOURCE.get('url')} (read {LIMITS_SOURCE.get('retrieved')})", "families": families,
            "status": _worst(f["status"] for f in families.values())}


# T-3408: per account key, the reads that MOVED AWAY from it to another logged-in key (its session ended; committee review
# 13 Nov 2026: never because it was busy or answered 429) and every HTTP 429 ("Too many requests", https://kite.trade/docs/connect/v3/exceptions/) it answered, per
# minute for USAGE_MINUTES, beside its budget files so every process (market-data, broker) adds to and reads the same
# counts. Never raises: counting must not stop a Kite call.
EVENTS = ("moved_away", "http_429")


def _events_file(account: str | None = None, base: Path | None = None) -> Path:
    return (base or state_dir()) / f"{_budget_name('events', account)}.json"


def note_event(kind: str, account: str | None = None, now: float | None = None, base: Path | None = None) -> None:
    if kind not in EVENTS:
        raise ValueError(f"not a Kite key event: {kind!r}")
    now = time.time() if now is None else now
    minute = int(now // 60) * 60
    path = _events_file(account, base)
    try:
        import fcntl
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a+", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                handle.seek(0)
                try:
                    body = json.loads(handle.read() or "{}")
                except ValueError:
                    body = {}
                rows = [r for r in (body.get(kind) or []) if isinstance(r, list) and len(r) == 2
                        and r[0] > minute - USAGE_MINUTES * 60]
                if rows and rows[-1][0] == minute:
                    rows[-1] = [minute, rows[-1][1] + 1]
                else:
                    rows.append([minute, 1])
                body[kind] = rows
                handle.seek(0)
                handle.truncate()
                handle.write(json.dumps(body))
                handle.flush()
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except (ImportError, OSError):
        with _local:
            rows = _local_usage.setdefault(f"{_budget_name('events', account)}.{kind}", [])
            if rows and rows[-1][0] == minute:
                rows[-1] = [minute, rows[-1][1] + 1]
            else:
                rows.append([minute, 1])


def events_last_hour(account: str | None = None, now: float | None = None, base: Path | None = None) -> dict:
    """Per event kind, the count in the last USAGE_MINUTES minutes (this minute included)."""
    now = time.time() if now is None else now
    since = int(now // 60) * 60 - USAGE_MINUTES * 60
    try:
        body = json.loads(_events_file(account, base).read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):
        body = {k: _local_usage.get(f"{_budget_name('events', account)}.{k}", []) for k in EVENTS}
    return {k: sum(r[1] for r in (body.get(k) or []) if isinstance(r, list) and len(r) == 2 and r[0] > since)
            for k in EVENTS}


_STATUS_RANK = ("OK", "NEAR_LIMIT", "AT_LIMIT")


def _worst(statuses) -> str:
    return max(statuses, key=lambda s: _STATUS_RANK.index(s) if s in _STATUS_RANK else 0, default="OK")


def usage_by_key(now: float | None = None, base: Path | None = None, extra: dict | None = None) -> dict:
    """T-3408 (owner 12 Nov 2026, two Kite keys): ``usage`` for EVERY registered account's key (kite_limits.yaml
    ``accounts``), each family as requests in the last complete minute against Kite's documented limit per minute
    (quote 60, historical 180, other 600: https://kite.trade/docs/connect/v3/exceptions/), so each key's own budget is
    seen. The top level is the primary account's ``usage`` (as before, for older readers) with ``status`` the worst of
    every key and ``keys`` one row per account. ``extra`` (market-data's counters): account -> fields merged into its row
    (reads moved away from the key, 429 answers). Ids and labels only."""
    from shared.contracts.kite_session import ACCOUNTS, PRIMARY_ACCOUNT
    rows = []
    for account in ACCOUNTS:
        one = usage(now, base, None if account.id == PRIMARY_ACCOUNT else account.id)
        families = {}
        for family, f in one["families"].items():
            last, peak = f["last_minute"], f["busiest_minute_last_hour"]
            families[family] = {"requests_last_minute": last["requests"],
                                "limit_per_minute": round(f["limit_per_second"] * 60),
                                "percent_of_limit": last["percent_of_limit"],
                                "busiest_percent_last_hour": peak["percent_of_limit"],
                                "requests_last_hour": f["requests_last_hour"],
                                "longest_wait_s": last["longest_wait_s"], "status": f["status"]}
        events = events_last_hour(None if account.id == PRIMARY_ACCOUNT else account.id, now, base)
        rows.append({"account": account.id, "label": account.label, "role": account.role, "status": one["status"],
                     "families": families, "moved_away_last_hour": events["moved_away"],
                     "http_429_last_hour": events["http_429"], **((extra or {}).get(account.id) or {})})
    top = usage(now, base)
    top["keys"] = rows
    top["status"] = _worst([top["status"], *(r["status"] for r in rows)])
    return top
