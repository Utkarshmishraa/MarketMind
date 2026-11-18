"""T-3417 (owner 12 Nov 2026: "make sure i am always able to see the logs of all the containers"): a process started
by hand inside a container (``docker exec <container> python -m jobs.cli run --job X``, ``python -m backtest.core.cli``)
writes to the caller's terminal only; ``docker logs`` shows the container's PID 1 output, so the run was invisible there.

``mirror_to_container()`` copies this process's stdout / stderr ALSO to PID 1's (``/proc/1/fd/1`` and ``/proc/1/fd/2``),
once, byte for byte (the log lines keep the format the console handler gives them). It does nothing when:
- this process is PID 1, or its stream already is one of PID 1's streams (a child of the jobs loop inherits it; a run
  started with ``> /proc/1/fd/1 2>&1`` has both on PID 1's stdout): no duplicates;
- this process already mirrors that stream, even when another wrapper now sits on top of the mirror (T-3483: the
  stale-cache rebuild wraps stdout in its ProgressWriter, then backtest.core.cli asked again; the second mirror wrote
  every progress line twice to PID 1: '193/224 SRF: 51 trades193/224 SRF: 51 trades' and a blank line). Once per
  process and stream, whatever wraps it later;
- the stream is relayed by a parent (``RELAYED_ENV``: the jobs runner pipes a job's stderr into its own, which is the
  mirrored one): no duplicates;
- the target cannot be opened for writing (dev machine, tests, another user's PID 1): silent, nothing changes;
- outside a container (no ``/.dockerenv``) for the real ``/proc/1/fd`` path.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROC_FD = "/proc/1/fd"
RELAYED_ENV = "MM_STDERR_RELAYED"   # set by jobs.runner for a job whose stderr and stdout it copies into its own
_FD = {"stdout": "1", "stderr": "2"}
_MIRRORED: dict[str, "_Tee"] = {}   # T-3483: the streams this process already mirrors (one mirror each, ever)


class _BinaryTee:
    """``sys.stdout.buffer`` of a mirrored stream: bytes go to the real buffer and to PID 1's stream."""

    def __init__(self, raw, tee: "_Tee"):
        self._raw, self._tee = raw, tee

    def write(self, data) -> int:
        written = self._raw.write(data)
        self._tee._mirror_bytes(bytes(data))
        return written

    def flush(self) -> None:
        self._raw.flush()

    def __getattr__(self, name):
        return getattr(self._raw, name)


class _Tee:
    """A text stream that writes to the original stream and to PID 1's matching stream."""

    def __init__(self, stream, target: Path, mirror):
        self.stream, self.target, self._mirror = stream, target, mirror

    def write(self, text) -> int:
        written = self.stream.write(text)
        self._mirror_bytes(str(text).encode("utf-8", "replace"))
        return written

    def _mirror_bytes(self, data: bytes) -> None:
        if self._mirror is None or not data:
            return
        try:
            self._mirror.write(data)
        except (OSError, ValueError):   # PID 1's stream closed (container stopping): the caller's copy still works
            self._mirror = None

    def flush(self) -> None:
        self.stream.flush()

    @property
    def buffer(self):
        raw = getattr(self.stream, "buffer", None)
        return None if raw is None else _BinaryTee(raw, self)

    def __getattr__(self, name):   # fileno, encoding, isatty, ... of the original stream
        return getattr(self.stream, name)


def _same_file(stream, target: Path) -> bool:
    try:
        mine, theirs = os.fstat(stream.fileno()), os.stat(target)
    except (OSError, ValueError, AttributeError, TypeError):   # no descriptor (pytest capture, StringIO): not the same
        return False
    return (mine.st_dev, mine.st_ino) == (theirs.st_dev, theirs.st_ino)


def mirror_to_container(proc_fd: str = PROC_FD, *, pid: int | None = None, environ=None) -> list[str]:
    """Mirror sys.stdout / sys.stderr to PID 1's streams where that is needed (see the module doc). Idempotent.
    Returns the stream names mirrored by this call."""
    pid = os.getpid() if pid is None else pid
    environ = os.environ if environ is None else environ
    if pid == 1 or (proc_fd == PROC_FD and not os.path.exists("/.dockerenv")):
        return []
    done = []
    for name, fd in _FD.items():
        stream = getattr(sys, name)
        if stream is None or isinstance(stream, _Tee) or name in _MIRRORED:
            continue
        if environ.get(RELAYED_ENV) == "1":   # 18 Nov 2026: the runner now pipes a job's stdout as well (T-3647), so both streams are relayed
            continue
        target = Path(proc_fd) / fd
        # 16 Nov 2026 (06:47 IST, every jobs line twice in docker logs): a run started as `... > /proc/1/fd/1 2>&1` has
        # its stderr on PID 1's STDOUT; only the matching stream was compared, so stderr was mirrored to PID 1's stderr
        # as well. A stream that already is either of PID 1's streams is never mirrored.
        if not os.access(target, os.W_OK) or any(_same_file(stream, Path(proc_fd) / each) for each in _FD.values()):
            continue
        try:
            mirror = open(target, "ab", buffering=0)
        except OSError:
            continue
        tee = _Tee(stream, target, mirror)
        setattr(sys, name, tee)
        _MIRRORED[name] = tee
        done.append(name)
    return done


def unmirror() -> None:
    """Restore the original streams (tests)."""
    for name in _FD:
        tee = _MIRRORED.pop(name, None)
        stream = getattr(sys, name)
        for each in {id(t): t for t in (tee, stream) if isinstance(t, _Tee)}.values():
            if each._mirror is not None:
                each._mirror.close()
                each._mirror = None
        if isinstance(stream, _Tee):
            setattr(sys, name, stream.stream)
