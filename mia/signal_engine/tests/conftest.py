import importlib
import importlib.util
import os
import sys
from pathlib import Path

MIA = Path(__file__).resolve().parents[2]
if str(MIA) not in sys.path:
    sys.path.insert(0, str(MIA))


import pytest  # noqa: E402

# T-867: many engine tests importorskip the optional stack, so a venv without it "passes" with those tests skipped
# (the release gate ran test_scanner_service.py as one skip for days). With SIGNAL_ENGINE_REQUIRE_STACK=1 (set by
# scripts/release-gate.sh) a missing package fails the run before any test is collected.
REQUIRED_STACK = ("pyarrow", "polars", "duckdb", "numba")


def pytest_configure(config):
    if os.environ.get("SIGNAL_ENGINE_REQUIRE_STACK") != "1":
        return
    missing = []
    for name in REQUIRED_STACK:
        try:
            if name == "numba":  # located, not imported: the engine imports numba only after its CPU/GPU guard
                if importlib.util.find_spec(name) is None:
                    raise ImportError(f"No module named '{name}'")
            else:
                importlib.import_module(name)
        except Exception as exc:  # ImportError, or a broken wheel raising something else
            missing.append(f"{name} ({type(exc).__name__}: {exc})")
    if missing:
        raise pytest.UsageError(
            "SIGNAL_ENGINE_REQUIRE_STACK=1 but the signal-engine stack does not import: " + "; ".join(missing)
            + ". Provision this venv from mia/requirements/signal-engine.optional.txt: SE_NO_RUNUSER=1"
            f" SE_PIP={Path(sys.executable).parent}/pip SE_PYTHON={sys.executable}"
            " bash mia/scripts/install-signal-engine-optional.sh <repo>/mia"
        )


@pytest.fixture(autouse=True)
def no_machine_signal_mode_override(monkeypatch, tmp_path):
    """A real /etc/mia/signal_engine.override.yaml on the machine must never change test outcomes (signal_mode.py)."""
    monkeypatch.setenv("MIA_SIGNAL_ENGINE_OVERRIDE", str(tmp_path / "no-override.yaml"))
