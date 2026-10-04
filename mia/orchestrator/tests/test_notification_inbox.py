from telegram_bot.storage import NotificationRepository
import pytest


def test_notification_restart_and_deduplication(tmp_path):
    path = tmp_path / "inbox.db"
    repo = NotificationRepository(path)
    repo.initialize()
    payload = {"mode": "PAPER", "decision": "ALERT_CE"}
    repo.accept("event-1", payload)
    repo.accept("event-1", payload)
    restarted = NotificationRepository(path)
    restarted.initialize()
    event = restarted.claim()
    assert event["event_id"] == "event-1"
    assert restarted.claim() is None
    restarted.finish("event-1", "DELIVERED")
    assert restarted.accept("event-1", payload)["state"] == "DELIVERED"


def test_event_id_cannot_replace_original_content(tmp_path):
    repo = NotificationRepository(tmp_path / "inbox.db")
    repo.initialize()
    repo.accept("event-1", {"mode": "PAPER"})
    with pytest.raises(ValueError):
        repo.accept("event-1", {"mode": "ALERT"})
