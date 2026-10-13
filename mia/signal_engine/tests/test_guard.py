import os
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from signal_engine import capabilities, config as C, guard

MIA = Path(__file__).resolve().parents[2]


def _subprocess_env():
    env = os.environ.copy()
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(MIA) + (os.pathsep + existing if existing else "")
    return env


@pytest.fixture
def clean_guard(monkeypatch):
    keys = list(guard.thread_env(1))
    for k in keys:
        monkeypatch.setenv(k, "preset")
    yield
    guard.remove_import_blocker()


def test_apply_sets_env_forced_and_from_config(clean_guard):
    cfg = C.load_config()
    env = guard.apply_cpu_guard(cfg)
    assert os.environ["CUDA_VISIBLE_DEVICES"] == ""
    assert os.environ["NUMBA_DISABLE_CUDA"] == "1"
    for key in ("NUMBA_NUM_THREADS", "POLARS_MAX_THREADS", "OMP_NUM_THREADS"):
        assert os.environ[key] == str(cfg.cpu.threads) == env[key]


def test_blocker_refuses_gpu_imports(clean_guard):
    guard.apply_cpu_guard(C.load_config())
    for name in ("torch", "cupy", "cudf", "cupy.cuda"):
        with pytest.raises(ImportError):
            __import__(name)


def test_probing_for_a_gpu_library_answers_none_instead_of_raising(clean_guard):
    """Polars calls importlib.util.find_spec("torch") while importing: that must not raise (first real install, 5 Oct)."""
    import importlib.util
    guard.apply_cpu_guard(C.load_config())
    for name in ("torch", "cupy", "cudf"):
        assert importlib.util.find_spec(name) is None


def test_polars_still_imports_under_the_guard():
    code = textwrap.dedent("""
        from signal_engine import config, guard
        guard.apply_cpu_guard(config.load_config())
        import polars
        print("ok", polars.__version__, guard.gpu_evidence(2)["gpu_modules"])
    """)
    pytest.importorskip("polars")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, env=_subprocess_env())
    assert run.stdout.startswith("ok"), run.stderr[-500:]
    assert run.stdout.strip().endswith("[]")


def test_evidence_ok_then_flags_gpu_module(clean_guard, monkeypatch):
    cfg = C.load_config()
    guard.apply_cpu_guard(cfg)
    ev = guard.gpu_evidence(cfg.cpu.threads)
    assert ev["ok"] and ev["cuda_visible_devices"] == "" and ev["gpu_modules"] == []
    monkeypatch.setitem(sys.modules, "cupy", object())
    bad = guard.gpu_evidence(cfg.cpu.threads)
    assert not bad["ok"] and "cupy" in bad["gpu_modules"]


def test_evidence_not_ok_without_guard():
    guard.remove_import_blocker()
    assert guard.gpu_evidence()["ok"] is False


def test_guard_runs_before_numeric_import_in_a_subprocess():
    code = textwrap.dedent("""
        import os
        os.environ["NUMBA_NUM_THREADS"] = "64"; os.environ["CUDA_VISIBLE_DEVICES"] = "0"
        from signal_engine import config, guard
        guard.apply_cpu_guard(config.load_config())
        try:
            import numba
            print("numba", os.environ["NUMBA_NUM_THREADS"], numba.config.NUMBA_NUM_THREADS, numba.config.DISABLE_CUDA)
        except ImportError:
            print("numba-missing", os.environ["NUMBA_NUM_THREADS"], "-", "-")
        print("cuda", repr(os.environ["CUDA_VISIBLE_DEVICES"]), guard.gpu_evidence(2)["ok"])
    """)
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, env=_subprocess_env()).stdout.split("\n")
    first = out[0].split()
    assert first[1] == "2"
    if first[0] == "numba":
        assert first[2] == "2" and first[3] == "1"
    assert out[1] == "cuda '' True"


class _Cfg:
    def __init__(self, strict=True, enabled=True):
        self.strict_stack, self.enabled_effective = strict, enabled


FULL = {"pyarrow": "1", "polars": "1", "duckdb": "1", "numba": "1"}


def test_status_reason_names_every_missing_package():
    assert capabilities.status_reason(_Cfg(), FULL) == ("READY", "OK")
    assert capabilities.status_reason(_Cfg(), {**FULL, "numba": None, "polars": None}) == (
        "DISABLED", "MISSING_PACKAGE: polars, numba")
    # non-strict: only pyarrow (storage) stays mandatory
    assert capabilities.status_reason(_Cfg(strict=False), {**FULL, "numba": None})[0] == "READY"
    assert capabilities.status_reason(_Cfg(strict=False), {**FULL, "pyarrow": None}) == (
        "DISABLED", "MISSING_PACKAGE: pyarrow")
    assert capabilities.status_reason(_Cfg(enabled=False), FULL) == ("DISABLED", "CONFIG_DISABLED")


def test_probe_reports_none_for_missing_and_broken(monkeypatch):
    import importlib
    real = importlib.import_module

    def fake(name, *a, **k):
        if name == "duckdb":
            raise OSError("broken wheel")
        if name == "nonexistent_pkg_xyz":
            raise ImportError(name)
        return real(name, *a, **k)

    monkeypatch.setattr(capabilities.importlib, "import_module", fake)
    result = capabilities.probe(("duckdb", "nonexistent_pkg_xyz", "yaml"))
    assert result["duckdb"] is None and result["nonexistent_pkg_xyz"] is None and result["yaml"]
