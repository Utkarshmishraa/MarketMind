"""T-3475: is the collector resting for the night? ONE read-only answer for every reader of the collector.

After its after-close work the host watchdog's rest cycle (deploy/docker/rest_cycle.py) stops the collector and records
the session whose rest ran in its state file, ``rest.collector_rested_session`` (``rest.rested_session`` for the whole
night rest). T-3538 (review 14 Nov 2026): ``collector_rested_session`` is written BEFORE the stop is launched (the rest
requested), so a reader trusting it skipped a collector that was still up or whose stop failed. The collector counts as
resting only once the stop is CONFIRMED (``rest.collector_rest_confirmed``: the watchdog's next pass after the stop's
rest-log row said docker_down_exit 0); ``rest_record`` reports the request as ``collector_requested``. Before this module only the status pages read that record (ideas.ops_board), while the readers of the
collector (ideas: engine bars, the plan's scanner, stream leases, the one-minute liveness probe; trades: the tick
stream) kept calling it all night and logged a ConnectTimeout line per try.

Two answers, both read-only (this module never starts, stops or restarts anything):

* ``night_rest(now)``: the status pages' view (T-2474): off-market, a rest marker for the session ``now`` belongs to or
  later means resting until the pre-open.
* ``resting(now, reader=...)``: may a reader skip calling the collector now? ``night_rest``'s collector answer, ended
  early when the collector was started again after the rest: the watchdog's morning start of a later day
  (``start.day`` after the rested session with an attempt) or the owner's ``mm start`` (the ``awake`` marker, newer than
  the collector's rest). While it holds, a reader makes no request and logs no failure; the process logs one
  ``collector_resting`` line per rested session and one ``collector_rest_over`` line when it ends.

Time only through shared.session (``quiet_since`` / ``session_of``): from the earliest pre-open to the F&O close, or on
a day the calendar does not verify, nothing is resting. A missing or unreadable state file is not resting: the readers
keep today's behaviour (fail toward trying), and ``rest_record`` says why (``record``: missing / unreadable)."""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import shared.session

_log = logging.getLogger(__name__)   # routed by shared.observability

STATE_DIR_ENV = "MARKETMIND_STATE_DIR"   # the read-only watchdog folder (compose: /var/lib/core/watchdog)
DEFAULT_STATE_DIR = "/var/lib/marketmind"
STATE_FILE = "state.json"                # deploy/docker/watchdog.py state: ``rest`` and ``start``
AWAKE_FILE = "awake"                     # rest_cycle.AWAKE_FILE: the owner's ``mm start`` after a rest
STARTED_BY_OWNER = "mm start"            # rest_cycle's ``by`` of that marker (a deploy's names its lane and commit)

_lock = threading.Lock()
# path -> ((mtime_ns, size), parsed body): one stat per read, a parse only when the file changed
_files: dict[Path, tuple[tuple[int, int], Any]] = {}
_logged: dict[str, str] = {}               # "session" -> the rested session already logged as resting


def watchdog_dir() -> Path:
    """The read-only watchdog folder this service mounts (MARKETMIND_STATE_DIR)."""
    return Path(os.getenv(STATE_DIR_ENV, DEFAULT_STATE_DIR))


def _read(path: Path) -> tuple[str, Any]:
    """("ok", body) / ("missing", None) / ("unreadable", None); the body is re-parsed only when the file changed."""
    try:
        st = path.stat()
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        return "missing", None
    with _lock:
        kept = _files.get(path)
    if kept is not None and kept[0] == stamp:
        return "ok", kept[1]
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "unreadable", None
    with _lock:
        _files[path] = (stamp, body)
    return "ok", body


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _at(value: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else None


def rest_record(now: datetime, *, state_dir: Path | None = None, schedule: Any = None) -> dict[str, Any]:
    """The rest cycle's record at ``now``: {collector, stack, session, should_run, record, started_again}.
    ``record``: "ok" / "missing" / "unreadable" / None (not read: ``now`` may not rest). ``started_again``: the collector
    was started after its rest (a later day's morning start, or the owner's ``mm start``)."""
    sched = schedule or shared.session.load()
    out = {"collector": False, "stack": False, "session": None, "should_run": True, "record": None,
           "started_again": False, "collector_requested": False}
    session = shared.session.session_of(now, sched)
    if session is None or shared.session.quiet_since(now, sched) is None:
        return out
    day = session.isoformat()
    out.update(session=day, should_run=False)
    folder = state_dir or watchdog_dir()
    status, body = _read(folder / STATE_FILE)
    out["record"] = status if status != "ok" or isinstance(body, dict) else "unreadable"
    if out["record"] != "ok":
        return out
    rest, start = _dict(body.get("rest")), _dict(body.get("start"))
    on_or_after = lambda key: isinstance(rest.get(key), str) and rest[key] >= day   # noqa: E731 - ISO dates
    stack = on_or_after("rested_session")
    out.update(stack=stack, collector=stack or on_or_after("collector_rest_confirmed"),   # T-3538: confirmed only
               collector_requested=on_or_after("collector_rested_session"))
    rested = max((v for v in (rest.get("collector_rested_session"), rest.get("rested_session")) if isinstance(v, str)),
                 default=None)
    morning = isinstance(start.get("day"), str) and rested is not None and start["day"] > rested \
        and bool(start.get("attempts"))
    awake_status, awake = _read(folder / AWAKE_FILE)
    woke, put_down = _at(_dict(awake).get("since")), _at(rest.get("collector_launched_at") or rest.get("rest_launched_at"))
    # T-4065 (live 17 Nov 2026: an app deploy at 19:32 IST during the rest, then "Live bars from the collector not
    # available: connection timed out; trying again in 300 s" all night): a deploy that starts a resting app stack writes
    # the awake marker too (DesiredStack.ps1 Set-MmAwakeAfterDeploy, by "mm <lane> <sha>"), but no app deploy starts the
    # collector (its own project, CLAUDE.md). Only the owner's ``mm start`` (or an older marker naming no one) does
    by = _dict(awake).get("by")
    starts_collector = by is None or str(by).strip() == STARTED_BY_OWNER
    owner = awake_status == "ok" and starts_collector and woke is not None and (put_down is None or woke > put_down)
    out["started_again"] = bool(morning or owner)
    return out


def night_rest(now: datetime, *, state_dir: Path | None = None, schedule: Any = None) -> dict[str, Any]:
    """T-2474 (live 30 Oct 21:17: System > Health 'Act now · Down: Live signals' while the collector rested on purpose):
    the status pages' view. {collector, stack, session, should_run}: off-market a marker for the session ``now`` belongs
    to (``session_of``) or later means resting until the pre-open; in session, on an unverified day or without a
    readable state file nothing is resting (fail closed: a down collector stays act now)."""
    rec = rest_record(now, state_dir=state_dir, schedule=schedule)
    # T-4164 (live 19 Nov 08:35, before the pre-open: 'Collector is still resting: the morning start has not started
    # it' while the morning start had started it two hours before): a collector started again is not resting, the
    # same rule ``resting()`` applies to its readers
    return {"collector": rec["collector"] and not rec["started_again"], "stack": rec["stack"],
            "session": rec["session"], "should_run": rec["should_run"]}


def resting(now: datetime, *, reader: str, state_dir: Path | None = None, schedule: Any = None) -> bool:
    """T-3475: True while ``reader`` must not call the collector (it rests by the rest cycle and was not started again).
    One ``collector_resting`` line per rested session in this process, one ``collector_rest_over`` when it ends."""
    rec = rest_record(now, state_dir=state_dir, schedule=schedule)
    rests = rec["collector"] and not rec["started_again"]
    with _lock:
        logged = _logged.get("session")
        if rests and logged != rec["session"]:
            _logged["session"] = rec["session"]
        elif not rests and logged is not None:
            _logged.pop("session")
        else:
            return rests
    # T-4065: the owner line is the plain phrase of shared.observability.console_text; the reader only at debug
    if rests:
        _log.info("collector_resting session=%s", rec["session"])
    else:
        _log.info("collector_rest_over")
    _log.debug("collector_rest_reader reader=%s rests=%s", reader, rests)
    return rests
