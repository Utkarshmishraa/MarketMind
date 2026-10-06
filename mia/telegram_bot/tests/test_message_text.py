"""T-363: the notifier message builder carries no confidence/certainty claim and no trend/range regime line."""
from telegram_bot.api import _format_message


ALERT = {"event_type": "ALERT_CE", "underlying": "NIFTY", "mode": "PAPER", "data_confidence": "HIGH 92%",
         "regime_name": "TRENDING_UP", "setup": {"entry": 100, "stop": 80, "target_1": 130},
         "event_timestamp": "2026-10-06T09:30:00+05:30"}


def test_no_confidence_or_regime_line():
    text = _format_message(ALERT).lower()
    assert "confidence" not in text and "certain" not in text and "92%" not in text
    assert "regime" not in text and "trending" not in text
    assert "mode: paper" in text and "premium entry: 100" in text


def test_prebuilt_message_passes_through_unchanged():
    assert _format_message({"message": "Prebuilt text"}) == "Prebuilt text"
