import pytest


@pytest.fixture(autouse=True)
def no_machine_signal_mode_override(monkeypatch, tmp_path):
    """A real /etc/mia/signal_engine.override.yaml on the machine must never change test outcomes (signal_mode.py)."""
    monkeypatch.setenv("MIA_SIGNAL_ENGINE_OVERRIDE", str(tmp_path / "no-override.yaml"))


@pytest.fixture(autouse=True)
def no_background_idea_scans(monkeypatch):
    """Test apps use fake credentials; the live idea worker must never reach real data sources."""
    monkeypatch.setenv("IDEAS_WORKER_ENABLED", "false")
    monkeypatch.setenv("APPROVAL_INBOX_URL", "")
    monkeypatch.delenv("NOTIFICATION_FORWARDING_ENABLED", raising=False)
    monkeypatch.setenv("DECISION_SCHEDULER_ENABLED", "false")   # T-250: the server-side cycle must not run in unit tests
    monkeypatch.setenv("OPERATIONS_SUMMARY_CACHE_SECONDS", "0")
