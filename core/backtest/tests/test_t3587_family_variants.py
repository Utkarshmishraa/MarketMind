"""T-3569 / T-3587: the one family-variant tool (backtest.tools.family_variants): every pre-registered variant of a live idea family (the 44
EMA pullback, the equity breakout and pullback) as a research library row, the family a field of the variant.

Fails on the old code: backtest.tools.family_variants, the T-3587 pre-registration and rows, the equity signal source
(backtest.core.engine.equity_signals), the card-target knob, the multi-session hold and the line subsets did not exist (T-3569's tool was
44 EMA only). Mocked bars on real sessions of the session owner and stub signals; no Kite, no data root, no clock read.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import pytest

import shared.session
from backtest import research_rules as rr
from backtest.tools import family_variants as fv
from shared.contracts.bar import Bar
from shared.session import IST

DAY = date(2024, 3, 5)
KNOBS = {"skip_open_minutes": None, "target_r": 1.0, "target_scale": None, "time_stop_minutes": None}


def _rows(ticket: str) -> list[dict]:
    return [r for r in rr.load_registry()["rules"] if r["ticket"] == ticket and not r.get("unavailable")]


def test_every_registered_variant_is_one_row_with_its_own_detector_and_tries():
    rows = {r["name"]: r for t in ("T-3569", "T-3587", "T-3389") for r in _rows(t)}
    assert sorted(rows) == sorted(fv.VARIANTS), "the pre-registrations and the registry are one list"
    for name, row in rows.items():
        spec = fv.VARIANTS[name]
        assert row["status"] == "NOT CERTIFIED" and list(row["universe"]) == ["FNO_STOCKS"]
        assert row["detector"] == f"backtest.tools.family_variants:{name.lower()}"
        rr.check_row(row)
        tries = rr.declared_tries(row)
        lines = fv.lines_of(name)
        assert {(line, rr.PRIMARY) for line in lines} <= set(tries)
        assert len(tries) == len(lines) * (1 + len(spec["neighbours"])) and len(spec["neighbours"]) == 2, "two neighbours, every one a try"


def test_cash_rows_are_the_long_only_delivery_baseline_of_the_future_rows():
    rows = {r["name"]: r for r in _rows("T-3587")}
    for family in ("BREAKOUT", "PULLBACK"):
        fut, cash = rows[f"{family}_FUT"], rows[f"{family}_CASH"]
        assert fut["costs"] == "futures" and cash["costs"] == "delivery" and cash["sides"] == "long"
        assert fv.lines_of(f"{family}_CASH") == ("buy",) and fv.lines_of(f"{family}_FUT") == ("buy", "sell")
        assert fv.VARIANTS[f"{family}_FUT"]["knobs"] == fv.VARIANTS[f"{family}_CASH"]["knobs"], "only the instrument differs"
        assert fv.VARIANTS[f"{family}_FUT"]["family"] == family


def test_option_contract_choice_rows_are_listed_unavailable():
    rows = [r for r in rr.load_registry()["rules"] if r["ticket"] == "T-3587" and r.get("unavailable")]
    assert sorted(r["name"] for r in rows) == ["EMA44_PB_OPT_ATM", "EMA44_PB_OPT_NEAR_DTE"]
    for row in rows:
        rr.check_row(row)
        assert row["status"] == "NOT CERTIFIED" and len(row["params"]["neighbours"]) == 2


def test_live_family_rule_is_not_a_variant_knob():
    """The variants vary only the registered knobs; each family's live rule is hashed into the version, never edited."""
    for name, spec in fv.VARIANTS.items():
        assert set(spec["knobs"]) <= set(fv.KNOBS) and spec["family"] in fv.SOURCES
        assert all(n["knob"] in fv.KNOBS for n in spec["neighbours"])
        assert len(fv.version_of({"name": name})) == 12
    assert fv.version_of({"name": "BREAKOUT_FUT"}) != fv.version_of({"name": "EMA44_PB_FUT_BASE"})


def _bars(prices: list[tuple[float, float, float, float]], day: date = DAY, minutes: int = 5) -> list[Bar]:
    opened = shared.session.fetch_start(day).astimezone(IST)
    return [Bar(opened + timedelta(minutes=minutes * i), o, h, low, c, 1000.0) for i, (o, h, low, c) in enumerate(prices)]


def _sig(bars: list[Bar], at: int, side: int, stop: float, target: float | None = None, sessions: int = 1, line: str | None = None):
    return fv.Signal(line or ("ce" if side > 0 else "pe"), side, bars[at].ts, stop, target, sessions)


def test_long_hits_the_one_r_target_from_the_next_bar_open():
    bars = _bars([(100, 101, 99, 100), (100, 100.5, 99.5, 100.2), (100.2, 102.5, 100, 102), (102, 102, 101, 101)])
    done, entry, target = fv.trade(_sig(bars, 1, 1, 98.0), KNOBS, bars, True, 5)
    assert entry == 100.0 and target == 102.0 and done["reason"] == "TARGET" and done["price"] == pytest.approx(102.0)


def test_short_stops_at_the_invalidation():
    bars = _bars([(100, 101, 99, 100), (100, 100.5, 99.5, 100), (100, 103, 99, 102)])
    done, entry, _ = fv.trade(_sig(bars, 1, -1, 102.0), KNOBS, bars, True, 5)
    assert entry == 100.0 and done["reason"] == "STOP" and done["price"] == pytest.approx(102.0)


def test_entry_through_the_stop_is_skipped():
    bars = _bars([(100, 101, 99, 100), (97, 98, 96, 97)])
    assert fv.trade(_sig(bars, 1, 1, 98.0), KNOBS, bars, True, 5) == (None, None, None)


def test_card_target_scaled_from_the_entry():
    bars = _bars([(100, 100, 100, 100), (100, 101, 99.5, 100.5), (100.5, 103.2, 100, 103)])
    sig = _sig(bars, 1, 1, 98.0, target=104.0)
    done, _, target = fv.trade(sig, {**KNOBS, "target_r": None, "target_scale": 0.75}, bars, True, 5)
    assert target == pytest.approx(103.0) and done["reason"] == "TARGET", "0.75 of the card target's distance from the entry"
    done, _, target = fv.trade(sig, {**KNOBS, "target_r": None, "target_scale": 1.0}, bars, True, 5)
    assert target == pytest.approx(104.0) and done["reason"] == "HORIZON"


def test_time_stop_exits_at_the_last_bar_inside_the_window_and_horizon_otherwise():
    bars = _bars([(100, 100.3, 99.7, 100)] * 30)
    done, _, _ = fv.trade(_sig(bars, 1, 1, 98.0), {**KNOBS, "time_stop_minutes": 60}, bars, True, 5)
    assert done["reason"] == "TIME_STOP" and done["exit_at"] == bars[1].ts + timedelta(minutes=55)
    done, _, _ = fv.trade(_sig(bars, 1, 1, 98.0), KNOBS, bars, True, 5)
    assert done["reason"] == "HORIZON" and done["exit_at"] == bars[-1].ts
    done, _, _ = fv.trade(_sig(bars, 1, 1, 98.0), KNOBS, bars, False, 5)
    assert done["reason"] == "OPEN", "a day that has not reached its plan exit leaves the trade open, never a win or a loss"


def test_multi_session_hold_reads_its_sessions_and_stays_open_until_they_exist():
    days = [DAY, date(2024, 3, 6), date(2024, 3, 7)]
    intraday = {d: _bars([(100, 100.4, 99.6, 100)] * 4, d, 15) for d in days}
    window, complete = fv._window(intraday, DAY, 3, 15)
    assert complete and len(window) == 12 and window[-1].session == days[-1]
    sig = _sig(intraday[DAY], 0, 1, 98.0, target=110.0, sessions=3, line="buy")
    done, _, _ = fv.trade(sig, {**KNOBS, "target_r": None, "target_scale": 1.0}, window, complete, 15)
    assert done["reason"] == "HORIZON" and done["exit_at"] == window[-1].ts, "a FLASH buy ends at its last session's close"
    window, complete = fv._window(intraday, days[1], 3, 15)
    assert not complete
    done, _, _ = fv.trade(replace(sig, at=window[0].ts), {**KNOBS, "target_r": None, "target_scale": 1.0}, window, complete, 15)
    assert done["reason"] == "OPEN"


def test_same_day_window_is_complete_once_a_later_session_is_stored():
    """Regression (T-3569 rows): with the plan exit at the session close no stored bar runs past it, so the day read as never complete and
    its trade stayed OPEN, holding the symbol busy for every later signal of the span (a smoke run on real bars: 2 events in 2.6 years)."""
    later = date(2024, 3, 6)
    intraday = {DAY: _bars([(100, 100.4, 99.6, 100)] * 4), later: _bars([(100, 100.4, 99.6, 100)] * 4, later)}
    assert fv._window(intraday, DAY, 1, 5) == (intraday[DAY], True)
    assert fv._window(intraday, later, 1, 5) == (intraday[later], False), "the newest stored day waits for its plan exit or a later day"


def test_run_applies_the_open_filter_and_one_trade_at_a_time(monkeypatch):
    bars = _bars([(100, 100.3, 99.7, 100)] * 40)
    sigs = [_sig(bars, 2, 1, 98.0), _sig(bars, 12, 1, 98.0), _sig(bars, 20, -1, 102.0)]
    monkeypatch.setattr(fv, "_signals", lambda family, symbol, intraday, daily: ({DAY: sigs}, {DAY: bars}, 5))
    monkeypatch.setattr(fv, "_window", lambda intraday, day, sessions, minutes: (bars, True))
    monkeypatch.setitem(fv.VARIANTS, "TEST_V", {"title": "t", "family": "INTRADAY_44EMA_PULLBACK",
                                                "knobs": {**KNOBS, "skip_open_minutes": 45, "target_r": None},
                                                "neighbours": [{"knob": "skip_open_minutes", "value": 5}]})
    inp = rr.RuleInput("X", [], {DAY: bars}, 5, None, "all", {}, None)
    got = fv.run(inp, "TEST_V")
    primary = [e for e in got if e["reading"] == rr.PRIMARY]
    # the 10-minute signal is inside the first 45 minutes; the 60-minute one holds to the plan exit, so the later PE signal is busy
    assert [(e["line"], e["outcome"]) for e in primary] == [("ce", "HORIZON")]
    near = [e for e in got if e["reading"] == "skip_open_minutes=5"]
    assert [(e["line"], e["outcome"]) for e in near] == [("ce", "HORIZON")], "the first signal holds the symbol until the plan exit"
    assert all(e["gross_pct"] == pytest.approx(0.0) for e in got)


def test_run_scores_only_the_registered_lines(monkeypatch):
    bars = _bars([(100, 100.3, 99.7, 100)] * 40)
    sigs = [_sig(bars, 2, -1, 102.0, line="sell"), _sig(bars, 12, 1, 98.0, target=101.0, line="buy")]
    monkeypatch.setattr(fv, "_signals", lambda family, symbol, intraday, daily: ({DAY: sigs}, {DAY: bars}, 5))
    monkeypatch.setattr(fv, "_window", lambda intraday, day, sessions, minutes: (bars, True))
    inp = rr.RuleInput("X", [], {DAY: bars}, 5, None, "primary", {}, None)
    assert {e["line"] for e in fv.run(inp, "BREAKOUT_CASH")} == {"buy"}, "cash delivery is long only"
    assert [e["line"] for e in fv.run(inp, "BREAKOUT_FUT")] == ["sell"], "the short holds the symbol, so the later buy is busy"


def test_equity_source_keeps_the_family_and_its_own_hold(monkeypatch):
    from backtest.core import engine
    seen = {}

    def fake(symbol, daily, bars, minutes):
        seen["minutes"] = minutes
        return [{"family": "BREAKOUT", "side": 1, "session": DAY, "entry_at": bars[1].ts, "stop": 98.0, "target": 104.0, "sessions": 10},
                {"family": "PULLBACK", "side": -1, "session": DAY, "entry_at": bars[2].ts, "stop": 102.0, "target": 97.0, "sessions": 1}]
    monkeypatch.setattr(engine, "equity_signals", fake)
    intraday = {DAY: _bars([(100, 100.3, 99.7, 100)] * 9)}
    signals, walk, minutes = fv.SOURCES["BREAKOUT"][0]("X", intraday, [])
    assert minutes == seen["minutes"] == 15 and len(walk[DAY]) == 3, "the EQUITY layer's 15-minute bars"
    assert signals == {DAY: [fv.Signal("buy", 1, walk[DAY][1].ts, 98.0, 104.0, 10)]}
