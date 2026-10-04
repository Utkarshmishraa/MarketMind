import pytest


@pytest.fixture(autouse=True)
def no_background_idea_scans(monkeypatch):
    """Test apps use fake credentials; the live idea worker must never reach real data sources."""
    monkeypatch.setenv("IDEAS_WORKER_ENABLED", "false")
    monkeypatch.setenv("APPROVAL_INBOX_URL", "")
    monkeypatch.delenv("NOTIFICATION_FORWARDING_ENABLED", raising=False)
