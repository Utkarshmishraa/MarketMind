"""T-2292: the code index parses in a pool of SPAWNED workers, never forked ones.

Root cause of the guards flake (29 Oct, c29a6509: one failed run, then two passes on the same commit): a pool worker
forked from the pytest process died of SIGSEGV inside the index build, so a guard failed with BrokenProcessPool. Three
WSL cores of exactly that crash exist (26 Oct 10:20, 29 Oct 16:40 and 20:24), each a one-thread child running
_scan_python_file, each faulting on a plain store whose address came back with bit 42 set. A spawned worker is a
fresh interpreter (fork + exec), so the index no longer runs code in a copy of the test process."""
from __future__ import annotations

import shutil

from . import index as index_module
from .index import OWNERS, ROOT, build


class _RecordingPool:
    """Stands in for ProcessPoolExecutor: records how it was asked to start workers, maps in-process."""
    seen: list = []

    def __init__(self, workers, mp_context=None):
        _RecordingPool.seen.append(mp_context)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def map(self, fn, jobs, chunksize=1):
        return map(fn, jobs)


def test_the_index_pool_spawns_its_workers_and_never_forks_the_test_process(tmp_path, monkeypatch):
    (tmp_path / OWNERS).parent.mkdir(parents=True)
    shutil.copy(ROOT / OWNERS, tmp_path / OWNERS)
    pkg = tmp_path / "core" / "pkg"
    pkg.mkdir(parents=True)
    for i in range(60):   # over the 50-file threshold, so build() uses its pool
        (pkg / f"m{i}.py").write_text(f"VALUE_{i} = {i}\n", encoding="utf-8")
    _RecordingPool.seen = []
    monkeypatch.setattr(index_module.concurrent.futures, "ProcessPoolExecutor", _RecordingPool)
    idx = build(tmp_path, workers=4)
    assert len(idx.py) == 60
    assert len(_RecordingPool.seen) == 1, "build() parsed without its pool"
    context = _RecordingPool.seen[0]
    assert context is not None and context.get_start_method() == "spawn", context
