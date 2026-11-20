"""T-4268 (live review 20 Nov 2026, 04:06): the Trades card 'Today's advisories - Act now' showed Thursday's 're-entered NIFTY 4 min
after a losing exit'. The tracker's day block names the session its advisory lines are about when it is not today's, and the
notes carry that name so the page files them under their own day. Fixture rows, fixed clock; no Kite."""
from datetime import datetime, timezone

from trades import keep_gains, view_lines
from trades.personal_trades import IST


def tracker_block(tmp_path, monkeypatch, now):
    from trades.personal_config import PersonalConfig
    from trades.personal_trades import PersonalTracker
    from trades.storage import TradeRepository

    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    tracker = PersonalTracker(repo, PersonalConfig())
    tracker.initialize()
    monkeypatch.setattr(keep_gains, "advisories", lambda kept, legs, pct, minutes, day_words=None: [{"kind": "x", "text": "Advisory: line"}])
    monkeypatch.setattr(type(tracker), "_adv_limits", {"guardrails_enabled": True, "giveback_advisory_pct": 50.0,
                                                       "cooldown_after_loss_minutes": 30.0, "after_exit_minutes": None,
                                                       "reentry_lookback_days": None})
    return tracker._keep_gains({"date": "2026-11-19", "value": 100.0}, [], [], now.astimezone(timezone.utc))


def test_a_read_before_the_open_names_thursday_as_the_day_of_the_lines(tmp_path, monkeypatch):
    block = tracker_block(tmp_path, monkeypatch, datetime(2026, 11, 20, 4, 6, tzinfo=IST))
    assert block["advisories_for"] == "Thu 19 Nov"
    assert view_lines.day_notes({"day": block})["advisories_for"] == "Thu 19 Nov"


def test_a_read_in_the_same_session_says_nothing_about_another_day(tmp_path, monkeypatch):
    block = tracker_block(tmp_path, monkeypatch, datetime(2026, 11, 19, 14, 0, tzinfo=IST))
    assert block["advisories_for"] is None
