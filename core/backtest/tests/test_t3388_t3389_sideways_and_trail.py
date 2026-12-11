"""T-3388 / T-3389 (and T-3346): one market-type classifier for the research library, a sideways-day filter and late-entry cut-off on the
intraday crossover My strategies, and trail variants of the 44 EMA pullback on the family_variants tool.

Fails on the old code: research_rules.market_of read the cup-and-handle study's 50-session-average rule (up / down / sideways), not the
backtest regime label; regime_report.RegimeAt, backtest.tools.sideways_day_filter, my_strategy_rules.live_signals, family_variants
trail_walk / trail knobs and the T-3388 / T-3389 pre-registrations and rows did not exist. Synthetic bars on real sessions of the session
owner; stub signals; no Kite, no data root, no clock read.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

import shared.session
from backtest import research_rules as rr
from backtest.tools import family_variants as fv
from backtest.tools import my_strategy_rules as msr
from backtest.tools import sideways_day_filter as sdf
from shared.contracts.bar import Bar
from shared.session import IST

DAY = date(2024, 3, 5)


def _daily(closes: list[float], start: date = date(2023, 1, 2)) -> list:
    from types import SimpleNamespace
    out, day = [], start
    for c in closes:
        while day.weekday() >= 5:
            day += timedelta(days=1)
        out.append(SimpleNamespace(session=day, open=c, high=c * 1.004, low=c * 0.996, close=c, volume=1.0))
        day += timedelta(days=1)
    return out


# ------------------------------------------------------------------------------------------------- one market-type classifier (T-3346)

def test_market_of_is_the_backtest_regime_label_as_of_the_previous_close():
    from backtest.selection import load_config
    from shared.contracts.daily_trend import before, trend
    bars = _daily([100 * 1.004 ** i for i in range(160)] + [100 * 1.004 ** 160 * 0.996 ** i for i in range(160)])
    got = rr.market_of(bars)
    config = load_config()
    for b in bars[::7]:
        want = trend(before(bars, b.session), config)["trend"]
        assert got[b.session.isoformat()] == ("unknown" if want == "UNAVAILABLE" else want)
    assert set(got.values()) <= {"TREND_UP", "RANGE", "TREND_DOWN", "unknown"}
    assert got[bars[150].session.isoformat()] == "TREND_UP" and got[bars[-1].session.isoformat()] == "TREND_DOWN"
    assert got[bars[0].session.isoformat()] == "unknown", "no label before the warm-up"
    assert "cup_handle" not in Path(rr.__file__).read_text(encoding="utf-8"), "the study's own average rule is not a second library classifier"


# ------------------------------------------------------------------------------------------------- the lane's classifier, asked lazily

def _nifty_5m(days: list[date], seed: float = 0.0) -> list[Bar]:
    out, price = [], 22000.0
    for d in days:
        opened = shared.session.fetch_start(d).astimezone(IST)
        for i in range(75):
            price *= 1 + 0.0008 * math.sin(i / 5 + seed + d.toordinal())
            out.append(Bar(opened + timedelta(minutes=5 * i), price, price * 1.0006, price * 0.9994, price, 1000.0))
    return out


def test_regime_at_is_the_live_regime_at_on_one_preparation():
    from backtest.core.regime_report import RegimeAt
    from ideas.ideas.regime_window import regime_at
    days = [date(2024, 3, 1), date(2024, 3, 4), DAY, date(2024, 3, 6)]
    bars = _nifty_5m(days)
    ask = RegimeAt(bars)
    for at in (bars[-1].ts, bars[-40].ts + timedelta(minutes=5), bars[100].ts):
        assert ask(at, 260) == regime_at(bars, at, 260)[0]
        assert ask(at, 200) == regime_at(bars, at, 200)[0]
    assert ask(bars[10].ts, 260) == "unknown", "fewer than 260 closed bars"
    assert len(ask.memo) == 7


# ------------------------------------------------------------------------------------------------- T-3388 sideways-day filter

def test_the_rows_are_the_pre_registration_and_declare_ten_tries_each():
    rows = [r for r in rr.load_registry()["rules"] if r["ticket"] == "T-3388"]
    assert sorted(r["name"] for r in rows) == sorted(sdf.ROWS)
    for row in rows:
        rr.check_row(row)
        assert row["status"] == "NOT CERTIFIED" and row["params"]["nifty_bars"] is True
        assert len(rr.declared_tries(row)) == 10
    assert sdf.BARS == 260 and sdf.CUTOFF == 315


def test_kept_skips_range_and_unknown_and_entries_from_the_cutoff():
    opened = shared.session.fetch_start(DAY)
    early, late = opened + timedelta(minutes=60), opened + timedelta(minutes=315)
    trend, side = (lambda at, n: "TREND_UP"), (lambda at, n: "RANGE")
    assert sdf.kept(trend, early, DAY, 260, 315) and sdf.kept(side, early, DAY, None, 315)
    assert not sdf.kept(side, early, DAY, 260, None)
    assert not sdf.kept(lambda at, n: "unknown", early, DAY, 260, None), "an unknown regime fails closed"
    assert not sdf.kept(None, early, DAY, 260, None)
    assert not sdf.kept(trend, late, DAY, None, 315) and sdf.kept(trend, late, DAY, None, 345)
    assert sdf.kept(trend, late - timedelta(minutes=5), DAY, None, 315)


def test_research_rule_scores_each_signal_once_per_line_and_reading_it_passes(monkeypatch):
    opened = shared.session.fetch_start(DAY).astimezone(IST)
    ats = [opened + timedelta(minutes=60), opened + timedelta(minutes=330)]   # 10:15 and 14:45
    ev = rr.event(msr.LINE, rr.PRIMARY, 1, DAY, DAY, 100.0, 99.0, None, 0.5, "TARGET", 100.0, 100.5)
    monkeypatch.setattr(msr, "strategy_of", lambda key: (object(), type("S", (), {"config": {"hold": {"horizon": "same_day"}}})()))
    monkeypatch.setattr(msr, "_route_params", lambda: {})
    monkeypatch.setattr(msr, "exit_series", lambda *a: [])
    monkeypatch.setattr(msr, "live_signals", lambda inp, s, st, ex: iter([(DAY, at, {}, dict(ev)) for at in ats]))
    monkeypatch.setattr(sdf, "regime_of", lambda nifty: (lambda at, n: "RANGE" if at == ats[0] else "TREND_UP"))
    inp = rr.RuleInput("AAA", [], {DAY: []}, 5, params={"my_strategy": "x", "nifty_bars": True})
    got = sdf.research_rule(inp)
    count = {}
    for e in got:
        count[(e["line"], e["reading"])] = count.get((e["line"], e["reading"]), 0) + 1
    assert count[("all", rr.PRIMARY)] == 2
    assert count[("skip_range", rr.PRIMARY)] == 1, "the sideways signal is skipped"
    assert ("cutoff", rr.PRIMARY) in count and count[("cutoff", rr.PRIMARY)] == 1 and count[("cutoff", "cutoff_minutes=345")] == 2
    assert ("skip_range_cutoff", rr.PRIMARY) not in count, "10:15 is sideways, 14:45 is past 14:30"
    assert count[("skip_range_cutoff", "cutoff_minutes=345")] == 1
    assert {k for k in count} <= set(sdf.READINGS) and all(e["outcome"] == "TARGET" for e in got)
    primary_only = sdf.research_rule(rr.RuleInput("AAA", [], {DAY: []}, 5, readings="primary", params=inp.params))
    assert {e["reading"] for e in primary_only} == {rr.PRIMARY}


# ------------------------------------------------------------------------------------------------- T-3389 trail variants

TRAIL = {k: None for k in fv.KNOBS}


def _bars(prices, day: date = DAY) -> list[Bar]:
    opened = shared.session.fetch_start(day).astimezone(IST)
    return [Bar(opened + timedelta(minutes=5 * i), o, h, low, c, 1000.0) for i, (o, h, low, c) in enumerate(prices)]


def test_the_trail_rows_are_registered_variants_with_no_target():
    rows = {r["name"]: r for r in rr.load_registry()["rules"] if r["ticket"] == "T-3389"}
    assert sorted(rows) == sorted(n for n, v in fv.VARIANTS.items() if v["prereg"] == "t3389_ema44_trail_preregistration.json")
    assert len(rows) == 5
    for name, row in rows.items():
        rr.check_row(row)
        assert fv.VARIANTS[name]["knobs"]["target_r"] is None and fv.VARIANTS[name]["knobs"]["trail"] in ("r", "atr")
        assert len(rr.declared_tries(row)) == 6
    with pytest.raises(ValueError, match="nifty_bars"):
        fv.check_row({**rows["EMA44_PB_FUT_TRAIL_CHOP"], "params": {}})


def test_r_trail_moves_at_the_bar_close_and_stops_on_the_next_bar():
    knobs = {**TRAIL, "trail": "r", "trail_step_r": 0.5, "trail_lock_r": 0.75, "trail_max": 3}
    walk = _bars([(100, 101, 99.4, 100.8), (100.8, 100.9, 99.4, 99.6)])
    got = fv.trail_walk(100.0, 1, 98.0, None, walk, knobs, 2.0, None, None, 5)
    assert got == {"price": 99.5, "reason": "TRAIL_STOP", "exit_at": walk[1].ts}, "new stop 101 - 0.75 x 2 = 99.5, in force from bar 2"
    wide = fv.trail_walk(100.0, 1, 98.0, None, walk, {**knobs, "trail_lock_r": 1.5}, 2.0, None, None, 5)
    assert wide is None, "a 1.5 R lock leaves the stop at 98, the bars run out"


def test_r_trail_caps_its_moves_and_the_short_side_mirrors():
    knobs = {**TRAIL, "trail": "r", "trail_step_r": 0.5, "trail_lock_r": 0.75, "trail_max": 1}
    walk = _bars([(100, 100.1, 98.9, 99), (99, 99.2, 97.0, 97.2), (97.2, 100.5, 97.1, 100.3)])
    got = fv.trail_walk(100.0, -1, 102.0, None, walk, knobs, 2.0, None, None, 5)
    assert got["reason"] == "TRAIL_STOP" and got["price"] == pytest.approx(100.4) and got["exit_at"] == walk[2].ts, \
        "one move only (98.9 + 0.75 x 2 = 100.4); the 97 low does not move it again"
    free = fv.trail_walk(100.0, -1, 102.0, None, walk, {**knobs, "trail_max": 3}, 2.0, None, None, 5)
    assert free["price"] == pytest.approx(98.5), "uncapped: the 97 low moves it to 98.5"


def test_atr_trail_widens_on_a_sideways_signal():
    knobs = {**TRAIL, "trail": "atr", "trail_atr": 2.0, "trail_atr_range": 3.0, "regime_bars": 260}
    walk = _bars([(100, 103, 99.9, 102.5), (102.5, 102.6, 100.5, 100.6)])
    trend = fv.trail_walk(100.0, 1, 97.0, None, walk, knobs, 3.0, 1.0, "TREND_UP", 5)
    assert trend == {"price": 101.0, "reason": "TRAIL_STOP", "exit_at": walk[1].ts}
    assert fv.trail_walk(100.0, 1, 97.0, None, walk, knobs, 3.0, 1.0, "RANGE", 5) is None, "3 ATR: stop 100, the low 100.5 holds"
    assert fv.trail_walk(100.0, 1, 97.0, None, walk, knobs, 3.0, 1.0, "unknown", 5) == trend


def test_late_activation_holds_the_stop_until_the_minutes_pass():
    knobs = {**TRAIL, "trail": "r", "trail_step_r": 0.5, "trail_lock_r": 0.75, "trail_max": 3, "trail_after_minutes": 30}
    walk = _bars([(100, 101, 99.9, 100.9), (100.9, 101, 99.4, 99.5)])
    assert fv.trail_walk(100.0, 1, 98.0, None, walk, knobs, 2.0, None, None, 5) is None
    walk = _bars([(100, 100.2, 99.9, 100)] * 6 + [(100, 101.2, 99.9, 101), (101, 101.1, 99.6, 99.7)])
    got = fv.trail_walk(100.0, 1, 98.0, None, walk, knobs, 2.0, None, None, 5)
    assert got == {"price": pytest.approx(99.7), "reason": "TRAIL_STOP", "exit_at": walk[7].ts}


def test_trade_routes_a_trailed_reading_and_ends_at_the_horizon_when_nothing_hits():
    knobs = {**TRAIL, "trail": "atr", "trail_atr": 2.0}
    bars = _bars([(100, 100.2, 99.8, 100)] * 10)
    sig = fv.Signal("ce", 1, bars[0].ts, 97.0)
    done, entry, target = fv.trade(sig, knobs, bars, True, 5, 1.0, None)
    assert entry == 100.0 and target is None and done["reason"] == "HORIZON" and done["exit_at"] == bars[-1].ts
    done, _, _ = fv.trade(sig, knobs, bars, False, 5, 1.0, None)
    assert done["reason"] == "OPEN"


def test_atr_at_reads_only_bars_closed_by_the_signal():
    bars = _bars([(100, 100 + k % 3, 99, 100) for k in range(30)])
    at = fv._atr_at({DAY: bars}, 5)
    from shared.contracts import indicators as ind
    series = ind.atr([b.high for b in bars], [b.low for b in bars], [b.close for b in bars], 14)
    assert at(bars[20].ts + timedelta(minutes=5)) == series[20]
    assert at(bars[20].ts + timedelta(minutes=4)) == series[19], "the forming bar is not read"
    assert at(bars[0].ts) is None
