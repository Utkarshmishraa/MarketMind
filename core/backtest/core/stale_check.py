"""T-1063 (found live 19 Oct: a deploy changed the gate config version and the Backtest page stayed empty until the next
trading night): is the backtest cache built for the version this code computes, and if not, rebuild it now when the
market is closed.

    python -m backtest.core.stale_check            report: CURRENT / STALE (exit 0 / 3)
    python -m backtest.core.stale_check --rebuild  STALE and outside the live window: run the gate rebuild
    python -m backtest.core.stale_check --request  STALE: queue a rebuild for the jobs scheduler (exit 3), start nothing
    python -m backtest.core.stale_check --rebuild --force  the owner's hand start (owner 19 Nov 2026): rebuilds although
                                                   batches.yaml loop.stale_rebuild.on_deploy is false; still never in market hours

Owner 19 Nov 2026 ("the backtest rebuild must not trigger after each deploy"): with ``loop.stale_rebuild.on_deploy`` false,
``--rebuild`` without ``--force`` on results that exist for an older build prints one line and exits 0, and the jobs loop
does not start a queued request; ``--request`` still records that the rules changed.

T-3413: the deploy (deploy/docker/Run-Docker.ps1 -Action up) only queues the rebuild (``--request``: one request file,
<data root>/backtest/rebuild_request.json); the jobs scheduler loop (jobs.loop) runs it as the backtest_stale_rebuild
job through the jobs runner (one jobs lock, logged in the batch state, its timeout, resumable from the run checkpoint),
outside the change freeze and never beside a batch pass or a Test-a-day / Test-a-setup run. Before (12 Nov) the deploy
started a detached ``docker exec -d ... --rebuild`` that competed with the after-close chain for the run lock.
T-1358 (live 23 Oct: in-session hotfixes left every gate verdict CONFIG_VERSION_MISMATCH until 02:00): the jobs
scheduler also runs ``--rebuild --workers 1`` after each session's close (batches.yaml backtest_stale_rebuild); a
CURRENT cache exits 0 at once, so on a day without a version change it costs one hash.
Inside the live window it never starts the CPU-heavy rebuild (T-374: hours of CPU beside the live stack); the nightly
backtest_run then rebuilds it. Read-only apart from the rebuild itself; no Kite calls, no orders.

T-1659 (owner 24 Oct: System said "backtest version mismatch (no further reason recorded)" while this rebuild was at
97/219): the status names the inputs that changed since the stored run (gate_store.version_inputs, recorded per run),
and a rebuild started here writes its progress to <data root>/backtest/rebuild_progress.json (symbols done of total),
which the System page reads.

Owner incident brief 10 Nov 2026 (P0 rebuild resource protection). On 10 Nov (a holiday) a deploy's rebuild ran 10
workers in the 6 GB jobs container, filled it, thrashed through ~4 GB of swap (~1.2 TB of disk I/O) and stalled at 1 of
224 symbols; its progress file still said RUNNING a day later. Now:
- one rebuild at a time, owned: ``--rebuild`` holds <data root>/backtest/.rebuild.lock (flock, released by the OS when
  the process ends, also when it is killed) for its whole run; a second one exits 0 naming the holder;
- an interrupted rebuild is recovered: a RUNNING progress file whose rebuild lock nobody holds is rewritten
  INTERRUPTED (the finished symbols stay in the run checkpoint, incremental.RunCheckpoint, and the next run resumes);
- heartbeat: every ``RebuildWatch`` beat (30 s) the progress file gets the container's memory in use / limit and the
  symbols-per-minute, and one ``backtest_rebuild_heartbeat`` event is logged;
- memory pressure / stall: memory in use (cgroup, page cache not counted) above ``stop_ratio`` of the limit on two
  beats in a row, or no symbol finished for ``stall_minutes``, stops the rebuild cleanly (its process group), the
  progress says STOPPED and why, one ``backtest_rebuild_stopped`` event; the gate cache is written only by a finished
  run (cli: cells and COMPLETE in one transaction), so a stopped run never leaves a cache marked valid.
- owner, 11 Nov 2026 ("make the heavy processes lighter ... so they do not break our system at run time"; 23:30 the Docker
  engine failed with about 1 GB free in the WSL VM): the rebuild also yields to the machine. The VM's free memory
  (MemAvailable of /proc/meminfo: a container on WSL sees the VM's, which Docker and every test run share) below
  backtest.yaml ``parallel.vm_free_min_mb`` (UNCALIBRATED) on two beats in a row stops it cleanly; the next run resumes.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

PROGRESS_FILE = "backtest/rebuild_progress.json"
# a RUNNING progress file not updated for this long belongs to a rebuild that was killed (one symbol takes minutes)
PROGRESS_STALE_MINUTES = 45
# the replay's progress lines (backtest.core.engine.run): "97/219 NIFTY: 12 trades", "equity 50/400 ABB: 3 trades"
_PROGRESS_LINE = re.compile(r"^(?P<equity>equity )?(?P<done>\d+)/(?P<total>\d+) \S")
# T-4088: the pool's own lines (backtest.core.incremental: sized_line at its start and when it shrinks, "... go on with N
# workers" when workers were lost or the memory limit grew): the worker count the pool really runs now
_POOL_LINE = re.compile(r"^backtest pool: (?P<sized>\d+) workers?,|\bgo on with (?P<now>\d+) workers?\b")


def read_config() -> dict:
    """config/backtest.yaml exactly as ``backtest.core.load_config()`` returns it, parsed once per file content
    (config_cache.parse_yaml: the bytes are read on every call, so an edit applies on the very next read; each caller
    gets its own copy). T-2598 (live 1 Nov: ideas batch-health p95 787-878 ms, p50 190-270 ms; timed in the local
    copy's ideas container, ~95 of its ~100 ms were three parses of this 29 KB file per read): the read-only status
    readers (this module, ideas/backtest_freshness.py) use it. ``load_config`` itself is unchanged: its file is a
    backtest implementation input (gate_store.IMPLEMENTATION_FILES), and editing it would mark every stored backtest
    result as built for another version."""
    from hashlib import sha256

    from backtest.core import CONFIG_PATH
    from config_cache import parse_yaml
    raw = CONFIG_PATH.read_bytes()
    config = parse_yaml(raw, str(CONFIG_PATH)) or {}
    config["config_version"] = sha256(raw).hexdigest()[:12]
    return config


def status(now: datetime | None = None) -> dict:
    """CURRENT / STALE, and for STALE: which inputs changed since the stored run (``changed``; None when that run is
    older than the per-input record) and the progress of a rebuild running now (``rebuild``; None when none runs)."""
    from backtest.core import data_root, gate_store
    bt = read_config()
    root = data_root(bt)
    path = gate_store.store_path(root, bt) if root is not None else None
    version = gate_store.current_version()   # T-1686: hashed again only when an input file changed
    rebuild = rebuild_progress(root, now) if root is not None else None
    if path is None or not path.is_file():
        return {"state": "STALE", "version": version, "built_for": None, "reason": "no backtest cache yet",
                "changed": None, "rerun": None, "rebuild": rebuild}
    run = gate_store.GateStore(path, read_only=True).latest_run("COMPLETE") or {}
    built = run.get("config_version")
    if built == version:
        return {"state": "CURRENT", "version": version, "built_for": built, "finished_at": run.get("finished_at"),
                "reason": "", "changed": [], "rerun": None, "rebuild": None}
    try:
        stored = json.loads(run.get("inputs_json") or "null")
    except ValueError:
        stored = None
    current = gate_store.current_inputs()
    changed = gate_store.changed_inputs(stored, current)
    if changed:
        why = "changed since the stored run: " + ", ".join(changed)
    elif changed is None:
        why = "the stored run is older than the record of which files changed"
    else:
        why = "no single input changed (the version rule itself changed)"
    # T-3481: which families' stored replays the rebuild recomputes (the others are reused), in plain words
    rerun = gate_store.rerun_plan(stored, {**current, **gate_store.section_inputs()})
    return {"state": "STALE", "version": version, "built_for": built, "finished_at": run.get("finished_at"),
            "reason": f"latest complete run is for version {built}, this code computes {version}; {why}; "
                      f"{rerun['why']}",
            "changed": changed, "rerun": rerun, "rebuild": rebuild}


def progress_path(root) -> Path:
    return Path(root) / PROGRESS_FILE


def rebuild_progress(root, now: datetime | None = None) -> dict | None:
    """The progress of a rebuild started by this module that is running now, or None (none, finished, failed, or a
    RUNNING file not updated for PROGRESS_STALE_MINUTES: that rebuild was killed). Read-only."""
    try:
        data = json.loads(progress_path(root).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        return {"state": "UNREADABLE", "error": type(exc).__name__}
    if not isinstance(data, dict) or data.get("state") != "RUNNING":
        return None
    try:
        updated = datetime.fromisoformat(str(data.get("updated_at")).replace("Z", "+00:00"))
    except ValueError:
        return None
    if (now or datetime.now(timezone.utc)) - updated > timedelta(minutes=PROGRESS_STALE_MINUTES):
        return None
    return data


class ProgressWriter(io.TextIOBase):
    """Wraps stdout during a rebuild: every line still goes to the log, and each replay progress line updates the
    progress file. The file is claimed on the first progress line only, so a run that refuses to start (another
    rebuild holds the run lock) never overwrites the running one's progress."""

    def __init__(self, stream, root, version: str, built_for: str | None, clock=lambda: datetime.now(timezone.utc)):
        super().__init__()
        self.stream, self.path, self.clock = stream, progress_path(root), clock
        self.data = {"state": "RUNNING", "version": version, "built_for": built_for,
                     "started_at": clock().isoformat(), "updated_at": None, "fo": None, "equity": None}
        self.claimed, self._buffer = False, ""
        self.advanced_at, self.units = clock(), 0   # the last symbol finished, and how many this run

    def write(self, text: str) -> int:
        self.stream.write(text)
        self._buffer += text
        *lines, self._buffer = self._buffer.split("\n")
        for line in lines:
            pool = _POOL_LINE.search(line.strip())
            if pool:   # T-4088: the heartbeat reads this count, never its own estimate, once the pool has said it
                self.data["workers"] = int(pool.group("sized") or pool.group("now"))
                if self.claimed:
                    self._save()
            match = _PROGRESS_LINE.match(line.strip())
            if match:
                key = "equity" if match.group("equity") else "fo"
                self.data[key] = {"done": int(match.group("done")), "total": int(match.group("total"))}
                self.claimed = True
                self.advanced_at, self.units = self.clock(), self.units + 1
                self._save()
        return len(text)

    def heartbeat(self, fields: dict) -> None:
        """One watch beat (memory, rate); written only once this run computes (it claimed the file)."""
        self.data["heartbeat"] = {"at": self.clock().isoformat(), **fields}
        if self.claimed:
            self._save()

    def flush(self) -> None:
        self.stream.flush()

    def fileno(self) -> int:   # code that writes to the real descriptor (subprocesses) still reaches the log
        return self.stream.fileno()

    @property
    def encoding(self):
        return getattr(self.stream, "encoding", "utf-8")

    def finish(self, state: str, reason: str | None = None) -> None:
        if self.data.get("state") == "STOPPED":   # a watch stop already said why; the run's end does not hide it
            return
        if self.claimed:
            self.data["state"] = state
            if reason:
                self.data["reason"] = reason
            self._save()

    def _save(self) -> None:
        self.data["updated_at"] = self.clock().isoformat()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
        tmp.replace(self.path)


REBUILD_LOCK = "backtest/.rebuild.lock"
REBUILD_REQUEST = "backtest/rebuild_request.json"   # T-3413: a deploy's queued rebuild, run by the jobs scheduler


def request_path(root) -> Path:
    return Path(root) / REBUILD_REQUEST


def request_rebuild(root, s: dict, by: str = "deploy", clock=lambda: datetime.now(timezone.utc)) -> dict:
    """T-3413: queue one rebuild for the jobs scheduler (written atomically; a later request replaces an earlier one,
    so a second deploy never queues a second rebuild). Returns the request."""
    body = {"requested_at": clock().isoformat(), "by": by, "version": s.get("version"), "built_for": s.get("built_for")}
    path = request_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(body), encoding="utf-8")
    os.replace(tmp, path)
    return body


def rebuild_request(root) -> dict | None:
    """The queued rebuild request, or None (none, or an unreadable file: the scheduler never runs on a guess)."""
    try:
        body = json.loads(request_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return body if isinstance(body, dict) and body.get("requested_at") else None


def clear_rebuild_request(root, requested_at: str | None) -> bool:
    """Remove the request the scheduler ran (``requested_at`` matches); a newer one queued meanwhile stays."""
    current = rebuild_request(root)
    if current is None or current.get("requested_at") != requested_at:
        return False
    try:
        request_path(root).unlink()
    except OSError:
        return False
    return True


def clear_built_request(version: str | None) -> bool:
    """Owner 17 Nov 2026: the cache is CURRENT for ``version``, so a deploy's request for that version is done: removed
    by whichever rebuild found or made it current (the after-close chain's backtest_stale_rebuild clears a request the
    jobs loop left for it). A request for another version stays; unreadable = left alone."""
    try:
        root = request_root()
        current = rebuild_request(root) if root is not None else None
        if current is None or current.get("version") != version:
            return False
        return clear_rebuild_request(root, current.get("requested_at"))
    except Exception:  # noqa: BLE001 - the request stays; the loop's quiet rule then finds the cache CURRENT (one hash)
        return False


def request_root():
    """This container's data root for the request (jobs.loop), else None."""
    from backtest.core import data_root, load_config
    return data_root(load_config())


def rebuild_lock(root, clock=lambda: datetime.now(timezone.utc)):
    """Take the one rebuild lock of ``root`` (an exclusive, non-blocking flock held for the whole ``--rebuild``; the OS
    releases it when the process ends, crash or kill included). Returns the open handle, or None when another rebuild
    holds it. The body names the owner (pid, since) for the holder line; a filesystem without flock never blocks."""
    import fcntl
    path = Path(root) / REBUILD_LOCK
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+", encoding="utf-8")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    except OSError as exc:
        print(f"backtest rebuild lock unavailable ({type(exc).__name__}); running without it", flush=True)
        return handle
    handle.seek(0)
    handle.truncate()
    handle.write(json.dumps({"pid": os.getpid(), "since": clock().isoformat()}))
    handle.flush()
    return handle


def rebuild_lock_holder(root) -> dict | None:
    """The owner of the rebuild lock while a process holds it, else None (probed: taken and released at once)."""
    handle = rebuild_lock(root)
    if handle is not None:
        handle.close()
        return None
    try:
        body = json.loads((Path(root) / REBUILD_LOCK).read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):
        body = None
    return body if isinstance(body, dict) else {"pid": None, "since": None}


def rebuild_running(root=None) -> bool:
    """A rebuild or another backtest run is computing now: the rebuild lock or the run lock is held by a live process
    (both are flocks, so a crashed run never blocks). Before 11 Nov this read the gate store's unfinished run row, which
    the cli writes only at its very end, so it never saw a running rebuild."""
    from backtest.core import data_root, load_config, run_wait
    root = data_root(load_config()) if root is None else root
    if root is None:
        return False
    return rebuild_lock_holder(root) is not None or not run_wait.lock_free(root)


def recover_interrupted(root, clock=lambda: datetime.now(timezone.utc)) -> dict | None:
    """A progress file left RUNNING by a rebuild that ended without finishing (killed, OOM, the container stopped:
    10 Nov 09:29 UTC, still RUNNING on 11 Nov) is rewritten INTERRUPTED, once its rebuild lock is free. Returns the
    old progress when it did so. The finished symbols stay in the run checkpoint; the next run resumes from them."""
    path = progress_path(root)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("state") != "RUNNING" or rebuild_lock_holder(root) is not None:
        return None
    fixed = {**data, "state": "INTERRUPTED", "interrupted_found_at": clock().isoformat(),
             "reason": "the rebuild ended without finishing (killed or stopped); the next run resumes its finished symbols"}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(fixed, indent=1), encoding="utf-8")
    tmp.replace(path)
    return data


def cgroup_memory_mb(cgroup_root: Path = Path("/sys/fs/cgroup")) -> tuple[float, float] | None:
    """(MB in use without the reclaimable page cache, MB limit) of this container's cgroup (v2, else v1), or None when
    no limit is set or it cannot be read. In use = usage - inactive_file, the figure `docker stats` shows."""
    root = Path(cgroup_root)
    for usage_f, limit_f, stat_f, key in (("memory.current", "memory.max", "memory.stat", "inactive_file"),
                                         ("memory/memory.usage_in_bytes", "memory/memory.limit_in_bytes",
                                          "memory/memory.stat", "total_inactive_file")):
        try:
            limit_raw = (root / limit_f).read_text(encoding="utf-8").strip()
            usage = int((root / usage_f).read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            continue
        if limit_raw == "max" or not limit_raw.isdigit() or int(limit_raw) >= 1 << 60:
            return None
        inactive = 0
        try:
            for line in (root / stat_f).read_text(encoding="utf-8").splitlines():
                name, _, value = line.partition(" ")
                if name == key:
                    inactive = int(value)
        except (OSError, ValueError):
            pass
        return max(0, usage - inactive) / 1048576, int(limit_raw) / 1048576
    return None


def vm_available_mb(meminfo: Path = Path("/proc/meminfo")) -> float | None:
    """MB free (MemAvailable) of the machine this process runs on; inside a Docker container on WSL that is the whole VM.
    None when it cannot be read."""
    try:
        for line in Path(meminfo).read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def vm_free_floor_mb(config: dict | None = None) -> float | None:
    """backtest.yaml parallel.vm_free_min_mb; None (no VM check) when missing or not a positive number."""
    try:
        value = float(((config if config is not None else read_config()).get("parallel") or {}).get("vm_free_min_mb"))
    except (TypeError, ValueError, OSError):
        return None
    return value if value > 0 else None


def _gb(mb: float) -> str:
    return f"{mb / 1024:.1f}".removesuffix(".0")


def heartbeat_line(progress: dict, fields: dict, workers: int | None = None, pause_at: str | None = None) -> str:
    """T-3417: the heartbeat in plain words for `docker logs` and the Logs page, for example
    'Backtest rebuild: 172 of 224 F&O symbols, 5.8 a minute, 6 workers, memory 6.4 of 12 GB, about 9 min left'.
    T-4088: ``workers`` is the pool's own count (the progress file's ``workers``); ``pause_at`` (HH:MM IST) is the start
    of today's market session, where a rebuild still running stops itself and carries on after the session."""
    fo, equity = progress.get("fo"), progress.get("equity")
    on_equity = equity is not None and (fo is None or fo["done"] >= fo["total"])
    phase, label = (equity, "equity") if on_equity else (fo, "F&O")
    rate = float(fields.get("symbols_per_minute") or 0)
    parts = [f"{phase['done']} of {phase['total']} {label} symbols" if phase else "starting (no symbol finished yet)",
             f"{rate:.1f} a minute"]
    if workers:
        parts.append(f"{workers} worker" + ("s" if workers != 1 else ""))
    if fields.get("memory_mb") is not None and fields.get("memory_limit_mb"):
        parts.append(f"memory {_gb(fields['memory_mb'])} of {_gb(fields['memory_limit_mb'])} GB")
    if phase and rate > 0 and phase["total"] > phase["done"]:
        parts.append(f"about {max(1, round((phase['total'] - phase['done']) / rate))} min left")
    if pause_at:
        parts.append(f"stops at {pause_at} IST for the market session and carries on after it from where it stopped")
    return "Backtest rebuild: " + ", ".join(parts)


class RebuildWatch:
    """The rebuild's heartbeat and its memory / stall guard (see the module doc). ``beat()`` is one check (tests call it
    with a fixed clock); ``start()`` runs it every ``every_s`` on a daemon thread. Thresholds are OPERATIONS values,
    UNCALIBRATED: the first rebuild after this change measures memory and symbols per minute in its heartbeat."""

    def __init__(self, writer, stop, *, memory=cgroup_memory_mb, clock=lambda: datetime.now(timezone.utc),
                 every_s: float = 30.0, stop_ratio: float = 0.92, stall_minutes: float = 30.0, log=None,
                 vm_free=vm_available_mb, vm_free_min_mb: float | None = None, workers: int | None = None,
                 pause_at: str | None = None):
        self.writer, self.stop, self.memory, self.clock, self.pause_at = writer, stop, memory, clock, pause_at
        self.every_s, self.stop_ratio, self.stall_minutes = every_s, stop_ratio, stall_minutes
        self.vm_free, self.vm_free_min_mb, self.workers = vm_free, vm_free_min_mb, workers
        self.log = log or _log_event
        self.high, self.low, self.stopped, self._thread = 0, 0, None, None

    def beat(self) -> str | None:
        """One check. Returns the stop reason when it stopped the rebuild, else None."""
        if self.stopped:
            return self.stopped
        now = self.clock()
        mem = self.memory()
        minutes = max((now - datetime.fromisoformat(self.writer.data["started_at"])).total_seconds() / 60, 1e-9)
        fields = {"symbols_per_minute": round(self.writer.units / minutes, 2), "symbols_this_run": self.writer.units}
        if mem is not None:
            fields.update(memory_mb=round(mem[0]), memory_limit_mb=round(mem[1]))
        free = self.vm_free() if self.vm_free_min_mb else None
        if free is not None:
            fields["vm_free_mb"] = round(free)
        self.writer.heartbeat(fields)
        # T-4088 (owner 18 Nov 06:50: "3 workers" while the pool ran 12): the pool's own count, written into the progress
        # data from its lines; until the pool has said it, the estimate from the limits (asked every beat)
        workers = self.writer.data.get("workers") or (self.workers() if callable(self.workers) else self.workers)
        self.log("backtest_rebuild_heartbeat",
                 line=heartbeat_line(self.writer.data, fields, workers, self.pause_at), **fields)
        if not self.writer.claimed:   # still waiting for the run lock (joining another run): nothing of ours to stop
            return None
        self.high = self.high + 1 if mem is not None and mem[0] >= self.stop_ratio * mem[1] else 0
        self.low = self.low + 1 if free is not None and free < self.vm_free_min_mb else 0
        why = None
        if self.high >= 2:
            why = (f"memory pressure: {mem[0]:.0f} of {mem[1]:.0f} MB in use (stop at {self.stop_ratio:.0%}) on two "
                   "checks in a row")
        elif self.low >= 2:
            why = (f"the WSL VM is short of memory: {free:.0f} MB free (stop below {self.vm_free_min_mb:g} MB) on two "
                   "checks in a row; the live services and the tests share it")
        elif (now - self.writer.advanced_at).total_seconds() >= self.stall_minutes * 60:
            why = f"stalled: no symbol finished for {self.stall_minutes:g} min"
        if why:
            self.stopped = why
            self.log("backtest_rebuild_stopped", level="WARNING", reason=why, line=f"Backtest rebuild stopped: {why}",
                     **fields)
            print(f"rebuild stopped: {why}; the finished symbols stay in the run checkpoint and the next run resumes",
                  flush=True)
            self.writer.finish("STOPPED", why)
            self.stop()
        return why

    def start(self) -> None:   # pragma: no cover - a timer thread; beat() carries the rules
        import threading

        def loop() -> None:
            import time as clock
            while not self.stopped:
                clock.sleep(self.every_s)
                try:
                    self.beat()
                except Exception:   # noqa: BLE001 - the guard never breaks the rebuild it watches
                    pass
        self._thread = threading.Thread(target=loop, name="rebuild-watch", daemon=True)
        self._thread.start()


def _log_event(event: str, **fields) -> None:
    """Through shared.observability's logging (the jobs container configures it); a plain log record otherwise."""
    import logging
    level = logging.WARNING if fields.pop("level", None) == "WARNING" else logging.INFO
    logging.getLogger("backtest.rebuild").log(level, event, extra={"log_event": event, "log_fields": fields})


def _stop_own_group() -> None:   # pragma: no cover - ends this process and its workers
    import signal
    os.killpg(os.getpgrp(), signal.SIGTERM)


def in_live_window(now: datetime | None = None) -> bool:
    """Inside the change freeze (shared.session.change_freeze: the one hold rule over deploy/ops.conf FREEZE_START /
    FREEZE_END; an unverified or unreadable calendar day holds, fail closed: no heavy job)."""
    import shared.session
    at = now or datetime.now(shared.session.IST)
    if shared.session.rebuild_in_session_today(at):   # owner's dated exception (deploy/ops.conf REBUILD_IN_SESSION_ON)
        return False
    return bool(shared.session.change_freeze(at)["held"])


def seconds_until_live_window(now: datetime | None = None) -> float | None:
    """Seconds until today's change freeze starts on a (possible) trading day, or None (it started, or no session)."""
    import shared.session
    local = (now or datetime.now(shared.session.IST)).astimezone(shared.session.IST)
    if shared.session.rebuild_in_session_today(local):   # owner's dated exception: no stop at the session start
        return None
    hold = shared.session.change_freeze(local)
    if not hold["session"] or hold["start"] is None:
        return None
    start = datetime.combine(local.date(), time.fromisoformat(hold["start"]), shared.session.IST)
    return (start - local).total_seconds() if local < start else None


def live_window_clock(seconds: float | None, now: datetime | None = None) -> str | None:
    """T-4088: the IST clock time (HH:MM) ``seconds`` from ``now`` (seconds_until_live_window's answer), None for None."""
    import shared.session
    if seconds is None:
        return None
    local = (now or datetime.now(shared.session.IST)).astimezone(shared.session.IST)
    return (local + timedelta(seconds=seconds)).strftime("%H:%M")


def rebuild_on_deploy() -> bool:
    """Owner 19 Nov 2026: batches.yaml loop.stale_rebuild.on_deploy. False = a version change never starts a heavy rebuild
    by itself (the after-close job and the nightly run skip it; only ``--rebuild --force`` by hand runs it). An unreadable
    config reads False: no heavy work on a guess (the jobs container refuses to start on an invalid one anyway)."""
    try:
        from jobs.jobs import load_loop_schedule
        return bool(load_loop_schedule().rebuild_on_deploy)
    except Exception:  # noqa: BLE001 - unreadable config: never start the heavy rebuild on an unknown switch
        return False


def skip_line(built_for: str | None, version: str) -> str:
    """The one plain line a scheduled step prints when the switch is off and the stored results are for an older build."""
    return (f"backtest rebuild skipped: the stored results are for version {built_for}, this code computes {version}, and "
            "batches.yaml loop.stale_rebuild.on_deploy is false, so a version change starts no rebuild by itself; the "
            "previous results stay in use, labelled with that version; run it by hand when you decide: "
            "python -m backtest.core.stale_check --rebuild --force")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rebuild", action="store_true", help="rebuild the gate cache when stale and the market is closed")
    parser.add_argument("--workers", type=int, default=None,
                        help="worker processes for the rebuild (cli run --workers; T-1358: the after-close job uses 1)")
    parser.add_argument("--request", action="store_true",
                        help="STALE: queue the rebuild for the jobs scheduler instead of running it (T-3413: the deploy)")
    parser.add_argument("--force", action="store_true",
                        help="owner 19 Nov 2026: rebuild by hand although batches.yaml loop.stale_rebuild.on_deploy is false")
    args = parser.parse_args(argv)
    run_args = ["run", "--gate"] + (["--workers", str(args.workers)] if args.workers else [])
    s = status()
    print(f"backtest cache {s['state']}: {s['reason'] or 'built for ' + s['version']}")
    if s["state"] == "CURRENT":
        if args.rebuild:
            clear_built_request(s["version"])
        return 0
    if args.request:
        root = request_root()
        if root is None:
            print("no replay data root: nothing queued")
            return 3
        request_rebuild(root, s)
        print("rebuild queued for the jobs scheduler (job backtest_stale_rebuild, outside the change freeze): it starts "
              "after a quiet spell with no new deploy, at the morning cut-off at the latest (batches.yaml loop.stale_rebuild)")
        return 3
    if not args.rebuild:
        return 3
    if not args.force and s.get("built_for") is not None and not rebuild_on_deploy():
        # owner 19 Nov 2026: results exist (for an older build): serve them, start nothing heavy; no cache at all builds
        print(skip_line(s["built_for"], s["version"]), flush=True)
        return 0
    import logging
    from shared.observability.client import configure
    # T-3417: the rebuild's start / heartbeat / finish lines reach docker logs and the Logs page; only in a process of
    # its own (a host that set up its logging already, such as pytest, keeps it)
    own = not logging.getLogger().handlers
    if own:
        configure("BACKTEST")
    try:
        code = _main_rebuild(run_args, s)
        if code == 0 and status()["state"] == "CURRENT":   # one hash: a stop or a lock refusal also exits 0
            clear_built_request(s["version"])
        return code
    finally:
        if own:
            configure("BACKTEST").close()   # sends the queued events (re-opened if the gate cache write closed it)


def _main_rebuild(run_args: list[str], s: dict) -> int:
    from backtest.core import data_root, load_config, run_wait
    root = data_root(load_config())
    if root is None:   # no replay data root: cli reports it (exit 2); nothing to own or recover
        if in_live_window():
            print("Backtest rebuild not started: market hours (no heavy work then); the nightly backtest run does it")
            return 3
        from backtest.core import cli
        return run_wait.run(run_args, None, run_wait.budget_seconds(), main=cli.main)
    # owner brief 10 Nov 2026: the one rebuild lock for this whole run (released by the OS however this process ends)
    lock = rebuild_lock(root)
    if lock is None:
        holder = rebuild_lock_holder(root) or {}
        print(f"a backtest rebuild is already running (process {holder.get('pid')}, since {holder.get('since')}): "
              "not starting a second one")
        return 0
    try:
        return _rebuild(root, s, run_args)
    finally:
        lock.close()


def _rebuild(root, s: dict, run_args: list[str], *, stop=_stop_own_group, watch_start: bool = True) -> int:
    """The rebuild itself, under the rebuild lock."""
    from backtest.core import incremental, run_wait
    old = recover_interrupted(root)
    if old is not None:
        print(f"an earlier rebuild ended without finishing (started {old.get('started_at')}, last progress "
              f"{old.get('updated_at')}): marked INTERRUPTED; its finished symbols are resumed", flush=True)
        _log_event("backtest_rebuild_interrupted_found", started_at=old.get("started_at"),
                   updated_at=old.get("updated_at"), version=old.get("version"))
    if in_live_window():
        print("Backtest rebuild not started: market hours (no heavy work then); the nightly backtest run does it")
        return 3
    # owner 10 Nov 2026 (9 Nov: two deploys each started a rebuild; the second, and the chain's own, failed on the lock):
    # a run already holding the run lock (another rebuild, or the chain's backtest_run) writes the same cache, so this
    # one does not start a second; it is not a failure
    if not run_wait.lock_free(root):
        print("Backtest rebuild not started: another backtest run is already building the same results")
        return 0
    writer = ProgressWriter(sys.stdout, root, s["version"], s.get("built_for"))
    if stop is _stop_own_group:
        try:   # owner 20 Oct (jobs ~200% CPU after each deploy): the lowest priority, so the live services always win
            os.nice(19 - os.nice(0))
        except (OSError, AttributeError):
            pass   # no nice on this platform
        try:
            os.setpgrp()   # its own process group (this rebuild + the workers it starts), never the scheduler's
        except OSError:
            pass   # already a group leader (the jobs runner starts each job in its own session)
    stop_at = seconds_until_live_window()
    live_stop = None
    if stop_at is not None:   # owner 20 Oct (jobs load): a rebuild started before the open never runs into the session
        import threading

        def _stop() -> None:
            print("Backtest rebuild stopped: the market opens soon; the nightly backtest run finishes it", flush=True)
            writer.finish("STOPPED", "the live window opens")
            stop()   # this rebuild and its worker processes only
        # T-3255: a daemon timer, cancelled when the rebuild ends. Before, the plain Timer kept a rebuild that finished
        # at night alive until 08:15, then rewrote its FINISHED progress to STOPPED and signalled its own group.
        live_stop = threading.Timer(stop_at, _stop)
        live_stop.name, live_stop.daemon = "rebuild-live-window-stop", True
        live_stop.start()
    workers = _workers(run_args)
    watch = RebuildWatch(writer, stop, vm_free_min_mb=vm_free_floor_mb(), workers=lambda: _workers(run_args),
                         pause_at=live_window_clock(stop_at))
    if watch_start:
        watch.start()
    rerun = (s.get("rerun") or {}).get("why")   # T-3481: which families' stored replays this rebuild recomputes
    _log_event("backtest_rebuild_started", version=s["version"], built_for=s.get("built_for"), workers=workers,
               rerun=rerun, line=started_line(s["version"], workers, rerun, live_window_clock(stop_at)))
    from backtest.core import cli
    print("Backtest rebuild started: the rules or code changed, so the past-data results are built again "
          "(progress below every 30 s, a short summary at the end)")
    # live 29 Oct: when another run holds the run lock (the deploy's rebuild while this after-close job runs, or the
    # reverse), wait for it within the chain's budget and exit 0 when it left the cache CURRENT (run_wait.run)
    budget = run_wait.budget_seconds()
    original, sys.stdout = sys.stdout, writer
    code = 1
    try:
        code = run_wait.run(run_args, None, budget, root=root, main=cli.main, rebuild_owned=True)
    except incremental.RunStopped as stopped:   # T-3255: a SIGTERM / SIGHUP (a stop, the jobs timeout, docker stop)
        why = f"stopped by signal {stopped.signum}"
        writer.finish("STOPPED", why)   # a watch or live-window stop already said why: that reason stays
        _log_event("backtest_rebuild_stopped", level="WARNING", reason=why, line=f"Backtest rebuild stopped: {why}")
        raise
    finally:
        if live_stop is not None:
            live_stop.cancel()
        sys.stdout = original
        stopped_before = watch.stopped
        watch.stopped = watch.stopped or "finished"   # ends the watch thread
        writer.finish("FINISHED" if code == 0 else "FAILED")
    if not stopped_before:   # a stop already logged its own line
        _reopen_telemetry()
        _log_event("backtest_rebuild_finished", **finished_fields(writer, code))
    return code


def started_line(version: str, workers: int | None, rerun: str | None = None, pause_at: str | None = None) -> str:
    """T-4088: the rebuild's first line. The count here is what the limits hold at this moment; the pool sizes itself
    when it starts and grows when the container gets more memory, and every heartbeat says the count it runs."""
    line = f"Backtest rebuild started for version {version}"
    if workers:
        line += (f" (room for {workers} worker{'s' if workers != 1 else ''} right now; the pool takes more when the "
                 "jobs service gets more memory, each progress line says how many run)")
    if pause_at:
        line += f"; it stops at {pause_at} IST for the market session and carries on after it from where it stopped"
    return line + (f": {rerun}" if rerun else "")


def finished_fields(writer, code: int) -> dict:
    """T-3417: the rebuild's last line (FINISHED / FAILED), symbols and minutes this run."""
    minutes = max(0.0, (writer.clock() - datetime.fromisoformat(writer.data["started_at"])).total_seconds() / 60)
    state = "FINISHED" if code == 0 else "FAILED"
    said = (f"Backtest rebuild finished: {writer.units} symbols in {minutes:.0f} min" if code == 0 else
            f"Backtest rebuild failed (exit code {code}) after {minutes:.0f} min, {writer.units} symbols done")
    return {"level": None if code == 0 else "WARNING", "state": state, "exit_code": code,
            "symbols_this_run": writer.units, "minutes": round(minutes, 1), "line": said}


def _reopen_telemetry() -> None:
    """The gate cache write (cli.write_gate_cache) closes the BACKTEST telemetry client it shares with this rebuild;
    a closed one drops events, so the finish line re-opens it (only when this process configured one)."""
    import logging
    from shared.observability.client import CentralHandler, configure
    for handler in list(logging.getLogger().handlers):
        if isinstance(handler, CentralHandler) and handler.client.closed:
            configure(handler.client.service)
            return


def _workers(run_args: list[str]) -> int | None:
    """The worker processes this rebuild's replay uses (cli run --workers, else incremental.worker_count's default)."""
    requested = int(run_args[run_args.index("--workers") + 1]) if "--workers" in run_args else None
    try:
        from backtest.core import incremental, load_config
        return incremental.worker_count(load_config(), requested=requested)
    except Exception:   # noqa: BLE001 - the progress line then leaves the worker count out
        return requested


if __name__ == "__main__":
    sys.exit(main())
