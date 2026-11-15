"""T-3516: the options lane's bearish PE scenarios (S1 / S3) in a NIFTY downtrend as a pre-registered research row, NOT CERTIFIED.

Fails on the old code: backtest.tools.bearish_lane_scenarios, the T-3516 pre-registration and the BEARISH_LANE_PE_SCENARIOS row did not exist,
so the regime the live router vetoes had no research line at all. Synthetic 5-minute bars on a real session of the session owner, a stub
regime; the scenario logic is the live registry's S1 / S3 through evaluate.judge. No Kite, no data root, no clock read.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

import shared.session
from backtest import research_rules as rr
from backtest.tools import bearish_lane_scenarios as bls
from shared.contracts.bar import Bar
from shared.session import IST

DAY = date(2024, 3, 5)


def _bars(day: date, path: list[tuple[float, float, float, float]]) -> list[Bar]:
    opened = shared.session.fetch_start(day).astimezone(IST)
    return [Bar(opened + timedelta(minutes=5 * i), o, h, lo, c, 0.0) for i, (o, h, lo, c) in enumerate(path)]


def _breakdown(after: list[tuple[float, float, float, float]] | None = None) -> list[Bar]:
    """Eight flat candles (a 0.05 % base), a red candle closing 0.23 % under it (S3 direct), then ``after``."""
    flat = [(22000.0, 22005.0, 21995.0, 22000.0)] * 8
    brk = [(22000.0, 22001.0, 21945.0, 21950.0)]
    tail = after if after is not None else [(21950.0 - 10 * k, 21952.0 - 10 * k, 21935.0 - 10 * k, 21940.0 - 10 * k) for k in range(20)]
    return _bars(DAY, flat + brk + tail)


def _inp(bars: list[Bar], vix: dict | None = None, readings: str = "all") -> rr.RuleInput:
    return rr.RuleInput(symbol="NIFTY 50", daily=[], intraday={DAY: bars}, bar_minutes=5, readings=readings, vix=vix, nifty={DAY: bars})


def down(at, bars):
    return "TREND_DOWN"


def sideways(at, bars):
    return "RANGE"


# ------------------------------------------------------------------------------------------------- the row is the pre-registration

def test_the_row_is_the_pre_registration_not_certified_with_24_tries():
    rows = [r for r in rr.load_registry()["rules"] if r["ticket"] == "T-3516"]
    assert [r["name"] for r in rows] == list(bls.ROWS)
    row = rows[0]
    rr.check_row(row)
    assert row["status"] == "NOT CERTIFIED" and row["sides"] == "short" and row["universe"] == ["NIFTY", "BANKNIFTY"]
    assert len(rr.declared_tries(row)) == 24 == len(set(rr.declared_tries(row)))
    assert bls.EXITS == {rr.PRIMARY: 60, "time_exit=30": 30, "time_exit=120": 120}
    assert bls.BARS == 260 and bls.DOWN == "TREND_DOWN"
    assert {s["scenario"] for s in bls.LINES.values()} == {"S1", "S3"}


def test_the_lines_judge_with_the_live_registry_entries():
    live = bls.live_scenarios()
    lines = bls.line_scenarios(live)
    assert lines["S3_DIRECT"].settings["variants"] == ["direct"]
    assert lines["S3_TREND"] is live["S3"] and lines["S1_TREND_DAY"] is live["S1"]
    assert lines["S3_RETEST"].settings["qualification"] == live["S3"].settings["qualification"]
    assert bls.version_of({}) == bls.version_of({}), "a stable version of the live entries and rule code"


def test_the_owner_lifted_the_downtrend_veto_and_switched_the_put_scenarios_on():
    """Owner 16 Nov 2026 ("No such restriction from now on for settings"): the router's downtrend has its rule, the
    baseline maps it to D, and S1 / S3 are on (was: downtrend off, vetoed, both off)."""
    from shared.contracts.ideas_params import load_params
    params = load_params()["option_lane"]
    assert params["qualification"]["by_regime"]["downtrend"] not in ("off", False)
    assert params["scenarios"]["baseline"]["mapping"]["downtrend"] == "D"
    entries = params["scenarios"]["entries"]
    assert entries["S1"]["enabled"] is True and entries["S3"]["enabled"] is True


# ------------------------------------------------------------------------------------------------- the setups

def test_a_breakdown_in_a_downtrend_is_a_setup_and_none_outside_it():
    inp = _inp(_breakdown())
    scen = bls.line_scenarios(bls.live_scenarios())
    got = bls.setups(inp, scen, down)
    day, candles, ei, entry, stop = got["S3_DIRECT"][0]
    assert (day, ei, entry) == (DAY, 8, 21950.0) and stop > entry
    assert got["S3_CONFIRM"][0][2:4] == (9, 21940.0), "the next candle closed under the signal low: entry at its close"
    assert all(not v for v in bls.setups(inp, scen, sideways).values()), "outside a NIFTY downtrend nothing is entered"
    assert all(not v for v in bls.setups(inp, scen, None).values()), "no regime reading: fails closed"


def test_no_confirmation_no_confirm_entry():
    bars = _breakdown([(21950.0, 21980.0, 21948.0, 21975.0)] + [(21975.0, 21980.0, 21970.0, 21975.0)] * 5)
    got = bls.setups(_inp(bars), bls.line_scenarios(bls.live_scenarios()), down)
    assert got["S3_DIRECT"] and not got["S3_CONFIRM"]


def test_the_vix_filter_reads_the_previous_sessions_only():
    days = [DAY - timedelta(days=k) for k in range(90, 0, -1)]
    calm = {d: 15.0 for d in days}
    assert bls.vix_ok(calm, DAY)
    assert not bls.vix_ok({**calm, days[-1]: 20.0}, DAY), "yesterday over the 60-session median"
    assert bls.vix_ok({**calm, DAY: 40.0}, DAY), "the signal day's own close is never read"
    assert not bls.vix_ok({d: 15.0 for d in days[-30:]}, DAY) and not bls.vix_ok(None, DAY)
    scen = bls.line_scenarios(bls.live_scenarios())
    assert bls.setups(_inp(_breakdown(), vix=calm), scen, down)["S3_VIX"]
    assert not bls.setups(_inp(_breakdown(), vix={**calm, days[-1]: 20.0}), scen, down)["S3_VIX"]


def test_the_trend_down_filter():
    assert bls.trend_ok({"adx": 26, "plus_di": 10, "minus_di": 21, "ema_gap": -1})
    assert not bls.trend_ok({"adx": 24, "plus_di": 10, "minus_di": 21, "ema_gap": -1})
    assert not bls.trend_ok({"adx": 26, "plus_di": 15, "minus_di": 21, "ema_gap": -1})
    assert not bls.trend_ok({"adx": 26, "plus_di": 10, "minus_di": 21, "ema_gap": 1})
    assert not bls.trend_ok({"adx": None, "plus_di": 10, "minus_di": 21, "ema_gap": -1})


def test_the_trend_reads_only_closed_candles():
    warm = date(2024, 3, 4)
    path = [(1000.0 - k, 1000.5 - k, 999.0 - k, 999.2 - k) for k in range(150)]
    t = bls.Trend({warm: _bars(warm, path[:75]), DAY: _bars(DAY, path[75:])}, bls.live_scenarios()["S3"].settings)
    first, opened = shared.session.fetch_start(warm), shared.session.fetch_start(DAY)
    assert t.at(first + timedelta(minutes=14))["adx"] is None and "why" in t.at(first)
    assert t.at(first + timedelta(minutes=15 * 20))["adx"] is None, "too few closed candles yet"
    late = t.at(opened + timedelta(minutes=15 * 10))   # the warm session's candles count
    assert late["adx"] is not None and late["minus_di"] > late["plus_di"] and late["ema_gap"] < 0


# ------------------------------------------------------------------------------------------------- the exit walk and the events

def test_walk_stop_time_and_close():
    c = [bls.Candle(shared.session.fetch_start(DAY) + timedelta(minutes=5 * i), 100, 101, 99, 100, 0) for i in range(20)]
    assert bls.walk(c, 0, 100.0, 105.0, 60) == (12, 100, "TIME")
    gap = c[:3] + [bls.Candle(c[3].at, 107, 108, 106, 107, 0)] + c[4:]
    assert bls.walk(gap, 0, 100.0, 105.0, 60) == (3, 107, "STOP"), "a candle that opened beyond the stop exits at its open"
    assert bls.walk(c, 0, 100.0, 100.5, 60) == (1, 100.5, "STOP")
    assert bls.walk(c, 15, 100.0, 105.0, 60) == (19, 100, "CLOSE")


def test_research_rule_events_per_reading_and_the_session_cap(monkeypatch):
    from backtest.tools import sideways_day_filter as sdf
    monkeypatch.setattr(sdf, "regime_of", lambda nifty: down)
    events = bls.research_rule(_inp(_breakdown()))
    lines = {(e["line"], e["reading"]) for e in events}
    assert ("S3_DIRECT", rr.PRIMARY) in lines and ("S3_DIRECT", "time_exit=30") in lines
    assert lines <= set(bls.research_rule.tries)
    assert all(e["side"] == -1 for e in events)
    first = next(e for e in events if e["line"] == "S3_DIRECT" and e["reading"] == rr.PRIMARY)
    assert first["outcome"] == "TIME" and first["gross_pct"] == pytest.approx((21950.0 - 21830.0) / 21950.0 * 100)
    per = {}
    for e in events:
        per[(e["line"], e["reading"])] = per.get((e["line"], e["reading"]), 0) + 1
    assert max(per.values()) <= bls.MAX_PER_SESSION
    assert {e["reading"] for e in bls.research_rule(_inp(_breakdown(), readings="primary"))} == {rr.PRIMARY}
    monkeypatch.setattr(sdf, "regime_of", lambda nifty: sideways)
    assert bls.research_rule(_inp(_breakdown())) == []
