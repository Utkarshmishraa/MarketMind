"""Owner MVP 020-027 (11 Nov 2026): execution-aware outcomes, the portfolio simulator, the one drawdown, scenario
tables, the dated costs reader and the strategy / experiment registries. Mocked bars, fixed dates; no Kite, no store."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from backtest.research import costs as rc
from backtest.research import execution as ex
from backtest.research import metrics, portfolio, registry, scenarios

DAY = "2026-10-27"
T0 = datetime.fromisoformat(f"{DAY}T10:00:00+05:30")
COSTS = rc.dated(DAY)[0]
CELL = {"median": 0.5, "pct": 1.0, "p90": 2.0}       # half-spread, % of mid
NO_SPREAD = {"median": 0.0, "pct": 0.0, "p90": 0.0}


def bar(minute, o, h, low, c):
    return SimpleNamespace(open_time=T0 + timedelta(minutes=minute), open=o, high=h, low=low, close=c)


def sim(bars, model="base", cell=CELL, target=110.0, lot=50.0, exit_minutes=60, **kw):
    start = T0 + timedelta(minutes=1)
    return ex.simulate(ask=100.0, stop=90.0, target=target, bars=bars, start=start,
                       exit_at=kw.pop("exit_at", start + timedelta(minutes=exit_minutes)), lot=lot,
                       model=ex.MODELS[model], cell=cell, tick=0.05, costs=COSTS, symbol="X26NOV100CE", **kw)


# ---- costs reader -------------------------------------------------------------------------------------------------
def test_every_current_part_has_a_primary_source_and_gst_is_unvalidated():
    p = rc.provenance(DAY)
    status = {r["part"]: r["status"] for r in p["parts"]}
    assert p["schedule"] == "fees-2026-04-01" and p["basis"] == "DATED"
    assert status.pop("gst") == rc.UNVALIDATED and set(status.values()) == {rc.VALIDATED}
    assert all(s["url"] and s["retrieved"] for r in p["parts"] for s in r["sources"])


def test_the_cited_urls_are_the_ones_costs_yaml_cites():
    text = (Path(rc.__file__).resolve().parents[2] / "config" / "costs.yaml").read_text(encoding="utf-8")
    urls = {s["url"] for v in rc.CURRENT_SOURCES.values() for s in v["sources"]}
    assert urls and all(u.replace("https://", "") in text for u in urls)


def test_an_old_window_marks_its_unread_parts_unvalidated_and_its_changes_validated():
    p = rc.provenance("2024-11-15")
    by = {r["part"]: r for r in p["parts"]}
    assert p["schedule"] == "fees-2024-10-01"
    assert by["brokerage"]["status"] == by["gst"]["status"] == by["sebi"]["status"] == rc.UNVALIDATED
    assert by["stt"]["status"] == rc.VALIDATED and by["stt"]["value"] == 0.10
    assert any("FATAX63809" in s["url"] for s in by["stt"]["sources"])
    early = rc.provenance("2015-01-02")
    assert early["basis"] == "SCENARIO_CURRENT_FEES" and {r["status"] for r in early["parts"]} == {rc.UNVALIDATED}


# ---- execution ----------------------------------------------------------------------------------------------------
def test_a_bar_touching_t1_is_not_a_fill_a_trade_through_is():
    touch = sim([bar(1, 100, 110.0, 99, 105)], cell=NO_SPREAD, exit_minutes=1)
    assert touch["result"] != ex.TARGET
    through = sim([bar(1, 100, 110.05, 99, 105)], cell=NO_SPREAD)
    assert through["result"] == ex.TARGET and through["exit_fill"] == 110.0
    # with a 1 % half-spread the bid must reach 110.05: the high must be 110.05 / 0.99
    assert sim([bar(1, 100, 111.0, 99, 105)], exit_minutes=1)["result"] != ex.TARGET
    assert sim([bar(1, 100, 111.2, 99, 105)])["result"] == ex.TARGET


def test_entry_pays_the_ask_plus_slippage_and_exits_sell_at_the_bid():
    t = sim([bar(1, 100, 101, 99, 100), bar(2, 100, 101, 99, 100)], exit_minutes=2)
    assert t["entry_fill"] == 100.05                              # ask + 1 tick (base)
    assert t["exit_fill"] == round(100 * 0.99 - 0.05, 4)            # close at the bid minus 1 tick
    assert t["result"] in (ex.TIME_NEG, ex.TIME_FLAT) and t["net"] < 0
    opt = sim([bar(1, 100, 101, 99, 100)], model="optimistic", exit_minutes=1)
    assert opt["entry_fill"] == 100.0 and opt["exit_fill"] == round(100 * 0.995, 4)


def test_a_stop_gap_fills_below_the_stop_and_its_cost_is_counted():
    t = sim([bar(1, 100, 100, 95, 96), bar(2, 85, 86, 84, 85)], cell=NO_SPREAD)
    assert t["result"] == ex.STOP and t["gap"] is True
    assert t["exit_fill"] == 84.95 and t["gap_cost"] == round((89.95 - 84.95) * 50, 2)
    plain = sim([bar(1, 100, 100, 89, 95)], cell=NO_SPREAD)
    assert plain["result"] == ex.STOP and plain["gap"] is False and plain["exit_fill"] == 89.95


def test_a_bar_reaching_both_is_the_stop_and_flagged():
    t = sim([bar(1, 100, 112, 89, 100)], cell=NO_SPREAD)
    assert t["result"] == ex.STOP and t["ambiguous"] is True


def test_time_exits_are_split_positive_negative_and_near_flat():
    up = sim([bar(1, 100, 104, 99, 104)], cell=NO_SPREAD, exit_minutes=1)
    down = sim([bar(1, 100, 101, 94, 95)], cell=NO_SPREAD, exit_minutes=1)
    flat = sim([bar(1, 100, 101, 99, 100.6)], cell=NO_SPREAD, exit_minutes=1)
    assert (up["result"], down["result"], flat["result"]) == (ex.TIME_POS, ex.TIME_NEG, ex.TIME_FLAT)
    assert abs(flat["r"]) < ex.NEAR_FLAT_R


def test_missing_data_is_an_outcome_with_its_reason_never_a_guess():
    assert sim([])["reason"] == "no bar of the contract after the alert"
    assert sim([bar(1, 100, 101, 99, 100)], lot=None)["reason"] == "contract missing: no lot size"
    assert sim([bar(1, 100, 101, 99, 100)], cell=None)["reason"].startswith("no measured spread")
    for t in (sim([]), sim([bar(1, 100, 101, 99, 100)], lot=None)):
        assert t["result"] == ex.UNAVAILABLE and t["net"] is None
    gappy = sim([bar(1, 100, 101, 99, 100), bar(30, 100, 101, 99, 100)], exit_minutes=59)
    assert gappy["missing_minutes"] == 28 and gappy["stale_exit"] is True
    counts = ex.classify_counts([sim([]), gappy])
    assert counts[ex.UNAVAILABLE] == 1 and counts["judged"] == 1 and counts["stale_exits"] == 1


def test_stress_pays_a_late_entry_and_wider_spread():
    t = sim([bar(1, 103, 104, 102, 103)], model="stress", exit_minutes=1)
    assert t["entry_fill"] == round(103 * 1.02 + 0.10, 4)
    assert t["net"] < sim([bar(1, 103, 104, 102, 103)], exit_minutes=1)["net"]


def test_exit_variants_never_run_past_the_plan_exit_except_the_close():
    start, plan = T0, T0.replace(hour=15, minute=15)
    close = T0.replace(hour=15, minute=30)
    assert ex.exit_time("30m", start, plan, close) == start + timedelta(minutes=30)
    late = T0.replace(hour=15, minute=0)
    assert ex.exit_time("60m", late, plan, close) == plan
    assert ex.exit_time("close", late, plan, close) == close and ex.exit_time("plan", late, None, close) == close


def test_charges_scale_with_lots_but_brokerage_does_not():
    t = sim([bar(1, 100, 104, 99, 104)], cell=NO_SPREAD, exit_minutes=1)
    two = ex.net_for(t, 2, COSTS)
    assert two > 2 * t["net"]                                     # brokerage is per order, paid once
    assert ex.loss_for(t, 1, COSTS) == t["loss_per_lot"]


# ---- metrics ------------------------------------------------------------------------------------------------------
def test_drawdown_books_at_the_exit_minute_and_ignores_tie_order():
    trades = [{"net": -300.0, "exit_at": f"{DAY}T10:30:00"}, {"net": 500.0, "exit_at": f"{DAY}T10:30:40"},
              {"net": -400.0, "exit_at": f"{DAY}T11:00:00"}, {"net": None, "exit_at": f"{DAY}T11:05:00"}]
    assert metrics.max_drawdown(trades) == metrics.max_drawdown(trades[::-1]) == 400.0


def test_the_bootstrap_resamples_whole_sessions_and_is_repeatable():
    trades = [{"session": "d1", "net": 100.0}, {"session": "d1", "net": 50.0}, {"session": "d2", "net": -30.0}]
    a, b = metrics.bootstrap(trades, ["d1", "d2", "d3"], n=500), metrics.bootstrap(trades, ["d1", "d2", "d3"], n=500)
    assert a == b and a["days"] == 3 and a["total"] == 120.0
    assert a["total_lo"] >= -90.0 and a["total_hi"] <= 450.0          # three draws of {150, -30, 0}


def test_concentration_of_the_best_groups():
    trades = [{"session": f"d{i}", "net": float(v)} for i, v in enumerate([500, 300, 100, 50, 40, 10, -100])]
    c = metrics.concentration(trades, "session")
    assert c["top_sum"] == 990.0 and c["share"] == round(990 / 900, 4) and c["without_top"] == -90.0
    assert metrics.concentration([{"session": "a", "net": -5.0}], "session")["share"] is None


# ---- portfolio ----------------------------------------------------------------------------------------------------
def trade(minute, net, symbol="A", sector="Banks", hold=30, score=3, reward=1.0, spread=0.01, result=ex.TARGET,
          loss=500.0):
    at = T0 + timedelta(minutes=minute)
    return {"session": DAY, "fired_at": at.isoformat(), "exit_at": (at + timedelta(minutes=hold)).isoformat(),
            "symbol": symbol, "side": "CE", "contract": f"{symbol}26NOV100CE", "sector": sector, "index_group": "g",
            "score": score, "reward_r": reward, "half_spread": spread, "result": result, "net": net, "lot": 50.0,
            "entry_fill": 100.0, "exit_fill": 100.0 + net / 50.0, "stop_fill_plan": 90.0, "loss_per_lot": loss}


def run(trades, **cfg):
    return portfolio.simulate(trades, [DAY], portfolio.Config(**cfg), lambda d: COSTS)


def test_the_cap_refuses_at_the_alerts_own_time_and_room_returns_after_an_exit():
    trades = [trade(0, 100.0, "A"), trade(5, -50.0, "B"), trade(10, 70.0, "C"), trade(31, 40.0, "D")]
    free, two = run(trades), run(trades, cap=2)
    assert (free["taken"], free["peak_open"], free["total"]) == (4, 3, 160.0)
    assert (two["taken"], two["refused_by"], two["total"]) == (3, {"open-position cap": 1}, 90.0)
    assert two["peak_capital"] == 2 * 100.0 * 50 and two["concurrency"][2] > 0
    grid = portfolio.session_minutes(DAY)                     # the F&O session from shared.session, every minute
    assert sum(two["concurrency"].values()) == len(grid) and grid[1] - grid[0] == timedelta(minutes=1)
    words = portfolio.concurrency_share(two)
    assert words.startswith("0: ") and "1-3: " in words and words.endswith("over 20: 0 %")


def test_group_caps_refuse_a_second_position_in_the_same_underlying_or_a_third_in_a_sector():
    trades = [trade(0, 10.0, "A"), trade(1, 10.0, "A"), trade(2, 10.0, "B"), trade(3, 10.0, "C"),
              trade(4, 10.0, "D", sector="IT")]
    p = run(trades, max_per_underlying=1, max_per_sector=2)
    assert p["refused_by"] == {"underlying limit": 1, "sector limit": 1} and p["taken"] == 3


def test_same_minute_alerts_compete_by_the_allocation_policy():
    trades = [trade(0, 10.0, "A", score=2, reward=0.5, spread=0.02), trade(0, 20.0, "B", score=5, reward=2.0,
                                                                          spread=0.03),
              trade(0, 30.0, "C", score=1, reward=0.1, spread=0.001)]
    picked = {p: run(trades, cap=1, policy=p)["trades"][0]["symbol"] for p in portfolio.POLICIES}
    assert picked == {"first": "A", "score": "B", "net_per_risk": "B", "liquidity": "C", "correlation": "A"}
    with pytest.raises(ValueError):
        run(trades, cap=1, policy="nope")


def test_risk_sizing_floors_the_lots_and_refuses_a_budget_below_one_lot():
    trades = [trade(0, 100.0, "A", loss=400.0, result=ex.STOP), trade(60, 100.0, "B", loss=2500.0)]
    p = run(trades, risk_budget=1000.0)
    assert p["trades"][0]["lots"] == 2 and p["refused_by"] == {"risk budget below the loss of one lot": 1}
    assert p["stopped"] == 1 and p["planned_stop_loss"] == ex.loss_for(trades[0], 2, COSTS)


def test_unjudged_alerts_are_counted_not_refused():
    p = run([trade(0, 10.0), {**trade(1, 0.0), "net": None, "exit_fill": None, "result": ex.UNAVAILABLE}])
    assert p["unjudged"] == 1 and p["refused"] == 0 and p["taken"] == 1


# ---- scenarios ----------------------------------------------------------------------------------------------------
def test_expiry_instrument_and_time_of_day_are_read_from_the_alert():
    assert scenarios.expiry({"symbol": "VEDL", "contract": "VEDL26NOV225PE"}) == "monthly 26NOV"
    assert scenarios.expiry({"symbol": "NIFTY", "contract": "NIFTY26N1723000CE"}) == "weekly 2026-11-17"
    assert scenarios.expiry({"symbol": "NIFTY", "contract": "NIFTY26O0925000CE"}) == "weekly 2026-10-09"
    assert scenarios.expiry({"symbol": "NIFTY", "contract": "NIFTY2610925000CE"}) == "weekly 2026-01-09"
    assert scenarios.instrument({"symbol": "BANKNIFTY"}) == "index option"
    assert scenarios.instrument({"symbol": "VEDL"}) == "stock option"
    assert scenarios.time_of_day({"fired_at": f"{DAY}T15:20:05+05:30"}) == "15:00-15:30"


def test_a_scenario_table_keeps_maturities_apart():
    trades = [{**trade(0, 100.0), "maturity": "APPROVED_LIVE"}, {**trade(1, -50.0), "maturity": "EXPERIMENTAL"}]
    lines = scenarios.table(trades, [DAY], "maturity")
    assert lines[1].startswith("| APPROVED_LIVE | 1 |") and lines[2].startswith("| EXPERIMENTAL | 1 |")


# ---- registry -----------------------------------------------------------------------------------------------------
def _experiment(**over):
    return {"hypothesis": "h", "baseline": "b", "candidate": "c", "changes": [], "dataset": {}, "assumptions": [],
            "results": {}, "decision": "d", "reason": "r", "status": "OK", **over}


def test_entries_are_write_once_and_a_new_version_supersedes(tmp_path):
    body = {"id": "s1", "parent": None, "regime": "any", "scenario": "x", "config_hash": "abc", "periods": {},
            "metrics": {}, "maturity": "EXPERIMENTAL", "recorded_at": "2026-11-11T10:00:00+05:30"}
    first = registry.register_strategy(body, tmp_path)
    second = registry.register_strategy({**body, "maturity": "CANDIDATE"}, tmp_path)
    rows = registry.read("strategies", tmp_path)
    assert [r["version"] for r in rows] == [1, 2] and rows[1]["supersedes"] == rows[0]["digest"]
    assert first != second and first.read_text(encoding="utf-8") == json.dumps(
        {k: v for k, v in rows[0].items() if k != "path"}, indent=1, sort_keys=True)
    with pytest.raises(FileExistsError):
        registry._write("strategies", {k: v for k, v in rows[0].items() if k != "path"}, tmp_path)
    with pytest.raises(ValueError):
        registry.register_strategy({**body, "maturity": "GREAT"}, tmp_path)


def test_a_failed_experiment_is_recorded_and_tuned_days_are_never_independent(tmp_path):
    path = registry.register_experiment(_experiment(status="FAILED", tuned_on=["d1"], judged_on=["d1", "d2"]), tmp_path)
    entry = json.loads(path.read_text(encoding="utf-8"))
    assert entry["status"] == "FAILED" and entry["validation"] == registry.POST_TUNING
    assert registry.can_promote(["d1"], ["d1", "d2"])[0] is False
    assert registry.can_promote(["d1"], ["d2"]) == (True, registry.INDEPENDENT)
    with pytest.raises(ValueError):
        registry.register_experiment({"hypothesis": "h"}, tmp_path)


def test_the_10_nov_runs_seed_once_and_are_never_rewritten(tmp_path):
    reviews = tmp_path / "reviews"
    reviews.mkdir()
    for stem in ("2026-11-10-qualification-matrix-BASELINE", "2026-11-10-regime-router-matrix-parity"):
        (reviews / f"{stem}.md").write_text("# report", encoding="utf-8")
    made = registry.seed(reviews, tmp_path / "reg")
    assert len(made) == 4                              # 2 runs present + the two strategies
    assert registry.seed(reviews, tmp_path / "reg") == []
    router = [e for e in registry.read("experiments", tmp_path / "reg") if e["seed_key"] == "router-parity-2026-11-10"]
    assert router[0]["validation"] == registry.POST_TUNING and router[0]["dataset"]["files"][0]["sha256"]


# ---- the re-run command's inputs -----------------------------------------------------------------------------------
def test_the_matrix_csv_is_read_back_typed_and_the_alert_time_is_the_trigger_close(tmp_path):
    from backtest.research import rerun
    path = tmp_path / "m.csv"
    path.write_text("session,bar_close_at,fired_at,symbol,result,net_per_lot,breakout,regime\n"
                    f"{DAY},{DAY}T10:00:00+05:30,{DAY}T14:30:05+05:30,X,T1,12.5,True,uptrend\n", encoding="utf-8")
    row = rerun.read_table(path)[0]
    assert row["net_per_lot"] == 12.5 and row["breakout"] is True and row["result"] == "T1"
    assert rerun.start_of(row) == T0 + timedelta(minutes=1)


def test_lane_outcome_summary_reports_the_outcomes_apart():
    from backtest.sandbox.lane_outcome import summary
    base = {"entry": 100.0, "stop": 90.0, "lot_size": 50.0}
    rows = [{**base, "result": "T1", "r": 1.0, "net_per_lot": 400.0},
            {**base, "result": "TIME", "r": 0.3, "net_per_lot": 120.0},
            {**base, "result": "TIME", "r": -0.3, "net_per_lot": -170.0},
            {**base, "result": "TIME", "r": 0.05, "net_per_lot": 10.0},
            {**base, "result": "NO_BARS", "r": None, "net_per_lot": None}]
    s = summary(rows)
    assert (s["t1"], s["time_positive"], s["time_negative"], s["time_flat"], s["unjudged"]) == (1, 1, 1, 1, 1)
