"""T-1063 (found live 19 Oct: a deploy changed the gate config version and the Backtest page stayed empty until the next
trading night): is the backtest cache built for the version this code computes, and if not, rebuild it now when the
market is closed.

    python -m backtest.core.stale_check            report: CURRENT / STALE (exit 0 / 3)
    python -m backtest.core.stale_check --rebuild  STALE and outside the live window: run the gate rebuild

The deploy (deploy/docker/Run-Docker.ps1 -Action up) runs it detached in the scheduler container after every deploy.
T-1358 (live 23 Oct: in-session hotfixes left every gate verdict CONFIG_VERSION_MISMATCH until 02:00): the jobs
scheduler also runs ``--rebuild --workers 1`` after each session's close (batches.yaml backtest_stale_rebuild); a
CURRENT cache exits 0 at once, so on a day without a version change it costs one hash.
Inside the live window it never starts the CPU-heavy rebuild (T-374: hours of CPU beside the live stack); the nightly
backtest_run then rebuilds it. Read-only apart from the rebuild itself; no Kite calls, no orders.

T-1659 (owner 24 Oct: System said "backtest version mismatch (no further reason recorded)" while this rebuild was at
97/219): the status names the inputs that changed since the stored run (gate_store.version_inputs, recorded per run),
and a rebuild started here writes its progress to <data root>/backtest/rebuild_progress.json (symbols done of total),
which the System page reads.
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

IST_OPEN_GUARD = (time(8, 15), time(15, 45))   # the change-freeze window (docs/PROCESS.md): no heavy jobs inside it
PROGRESS_FILE = "backtest/rebuild_progress.json"
# a RUNNING progress file not updated for this long belongs to a rebuild that was killed (one symbol takes minutes)
PROGRESS_STALE_MINUTES = 45
# the replay's progress lines (backtest.core.engine.run): "97/219 NIFTY: 12 trades", "equity 50/400 ABB: 3 trades"
_PROGRESS_LINE = re.compile(r"^(?P<equity>equity )?(?P<done>\d+)/(?P<total>\d+) \S")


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
                "changed": None, "rebuild": rebuild}
    run = gate_store.GateStore(path, read_only=True).latest_run("COMPLETE") or {}
    built = run.get("config_version")
    if built == version:
        return {"state": "CURRENT", "version": version, "built_for": built, "finished_at": run.get("finished_at"),
                "reason": "", "changed": [], "rebuild": None}
    try:
        stored = json.loads(run.get("inputs_json") or "null")
    except ValueError:
        stored = None
    changed = gate_store.changed_inputs(stored, gate_store.current_inputs())
    if changed:
        why = "changed since the stored run: " + ", ".join(changed)
    elif changed is None:
        why = "the stored run is older than the record of which files changed"
    else:
        why = "no single input changed (the version rule itself changed)"
    return {"state": "STALE", "version": version, "built_for": built, "finished_at": run.get("finished_at"),
            "reason": f"latest complete run is for version {built}, this code computes {version}; {why}",
            "changed": changed, "rebuild": rebuild}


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

    def write(self, text: str) -> int:
        self.stream.write(text)
        self._buffer += text
        *lines, self._buffer = self._buffer.split("\n")
        for line in lines:
            match = _PROGRESS_LINE.match(line.strip())
            if match:
                key = "equity" if match.group("equity") else "fo"
                self.data[key] = {"done": int(match.group("done")), "total": int(match.group("total"))}
                self.claimed = True
                self._save()
        return len(text)

    def flush(self) -> None:
        self.stream.flush()

    def fileno(self) -> int:   # code that writes to the real descriptor (subprocesses) still reaches the log
        return self.stream.fileno()

    @property
    def encoding(self):
        return getattr(self.stream, "encoding", "utf-8")

    def finish(self, state: str) -> None:
        if self.claimed:
            self.data["state"] = state
            self._save()

    def _save(self) -> None:
        self.data["updated_at"] = self.clock().isoformat()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
        tmp.replace(self.path)


def rebuild_running(now: datetime | None = None, max_hours: float = 3.0) -> bool:
    """A run of the gate cache started within ``max_hours`` and not finished (a deploy during a rebuild must not start
    a second one; an older unfinished run is a crashed one and does not block)."""
    from datetime import timezone
    from backtest.core import data_root, gate_store, load_config
    bt = load_config()
    root = data_root(bt)
    path = gate_store.store_path(root, bt) if root is not None else None
    if path is None or not path.is_file():
        return False
    run = gate_store.GateStore(path, read_only=True).latest_run(None) or {}
    if run.get("finished_at") or not run.get("started_at"):
        return False
    started = datetime.fromisoformat(str(run["started_at"]).replace("Z", "+00:00"))
    age = ((now or datetime.now(timezone.utc)) - started).total_seconds() / 3600
    return age < max_hours


def in_live_window(now: datetime | None = None) -> bool:
    from ideas.ideas.ban_gate import trading_day
    from ideas.ideas.series import IST
    local = (now or datetime.now(IST)).astimezone(IST)
    if not IST_OPEN_GUARD[0] <= local.time() < IST_OPEN_GUARD[1]:
        return False
    answer, _ = trading_day(local.date())
    return answer is not False   # unknown calendar counts as a trading day (fail closed: no heavy job)


def seconds_until_live_window(now: datetime | None = None) -> float | None:
    """Seconds until today's 08:15 IST guard starts on a trading day, or None (later today, or not a trading day)."""
    from ideas.ideas.ban_gate import trading_day
    from ideas.ideas.series import IST
    local = (now or datetime.now(IST)).astimezone(IST)
    start = local.replace(hour=IST_OPEN_GUARD[0].hour, minute=IST_OPEN_GUARD[0].minute, second=0, microsecond=0)
    if local >= start:
        return None
    answer, _ = trading_day(local.date())
    return None if answer is False else (start - local).total_seconds()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rebuild", action="store_true", help="rebuild the gate cache when stale and the market is closed")
    parser.add_argument("--workers", type=int, default=None,
                        help="worker processes for the rebuild (cli run --workers; T-1358: the after-close job uses 1)")
    args = parser.parse_args(argv)
    run_args = ["run", "--gate"] + (["--workers", str(args.workers)] if args.workers else [])
    s = status()
    print(f"backtest cache {s['state']}: {s['reason'] or 'built for ' + s['version']}")
    if s["state"] == "CURRENT":
        return 0
    if not args.rebuild:
        return 3
    if rebuild_running():
        print("a backtest rebuild is already running: not starting a second one")
        return 0
    if in_live_window():
        print("inside 08:15-15:45 IST on a trading day: not rebuilding now; the nightly backtest_run rebuilds it")
        return 3
    from backtest.core import data_root, load_config, run_wait
    root = data_root(load_config())
    # owner 10 Nov 2026 (9 Nov: two deploys each started a rebuild; the second, and the chain's own, failed on the lock):
    # a run already holding the run lock (another rebuild, or the chain's backtest_run) writes the same cache, so this
    # one does not start a second; it is not a failure
    if root is not None and not run_wait.lock_free(root):
        print("another backtest run holds the run lock: not starting a second one (it writes the same cache)")
        return 0
    writer = ProgressWriter(sys.stdout, root, s["version"], s.get("built_for")) if root is not None else None
    stop_at = seconds_until_live_window()
    if stop_at is not None:   # owner 20 Oct (jobs load): a rebuild started before the open never runs into the session
        import signal
        import threading
        try:
            os.setpgrp()   # its own process group (this rebuild + the workers it starts), never the scheduler's
        except OSError:
            pass

        def _stop() -> None:
            print("the live window opens: rebuild stopped; the nightly backtest_run finishes it", flush=True)
            if writer is not None:
                writer.finish("STOPPED")
            os.killpg(os.getpgrp(), signal.SIGTERM)   # this rebuild and its worker processes only
        threading.Timer(stop_at, _stop).start()
    from backtest.core import cli
    print("rebuilding the backtest gate cache for the new version (backtest.core.cli run --gate)")
    # live 29 Oct: when another run holds the run lock (the deploy's rebuild while this after-close job runs, or the
    # reverse), wait for it within the chain's budget and exit 0 when it left the cache CURRENT (run_wait.run)
    budget = run_wait.budget_seconds()
    if writer is None:
        return run_wait.run(run_args, None, budget, main=cli.main)
    original, sys.stdout = sys.stdout, writer
    code = 1
    try:
        code = run_wait.run(run_args, None, budget, root=root, main=cli.main)
    finally:
        sys.stdout = original
        writer.finish("FINISHED" if code == 0 else "FAILED")
    return code


if __name__ == "__main__":
    sys.exit(main())
