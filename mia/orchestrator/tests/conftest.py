import pytest


@pytest.fixture(autouse=True)
def no_background_idea_scans(monkeypatch):
    """Test apps use fake credentials; the live idea worker must never reach real data sources."""
    monkeypatch.setenv("IDEAS_WORKER_ENABLED", "false")
    monkeypatch.setenv("APPROVAL_INBOX_URL", "")
    monkeypatch.delenv("NOTIFICATION_FORWARDING_ENABLED", raising=False)
    monkeypatch.setenv("DECISION_SCHEDULER_ENABLED", "false")   # T-250: the server-side cycle must not run in unit tests
    monkeypatch.setenv("OPERATIONS_SUMMARY_CACHE_SECONDS", "0")
