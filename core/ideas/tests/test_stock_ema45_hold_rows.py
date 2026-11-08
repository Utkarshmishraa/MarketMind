"""Owner 7 Nov 2026: the EMA 9/20 45-minute breakout held 2 and 3 sessions on the stock monthly. What T-3165 built for the indexes, read for a stock.

Old code: a stock's monthly could be one whose expiry week (physical-settlement delivery margin, options.same_day_exit_due) begins before the plan's exit, so
the plan the alert stated was closed early; a plan's last message spoke of a day and week trend the row may not have. Fixed clock, mocked bars. Never an order."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import yaml

from backtest.tools import stock_ema45_hold_study as study
from ideas.ideas import my_strategies as my
from ideas.ideas.options import EXPIRY_WEEK_SESSIONS, sessions_to_expiry
from ideas.tests.test_t3144_my_strategies import REAL, at, cross_row, strategy_raw

IDS = {"stock-ema-9-20-45-hold-2-sessions": 2, "stock-ema-9-20-45-hold-3-sessions": 3}
SEP, OCT, NOV = date(2026, 9, 29), date(2026, 10, 27), date(2026, 11, 24)


def book(underlying: str) -> list:
    return [SimpleNamespace(expiry=e, underlying=underlying) for e in (SEP, OCT, NOV)]


def held(sessions: int = 2) -> my.Strategy:
    return my._strategy(strategy_raw(config={"hold": {"horizon": "sessions", "sessions": sessions}}, contract="monthly"))


def expiries(strategy: my.Strategy, underlying: str, day: date) -> list[date]:
    return sorted(c.expiry for c in my.contracts_for(strategy, book(underlying), day))


def test_a_stock_hold_that_would_run_into_its_expiry_week_takes_the_next_month():
    assert sessions_to_expiry(date(2026, 9, 23), SEP) == 4 and sessions_to_expiry(date(2026, 9, 24), SEP) == 3     # the dates below, on the real calendar
    assert expiries(held(), "M&M", date(2026, 9, 21))[0] == SEP     # exits Wed 23 Sep, on E-4: the plan ends as stated
    assert expiries(held(), "M&M", date(2026, 9, 22))[0] == OCT     # old: September, closed early on E-4 with the alert saying 2 sessions
    assert expiries(held(3), "M&M", date(2026, 9, 21))[0] == OCT


def test_the_study_reads_the_same_expiry_week_as_the_live_rule():
    assert study.EXPIRY_WEEK_SESSIONS == EXPIRY_WEEK_SESSIONS


def test_an_index_settles_in_cash_so_it_keeps_the_months_last_expiry():
    assert expiries(held(), "NIFTY", date(2026, 9, 22))[0] == SEP


def real_rows() -> dict:
    return {r["id"]: r for r in yaml.safe_load(REAL.read_text(encoding="utf-8"))["strategies"]}


def test_the_two_stock_rows_are_the_same_signal_as_the_live_row_held_on_the_monthly():
    rows, loaded = real_rows(), my.load(REAL)
    same_day = loaded.by_family("MY_EMA_9_20_45_BREAKOUT")
    for key, sessions in IDS.items():
        one = next(s for s in loaded.strategies if s.id == key)
        assert one.enabled and one.universe == "stock" and one.watchlist is None and one.contract == my.MONTHLY and one.hold_sessions == sessions and one.direction == 1
        assert one.minutes == same_day.minutes == 45
        for part in ("ema", "volume", "supertrend"):
            assert one.config[part] == same_day.config[part]
        assert not one.config["extras"]["day_week_trend"]["enabled"]
        assert all(words in one.evidence for words in ("upper bound", "survivors", "a loss after it", "falling quarters", "worst trade", "not the best of the 49 tries"))
        assert rows[key]["exit_plan"]["target_atr"] is None
    assert same_day.universe == "all" and not same_day.holds_overnight     # the same-day row stays as it was


def test_the_rows_fire_on_a_stock_cross_at_a_45_minute_close_and_never_on_an_index():
    strategies = tuple(s for s in my.load(REAL).strategies if s.id in IDS)
    settled = my.Settings(enabled=True, line="line", strategies=strategies)
    day = date(2026, 11, 3)
    stock, _ = my.scan(settled, [cross_row(symbol="M&M", count=45)], None, at(day, "10:01"), {})
    assert sorted(s["family"] for s in stock) == sorted(s.family for s in strategies) and {s["side"] for s in stock} == {"CE"}
    assert my.scan(settled, [cross_row(symbol="NIFTY", is_index=True, count=45)], None, at(day, "10:01"), {})[0] == []


