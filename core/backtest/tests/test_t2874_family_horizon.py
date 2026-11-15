"""T-2874: every backtest report row names its family's own horizon (config). The stock families BREAKOUT / PULLBACK
are labelled over their idea's own holding period (T-1581: a Flash BUY 10 sessions, its Short Term follow-up 63, a
cash short one session), but the run's ``label_horizons`` gave them the option horizon (``label_horizon``: 2 sessions),
their trade rows carried no ``label_horizon`` and the Backtest page's family rows (``ideas.backtest_summary``) no
horizon at all, so the page showed none of its own. Config values are read, never copied; no clock, no network."""
from __future__ import annotations

from backtest.core import engine
from backtest.splits import load_validation
from backtest.tests.test_t1581_stock_horizon import _equity_ctx, _idea, _sessions
from ideas import backtest_summary as bs
from ideas.ideas.lifecycle import time_limit_sessions
from shared.contracts.ideas_params import load_params

PARAMS, LABELLING = load_params(), load_validation()["labelling"]
FLASH, SHORT_TERM = time_limit_sessions("FLASH", PARAMS), time_limit_sessions("SHORT_TERM", PARAMS)


def test_a_stock_family_has_its_own_holding_period_not_the_option_horizon():
    buy = engine.family_horizon("BREAKOUT", "BUY", LABELLING, PARAMS)
    assert buy["label"] == f"{FLASH}_SESSIONS" and buy["sessions"] == FLASH and buy["idea_horizon"] == "FLASH"
    assert buy["follow_up"] == {"idea_horizon": "SHORT_TERM", "sessions": SHORT_TERM}
    sell = engine.family_horizon("PULLBACK", "SELL", LABELLING, PARAMS)
    assert sell["sessions"] == 1 and sell["idea_horizon"] == "INTRADAY"
    # the option horizon a stock family used to be given
    assert engine.label_horizon("BREAKOUT", LABELLING) != buy["label"]


def test_an_option_family_keeps_its_labelling_horizon():
    got = engine.family_horizon("STAGED_BREAKOUT", "CE", LABELLING, PARAMS)
    assert got["label"] == engine.label_horizon("STAGED_BREAKOUT", LABELLING) == "SAME_DAY_PLAN_EXIT"
    assert got["sessions"] == 1


def test_a_stock_trade_row_names_its_label_horizon(monkeypatch):
    sessions = _sessions(12)
    ctx = _equity_ctx(sessions, hit_session=5, ideas=[_idea(sessions[0], "FLASH")], monkeypatch=monkeypatch)
    [trade] = engine.equity_trades(ctx, "TEST", lambda s: None, [], {})
    assert trade["label_horizon"] == f"{FLASH}_SESSIONS"


def _cell(family: str, side: str) -> dict:
    return {"scope": "UNIVERSE", "family": family, "side": side, "n": 10, "expectancy": 5.0, "t1_rate": 0.5,
            "regime_key": "RANGE|NORMAL|ALIGNED", "from_session": "2026-01-05", "to_session": "2026-02-05"}


def test_the_family_rows_carry_each_familys_own_horizon():
    rows = {(r["family"], r["side"]): r
            for r in bs.summarize([_cell("BREAKOUT", "BUY"), _cell("STAGED_BREAKOUT", "CE")], [])}
    stock, option = rows[("BREAKOUT", "BUY")]["horizon"], rows[("STAGED_BREAKOUT", "CE")]["horizon"]
    assert stock["state"] == "OK" and stock["label"] == f"{FLASH}_SESSIONS" and stock["idea_horizon"] == "FLASH"
    assert option["state"] == "OK" and option["label"] == "SAME_DAY_PLAN_EXIT"


def test_an_unreadable_horizon_config_is_stated_never_a_failed_row():
    def broken(family, side):
        return {"state": "UNAVAILABLE", "reason": "horizon config unreadable (OSError)"}
    [row] = bs.summarize([_cell("BREAKOUT", "BUY")], [], horizon=broken)
    assert row["horizon"]["state"] == "UNAVAILABLE" and row["trades"] == 10


def test_a_recent_only_row_carries_its_horizon():
    recent = {"state": "OK", "windows": {"60": {"sessions": 60}}, "minimum": {},
              "families": {"PULLBACK|BUY": {"deciding": {"layer": "EQUITY|15minute", "trades": 8, "expectancy_rs": 1.0,
                                                         "t1_rate": 0.5, "sessions": 6, "enough": False}}}}
    [row] = bs.recent_only_rows([], recent)
    assert row["horizon"]["label"] == f"{FLASH}_SESSIONS"
