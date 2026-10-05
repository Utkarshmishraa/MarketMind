"""CPU-only guard (design D4). Must run BEFORE numba / polars / pyarrow are imported.

The user's rule (R-084): no GPU for wrangling or indicators, because a ~10 GB local model is resident
in VRAM on the production laptop. Three layers: (1) environment set here, (2) the systemd unit
(``DevicePolicy=closed`` plus the same variables), (3) this module refuses to import GPU libraries and
reports evidence into ``/health``.
"""
from __future__ import annotations

import importlib.abc
import os
import sys

# Libraries the engine must never load. numba.cuda is judged separately (harmless when CUDA is disabled).
BLOCKED_MODULES = ("torch", "cupy", "cudf", "pycuda", "cuml", "tensorflow", "jax")
_GPU_LIB_MARKERS = ("libcuda", "libnvidia", "libdxcore", "libcudart", "libcublas")


class GpuImportRefused(ImportError):
    """Raised when something tries to import a GPU library inside the engine process."""


class _Blocker(importlib.abc.MetaPathFinder):
    """Marker that the guard is installed. It never raises: libraries such as Polars probe for optional GPU packages
    with importlib.util.find_spec("torch") while they import, and an exception there made Polars unimportable (found
    on the first real install, 5 Oct). The actual blocking is done by None entries in sys.modules: `import torch`
    raises ImportError and find_spec("torch") answers None (the library looks "not installed")."""

    def find_spec(self, fullname, path=None, target=None):
        return None


_BLOCKER = _Blocker()
_APPLIED: dict | None = None
_POISONED: set[str] = set()


def thread_env(threads: int) -> dict[str, str]:
    n = str(int(threads))
    return {
        "CUDA_VISIBLE_DEVICES": "",
        "NVIDIA_VISIBLE_DEVICES": "void",
        "NUMBA_DISABLE_CUDA": "1",
        "NUMBA_NUM_THREADS": n,
        "POLARS_MAX_THREADS": n,
        "OMP_NUM_THREADS": n,
        "OPENBLAS_NUM_THREADS": n,
        "MKL_NUM_THREADS": n,
        "ARROW_DEFAULT_MEMORY_POOL": "system",
    }


def apply_cpu_guard(cfg) -> dict:
    """Set the environment, install the import blocker, return the applied values. Idempotent."""
    global _APPLIED
    env = thread_env(cfg.cpu.threads)
    for key, value in env.items():
        os.environ[key] = value          # forced, not setdefault: an inherited value must not widen the budget
    if _BLOCKER not in sys.meta_path:
        sys.meta_path.insert(0, _BLOCKER)
    for name in BLOCKED_MODULES:             # import halted: ImportError, and find_spec() answers None
        if name not in sys.modules:
            sys.modules[name] = None
            _POISONED.add(name)
    _APPLIED = env
    return dict(env)


def remove_import_blocker() -> None:
    """Test helper only."""
    global _APPLIED
    if _BLOCKER in sys.meta_path:
        sys.meta_path.remove(_BLOCKER)
    for name in list(_POISONED):
        if name in sys.modules and sys.modules[name] is None:
            del sys.modules[name]
        _POISONED.discard(name)
    _APPLIED = None


def _gpu_modules() -> list[str]:
    found = [m for m in BLOCKED_MODULES if sys.modules.get(m) is not None]   # None = our poison, not a loaded module
    if "numba.cuda" in sys.modules and os.environ.get("NUMBA_DISABLE_CUDA") != "1":
        found.append("numba.cuda")
    return sorted(found)


def _gpu_libs_mapped() -> bool:
    try:
        with open("/proc/self/maps", encoding="utf-8", errors="replace") as handle:
            return any(marker in line for line in handle for marker in _GPU_LIB_MARKERS)
    except OSError:
        return False        # not Linux: nothing to read (no evidence either way)


def gpu_evidence(expected_threads: int | None = None) -> dict:
    """Proof for ``/health.cpu_guard``: env values, GPU modules loaded, GPU libraries mapped. No secrets."""
    env = {k: os.environ.get(k) for k in (
        "CUDA_VISIBLE_DEVICES", "NUMBA_DISABLE_CUDA", "NUMBA_NUM_THREADS", "POLARS_MAX_THREADS", "OMP_NUM_THREADS")}
    modules, mapped = _gpu_modules(), _gpu_libs_mapped()
    threads_ok = True
    if expected_threads is not None:
        threads_ok = all(env[k] == str(int(expected_threads)) for k in ("NUMBA_NUM_THREADS", "POLARS_MAX_THREADS", "OMP_NUM_THREADS"))
    applied = _APPLIED is not None and _BLOCKER in sys.meta_path
    env_ok = os.environ.get("CUDA_VISIBLE_DEVICES") == "" and env["NUMBA_DISABLE_CUDA"] == "1"
    return {
        "ok": bool(applied and env_ok and threads_ok and not modules and not mapped),
        "applied": applied,
        "cuda_visible_devices": env["CUDA_VISIBLE_DEVICES"],
        "numba_disable_cuda": env["NUMBA_DISABLE_CUDA"],
        "threads": {k: env[k] for k in ("NUMBA_NUM_THREADS", "POLARS_MAX_THREADS", "OMP_NUM_THREADS")},
        "gpu_modules": modules,
        "gpu_libs_mapped": mapped,
        "import_blocker": _BLOCKER in sys.meta_path,
    }
