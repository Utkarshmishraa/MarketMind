import sys
from pathlib import Path

MIA = Path(__file__).resolve().parents[2]
if str(MIA) not in sys.path:
    sys.path.insert(0, str(MIA))


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def no_machine_signal_mode_override(monkeypatch, tmp_path):
    """A real /etc/mia/signal_engine.override.yaml on the machine must never change test outcomes (signal_mode.py)."""
    monkeypatch.setenv("MIA_SIGNAL_ENGINE_OVERRIDE", str(tmp_path / "no-override.yaml"))
