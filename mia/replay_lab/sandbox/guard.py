"""T-1387 (Test a day 2/8): the fence a sandbox run puts around itself before it reads a recorded day.

    from replay_lab.sandbox import guard
    guard.install(run_dir, allowed_ro_paths=[snapshot_db, ...])

``install`` scrubs the environment and adds a ``sys.addaudithook`` hook (for the rest of the process: an audit hook
cannot be removed, so a sandbox run is its own process). From then on these raise ``SandboxViolation``:

* network: ``socket.connect`` (TCP, UDP and Unix sockets), ``sendto`` / ``sendmsg``, DNS lookups;
* processes: ``subprocess.Popen``, ``os.system``, ``os.exec*``, ``os.posix_spawn``, ``os.spawn*``, ``os.fork``,
  ``os.startfile``, ``pty.spawn``;
* files: ``open()`` / ``os.open`` for writing (``w``, ``a``, ``x``, ``+`` or a write/create/truncate flag) of any path
  outside ``run_dir``, and remove / rename / mkdir / chmod / link / truncate outside it; reading a credential file
  named by a scrubbed variable (the Kite env file, service / client token files);
* SQLite: ``sqlite3.connect`` to any file other than a file under ``run_dir`` or one of ``allowed_ro_paths``, and those
  only as a ``file:...?mode=ro`` URI with ``uri=True``; ``ATTACH`` of anything else (an authorizer on every connection
  opened after install);
* imports: ``kiteconnect``.

Environment scrub: ``SERVER_KITE_ENV_FILE``, every ``*_TOKEN_FILE``, ``*_TOKEN``, ``*_SECRET``, ``*_PASSWORD``,
``*_API_KEY``, ``KITE_*`` and ``*_URL`` variable is removed (names recorded, values never), ``TMPDIR`` points into the
run dir, and ``ORCHESTRATOR_ENGINE_BARS=false``.

This is a guard rail against the sandbox touching live state by mistake, not a security boundary against hostile
code: native extensions (``ctypes``, C libraries) are not intercepted, and a connection's authorizer can be replaced
by the code that owns it. Every violation is also kept in ``violations()`` for the run report."""
from __future__ import annotations

import os
import re
import sqlite3
import sys
import tempfile
import threading
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

SCRUB_EXACT = {"SERVER_KITE_ENV_FILE"}
SCRUB_PATTERN = re.compile(r"(^KITE_|_URL$|_TOKEN_FILE$|_TOKEN$|_SECRET$|_PASSWORD$|_API_KEY$)")
FORCED_ENV = {"ORCHESTRATOR_ENGINE_BARS": "false"}
DENIED_IMPORTS = ("kiteconnect",)
NETWORK_EVENTS = {"socket.connect", "socket.sendto", "socket.sendmsg", "socket.getaddrinfo", "socket.gethostbyname",
                  "socket.gethostbyaddr", "socket.getnameinfo"}
PROCESS_EVENTS = {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty",
                  "os.startfile", "pty.spawn", "os.kill", "os.killpg"}
# event -> indexes of the path arguments that must lie inside the run dir
PATH_EVENTS = {"os.remove": (0,), "os.rmdir": (0,), "os.mkdir": (0,), "os.rename": (0, 1), "os.replace": (0, 1),
               "os.chmod": (0,), "os.chown": (0,), "os.link": (0, 1), "os.symlink": (1,), "os.truncate": (0,),
               "os.utime": (0,), "shutil.rmtree": (0,), "shutil.move": (0, 1), "shutil.copyfile": (1,),
               "shutil.copytree": (1,)}
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC


class SandboxViolation(RuntimeError):
    """A sandboxed run tried something only the live app may do. Deliberately not an OSError: ``except OSError`` in
    library code must not swallow it."""


_STATE: dict = {}
_LOCAL = threading.local()


def violations() -> list[str]:
    return list(_STATE.get("violations", []))


def installed() -> bool:
    return bool(_STATE)


def _real(path) -> str:
    return os.path.realpath(os.fspath(path))


def _inside(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def _deny(event: str, detail: str):
    message = f"sandbox: {event} denied ({detail})"
    _STATE["violations"].append(message)
    raise SandboxViolation(message)


def _sqlite_target(database) -> tuple[str | None, bool]:
    """(real path or None for an in-memory database, read-only?) of a sqlite3.connect / ATTACH argument."""
    text = os.fsdecode(database) if isinstance(database, (bytes, os.PathLike)) else str(database)
    if text in ("", ":memory:"):
        return None, False
    if text.startswith("file:"):
        parts = urlsplit(text)
        query = parse_qs(parts.query)
        if query.get("mode") == ["memory"]:
            return None, False
        path = unquote(parts.path) if parts.path else unquote(parts.netloc)
        return _real(path), query.get("mode") == ["ro"]
    return _real(text), False


def _check_sqlite(database) -> None:
    path, read_only = _sqlite_target(database)
    if path is None:
        return
    if _inside(path, _STATE["run_dir"]):
        return
    if path in _STATE["allowed_ro"]:
        if not read_only:
            _deny("sqlite3.connect", f"{path} is allowed read-only only: open it as file:...?mode=ro with uri=True")
        return
    _deny("sqlite3.connect", f"{path} is neither in the run dir nor an allowed read-only snapshot")


def _check_open(path, mode, flags) -> None:
    if isinstance(path, int):
        return   # an already-open descriptor (stdout, a pipe the run was given)
    real = _real(path)
    writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or bool((flags or 0) & WRITE_FLAGS)
    if writing:
        if not (_inside(real, _STATE["run_dir"]) or real == os.devnull):
            _deny("open", f"write to {real} outside the run dir")
        return
    if real in _STATE["secret_files"]:
        _deny("open", f"read of a credential file named by a scrubbed variable: {real}")


def _hook(event: str, args: tuple) -> None:
    if not _STATE or getattr(_LOCAL, "busy", False):
        return
    _LOCAL.busy = True
    try:
        if event in NETWORK_EVENTS:
            _deny(event, f"no network in the sandbox: {args[1:2] or args}")
        elif event in PROCESS_EVENTS:
            _deny(event, f"no processes in the sandbox: {str(args[:1])[:120]}")
        elif event == "open":
            _check_open(args[0], args[1] if len(args) > 1 else None, args[2] if len(args) > 2 else 0)
        elif event == "sqlite3.connect":
            _check_sqlite(args[0])
        elif event in PATH_EVENTS:
            for i in PATH_EVENTS[event]:
                if i < len(args) and args[i] is not None and not isinstance(args[i], int):
                    real = _real(args[i])
                    if not _inside(real, _STATE["run_dir"]):
                        _deny(event, f"{real} is outside the run dir")
        elif event == "import" and args and str(args[0]).split(".")[0] in DENIED_IMPORTS:
            _deny("import", f"{args[0]}: the sandbox never loads a Kite client")
    finally:
        _LOCAL.busy = False


def _authorizer(action, arg1, arg2, dbname, source):
    if action == sqlite3.SQLITE_ATTACH:
        if not arg1:   # a bound parameter / expression: SQLite does not show the file, so it cannot be checked
            _STATE["violations"].append("sandbox: ATTACH denied (file name not a literal, cannot be checked)")
            return sqlite3.SQLITE_DENY
        try:
            _check_sqlite(arg1)
        except SandboxViolation:
            return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _guarded_connect(original):
    def connect(database, *args, **kwargs):
        text = os.fsdecode(database) if isinstance(database, (bytes, os.PathLike)) else str(database)
        # connect(database, timeout, detect_types, isolation_level, check_same_thread, factory, cached_statements, uri)
        uri = kwargs.get("uri", args[6] if len(args) > 6 else False)
        if text.startswith("file:") and not uri:
            _deny("sqlite3.connect", f"{text} is a URI but uri=True is missing (it would create a file named 'file:')")
        conn = original(database, *args, **kwargs)
        conn.set_authorizer(_authorizer)
        return conn
    connect.__wrapped__ = original
    return connect


def scrub_environment(run_dir: Path) -> tuple[list[str], set[str]]:
    """Remove credential / service-address variables; returns (removed names, real paths of the files they named)."""
    removed, files = [], set()
    for name in sorted(os.environ):
        if name in SCRUB_EXACT or SCRUB_PATTERN.search(name):
            value = os.environ.pop(name)
            removed.append(name)
            if name in SCRUB_EXACT or name.endswith("_FILE"):
                files.add(_real(value))
    os.environ.update(FORCED_ENV)
    tmp = run_dir / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    os.environ["TMPDIR"] = str(tmp)
    tempfile.tempdir = str(tmp)
    return removed, files


def install(run_dir, allowed_ro_paths=()) -> dict:
    """Fence this process to ``run_dir`` (created) plus the read-only ``allowed_ro_paths``; once per process."""
    if _STATE:
        raise SandboxViolation("sandbox guard already installed in this process")
    run = Path(run_dir)
    run.mkdir(parents=True, exist_ok=True)
    removed, secret_files = scrub_environment(run)
    allowed = {_real(p) for p in allowed_ro_paths}
    _STATE.update({"run_dir": _real(run), "allowed_ro": allowed, "secret_files": secret_files, "violations": []})
    sqlite3.connect = _guarded_connect(sqlite3.connect)
    sqlite3.dbapi2.connect = sqlite3.connect
    sys.addaudithook(_hook)
    return {"run_dir": _STATE["run_dir"], "allowed_ro": sorted(allowed), "scrubbed_env": removed,
            "forced_env": dict(FORCED_ENV)}
