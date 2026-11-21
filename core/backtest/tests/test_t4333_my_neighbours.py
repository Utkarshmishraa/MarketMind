"""T-4333 (owner 21 Nov 2026): pre-registered neighbour readings for the seven live My strategy rows that declared none, so the library's grader can reach
SMALL EDGE for them (grader_power: a row with no neighbour readings can never be graded above NO EDGE).

Pins: the seven rows now point at the neighbour detector and the pre-registration, each row's declared tries are its primary and exactly the derived
neighbours (38 in all, equal to the pre-registration's count); the derivation rule is the fixed one (ema pair, one step of the timeframe list, the window,
ADX and RSI minimums), never moves two things at once, skips what a strategy does not use and keeps a window inside the session; the primary reading is the
generic detector's byte for byte; the forward run reads the primary only; a neighbour never touches the live file.
"""
from __future__ import annotations

import json

from backtest import research_rules as rr
from backtest.tests.test_t3244_my_strategy_rules import UP, _with
from backtest.tools import my_strategy_neighbours as nb, my_strategy_rules as msr

PRE = json.loads((rr.STUDIES / nb.PREREG_FILE).read_text(encoding="utf-8"))


def _rows() -> dict:
    return {r["name"]: r for r in rr.load_registry()["rules"]}


def test_the_seven_rows_declare_their_primary_and_exactly_the_derived_neighbours():
    rows = _rows()
    total = 0
    for name, sid in nb.ROWS.items():
        row = rows[name]
        assert row["detector"].startswith("backtest.tools.my_strategy_neighbours:") and row["preregistration"] == nb.PREREG_FILE
        assert row["params"]["my_strategy"] == sid and str(row["registered"]) == "2026-11-08", "the forward record keeps accruing from its registration day"
        rr.check_row(row)
        names = list(nb.neighbours_of(sid))
        assert rr.declared_tries(row) == [("signal", "primary"), *[("signal", n) for n in names]]
        assert list(PRE["rows"][name]["neighbours"]) == names
        total += len(names)
    assert total == 38 and PRE["tries"].startswith("38 ")


def _cfg(**over) -> dict:
    base = {"timeframe_minutes": 45, "ema": {"mode": "on", "fast": 9, "slow": 20}, "extras": {"time_window": {"enabled": False}, "adx": {"enabled": False}, "rsi": {"enabled": False}}}
    base.update(over)
    return base


def test_the_derivation_is_the_fixed_rule_and_moves_one_thing_at_a_time():
    got = nb.derive(_cfg())
    assert set(got) == {"ema_down", "ema_up", "timeframe_short", "timeframe_long"}
    assert got["ema_down"] == (("ema",), {"fast": 8, "slow": 18}) and got["ema_up"] == (("ema",), {"fast": 10, "slow": 22})
    assert got["timeframe_short"] == (("timeframe_minutes",), 30) and got["timeframe_long"] == (("timeframe_minutes",), 60)
    assert "timeframe_long" not in nb.derive(_cfg(timeframe_minutes=60)) and "timeframe_short" not in nb.derive(_cfg(timeframe_minutes=5))
    assert not any(k.startswith("ema") for k in nb.derive(_cfg(ema={"mode": "off", "fast": 9, "slow": 20})))
    opens = nb.derive(_cfg(extras={"time_window": {"enabled": True, "from_minutes_after_open": 0, "to_minutes_after_open": 225}, "adx": {"enabled": True, "min": 25.0}, "rsi": {"enabled": True, "min": 60.0}}))
    assert opens["window_early"][1] == {"to_minutes_after_open": 195} and opens["window_late"][1] == {"to_minutes_after_open": 255}
    assert (opens["adx_looser"][1], opens["adx_tighter"][1]) == (20.0, 30.0) and (opens["rsi_looser"][1], opens["rsi_tighter"][1]) == (55.0, 65.0)
    narrow = nb.derive(_cfg(extras={"time_window": {"enabled": True, "from_minutes_after_open": 314, "to_minutes_after_open": 316}, "adx": {"enabled": False}, "rsi": {"enabled": False}}))
    assert narrow["window_late"][1] == {"from_minutes_after_open": 344, "to_minutes_after_open": 346}, "a late window moves whole, its width kept"
    assert narrow["window_early"][1]["from_minutes_after_open"] < narrow["window_early"][1]["to_minutes_after_open"]


def test_the_primary_reading_is_the_generic_detectors_figure_and_the_forward_run_reads_it_only():
    key = "late-day-index-calls"   # the fixture's own strategy; the module's detector factory is the same for every row
    rule = nb._rule(key)
    inp = _with(UP, key)
    everything = rr.RuleInput(inp.symbol, inp.daily, inp.intraday, inp.bar_minutes, inp.first_signal, "all", inp.params, None)
    generic = msr.research_rule(everything)
    mine = rule(everything)
    assert [e for e in mine if e["reading"] == rr.PRIMARY] == generic and generic
    assert {e["reading"] for e in rule(inp)} <= {rr.PRIMARY}, "the forward run reads the primary only"
    assert rule.tries[0] == ("signal", rr.PRIMARY) and len(rule.tries) == 1 + len(nb.neighbours_of(key))


def test_a_neighbour_never_touches_the_live_file():
    _, live = msr.strategy_of("stock-breakdown-ema-30")
    before = repr(live.config)
    for _name, (path, value) in nb.neighbours_of("stock-breakdown-ema-30").items():
        nb.moved(live, path, value)
    assert repr(live.config) == before
    assert nb.version_of({"params": {"my_strategy": "stock-breakdown-ema-30"}}) == nb.version_of({"params": {"my_strategy": "stock-breakdown-ema-30"}})


def _lines(primary_mean=0.15, primary_t=3.0, first=0.1, second=0.2, neighbours=(0.1, 0.1, -0.05, 0.2)):
    out = {"primary": {"n": 300, "mean": primary_mean, "t": primary_t, "first": first, "second": second, "first_n": 150, "second_n": 150}}
    for i, m in enumerate(neighbours):
        out[f"n{i}"] = {"n": 300, "mean": m, "t": 1.0, "first": m, "second": m, "first_n": 150, "second_n": 150}
    return out


def test_grading_reads_the_primary_and_its_neighbours_by_the_librarys_own_tier_rule():
    assert nb.grade(_lines(), 0.01)["tier"] == "SMALL EDGE" and nb.grade(_lines(), 0.01)["neighbours_positive"] == "3/4"
    assert nb.grade(_lines(neighbours=(0.1, -0.1, -0.05, 0.2)), 0.01)["tier"] == "NO EDGE", "only half the neighbours above zero: not most"
    assert nb.grade(_lines(second=-0.1), 0.01)["tier"] == "NO EDGE", "a negative half"
    assert nb.grade(_lines(primary_t=1.5), 0.01)["tier"] == "NO EDGE"
    assert nb.grade(_lines(), 0.5)["tier"] == "NO EDGE", "the whole-search correction's q is a check"
    assert "not BH q<=0.1" in " ".join(nb.grade(_lines(), None)["reasons"]), "a missing correction is said, never assumed"
