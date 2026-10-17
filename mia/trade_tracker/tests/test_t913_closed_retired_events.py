"""T-913: a closed trade names which of its events are retired alert types, read from config/alerts.yaml
retired.events (market_contracts.alert_types, the one list), so the client labels them "retired rule" without a
list of its own (lib/personal-trades.js kept LIMIT_STOP_ADVISED / LIMIT_LOSS_EXIT and missed the DAILY_* types).

Old code: closed-trade rows carried only the event type names (no retired_events), so this fails on it. SIMULATED."""
import json
from datetime import timedelta

from market_contracts.alert_types import retired_alert_types
from trade_tracker.tests.test_personal_trades import NOW, fill, kite_row, run, scenario, setup, sync  # noqa: F401


def test_closed_trade_lists_its_retired_events_from_the_one_list(setup):
    tracker, upstream, _ = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 5, 6)]
    scenario(upstream, [kite_row(0, 0.0, 47.0, pnl=-1050.0, close=49.0)],
             [fill("BUY", 350, 50.0, t[0], "b1"), fill("SELL", 350, 47.0, t[1], "s1")])
    run(sync(upstream, tracker, t[1], price_alerts=False))
    with tracker.repo.connect() as conn:
        pos = json.loads(conn.execute("SELECT payload FROM personal_positions WHERE status='CLOSED'").fetchone()["payload"])
        # rows stored before the rules were removed keep their type (R-083 / T-890)
        for kind in ("LIMIT_STOP_ADVISED", "DAILY_LIMIT_REACHED", "STOP_NEAR"):
            assert tracker._emit(conn, pos, kind, "t913", 47.0, t[2], "stored history")
    [trade] = tracker.closed_trades(NOW.date(), NOW.date())["items"]
    assert {"LIMIT_STOP_ADVISED", "DAILY_LIMIT_REACHED", "STOP_NEAR"} <= set(trade["events"])
    assert trade["retired_events"] == ["DAILY_LIMIT_REACHED", "LIMIT_STOP_ADVISED"]
    assert set(trade["retired_events"]) <= retired_alert_types() and "STOP_NEAR" not in retired_alert_types()
