"""Owner 20 Oct (jobs load after deploys): a deploy-started backtest rebuild never runs into the live window."""
from datetime import datetime

from orchestrator.ideas.series import IST
from replay_lab.backtest.stale_check import seconds_until_live_window


def test_a_morning_rebuild_on_a_trading_day_stops_at_0815():
    assert seconds_until_live_window(datetime(2026, 10, 21, 7, 0, tzinfo=IST)) == 75 * 60   # Wed 21 Oct, trading


def test_no_stop_after_the_window_started_or_on_a_holiday_or_weekend():
    assert seconds_until_live_window(datetime(2026, 10, 21, 16, 30, tzinfo=IST)) is None    # evening deploy: run on
    assert seconds_until_live_window(datetime(2026, 10, 20, 7, 0, tzinfo=IST)) is None      # NSE holiday 20 Oct
    assert seconds_until_live_window(datetime(2026, 10, 24, 7, 0, tzinfo=IST)) is None      # Saturday
