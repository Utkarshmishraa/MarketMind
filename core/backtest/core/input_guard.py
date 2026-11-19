"""P0 data consistency (owner review brief 18 Nov 2026): a backtest replay never reads the input stores while they are
being rewritten, and never starts before the session's settled closes are in.

18 Nov 2026: a deploy's rebuild started 07:43:54 and replayed until 08:42:59; the morning settled-close re-read
(backtest.tools.day_close_reread) rewrote backtest/day and universe/day for session 17 Nov from 08:03 to 08:09:15 while
that replay read the same files, so one run could have read some names before and some after the correction.

Three rules, one module:

- **The input lock** ``<data root>/backtest/.inputs.lock`` (a flock). The re-read holds it EXCLUSIVE for its whole run
  (it takes it before its first Kite read: market-data serves one settled read per token and session, so a read whose
  write would then be refused is lost). A replay (``backtest.core.cli run``: the after-close backtest_run, a deploy's
  rebuild, a run by hand) holds it SHARED for its whole run, and so does the options lane's nightly challenger for its
  tuning (T-4095, ``backtest.research.challenger``). All ask without waiting: busy = a plain refusal, the scheduler asks
  again later (no wait loop here). The OS drops a flock when its process ends, crash or kill included, so a dead holder
  never blocks; the body names the holder (pid, role, since) for the plain line and its age. Nothing else takes it:
  market-data, the collector and the live services never wait on it.
- **The settled dependency** (``replay_wait``): while the session's re-read is due (shared.session.day_close_reread_due)
  and has not COMPLETED, and from ``REREAD_LEAD_MINUTES`` before it becomes due, a replay waits. Complete is only the
  re-read's own progress record (``REREAD_PROGRESS``, written by the job itself, so it survives a scheduler or container
  restart) with that session and state COMPLETE: RUNNING (failed reads, interrupted), NO_LOGIN, DOWN and WINDOW_ENDED
  never count. With ``expired_until`` (the jobs loop: the first after-close slot) a session whose window ended without a
  complete re-read also holds a waiting rebuild until then: the after-close chain's fetch reads that session again
  before its own replay.
- **The input check** (``changed_inputs``): a replay records the input manifest (incremental.input_manifest, the same
  lines its run checkpoint is keyed on) when it starts and compares at the end; any change means the run read a mixed
  set, so it publishes nothing (cli run) and a clean recompute is queued.

Reads files only; no Kite call, no order."""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

import shared.session

INPUT_LOCK = "backtest/.inputs.lock"
REREAD_PROGRESS = "backtest/day_close_reread.json"   # backtest.tools.day_close_reread's own progress record
REREAD_COMPLETE = "COMPLETE"
# A replay that starts this long before the session's settled closes may be read (shared.session.day_close_settled_at)
# waits for that read: 18 Nov 2026 the rebuild started 20 minutes before it and ran 59 minutes; rebuilds measured 59 and
# 96 minutes (17 Oct, 18 Nov). UNCALIBRATED (an ARCHITECT choice: about the longest rebuild seen, rounded up).
REREAD_LEAD_MINUTES = 120
WRITER, READER = "settled close re-read", "backtest replay"


def wall_now() -> datetime:
    """The real IST clock of a replay's start check (backtest/tests/conftest.py pins it, so a test's replay never
    depends on the hour it runs at)."""
    return datetime.now(shared.session.IST)


def lock_path(root) -> Path:
    return Path(root) / INPUT_LOCK


def take(root, *, exclusive: bool, role: str, clock: Callable[[], datetime] | None = None):
    """The input lock, without waiting: exclusive for the writer, shared for a replay. Returns the open handle (kept for
    the whole run; closing it or the process ending releases it), or None when the other side holds it. A filesystem
    without flock never blocks (the line says so; the end-of-run input check still guards the replay)."""
    import fcntl
    path = lock_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+", encoding="utf-8")
    try:
        fcntl.flock(handle, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    except OSError as exc:
        print(f"backtest input lock unavailable ({type(exc).__name__}); running without it", flush=True)
        return handle
    now = (clock or wall_now)()
    handle.seek(0)
    handle.truncate()
    handle.write(json.dumps({"pid": os.getpid(), "role": role, "since": now.isoformat(timespec="seconds")}))
    handle.flush()
    return handle


def holder(root) -> dict | None:
    """Who holds the input lock now (probed: taken exclusive and released at once), else None. ``alive`` says whether
    the named process still runs here (a holder from another process namespace reads False; the lock still counts)."""
    import fcntl
    path = lock_path(root)
    if not path.is_file():
        return None
    try:
        handle = open(path, "a+", encoding="utf-8")
    except OSError:
        return None
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        pass
    except OSError:
        handle.close()
        return None
    else:
        fcntl.flock(handle, fcntl.LOCK_UN)
        handle.close()
        return None
    handle.close()
    try:
        body = json.loads(path.read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):
        body = {}
    body = body if isinstance(body, dict) else {}
    return {**body, "alive": _alive(body.get("pid"))}


def _alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
    except (TypeError, ValueError, ProcessLookupError):
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def holder_line(found: dict | None, now: datetime | None = None) -> str:
    """Plain words for the holder: its role, process and how long it has held the lock."""
    if not found:
        return "nobody"
    words = f"the {found.get('role') or 'other side'} (process {found.get('pid')}"
    try:
        since = datetime.fromisoformat(str(found.get("since")))
        if now is not None and since.tzinfo is not None:
            words += f", for {max(0, int((now - since).total_seconds() // 60))} min"
    except ValueError:
        pass
    return words + ")"


def reread_record(root) -> dict:
    try:
        body = json.loads((Path(root) / REREAD_PROGRESS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return body if isinstance(body, dict) else {}


def reread_complete(root, session: date) -> bool:
    """The re-read of ``session`` finished with every name read (its own record says COMPLETE for that session)."""
    body = reread_record(root)
    return body.get("session") == session.isoformat() and body.get("state") == REREAD_COMPLETE


def replay_wait(root, now: datetime, *, expired_until: datetime | None = None,
                complete: Callable[[date], bool] | None = None) -> str | None:
    """None when a replay may start at ``now``; otherwise why it waits, in plain words. Fails closed on a day the
    calendar cannot verify."""
    done = complete or (lambda day: reread_complete(root, day))
    now = now.astimezone(shared.session.IST)
    session = shared.session.session_of(now)
    if session is None:
        return "the trading calendar cannot verify today, so it cannot say whether the settled closes are in"
    if shared.session.day_close_reread_due(now) == session:
        if done(session):
            return None
        record = reread_record(root)
        state = record.get("state") if record.get("session") == session.isoformat() else None
        return (f"the settled closes of {session:%d %b} are not read in yet (the morning re-read is "
                f"{'at ' + state.lower().replace('_', ' ') if state else 'not started'}); the replay starts once it finished")
    settled = shared.session.day_close_settled_at(session)
    if now >= settled - timedelta(minutes=REREAD_LEAD_MINUTES):
        return (f"the settled closes of {session:%d %b} are read in from {settled:%H:%M}; a replay started now would "
                "still run then, so it starts once they are in")
    if expired_until is not None and now < expired_until:
        before = shared.session.previous_session(session)
        if now.date() == session and not done(before):
            return (f"the settled closes of {before:%d %b} were not read in before the pre-open; the after-close chain "
                    "reads that session again before its replay")
    return None


def changed_inputs(before: list[str], root, config: dict) -> list[str]:
    """The input files that changed since ``before`` (incremental.input_manifest at the run's start), in words."""
    from backtest.core.incremental import input_manifest, manifest_changes, manifest_fingerprint
    after = input_manifest(root, config)
    if manifest_fingerprint(after) == manifest_fingerprint(before):
        return []
    return manifest_changes(before, after) or ["the input folders changed"]
