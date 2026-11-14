"""Owner 20 Oct (jobs load after deploys): a deploy-started backtest rebuild never runs into the live window."""
from datetime import datetime

from shared.session import IST
from backtest.core.stale_check import seconds_until_live_window


def test_a_morning_rebuild_on_a_trading_day_stops_at_0815():
    assert seconds_until_live_window(datetime(2026, 10, 21, 7, 0, tzinfo=IST)) == 75 * 60   # Wed 21 Oct, trading


def test_no_stop_after_the_window_started_or_on_a_holiday_or_weekend():
    assert seconds_until_live_window(datetime(2026, 10, 21, 16, 30, tzinfo=IST)) is None    # evening deploy: run on
    assert seconds_until_live_window(datetime(2026, 10, 20, 7, 0, tzinfo=IST)) is None      # NSE holiday 20 Oct
    assert seconds_until_live_window(datetime(2026, 10, 24, 7, 0, tzinfo=IST)) is None      # Saturday


def test_the_stop_follows_the_one_change_freeze_window(monkeypatch):
    """T-3022: the guard is shared.session.change_freeze (deploy/ops.conf FREEZE_START / FREEZE_END), not a copy."""
    from backtest.core.stale_check import in_live_window
    monkeypatch.setenv("MIA_FREEZE_START", "09:00")
    monkeypatch.setenv("MIA_FREEZE_END", "10:00")
    assert seconds_until_live_window(datetime(2026, 10, 21, 7, 0, tzinfo=IST)) == 120 * 60
    assert in_live_window(datetime(2026, 10, 21, 9, 30, tzinfo=IST))
    assert not in_live_window(datetime(2026, 10, 21, 8, 30, tzinfo=IST))
    assert not in_live_window(datetime(2026, 10, 24, 9, 30, tzinfo=IST))   # Saturday
