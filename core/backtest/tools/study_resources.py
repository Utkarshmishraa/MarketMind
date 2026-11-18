"""T-3137 (sweep 6 Nov 2026: the owner asked why a study was slow, where it ran, and saw 95 % memory): the one rule for
how many worker processes a research study starts and where it should read from.

- ``study_workers``: the asked workers, never more than CPUs - 1 and never more than the machine's free memory holds
  (MemAvailable - ``reserve_mb``) / ``per_worker_mb``, at least 1. On WSL MemAvailable is the VM's, which the live
  Docker stack and every test run share. Values UNCALIBRATED: ~1.5 GB a worker is the backtest's 8 Nov measurement on
  10-year data; the reserve keeps the live stack's headroom.
- ``drive_note``: a study whose code runs from a Windows drive (/mnt/<letter>) pays the WSL bridge on every file call
  (docs/COMMANDS.md known problem 22: 52 s from a Linux copy, over an hour from /mnt/d); it says so once, with the fix.

Read-only; nothing here decides a trade.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

PER_WORKER_MB = 1536
RESERVE_MB = 2048
_WINDOWS_DRIVE = re.compile(r"^/mnt/[a-z]/")
_READ = object()


def study_workers(requested: int, *, per_worker_mb: float = PER_WORKER_MB, reserve_mb: float = RESERVE_MB,
                  cpus: int | None = None, free_mb=_READ, limit_mb=_READ) -> tuple[int, str]:
    """(workers, one line saying how they were chosen)."""
    from backtest.core.incremental import effective_cpus
    from backtest.core.stale_check import vm_available_mb
    cpus = cpus or effective_cpus()
    n = max(1, min(int(requested or 1), max(1, cpus - 1)))
    why = f"{n} worker(s): asked {requested}, {cpus} CPUs"
    free = vm_available_mb() if free_mb is _READ else free_mb
    if free is not None:
        fits = max(1, int((float(free) - reserve_mb) // per_worker_mb))
        if fits < n:
            n = fits
            why = f"{n} worker(s): asked {requested}, {cpus} CPUs"
        why += f", {free:.0f} MB free (keep {reserve_mb:g} MB, ~{per_worker_mb:g} MB a worker)"
    # T-4059: inside a container the free memory of the VM is not what the study may use: its memory limit is
    # (the backtest pool's own rule, incremental.memory_worker_cap).
    from backtest.core.incremental import container_memory_limit_mb, memory_worker_cap
    limit = container_memory_limit_mb() if limit_mb is _READ else limit_mb
    cap = memory_worker_cap({"parallel": {"worker_memory_mb": per_worker_mb}}, limit)
    if cap is not None and cap < n:
        n = cap
        why = f"{n} worker(s): asked {requested}, {cpus} CPUs" + why[why.index(" CPUs") + 5:]
    if limit:
        why += f", container memory limit {limit:.0f} MB"
    return n, why


def drive_note(*paths: Path | str | None) -> str | None:
    """A warning when this code or a work folder sits on a Windows drive mount, else None."""
    places = [str(Path(__file__).resolve())] + [str(p) for p in paths if p]
    slow = [p for p in places if _WINDOWS_DRIVE.match(p.replace(os.sep, "/"))]
    if not slow:
        return None
    return ("slow path: " + ", ".join(slow) + " is on a Windows drive (WSL bridge on every file call); run the study "
            "from a Linux copy: git -c core.eol=lf archive <sha> core | tar -x -C /var/tmp/<folder> "
            "(docs/COMMANDS.md known problem 22)")


def announce(requested: int, *paths: Path | str | None, **kwargs) -> int:
    """Print how many workers and any slow-path note; return the workers to start."""
    n, why = study_workers(requested, **kwargs)
    print(f"study resources: {why}", flush=True)
    note = drive_note(*paths)
    if note:
        print(note, flush=True)
    return n
