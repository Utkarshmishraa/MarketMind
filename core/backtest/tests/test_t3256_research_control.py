"""T-3256: the no-signal CONTROL in the research rule library (backtest/tools/oscillator_rules.py control_*, the CONTROL_* rows of
backtest/studies/research_rules.yaml, backtest/research_rules.py edge_over_control / tiers / night).

Fixed fixtures and a fixed session, no data root. Fails on the old code: there was no control signal or detector, ``tiers`` took no controls,
and latest.json carried no control mean or edge over control. T-3433 C3: the grade is the line's own net; the edge over the control is a label.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from backtest import research_rules as rr
from backtest.tools import oscillator_rules as orl

REGISTRY = rr.load_registry()["rules"]
ROWS = {r["name"]: r for r in REGISTRY}
CONTROLS = {n: r for n, r in ROWS.items() if n.startswith(rr.CONTROL_PREFIX)}


# ------------------------------------------------------------------------------------------------- fixtures

def _day_bars(closes, start=date(2020, 1, 1), spread=0.5):
    out, d, prev = [], start, closes[0]
    for c in closes:
        while d.weekday() >= 5:
            d += timedelta(days=1)
        out.append(SimpleNamespace(session=d, open=prev, high=max(prev, c) + spread, low=min(prev, c) - spread, close=c, volume=1000.0))
        prev, d = c, d + timedelta(days=1)
    return out


def _wavy(n=400, seed=11, drift=0.0):
    rng = np.random.default_rng(seed)
    return [100 * float(np.exp(x)) for x in np.cumsum(rng.normal(drift, 0.012, n))]


def _block(n, mean, t, se, h1, h2):
    return {"all": {"n": n, "days": n // 4, "mean": mean, "t": t, "se": se},
            "halves": {"first": {"n": n // 2, "mean": h1}, "second": {"n": n // 2, "mean": h2}}}


def _result(name, primary, neighbours=(0.9, 1.1), key="K"):
    readings = {rr.PRIMARY: primary, **{f"hold {i}": {"all": {"n": 500, "mean": m}} for i, m in enumerate(neighbours)}}
    return {"name": name, "control_key": key, "development": {"lines": {"day|long|TREND_UP": readings}}, "forward": {}}


def _control(mean, se, h1, h2, name="CONTROL_EVERY3_STOCKS"):
    return {"name": name, "development": {"lines": {"day|long|TREND_UP": {rr.PRIMARY: _block(9000, mean, round(mean / se, 2), se, h1, h2)}}}}


# ------------------------------------------------------------------------------------------------- grading on the edge over the control

def test_the_grade_is_the_raw_net_and_the_edge_over_the_control_a_label():
    """T-3433 C3 (method audit 13 Nov 2026): the owner trades the money, so a line is graded on its own net after costs; its edge over the
    no-signal control answers "does the trigger add information" and is shown beside the grade, never used for it. Old code: a rule whose raw
    mean equalled the control's was NO EDGE whatever money it made."""
    rule = _result("XO_DRIFT", _block(4000, 1.2, 7.2, 0.166, 1.1, 1.3))
    alone = json.loads(json.dumps(rule))
    rr.tiers([alone], 1)
    assert alone["tiers"]["day|long|TREND_UP"]["tier"] == rr.SMALL_EDGE
    assert "(no control)" in alone["tiers"]["day|long|TREND_UP"]["basis"]
    rr.tiers([rule], 1, {"K": _control(1.2, 0.15, 1.1, 1.3)})
    got = rule["tiers"]["day|long|TREND_UP"]
    assert got["tier"] == alone["tiers"]["day|long|TREND_UP"]["tier"]                         # the control never changes the grade
    assert got["graded_on"] == "raw net" and got["control"] == "CONTROL_EVERY3_STOCKS" and "a label only" in got["basis"]
    assert got["control_mean_net_pct"] == 1.2 and got["edge_over_control_pct"] == 0.0 and got["edge_t"] == 0.0
    assert got["primary"]["mean"] == 1.2 and got["holm_p"] == pytest.approx(rr.one_sided_p(7.2))


def test_the_edge_over_the_control_is_the_welch_difference_shown_beside_the_grade():
    rule = _result("XO_REAL", _block(4000, 1.2, 12.0, 0.1, 1.1, 1.3))
    rr.tiers([rule], 1, {"K": _control(0.2, 0.05, 0.1, 0.3)})
    got = rule["tiers"]["day|long|TREND_UP"]
    assert got["edge_over_control_pct"] == pytest.approx(1.0)
    assert got["edge_t"] == pytest.approx(round(1.0 / np.sqrt(0.1 ** 2 + 0.05 ** 2), 2))      # Welch on the day-clustered errors
    assert got["tier"] == rr.SMALL_EDGE
    weak = _result("XO_WEAK", _block(4000, 1.3, 7.8, 0.166, 1.2, -0.1))                      # second half below zero: no edge, control or not
    rr.tiers([weak], 1, {"K": _control(1.2, 0.15, 1.1, 1.3)})
    w = weak["tiers"]["day|long|TREND_UP"]
    assert w["tier"] == rr.NO_EDGE and "not both halves>0" in w["reasons"] and w["edge_t"] < rr.EDGE_T


def test_a_cell_the_control_never_traded_keeps_the_raw_grade_and_says_so():
    rule = _result("XO_X", _block(4000, 1.2, 12.0, 0.1, 1.1, 1.3))
    control = {"name": "CONTROL_EVERY3_STOCKS", "development": {"lines": {"day|short|RANGE": {rr.PRIMARY: _block(90, 0.1, 1.0, 0.1, 0.1, 0.1)}}}}
    rr.tiers([rule], 1, {"K": control})
    got = rule["tiers"]["day|long|TREND_UP"]
    assert got["graded_on"] == "raw net" and "has no trade in this line" in got["basis"] and got["edge_over_control_pct"] is None


def test_the_clustered_se_is_the_day_clustered_ts_denominator():
    values, days = [1.0, 3.0, 2.0, 6.0, -1.0], ["a", "a", "b", "b", "c"]
    per_day = np.array([2.0, 4.0, -1.0])
    assert rr.clustered_se(values, days) == pytest.approx(per_day.std(ddof=1) / np.sqrt(3), abs=1e-6)
    line = rr._line(values, days)
    assert line["t"] == pytest.approx(round(per_day.mean() / line["se"], 2), abs=0.01)
    assert rr.clustered_se([1.0, 2.0], ["a", "a"]) is None


# ------------------------------------------------------------------------------------------------- the control detector

def test_the_control_enters_both_sides_on_every_nth_candle_through_the_one_trade_path():
    bars = _day_bars(_wavy(60))
    assert orl.signals({"signal": "control", "every": 3}, bars) == [(i, s) for i in range(0, 60, 3) for s in (1, -1)]
    assert orl.signals({"signal": "control"}, bars)[:4] == [(0, 1), (0, -1), (3, 1), (3, -1)]      # default every 3rd candle
    inp = rr.RuleInput("AAA", bars, params=CONTROLS["CONTROL_EVERY3_STOCKS"]["params"], market_type=lambda d: "RANGE")
    events = orl.control_rule_day(inp)
    assert events == orl.trades(inp, orl.DAY, bars, {rr.PRIMARY: orl.HOLDS[rr.PRIMARY]})
    assert {e["reading"] for e in events} == {rr.PRIMARY}
    e = next(x for x in events if x["signal_day"] == bars[6].session.isoformat() and x["side"] == 1)
    assert e["entry_price"] == pytest.approx(bars[7].open) and e["exit_price"] == pytest.approx(bars[16].close)    # in next open, out at the 10th close
    short = next(x for x in events if x["signal_day"] == bars[6].session.isoformat() and x["side"] == -1)
    assert short["gross_pct"] == pytest.approx(-e["gross_pct"]) and short["line"] == "day|short|RANGE"
    fast = orl.control_rule_fast_day(inp)
    f = next(x for x in fast if x["signal_day"] == bars[6].session.isoformat() and x["side"] == 1)
    assert f["exit_price"] == pytest.approx(bars[11].close)                                          # the FAST hold: 5 candles


def test_every_graded_oscillator_row_has_its_control_and_controls_are_never_rules():
    keys = {rr.control_key(r): n for n, r in CONTROLS.items()}
    assert set(CONTROLS) == {"CONTROL_EVERY3_INDEX", "CONTROL_EVERY3_STOCKS", "CONTROL_EVERY3_FAST_INDEX", "CONTROL_EVERY3_FAST_STOCKS",
                             "CONTROL_RETUNE_INDEX", "CONTROL_RETUNE_STOCKS"}   # T-3442: the retune search's own controls
    assert len(keys) == len(CONTROLS)
    for name, row in ROWS.items():
        if row["ticket"] == "T-3249":
            assert rr.control_key(row) in keys, name
            ctrl = CONTROLS[keys[rr.control_key(row)]]
            assert {line for line, _ in rr.declared_tries(ctrl)} == {line for line, _ in rr.declared_tries(row)}   # the same cells
    for name, row in CONTROLS.items():
        rr.check_row(row)
        assert rr.is_control(row) and row["status"] == "NOT CERTIFIED" and row["params"] == {"signal": "control", "every": 3}
        assert {reading for _, reading in rr.declared_tries(row)} == {rr.PRIMARY}
    assert keys[rr.control_key(ROWS["XO_EMA_9_21_STOCKS"])] == "CONTROL_EVERY3_STOCKS"
    assert keys[rr.control_key(ROWS["XO_EMA_5_13_FAST_STOCKS"])] == "CONTROL_EVERY3_FAST_STOCKS"
    assert keys[rr.control_key(ROWS["OSC_RSI_50_INDEX"])] == "CONTROL_EVERY3_INDEX"
    assert rr.control_key(ROWS["FLAG_POLE"]) is None                                                 # no control: graded on the raw mean


def test_a_control_row_must_be_named_control_and_run_a_control_detector():
    with pytest.raises(rr.RegistryError, match="CONTROL_"):
        rr.check_row({**CONTROLS["CONTROL_EVERY3_STOCKS"], "name": "EVERY3_STOCKS"})
    with pytest.raises(rr.RegistryError, match="CONTROL_"):
        rr.check_row({**ROWS["XO_EMA_9_21_STOCKS"], "name": "CONTROL_XO"})
    with pytest.raises(rr.RegistryError, match="control"):
        rr.check_row({**ROWS["XO_EMA_9_21_STOCKS"], "params": {"signal": "control", "every": 3}})
    with pytest.raises(rr.RegistryError, match="every"):
        rr.check_row({**CONTROLS["CONTROL_EVERY3_STOCKS"], "params": {"signal": "control", "every": 0}})


# ------------------------------------------------------------------------------------------------- the night

SESSION = date(2022, 3, 1)
HOLDOUT_FROM = "2021-09-01"


class CellData(rr.Data):
    """Day bars only, NIFTY's regime through the real ``Data.market_type`` on a fake cache."""

    def __init__(self, bars, development):
        cache = SimpleNamespace(daily=lambda symbol: bars[symbol])
        super().__init__(cache, {"development": development, "holdout_from": HOLDOUT_FROM}, None, Path("."),
                         {"stats": {"regime_benchmark": "NIFTY 50"}})
        self.bars = bars

    def symbols(self, universe):
        return {"FNO_STOCKS": ["AAA", "BBB"], "NIFTY": ["NIFTY 50"], "BANKNIFTY": ["NIFTY BANK"]}[universe]

    def daily(self, symbol):
        return self.bars[symbol]


def _cell_data():
    bars = {}
    for seed, s in enumerate(["AAA", "BBB", "NIFTY 50", "NIFTY BANK"]):
        bars[s] = [b for b in _day_bars(_wavy(900, seed=seed + 20, drift=0.001), start=date(2019, 1, 1)) if b.session <= SESSION]
    dev = {b.session.isoformat() for b in bars["NIFTY 50"] if b.session.isoformat() < "2021-06-01"}
    return CellData(bars, dev)


def _night(tmp_path, names):
    from option_charges import load_costs
    rows = [{**ROWS[n], "registered": "2022-01-03"} for n in names]
    path = tmp_path / "research_rules.yaml"
    path.write_text(json.dumps({"schema": rr.SCHEMA, "night": {"max_minutes": 45}, "rules": rows}, default=str), encoding="utf-8")
    out = tmp_path / "root" / rr.OUT
    return rr.night(SESSION, _cell_data(), registry=rr.load_registry(path), costs=load_costs(), out=out, ledger=tmp_path / "trials.jsonl",
                    now=lambda: datetime(2022, 3, 1, 12, 0))


def test_the_night_shows_each_cells_edge_over_its_control_and_never_grades_or_counts_the_control(tmp_path):
    body = _night(tmp_path, ["XO_EMA_9_21_STOCKS", "CONTROL_EVERY3_STOCKS", "FLAG_POLE"])
    by = {r["name"]: r for r in body["rules"]}
    control = by["CONTROL_EVERY3_STOCKS"]
    assert control["state"] == rr.CONTROL and not control.get("tiers") and control["fired_today"] == 0
    from backtest import trial_ledger
    ledger = [json.loads(x) for x in (tmp_path / "trials.jsonl").read_text(encoding="utf-8").splitlines()]
    studies = trial_ledger.one_try_count(runtime=None)["parts"]["studies"]   # T-3363: every recorded search, T-3226's included
    assert body["tries_counted"] == studies + len(ledger) and len(ledger) >= 6 * 3 + 6
    assert ledger and not any(str(r.get("family")).startswith(rr.CONTROL_PREFIX) for r in ledger)            # a control is never a try
    assert not any(f["rule"].startswith(rr.CONTROL_PREFIX) for f in body["fired"])
    assert not any(c["rule"].startswith(rr.CONTROL_PREFIX) for c in body["market_cells"])
    assert body["controls"] == [{"name": "CONTROL_EVERY3_STOCKS", "key": rr.control_key(ROWS["CONTROL_EVERY3_STOCKS"]), "state": rr.CONTROL,
                                 "every": 3}]
    control_lines = control["development"]["lines"]
    cells = [c for c in body["market_cells"] if c["rule"] == "XO_EMA_9_21_STOCKS" and c["n"]]
    assert cells
    for c in cells:
        ctrl = control_lines[c["line"]][rr.PRIMARY]["all"]
        assert c["graded_on"] == "raw net" and "CONTROL_EVERY3_STOCKS" in c["basis"] and c["edge_over_control_pct"] is not None
        assert c["control_mean_net_pct"] == ctrl["mean"]
        mine = by["XO_EMA_9_21_STOCKS"]["development"]["lines"][c["line"]][rr.PRIMARY]["all"]
        # audit 13 Nov 2026: the edge is the difference of the per-day means (the estimator the day-clustered se belongs to)
        assert c["edge_over_control_pct"] == pytest.approx(round(mine["day_mean"] - ctrl["day_mean"], 3))
        assert c["edge_t"] is not None
    flag = by["FLAG_POLE"]["tiers"]
    assert flag and all("(no control)" in t["basis"] and t["edge_over_control_pct"] is None for t in flag.values())
    assert "no-signal control" in body["tier_basis"] and "not used for it" in body["tier_basis"]
    assert "CONTROL" in body["label"] and "control" in body["market_cells_basis"]
    stored = json.loads((tmp_path / "root" / rr.OUT / "latest.json").read_text(encoding="utf-8"))
    assert stored["market_cells"] == json.loads(json.dumps(body["market_cells"]))
    assert all("edge_over_control_pct" in c and "control_mean_net_pct" in c for c in stored["market_cells"])
    view = rr.view(tmp_path / "root")                                       # GET /api/ideas/research-loop research_rules
    assert view["controls"] == stored["controls"]
    vcell = next(c for c in view["market_cells"] if c["edge_over_control_pct"] is not None)
    assert vcell["edge_over_control_pct"] is not None and vcell["control_mean_net_pct"] is not None
    vrule = next(r for r in view["rules"] if r["name"] == "XO_EMA_9_21_STOCKS")
    assert all("edge_over_control_pct" in t for t in vrule["tiers"].values())


def test_a_rule_run_alone_shows_its_edge_over_the_controls_last_result(tmp_path):
    _night(tmp_path, ["XO_EMA_9_21_STOCKS", "CONTROL_EVERY3_STOCKS"])
    from option_charges import load_costs
    rows = [{**ROWS[n], "registered": "2022-01-03"} for n in ("XO_EMA_9_21_STOCKS", "CONTROL_EVERY3_STOCKS")]
    path = tmp_path / "research_rules.yaml"
    path.write_text(json.dumps({"schema": rr.SCHEMA, "night": {"max_minutes": 45}, "rules": rows}, default=str), encoding="utf-8")
    body = rr.night(SESSION, _cell_data(), registry=rr.load_registry(path), costs=load_costs(), out=tmp_path / "root" / rr.OUT,
                    ledger=tmp_path / "trials.jsonl", only="XO_EMA_9_21_STOCKS", now=lambda: datetime(2022, 3, 2, 12, 0))
    assert [r["name"] for r in body["rules"]] == ["XO_EMA_9_21_STOCKS"]
    assert any(t.get("edge_over_control_pct") is not None for t in body["rules"][0]["tiers"].values())
