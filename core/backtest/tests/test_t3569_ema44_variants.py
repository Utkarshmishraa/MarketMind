"""T-3569: the 44 EMA pullback family's pre-registered research variants (backtest.tools.ema44_variants) as research library rows.

Fails on the old code: the module, its pre-registration and the registry rows did not exist. Mocked 5-minute bars on a real session of
the session owner and stub signals; no Kite, no data root, no clock read.
"""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

import shared.session
from backtest import research_rules as rr
from backtest.tools import ema44_variants as ev
from ideas.ideas.series import Bar
from shared.session import IST

DAY = date(2024, 3, 5)


def _rows() -> list[dict]:
    return [r for r in rr.load_registry()["rules"] if r["ticket"] == "T-3569"]


def test_every_registered_variant_is_one_row_with_its_own_detector_and_tries():
    rows = {r["name"]: r for r in _rows()}
    assert sorted(rows) == sorted(ev.VARIANTS), "the pre-registration and the registry are one list"
    for name, row in rows.items():
        assert row["status"] == "NOT CERTIFIED" and row["costs"] == "futures" and list(row["universe"]) == ["FNO_STOCKS"]
        rr.check_row(row)
        tries = rr.declared_tries(row)
        assert ("ce", rr.PRIMARY) in tries and ("pe", rr.PRIMARY) in tries
        assert len(tries) == 2 * (1 + len(ev.VARIANTS[name]["neighbours"])), "every neighbour of both lines is a declared try"


def test_live_family_rule_is_not_a_variant_knob():
    """The variants vary only the registered knobs; the live rule (signal_engine.yaml) is hashed into the version, never edited."""
    for spec in ev.VARIANTS.values():
        assert set(spec["knobs"]) == set(ev.KNOBS)
        assert all(n["knob"] in ev.KNOBS for n in spec["neighbours"])
    assert len(ev.version_of({})) == 12


def _bars(prices: list[tuple[float, float, float, float]]) -> list[Bar]:
    opened = shared.session.fetch_start(DAY).astimezone(IST)
    return [Bar(opened + timedelta(minutes=5 * i), o, h, low, c, 1000.0) for i, (o, h, low, c) in enumerate(prices)]


def _sig(bars: list[Bar], at: int, side: str, invalidation: float):
    return SimpleNamespace(confirmed_at=bars[at].ts, invalidation=invalidation, side=side)


KNOBS = {"skip_open_minutes": None, "target_r": 1.0, "time_stop_minutes": None}


def test_long_hits_the_one_r_target_from_the_next_bar_open():
    bars = _bars([(100, 101, 99, 100), (100, 100.5, 99.5, 100.2), (100.2, 102.5, 100, 102), (102, 102, 101, 101)])
    done, entry = ev.trade(_sig(bars, 1, "CE", 98.0), 1, KNOBS, bars, True, 5)
    assert entry == 100.0 and done["reason"] == "TARGET" and done["price"] == pytest.approx(102.0)


def test_short_stops_at_the_invalidation():
    bars = _bars([(100, 101, 99, 100), (100, 100.5, 99.5, 100), (100, 103, 99, 102)])
    done, entry = ev.trade(_sig(bars, 1, "PE", 102.0), -1, KNOBS, bars, True, 5)
    assert entry == 100.0 and done["reason"] == "STOP" and done["price"] == pytest.approx(102.0)


def test_entry_through_the_invalidation_is_skipped():
    bars = _bars([(100, 101, 99, 100), (97, 98, 96, 97)])
    assert ev.trade(_sig(bars, 1, "CE", 98.0), 1, KNOBS, bars, True, 5) == (None, None)


def test_time_stop_exits_at_the_last_bar_inside_the_window_and_horizon_otherwise():
    flat = [(100, 100.3, 99.7, 100)] * 30
    bars = _bars(flat)
    done, _ = ev.trade(_sig(bars, 1, "CE", 98.0), 1, {**KNOBS, "time_stop_minutes": 60}, bars, True, 5)
    assert done["reason"] == "TIME_STOP" and done["exit_at"] == bars[1].ts + timedelta(minutes=55)
    done, _ = ev.trade(_sig(bars, 1, "CE", 98.0), 1, KNOBS, bars, True, 5)
    assert done["reason"] == "HORIZON" and done["exit_at"] == bars[-1].ts
    done, _ = ev.trade(_sig(bars, 1, "CE", 98.0), 1, KNOBS, bars, False, 5)
    assert done["reason"] == "OPEN", "a day that has not reached its plan exit leaves the trade open, never a win or a loss"


def test_no_target_runs_to_the_plan_exit():
    bars = _bars([(100, 101, 99, 100), (100, 100.5, 99.5, 100), (100, 105, 100, 105), (105, 106, 104, 106)])
    done, _ = ev.trade(_sig(bars, 1, "CE", 98.0), 1, {**KNOBS, "target_r": None}, bars, True, 5)
    assert done["reason"] == "HORIZON" and done["price"] == 106


def test_run_applies_the_open_filter_and_one_trade_at_a_time(monkeypatch):
    bars = _bars([(100, 100.3, 99.7, 100)] * 40)
    sigs = [_sig(bars, 2, "CE", 98.0), _sig(bars, 12, "CE", 98.0), _sig(bars, 20, "PE", 102.0)]
    monkeypatch.setattr(ev, "_signals", lambda symbol, intraday: {DAY: sigs})
    monkeypatch.setattr(ev, "_day_bars", lambda intraday, day, minutes: (bars, True))
    monkeypatch.setitem(ev.VARIANTS, "TEST_V", {"title": "t", "knobs": {**KNOBS, "skip_open_minutes": 45, "target_r": None},
                                                "neighbours": [{"knob": "skip_open_minutes", "value": 5}]})
    inp = rr.RuleInput("X", [], {DAY: bars}, 5, None, "all", {}, None)
    got = ev.run(inp, "TEST_V")
    primary = [e for e in got if e["reading"] == rr.PRIMARY]
    # the 10-minute signal is inside the first 45 minutes; the 60-minute one holds to the plan exit, so the later PE signal is busy
    assert [(e["line"], e["outcome"]) for e in primary] == [("ce", "HORIZON")]
    near = [e for e in got if e["reading"] == "skip_open_minutes=5"]
    assert [(e["line"], e["outcome"]) for e in near] == [("ce", "HORIZON")], "the first signal holds the symbol until the plan exit"
    assert all(e["gross_pct"] == pytest.approx(0.0) for e in got)
