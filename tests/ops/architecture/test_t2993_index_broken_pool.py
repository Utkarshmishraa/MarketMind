"""T-2993: a parser worker that dies no longer fails every guard that reads the code index.

6 Nov 2026 service audit F17: one `mm guards` run ended with 43 errors, all BrokenProcessPool from index.build() (memory
was fine: 8.2 GB free), and the rerun of the same commit passed. Parsing is deterministic and read-only, so a broken
pool parses the same list again in this process, says so on stderr, and every file is still checked."""
from __future__ import annotations

import concurrent.futures.process
import shutil

from . import index as index_module
from .index import OWNERS, ROOT, build


class _DyingPool:
    """Stands in for ProcessPoolExecutor: its worker dies part-way through the map."""

    def __init__(self, workers, mp_context=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def map(self, fn, jobs, chunksize=1):
        jobs = list(jobs)
        yield fn(jobs[0])
        raise concurrent.futures.process.BrokenProcessPool("A process in the process pool was terminated abruptly")


def _tree(tmp_path):
    (tmp_path / OWNERS).parent.mkdir(parents=True)
    shutil.copy(ROOT / OWNERS, tmp_path / OWNERS)
    pkg = tmp_path / "core" / "pkg"
    pkg.mkdir(parents=True)
    for i in range(60):   # over the 50-file threshold, so build() uses its pool
        (pkg / f"m{i}.py").write_text(f"def f_{i}():\n    return {i}\n", encoding="utf-8")
    return tmp_path


def test_a_broken_pool_parses_every_file_in_process_and_says_so(tmp_path, monkeypatch, capsys):
    root = _tree(tmp_path)
    monkeypatch.setattr(index_module.concurrent.futures, "ProcessPoolExecutor", _DyingPool)
    idx = build(root, workers=4)
    serial = build(root, workers=1)
    assert sorted(idx.py) == sorted(serial.py) and len(idx.py) == 60
    assert all(idx.py[rel].defs == serial.py[rel].defs for rel in serial.py)
    assert "T-2993" in capsys.readouterr().err


def test_an_error_inside_a_file_is_not_hidden_by_the_fallback(monkeypatch):
    def boom(_job):
        raise ValueError("a parse bug")
    monkeypatch.setattr(index_module, "_scan_python_file", boom)
    jobs = [(f"core/pkg/m{i}.py", "x", None) for i in range(60)]

    class _InProcessPool(_DyingPool):
        def map(self, fn, jobs, chunksize=1):
            return map(fn, jobs)
    try:
        index_module.scan_python_files(jobs, 4, pool_factory=lambda: _InProcessPool(4))
    except ValueError as exc:
        assert "a parse bug" in str(exc)
    else:
        raise AssertionError("a parse error must fail the guard, never fall back")
