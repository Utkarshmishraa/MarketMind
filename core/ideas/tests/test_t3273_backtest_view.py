"""T-3273 (owner 8 Nov 2026, Backtest rebuild): the Backtest page's one prepared read per tab.

Old code: the Families tab made three reads (families, stages, the register) and My strategies two, and the register
(2.0 s live) was rebuilt on every read; a family had no evidence grade and no equity curve. Now each tab is one read
assembled from parts kept in memory and rebuilt only when their inputs change. Fixed data, no clock, no network; the
timing on fixed data is printed with -s."""
from __future__ import annotations

import asyncio
import json
import threading
import time

import httpx
import pytest
from fastapi import FastAPI

from backtest import research_rules as rr
from ideas import backtest_view as bv, backtest_view_parts as parts

FAMILY = {"family": "STAGED_BREAKOUT", "side": "CE", "trades": 120, "expectancy_rs": 55.0, "expectancy_ci": [12.0, 98.0],
          "t1_rate": 0.41, "certification": "NOT_CERTIFIED", "recent": {"last_60": {"expectancy_rs": 20.0}}}
SUMMARY = {"state": "CURRENT", "run": {"run_id": "r1", "finished_at": "2026-11-08T10:07:23+00:00"}, "shown_version": "v1",
           "freshness": {"state": "CURRENT", "stale": False, "covered_through": "2026-11-06"}, "recent": {"state": "OK"},
           "families": [FAMILY, {**FAMILY, "family": "STAGED_BREAKDOWN", "side": "PE", "expectancy_rs": -96.9, "expectancy_ci": None}],
           "recent_only_families": [{"family": "BREAKOUT", "side": "BUY", "basis": "RECENT_ONLY", "trades": 451, "expectancy_rs": -762.5}],
           "closest_to_certified": {"cells": []}, "study_evidence": {"state": "OK", "attempted_trials": 900}}
RESEARCH = {"state": "OK", "session": "2026-11-06", "built_at": "2026-11-06T17:40:00+00:00",
            "rules": [{"name": "FLAG_POLE", "state": "OK", "tiers": {"bull": {"tier": "SMALL EDGE", "edge_over_control_pct": 0.12}}},
                      {"name": "CONTROL_DAILY", "state": "CONTROL"}, {"name": "CUP_HANDLE", "state": "FAILED", "reason": "boom"}]}
REGISTER = {"families": [{"family": "STAGED_BREAKOUT", "stage": "UNCALIBRATED"}, {"family": "INDEX_LEVELS", "stage": "UNCALIBRATED"}],
            "owner_review": [], "sources": {"paper_ledger": "OK"}}


# ---------------------------------------------------------------------------------------------- the grade

def test_a_family_is_graded_in_the_librarys_three_tiers_and_says_what_is_missing():
    """Old code: a family showed only "Not passed yet" (its certificate); a modest real edge read like a loss. T-3364: an own
    figure is graded by the library's one grader, so it names every check it misses."""
    own = parts.family_grade(FAMILY, True, peers=[FAMILY])
    assert own["grade"] == rr.NO_EDGE and parts.NO_HALVES in own["missing"]
    certified = parts.family_grade({**FAMILY, "certification": "CERTIFIED"}, True)
    assert certified["grade"] == rr.PROVEN and certified["missing"] == []
    losing = parts.family_grade({**FAMILY, "expectancy_rs": -5.0}, True)
    assert losing["grade"] == rr.NO_EDGE and "mean>0" in losing["missing"]
    assert "no likely range: t unknown" in parts.family_grade({**FAMILY, "expectancy_ci": None}, True)["missing"]
    assert "last 60 sessions above zero" in parts.family_grade(FAMILY, False)["missing"]   # recent windows unreadable
    few = parts.family_grade({**FAMILY, "trades": 12}, True)
    assert few["grade"] == rr.NO_EDGE and "n>=30" in few["missing"]
    recent = parts.family_grade({"basis": "RECENT_ONLY", "trades": 400, "expectancy_rs": 50.0}, True)
    assert recent["grade"] == rr.NO_EDGE and "recent sessions only" in recent["missing"][0]
    assert all("plain-buying control" in parts.family_grade(f, True)["basis"] for f in (FAMILY, {**FAMILY, "trades": 1}))


def test_a_family_with_a_library_row_takes_its_tier_graded_over_the_control():
    got = parts.family_grade({**FAMILY, "family": "FLAG_POLE"}, True, RESEARCH)
    assert got["grade"] == rr.SMALL_EDGE and got["source"] == "library" and "+0.12%" in got["basis"]
    assert parts.family_grade(FAMILY, True, RESEARCH)["source"] == "own"          # no library row of that name
    assert parts.library_tier("CUP_HANDLE", RESEARCH) is None                     # a failed rule grades nothing


def test_t3547_a_certified_grade_names_the_layer_whose_holdout_earned_it():
    """Old code: one PROVEN grade "passed every test including the holdout" beside trade-weighted figures that mixed the
    REAL_OPTION and MODELLED layers, with no word of which layer was certified."""
    from ideas import backtest_summary
    cell = {"scope": "UNIVERSE", "family": "STAGED_BREAKOUT", "side": "CE", "regime_key": "TREND_UP|x", "expectancy": 40.0, "t1_rate": 0.4}
    cells = [{**cell, "layer": "REAL_OPTION", "n": 60}, {**cell, "layer": "MODELLED", "n": 900, "expectancy": 120.0}]
    certs = [{"family": "STAGED_BREAKOUT", "side": "CE", "layer": "REAL_OPTION", "verdict": "CERTIFIED", "evaluated_at": "2026-11-08T10:00:00Z"}]
    [row] = backtest_summary.summarize(cells, certs, horizon=lambda f, s: {"state": "OK"}, bench={})
    assert row["certified_layer"] == "REAL_OPTION" and row["layers"] == ["MODELLED", "REAL_OPTION"] and row["modelled_trades"] == 900
    got = parts.family_grade(row, True)
    assert got["grade"] == rr.PROVEN and got["layer"] == "REAL_OPTION" and got["layer_words"] == "real option prices"
    assert "certified on the real option prices holdout" in got["basis"]
    unknown = parts.family_grade({**FAMILY, "certification": "CERTIFIED"}, True)
    assert unknown["layer"] is None and "its price basis was not recorded" in unknown["basis"]
    [plain] = backtest_summary.summarize(cells, [], horizon=lambda f, s: {"state": "OK"}, bench={})
    assert plain["certified_layer"] is None


# ---------------------------------------------------------------------------------------------- T-3364: one SMALL EDGE

def test_t3364_an_own_nightly_figure_never_reaches_small_edge_by_a_second_rule():
    """Old code: 30+ trades, mean > 0, range low > 0 and last 60 > 0 gave SMALL EDGE on the Backtest page, with no t, no
    luck correction, no halves: a second definition beside the library's. Now the one grader (tier_of) decides."""
    strong = {**FAMILY, "trades": 900, "expectancy_rs": 300.0, "expectancy_ci": [250.0, 350.0]}
    got = parts.family_grade(strong, True, peers=[strong])
    assert got["grade"] == rr.NO_EDGE and got["t"] > 3
    assert "both halves>0" in got["missing"] and "most neighbours>0" in got["missing"]


def test_t3364_the_modelled_haircut_is_taken_before_grading():
    """Old code graded the raw modelled mean: Rs +150 a trade on modelled premiums read as above zero although the
    measured model bias is Rs 180 a trade."""
    bench = {"model_gain_rs_per_trade": 180.0}
    modelled = {**FAMILY, "expectancy_rs": 150.0, "expectancy_ci": [100.0, 200.0],
                "upper_bound": {"state": "UPPER_BOUND", "benchmark": bench}, "modelled_trades": 120}
    got = parts.family_grade(modelled, True, peers=[modelled])
    assert got["mean_after_haircut"] == -30.0 and "mean>0" in got["missing"]
    assert got["missing"][0].startswith("graded after the ₹180/trade modelled-premium haircut")
    unread = {**modelled, "upper_bound": {"state": "UPPER_BOUND", "benchmark": None}}
    assert "modelled premiums with no readable haircut benchmark" in parts.family_grade(unread, True, peers=[unread])["missing"]


def test_t3364_luck_test_runs_over_every_family_shown():
    """BH q over every family and side beside it: the same figure alone or among many losers gets a different q; without
    peers q is unknown and the check fails closed."""
    row = {**FAMILY, "expectancy_rs": 60.0, "expectancy_ci": [20.0, 100.0]}
    losers = [{**FAMILY, "family": f"L{i}", "expectancy_rs": -10.0, "expectancy_ci": [-50.0, 30.0]} for i in range(20)]
    alone = parts.family_grade(row, True, peers=[row])["bh_q"]
    crowd = parts.family_grade(row, True, peers=[row, *losers])["bh_q"]
    assert alone is not None and crowd > alone
    assert parts.family_grade(row, True)["bh_q"] is None and "BH q<=0.1" in parts.family_grade(row, True)["missing"]


def test_t3364_the_library_line_follows_the_rows_side():
    """Old code took the rule's first line whatever the row's side: a SELL / PE row showed the bull line's SMALL EDGE."""
    research = {"state": "OK", "rules": [
        {"name": "FLAG_POLE", "state": "OK", "sides": "both",
         "tiers": {"bull": {"tier": rr.SMALL_EDGE}, "bear": {"tier": rr.NO_EDGE}}},
        {"name": "LONG_ONLY", "state": "OK", "sides": "long", "tiers": {"signal": {"tier": rr.SMALL_EDGE}}},
        {"name": "ORB", "state": "OK", "sides": "both", "tiers": {"REVERSAL|15": {"tier": rr.SMALL_EDGE}, "RETEST|15": {"tier": rr.NO_EDGE}}}]}
    assert parts.library_tier("FLAG_POLE", research, "PE")["grade"] == rr.NO_EDGE
    assert parts.library_tier("FLAG_POLE", research, "SELL")["line"] == "bear"
    assert parts.library_tier("FLAG_POLE", research, "CE")["grade"] == rr.SMALL_EDGE
    assert parts.library_tier("LONG_ONLY", research, "SELL") is None           # a long-only rule never grades a sell
    assert parts.library_tier("LONG_ONLY", research, "BUY")["grade"] == rr.SMALL_EDGE
    assert parts.library_tier("ORB", research, "BUY") is None                  # several lines, none on a side: no pick


# ---------------------------------------------------------------------------------------------- the equity curve

def _trade(family, side, session, net, layer="MODELLED", interval="5minute", **over):
    return json.dumps({"family": family, "side": side, "session": session, "net_rupees": net, "layer": layer,
                       "interval": interval, "outcome": "T1_BEFORE_STOP", **over})


def test_the_equity_curve_sums_the_gates_layer_by_month_and_leaves_survivor_rows_out(tmp_path):
    trades = tmp_path / "trades.jsonl"
    trades.write_text("\n".join([
        _trade("STAGED_BREAKOUT", "CE", "2026-09-02", 100.0), _trade("STAGED_BREAKOUT", "CE", "2026-09-20", -40.0),
        _trade("STAGED_BREAKOUT", "CE", "2026-10-01", 25.5),
        _trade("STAGED_BREAKOUT", "CE", "2026-10-02", 999.0, layer="REAL_OPTION", interval="minute"),   # another layer
        _trade("BREAKOUT", "BUY", "2026-10-02", 70.0, layer="EQUITY", interval="15minute", universe_basis="STORED_DAILY_SURVIVORS"),
    ]) + "\n", encoding="utf-8")
    got = parts.equity_curves(trades, {"MODELLED|5minute", "EQUITY|15minute"}, {"labelling": {"certify_exit": "t1_or_stop"}})
    assert got == {"STAGED_BREAKOUT-CE": [{"month": "2026-09", "trades": 2, "net_rupees": 60.0},
                                         {"month": "2026-10", "trades": 1, "net_rupees": 25.5}]}


def test_the_curves_part_reads_the_night_runs_trades_file_in_a_process_of_its_own(tmp_path, monkeypatch):
    """The whole trades file is read once per state of the file, outside this service's process (its GIL)."""
    import os

    from ideas import backtest_summary, day_review
    from shared.contracts import risk_rules
    trades = tmp_path / "trades.jsonl"
    trades.write_text(_trade("STAGED_BREAKOUT", "CE", "2026-10-01", 12.5) + "\n", encoding="utf-8")
    monkeypatch.setattr(backtest_summary, "_recent_files", lambda: (trades, tmp_path / "rejected.jsonl", {}))
    monkeypatch.setattr(risk_rules, "load_config", lambda *a, **k: ({"backtest_gate": {"layers": {"OPTION": "MODELLED|5minute"}}}, None))
    from backtest import splits
    monkeypatch.setattr(splits, "load_validation", lambda *a: {"labelling": {"certify_exit": "t1_or_stop"}})   # passed to the child
    pids = []
    real = day_review.in_own_process
    monkeypatch.setattr(day_review, "in_own_process", lambda fn, *args: pids.append(real(os.getpid)) or real(fn, *args))
    view = bv.BacktestView(tmp_path / "t.sqlite3", None, summary=lambda: SUMMARY, research=lambda: RESEARCH)
    got = view._curves_build()
    assert got["STAGED_BREAKOUT-CE"][0] == {"month": "2026-10", "trades": 1, "net_rupees": 12.5}
    assert pids and pids[0] != os.getpid()
    stamp = view._curves_stamp()
    assert stamp == view._curves_stamp() and stamp[0] == str(trades)
    trades.write_text(trades.read_text(encoding="utf-8") + _trade("STAGED_BREAKOUT", "CE", "2026-10-02", 1.0) + "\n", encoding="utf-8")
    assert view._curves_stamp() != stamp                                         # a new night run: a new build


# ---------------------------------------------------------------------------------------------- the kept parts

def test_a_part_is_built_once_per_input_and_served_from_memory():
    calls, stamp = [], {"v": 1}
    part = bv.Part("p", lambda: stamp["v"], lambda: calls.append(1) or len(calls))
    assert part.get() == {"state": "OK", "value": 1} and part.get() == {"state": "OK", "value": 1} and len(calls) == 1


def test_a_changed_input_is_answered_from_the_last_build_while_one_background_build_replaces_it():
    """Old code: the register was built on every read while the page waited (2.0 s live)."""
    gate, stamp, calls = threading.Event(), {"v": 1}, []

    def build():
        calls.append(1)
        if len(calls) > 1:
            gate.wait(5)
        return len(calls)
    part = bv.Part("p", lambda: stamp["v"], build)
    part.get()
    stamp["v"] = 2
    during = [part.get(), part.get()]
    assert all(g["value"] == 1 and g["rebuilding"] for g in during) and len(calls) == 2   # ONE background build
    gate.set()
    part.building.join(5) if part.building else None
    assert part.get() == {"state": "OK", "value": 2}


def test_a_failed_build_is_stated_never_empty_and_not_retried_before_its_retry_time():
    stamp, calls, now = {"v": 1}, [], {"t": 1000.0}

    def build():
        calls.append(1)
        if stamp["v"] == 2:
            raise OSError("disk gone")
        return "good"
    part = bv.Part("p", lambda: stamp["v"], build, clock=lambda: now["t"], retry=(60.0, 900.0))
    assert part.get()["value"] == "good"
    stamp["v"], now["t"] = 2, 1030.0
    part.get()
    part.building.join(5) if part.building else None
    kept = part.get()
    assert kept == {"state": "STALE", "value": "good", "age_s": 30, "reason": "OSError: disk gone", "retry_in_s": 60}
    assert part.get()["state"] == "STALE" and len(calls) == 2   # not tried again before its retry time
    broken = bv.Part("q", lambda: 1, lambda: (_ for _ in ()).throw(OSError("no file")), clock=lambda: now["t"], retry=(60.0, 900.0))
    assert broken.get() == {"state": "UNAVAILABLE", "reason": "OSError: no file", "retry_in_s": 60}
    assert broken.get()["state"] == "UNAVAILABLE"


def test_t3545_a_part_that_failed_once_at_a_fixed_stamp_recovers_after_the_retry_interval():
    """Old code: ``failed_here`` kept a failed part UNAVAILABLE for good until its input changed or the service restarted."""
    now, calls, healthy = {"t": 0.0}, [], {"v": False}

    def build():
        calls.append(1)
        if not healthy["v"]:
            raise OSError("trades file busy")
        return {"k": [1]}
    part = bv.Part("curves", lambda: "same-stamp", build, clock=lambda: now["t"], retry=(60.0, 900.0))
    assert part.get() == {"state": "UNAVAILABLE", "reason": "OSError: trades file busy", "retry_in_s": 60}
    healthy["v"] = True   # the source is healthy again; the stamp never changes
    now["t"] = 59.0
    assert part.get()["state"] == "UNAVAILABLE" and len(calls) == 1   # before the interval: no new try
    now["t"] = 61.0
    retrying = part.get()
    assert retrying["state"] in ("RETRYING", "OK") and len(calls) == 2
    part.building.join(5) if part.building else None
    assert part.get() == {"state": "OK", "value": {"k": [1]}}


def test_t3545_the_retry_backs_off_and_is_bounded():
    now, calls = {"t": 0.0}, []

    def build():
        calls.append(1)
        raise OSError("down")
    part = bv.Part("p", lambda: 1, build, clock=lambda: now["t"], retry=(60.0, 150.0))
    waits = []
    for _ in range(4):
        got = part.get()
        part.building.join(5) if part.building else None
        got = part.get()
        waits.append(got["retry_in_s"])
        now["t"] += got["retry_in_s"]
    assert waits == [60, 120, 150, 150] and len(calls) == 4


def test_t3545_retry_settings_come_from_ideas_yaml_and_fall_back_when_unreadable():
    assert bv.retry_settings() == (60.0, 900.0)   # config/ideas.yaml backtest_view_retry
    assert bv.retry_settings({"backtest_view_retry": {"first_seconds": 30, "max_seconds": 120}}) == (30.0, 120.0)
    assert bv.retry_settings({"backtest_view_retry": {"first_seconds": 1, "max_seconds": 120}}) == bv.DEFAULT_RETRY
    assert bv.retry_settings({}) == bv.DEFAULT_RETRY


def test_a_part_that_never_holds_a_read_says_it_is_being_built():
    gate = threading.Event()
    part = bv.Part("curves", lambda: 1, lambda: gate.wait(5) and {"k": []}, wait_first=False)
    assert part.get() == {"state": "BUILDING", "reason": "being built now"}
    gate.set()
    part.building.join(5) if part.building else None
    assert part.get() == {"state": "OK", "value": {"k": []}}


# ---------------------------------------------------------------------------------------------- the route

@pytest.fixture
def app(tmp_path, monkeypatch):
    from ideas import strategy_register
    from ideas.ideas import type_lifecycle
    built = []
    monkeypatch.setattr(strategy_register, "compute", lambda db, live, summary: built.append(1) or REGISTER)
    monkeypatch.setattr(type_lifecycle, "view", lambda db, source: {"types": [], "rule": "the ladder"})
    monkeypatch.setattr(bv.BacktestView, "_curves_build", lambda self: {"STAGED_BREAKOUT-CE": [{"month": "2026-10", "trades": 3, "net_rupees": 9.0}]})
    monkeypatch.setattr(bv.BacktestView, "_mine_build", lambda self: {"mine": {"line": "L", "strategies": [{"id": "a", "family": "MY_A"}]},
                                                                     "day": {"session": "2026-11-06"}})
    monkeypatch.setattr(bv.BacktestView, "_mine_stamp", lambda self: 1)
    view = bv.BacktestView(tmp_path / "trading.sqlite3", None, summary=lambda: SUMMARY, research=lambda: RESEARCH)
    api = FastAPI()
    api.include_router(bv.build_router(tmp_path / "trading.sqlite3", view=view))
    api.state.built = built
    return api


def _get(app, path, headers=None):
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://x") as c:
            return await c.get(path, headers=headers or {})
    return asyncio.run(run())


def test_the_families_tab_is_one_read_with_grades_register_rows_curves_and_the_drawer(app):
    first = _get(app, "/api/ideas/backtest/view/families").json()
    rows = {r["key"]: r for r in first["families"]["rows"]}
    assert set(rows) == {"STAGED_BREAKOUT-CE", "STAGED_BREAKDOWN-PE", "BREAKOUT-BUY"}
    assert rows["STAGED_BREAKOUT-CE"]["grade"]["grade"] == rr.NO_EDGE and rows["STAGED_BREAKOUT-CE"]["grade"]["bh_q"] is not None
    assert rows["STAGED_BREAKDOWN-PE"]["grade"]["grade"] == rr.NO_EDGE
    assert rows["BREAKOUT-BUY"]["kind"] == "RECENT_ONLY" and rows["STAGED_BREAKOUT-CE"]["register"]["stage"] == "UNCALIBRATED"
    assert [r["family"] for r in first["families"]["untested"]] == ["INDEX_LEVELS"]
    assert first["families"]["drawer"]["study_evidence"]["attempted_trials"] == 900
    assert first["parts"]["curves"]["state"] in ("BUILDING", "OK")              # the curves never hold the first read
    assert first["run"]["research"] == {"state": "OK", "session": "2026-11-06", "built_at": "2026-11-06T17:40:00+00:00",
                                        "reason": None, "rules": 2, "failed": 1, "waiting": 0}
    for _ in range(50):
        if app.router.routes and _get(app, "/api/ideas/backtest/view/families").json()["parts"]["curves"]["state"] == "OK":
            break
        time.sleep(0.02)
    again = _get(app, "/api/ideas/backtest/view/families").json()
    assert {r["key"]: r for r in again["families"]["rows"]}["STAGED_BREAKOUT-CE"]["curve"][0]["net_rupees"] == 9.0
    assert app.state.built == [1]                                                # the register built once


def test_a_kept_tab_answers_in_well_under_300_ms_on_fixed_data(app):
    _get(app, "/api/ideas/backtest/view/families")
    took = []
    for tab in ("families", "research-rules"):
        start = time.perf_counter()
        assert _get(app, f"/api/ideas/backtest/view/{tab}").status_code == 200
        took.append((tab, round((time.perf_counter() - start) * 1000, 1)))
    print("T-3273 kept tab reads (ms):", took)
    assert all(ms < 300 for _, ms in took)


def test_my_strategies_is_the_owners_only_and_carries_the_day(app):
    assert _get(app, "/api/ideas/backtest/view/my-strategies").status_code == 403
    body = _get(app, "/api/ideas/backtest/view/my-strategies", {"x-marketmind-owner-read": "1"}).json()
    assert body["my_strategies"]["strategies"][0]["today"] == 0 and body["my_day"]["session"] == "2026-11-06"
    assert _get(app, "/api/ideas/backtest/view/nope").status_code == 404


def test_an_unreadable_part_says_could_not_be_read_with_its_reason(tmp_path):
    view = bv.BacktestView(tmp_path / "t.sqlite3", None, summary=lambda: {"state": "UNAVAILABLE", "reason": "no backtest cache"},
                           research=lambda: {"state": "UNAVAILABLE", "reason": "the research rules have not run yet"})
    api = FastAPI()
    api.include_router(bv.build_router(tmp_path / "t.sqlite3", view=view))
    body = _get(api, "/api/ideas/backtest/view/research-rules").json()
    assert body["parts"]["backtest"] == {"state": "UNAVAILABLE", "reason": "no backtest cache"}
    assert body["research_rules"]["reason"] == "the research rules have not run yet"


def test_the_old_backtest_reads_are_gone():
    """The page's old reads (families, the register, My strategies and its day, the stages) are deleted with it."""
    import importlib.util

    from ideas import backtest_summary, paper_ledger_router, strategy_register
    assert importlib.util.find_spec("ideas.my_strategies_router") is None
    assert not hasattr(strategy_register, "build_router")
    paths = {r.path for r in backtest_summary.build_router().routes}
    assert "/api/ideas/backtest/families" not in paths
    assert "/api/ideas/idea-types/stages" not in {r.path for r in paper_ledger_router.build_router("x.sqlite3").routes}
