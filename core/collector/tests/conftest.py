import importlib
import importlib.util
import os
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[2]
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))


import pytest  # noqa: E402

# T-867: the release gate once ran test_scanner_service.py as one skip for days (its tests skipped without the optional
# stack). T-3267: the engine tests import the stack directly, so a venv without it fails; with
# SIGNAL_ENGINE_REQUIRE_STACK=1 (set by scripts/release-gate.sh) it fails before any test is collected, naming how to
# provision the venv.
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
            + ". Provision this venv from core/requirements/signal-engine.optional.txt: SE_NO_RUNUSER=1"
            f" SE_PIP={Path(sys.executable).parent}/pip SE_PYTHON={sys.executable}"
            " bash core/scripts/install-signal-engine-optional.sh <repo>/core"
        )


@pytest.fixture(autouse=True)
def no_machine_signal_mode_override(monkeypatch, tmp_path):
    """A real /etc/marketmind/collector.override.yaml on the machine must never change test outcomes (signal_mode.py)."""
    monkeypatch.setenv("MM_SIGNAL_ENGINE_OVERRIDE", str(tmp_path / "no-override.yaml"))
