"""T-1581: stock ideas are backtested over their own holding period, with a gap before the holdout at least that long.

The EQUITY layer labelled every stock idea over validation.yaml's 2-session option horizon (backtest.yaml
``engine.equity.horizon_sessions: null``), although a Flash idea is held up to 10 sessions and a Short Term idea up
to 63 (ideas.yaml ``equity.flash`` / ``equity.short_term`` ``max_sessions``, the live time limit). A Flash idea that
reached its target on day 6 was labelled NEITHER. Option layers keep the 2-session horizon; an intraday cash short
keeps its one session.
"""
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from shared.contracts.ideas_params import load_params
from shared.session import IST
from shared.contracts.bar import Bar
from backtest.core import engine, stats
from backtest.core.certify import certify
from option_charges import load_costs
from backtest import splits
from backtest.splits import embargoed_split, load_validation

PARAMS = load_params()
VALIDATION = load_validation()
FLASH = int(PARAMS["equity"]["flash"]["max_sessions"])
SHORT_TERM = int(PARAMS["equity"]["short_term"]["max_sessions"])
OPTION_HORIZON = int(VALIDATION["labelling"]["horizon_sessions"])


def _sessions(n: int, start: date = date(2026, 1, 5)) -> list[date]:
    out, day = [], start
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


def _equity_ctx(sessions: list[date], hit_session: int, ideas: list, monkeypatch) -> SimpleNamespace:
    """One stock with a flat 100 price; the bar of session ``hit_session`` (0-based) trades up to 110."""
    bars = []
    for i, s in enumerate(sessions):
        high = 110.0 if i == hit_session else 100.5
        bars.append(Bar(datetime.combine(s, time(9, 15), IST), 100, high, 99.5, 100, 10))
    daily = [Bar(datetime.combine(sessions[0] - timedelta(days=i), time(15, 30), IST), 100, 101, 99, 100, 1)
             for i in range(70, 0, -1)]

    class Cache:
        root = Path(".")

        def bars(self, interval, symbol):
            return bars if interval == "15minute" else []

        def daily(self, symbol):
            return daily

    monkeypatch.setattr(engine, "INTERVAL_MINUTES", {"15minute": 15})
    monkeypatch.setattr(engine, "resample", lambda b, m: b)
    monkeypatch.setattr(engine, "simulate_equity", lambda *a, **k: ideas)
    return SimpleNamespace(history_from=date(2018, 1, 1), cache=Cache(), config={}, horizon=OPTION_HORIZON, params=PARAMS,
                           families={"BREAKOUT", "PULLBACK"}, costs=load_costs(), labelling=VALIDATION["labelling"],
                           equity={"source_interval": "15minute", "bar_minutes": 15, "universe": "fo",
                                   "notional_rupees": 100000, "min_daily_sessions": 60})


def _idea(session: date, horizon: str, side: str = "BUY") -> SimpleNamespace:
    buy = side == "BUY"
    return SimpleNamespace(family="BREAKOUT", side=side, horizon=horizon, entry=100.0, stop=90.0 if buy else 110.0,
                           targets=[105.0 if buy else 95.0], opened_session=session,
                           entry_at=datetime.combine(session, time(9, 15), IST))


def test_the_live_time_limit_is_the_one_source_of_the_stock_horizon():
    from ideas.ideas.lifecycle import time_limit_sessions
    assert FLASH == 10 and SHORT_TERM == 63      # ideas.yaml today; the test below reads them, never a copy
    assert time_limit_sessions("FLASH", PARAMS) == FLASH
    assert time_limit_sessions("SHORT_TERM", PARAMS) == SHORT_TERM
    assert time_limit_sessions("INTRADAY", PARAMS) == 1
    backtest_equity = (engine.load_config().get("engine") or {}).get("equity") or {}
    assert "horizon_sessions" not in backtest_equity and "short_intraday_only" not in backtest_equity


def test_a_flash_idea_that_hits_its_target_on_day_six_is_labelled_t1(monkeypatch):
    sessions = _sessions(12)
    ctx = _equity_ctx(sessions, hit_session=5, ideas=[_idea(sessions[0], "FLASH")], monkeypatch=monkeypatch)
    [trade] = engine.equity_trades(ctx, "TEST", lambda s: None, [], {})
    # old code: a 2-session window, outcome NEITHER (time exit at the close of day 2)
    assert trade["outcome"] == "T1_BEFORE_STOP"
    assert trade["horizon_sessions"] == FLASH
    assert trade["horizon_end"] == sessions[FLASH - 1].isoformat() and trade["horizon_complete"] is True


def test_a_flash_idea_without_a_touch_ends_at_its_tenth_session(monkeypatch):
    sessions = _sessions(12)
    ctx = _equity_ctx(sessions, hit_session=11, ideas=[_idea(sessions[0], "FLASH")], monkeypatch=monkeypatch)
    [trade] = engine.equity_trades(ctx, "TEST", lambda s: None, [], {})
    assert trade["outcome"] == "NEITHER"           # the day-12 move is after the live time limit
    assert trade["horizon_end"] == sessions[FLASH - 1].isoformat()


def test_a_short_term_idea_is_labelled_over_63_sessions(monkeypatch):
    sessions = _sessions(70)
    ctx = _equity_ctx(sessions, hit_session=40, ideas=[_idea(sessions[0], "SHORT_TERM")], monkeypatch=monkeypatch)
    [trade] = engine.equity_trades(ctx, "TEST", lambda s: None, [], {})
    assert trade["outcome"] == "T1_BEFORE_STOP"
    assert trade["horizon_sessions"] == SHORT_TERM
    assert trade["horizon_end"] == sessions[SHORT_TERM - 1].isoformat()


def test_an_intraday_cash_short_keeps_its_one_session(monkeypatch):
    sessions = _sessions(5)
    ctx = _equity_ctx(sessions, hit_session=1, ideas=[_idea(sessions[0], "INTRADAY", side="SELL")],
                      monkeypatch=monkeypatch)
    [trade] = engine.equity_trades(ctx, "TEST", lambda s: None, [], {})
    assert trade["horizon_sessions"] == 1 and trade["horizon_end"] == sessions[0].isoformat()


def test_option_layers_keep_the_validation_horizon():
    assert OPTION_HORIZON == 2
    window = _sessions(OPTION_HORIZON)
    fields = engine._horizon_fields(window, OPTION_HORIZON)
    assert fields["horizon_sessions"] == OPTION_HORIZON and fields["horizon_complete"] is True


# ── the gap rule ──────────────────────────────────────────────────────────────────────────────────────────────

def _trade(layer: str, session: str, horizon: int, family: str = "BREAKOUT") -> dict:
    return {"layer": layer, "interval": "15minute" if layer == "EQUITY" else "5minute", "symbol": "TEST",
            "family": family, "side": "BUY", "session": session, "entry_at": f"{session}T09:30:00+05:30",
            "outcome": "NEITHER", "net_rupees": 0.0, "horizon_sessions": horizon, "horizon_complete": True,
            "horizon_end": session}


def test_widen_embargo_moves_holdout_into_the_gap_and_never_touches_development():
    days = [s.isoformat() for s in _sessions(60)]
    base = embargoed_split(days, 0.25, [], 2)
    wide = splits.widen_embargo(base, 10)
    assert wide["development"] == base["development"]
    assert len(wide["embargo"]) == 10 and wide["embargo_sessions"] == 10
    assert wide["embargo"][:2] == base["embargo"] and wide["holdout"] == base["holdout"][8:]
    assert splits.widen_embargo(base, 2) is base           # already long enough: unchanged


def test_horizon_embargo_is_at_least_the_longest_horizon_and_the_configured_gap():
    base = int(VALIDATION["split"].get("embargo_sessions") or VALIDATION["labelling"]["horizon_sessions"])
    assert splits.horizon_embargo([], VALIDATION) == base
    assert splits.horizon_embargo([{"horizon_sessions": 2}, {"horizon_sessions": FLASH}], VALIDATION) == FLASH
    assert splits.horizon_embargo([{"session": "2026-01-05"}], VALIDATION) == base   # older trades without the field


def test_stats_give_the_stock_layer_a_gap_of_its_horizon_and_leave_options_unchanged():
    days = [s.isoformat() for s in _sessions(80)]
    trades = [_trade("EQUITY", d, FLASH) for d in days] + [_trade("MODELLED", d, OPTION_HORIZON) for d in days]
    result = stats.build(trades, {}, calibration=[], holdout_fraction=0.25)
    equity, option = result["layers"]["EQUITY|15minute"], result["layers"]["MODELLED|5minute"]
    assert equity["development"] == option["development"]       # one calendar development for every layer
    assert equity["embargo"]["sessions"] >= FLASH and equity["embargo_sessions"] >= FLASH
    assert option["embargo"]["sessions"] == result["split"]["embargo"]["sessions"]   # options unchanged
    assert option["holdout"] == result["split"]["holdout"]
    first_hold = days.index(equity["holdout"]["from"])
    last_dev = days.index(equity["development"]["to"])
    assert first_hold - last_dev > FLASH      # a 10-session window from the last development day ends before it


def test_certification_holdout_of_a_stock_cell_starts_after_its_horizon():
    days = [s.isoformat() for s in _sessions(80)]
    rows = [{**_trade("EQUITY", d, FLASH), "market_regime": "TREND_UP|NORMAL_VOL", "regime_key": "X"} for d in days]
    seen: dict = {}

    def spent(key, sessions):
        seen["sessions"] = list(sessions)
        return set()

    validation = {**VALIDATION, "split": {**VALIDATION["split"], "calibration_sessions": []}}
    library = {"families": {"BREAKOUT": {"status": "PUBLISHED_PRIOR", "class": "C"}},
               "classes": {"C": {"status": "PUBLISHED_PRIOR", "eligible_regimes": ["TREND_UP|NORMAL_VOL"]}}}
    import backtest.core.certify as cert
    original = cert.candidate_cells
    try:
        cert.candidate_cells = lambda trades, gate, lib: {("BREAKOUT", "BUY", "TREND_UP|NORMAL_VOL", "EQUITY|15minute"): rows}
        certify(rows, {"min_trades": 1}, {}, validation, library, "v", lambda key: None, spent=spent)
    finally:
        cert.candidate_cells = original
    base = embargoed_split(days, float(validation["split"]["holdout_fraction"]), [], None)
    first = days.index(seen["sessions"][0])
    assert first - days.index(base["development"][-1]) > FLASH
