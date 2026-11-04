"""T-2642 (owner mandate Part 4.3 + 6): the performance matrix maths, provenance separation, the research summary and
the read routes. Fixed data and a fixed bootstrap seed (no Kite, no orders). Before T-2642 no matrix, no incremental
confirmation value and no research summary existed (ideas.performance missing)."""
from __future__ import annotations

from datetime import date

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import outcome_records as orc
from ideas import performance as perf
from ideas.paper_ledger import PaperLedger
from ideas.paper_ledger_router import build_router

CFG = {"min_n": 4, "ci_level": 0.95, "bootstrap_samples": 200, "bootstrap_seed": 7}


def unit(i, net, session="2026-10-06", family="F", side="BUY", kind="OPTION", gross=None, rr=1.5, regime="TREND_UP",
         checks=None, triggered=True, provenance="REAL_OPTION", rupees=None, failures=()):
    return {"idea_id": f"I{i}", "session": session, "at": f"{session}T10:{i:02d}:00+05:30", "family": family,
            "side": side, "kind": kind, "provenance": provenance, "state": "STOP_HIT", "triggered": triggered,
            "net_r": net, "gross_r": gross if gross is not None else (None if net is None else net + 0.1),
            "net_rupees": rupees if rupees is not None else (None if net is None else net * 100),
            "costs_rupees": None if net is None else 10.0, "rr": rr, "regime": regime,
            "confirmations": checks or {}, "failures": list(failures)}


def test_t2642_block_maths():
    units = [unit(1, 2.0, "2026-10-05"), unit(2, -1.0, "2026-10-05"), unit(3, -1.0, "2026-10-06"),
             unit(4, 1.5, "2026-10-06"), unit(5, -1.0, "2026-10-07"), unit(6, None, triggered=False)]
    b = perf.block(units, CFG)
    assert (b["signals"], b["triggered"], b["closed"], b["wins"], b["losses"]) == (6, 5, 5, 2, 3)
    assert b["status"] == "OK" and b["win_rate"] == 0.4 and b["win_rate_ci"]
    assert b["expectancy_r"] == 0.1 and b["net_r_sum"] == 0.5 and b["expectancy_rupees"] == 10.0
    assert b["profit_factor"] == round(3.5 / 3.0, 3)
    # trade sequence +2, -1, -1, +1.5, -1: peak 2 -> trough 0 = 2 R; per session +1, +0.5, -1: peak 1.5 -> 0.5 = 1 R
    assert b["max_drawdown_r"] == 2.0 and b["max_drawdown_session_r"] == 1.0 and b["worst_session"] == "2026-10-07"
    assert b["cost_r_sum"] == 0.5 and b["break_even_win_rate"] == round((1 + 0.1) / (1 + 1.5), 4)
    assert b["last_evaluated"] == "2026-10-07" and b["sessions"] == 3


def test_t2642_too_few_to_judge_shows_counts_never_rates():
    b = perf.block([unit(1, 2.0), unit(2, -1.0)], CFG)
    assert b["status"] == "INSUFFICIENT_SAMPLE" and b["sample"] == "too few to judge (n=2, needs 4)"
    assert b["win_rate"] is None and b["expectancy_r"] is None and b["profit_factor"] is None
    assert b["wins"] == 1 and b["losses"] == 1 and b["net_r_sum"] == 1.0   # descriptive counts stay


def test_t2642_incremental_value_of_a_confirmation_on_the_same_ideas():
    yes, no = {"market_now": {"passed": True}}, {"market_now": {"passed": False}}
    units = [unit(i, 1.0, checks=yes) for i in range(4)] + [unit(10 + i, -1.0, checks=no) for i in range(4)]
    rows = {(r["family"], r["confirmation"]): r for r in perf.incremental(units, CFG)}
    row = rows[("F", "market_now")]
    assert row["base"] == {"n": 8, "mean_net_r": 0.0, "sample": "enough to judge"}
    assert row["passed"]["mean_net_r"] == 1.0 and row["failed"]["mean_net_r"] == -1.0
    assert row["delta_mean_net_r"] == 1.0 and row["verdict"] == "adds value"
    assert ("ALL", "market_now") in rows
    small = perf.incremental([unit(1, 1.0, checks=yes), unit(2, -1.0, checks=no)], CFG)[0]
    assert small["delta_mean_net_r"] is None and small["passed"]["sample"].startswith("too few to judge")


def test_t2642_matrix_dimensions():
    units = [unit(1, 1.0, regime="RANGE", checks={"market_now": {"passed": True}}),
             unit(2, -1.0, family="G", provenance="MODELLED")]
    m = perf.matrix(units, CFG)
    assert [(r["family"], r["side"], r["kind"]) for r in m["by_type"]] == [("F", "BUY", "OPTION"), ("G", "BUY", "OPTION")]
    assert {r["provenance"] for r in m["by_provenance"]} == {"REAL_OPTION", "MODELLED"}
    assert [(r["confirmation"], r["result"]) for r in m["by_confirmation"]] == [("market_now", "passed")]
    assert set(m["by_type"][0]["by_regime"]) == {"RANGE"}


def _record(idea_id, session, net, provenance="MODELLED", store="LIVE", state="STOP_HIT", family="F"):
    return {"idea_id": idea_id, "session": session, "provenance": provenance, "store_provenance": store,
            "family": family, "side": "BUY", "kind": "OPTION", "horizon": "OPTION", "symbol": "X", "tradingsymbol": "XCE",
            "timeframe_minutes": 1, "rule_version": "v1", "config_id": None, "code_commit": None,
            "signal_at": f"{session}T10:00:00+05:30", "signal_detected_at": None, "triggered_at": f"{session}T10:01:00+05:30",
            "entry": 5.0, "stop": 4.0, "targets": [6.5], "reward_risk_t1": 1.5, "regime_label": "TREND_UP", "regime": {},
            "quote": None, "confirmations": {"market_now": {"passed": net is not None and net > 0}},
            "contradictions": [], "watch_reason": None, "filter_reason": None, "backtest": None,
            "paper_status": "CLOSED" if net is not None else "NONE", "entry_fill_basis": "FALLBACK", "state": state,
            "path": ["GENERATED", state], "horizon_complete": True, "outcome": "STOP_FIRST", "exit_type": "STOP_HIT",
            "exit_at": f"{session}T10:30:00+05:30", "gross_r": None if net is None else net + 0.1, "net_r": net,
            "net_rupees_1_lot": None if net is None else net * 90, "costs_rupees_1_lot": None if net is None else 9.0,
            "mfe_r": 0.1, "mae_r": 1.0, "minutes_to_outcome": 29, "failures": ["MARKET_MOVED_AGAINST"] if net and net < 0 else [],
            "chart": None, "stages": [], "built_at": "2026-10-07T16:00:00+05:30"}


def seeded(tmp_path):
    ledger = PaperLedger(tmp_path / "ledger.sqlite3")
    days = ["2026-10-05", "2026-10-06", "2026-10-07"]
    recs = []
    for d_i, day in enumerate(days):
        recs += [_record(f"W{d_i}", day, 1.4), _record(f"L{d_i}", day, -1.1),
                 _record(f"N{d_i}", day, None, state="NEVER_TRIGGERED")]
    recs.append(_record("T0", days[0], 5.0, provenance="TEST", store="SIMULATED", state="TARGET_HIT"))
    for day in days:
        orc.write_session(ledger, day, [r for r in recs if r["session"] == day])
    with ledger.connect() as conn:   # one REPLAY row of the current rule version (the T-831 table shape it reads)
        conn.execute("CREATE TABLE IF NOT EXISTS paper_replay (rule_version_id TEXT, basis TEXT, idea_id TEXT, session TEXT,"
                     " family TEXT, side TEXT, kind TEXT, status TEXT, outcome TEXT, admitted INTEGER, net_r REAL,"
                     " gross_r REAL, net_rupees_1_lot REAL, costs_rupees_1_lot REAL, card_entry REAL, stop REAL,"
                     " target_1 REAL, entry_at TEXT, exit_at TEXT, regime_label TEXT)")
        conn.execute("INSERT INTO paper_replay VALUES ('current','REPLAY','R1','2026-10-06','F','BUY','OPTION','CLOSED',"
                     "'STOP_FIRST',1,-9.0,-8.9,-900,9,5,4,6.5,'2026-10-06T10:00:00+05:30',NULL,'TREND_UP')")
    return ledger


BACKTEST = lambda: {"state": "OK", "shown_version": "cfg1", "families": [   # noqa: E731
    {"family": "F", "side": "BUY", "trades": 400, "expectancy_rs": 12.5, "t1_rate": 0.41}]}


def test_t2642_provenances_are_never_blended(tmp_path):
    ledger = seeded(tmp_path)
    view = perf.performance_view(ledger, backtest_source=BACKTEST, cfg=CFG)
    assert view["status"] == "OK" and view["excluded"]["TEST"] == 1
    paper = view["blocks"]["PAPER_LIVE"]["overall"]
    assert paper["signals"] == 9 and paper["triggered"] == 6 and paper["closed"] == 6   # the TEST win is not in it
    assert paper["net_r_sum"] == round(3 * 1.4 - 3 * 1.1, 4)
    replay = view["blocks"]["REPLAY"]["overall"]
    assert replay["closed"] == 1 and replay["net_r_sum"] == -9.0                          # replay apart
    assert view["blocks"]["MODELLED_BACKTEST"]["families"][0]["expectancy_rs"] == 12.5     # reported, not recomputed
    rows = perf.records_view(ledger, family="F", confirmation="market_now", result="failed")
    assert rows["total"] == 3 + 3 and all(r["family"] == "F" for r in rows["items"])       # losses + never triggered
    assert perf.records_view(ledger, state="NEVER_TRIGGERED")["total"] == 3


def test_t2642_research_summary_from_the_ledger(tmp_path):
    ledger = seeded(tmp_path)
    out = perf.write_summaries(ledger, date(2026, 10, 7), backtest_source=BACKTEST, cfg=CFG)
    daily, weekly = out["daily"], out["weekly"]
    assert daily["period"] == "2026-10-07" and daily["sessions"] == ["2026-10-07"]
    assert daily["counts_by_stage"]["STOP_HIT"] == 2 and daily["counts_by_stage"]["NEVER_TRIGGERED"] == 1
    assert daily["top_failures"] == [{"code": "MARKET_MOVED_AGAINST", "plain": orc.FAILURES["MARKET_MOVED_AGAINST"],
                                      "count": 1}]
    assert daily["regime_failures"]["TREND_UP"]["losses"] == 1
    assert weekly["period"] == "2026-W41" and weekly["sessions"] == ["2026-10-05", "2026-10-06", "2026-10-07"]
    assert weekly["top_types"][0]["family"] == "F" and weekly["top_types"][0]["expectancy_r"] == 0.15
    drift = weekly["drift"][0]
    assert drift["paper_mean_net_rupees"] == 13.5 and drift["backtest_expectancy_rs"] == 12.5 and drift["drift_rupees"] == 1.0
    assert daily["changes"] == {"improved": [], "deteriorated": []}   # same mean as the earlier sessions
    assert perf.summary_view(ledger, "weekly")["period"] == "2026-W41"
    assert perf.summary_view(ledger, "daily", "2026-10-07")["status"] == "OK"
    assert perf.summary_view(ledger, "daily", "2026-10-01")["status"] == "UNAVAILABLE"
    assert daily["ai_text"] is None   # the local AI may only rephrase; nothing here comes from it


def test_t2642_routes(tmp_path):
    ledger = seeded(tmp_path)
    perf.write_summaries(ledger, date(2026, 10, 7), backtest_source=BACKTEST, cfg=CFG)
    app = FastAPI()
    app.include_router(build_router(tmp_path / "unused.sqlite3", ledger))
    client = TestClient(app)
    body = client.get("/api/ideas/performance").json()
    assert body["status"] == "OK" and body["simulated"] is True and "PAPER_LIVE" in body["blocks"]
    assert client.get("/api/ideas/performance/records", params={"state": "STOP_HIT"}).json()["total"] == 6
    assert client.get("/api/ideas/performance/summary", params={"kind": "weekly"}).json()["period"] == "2026-W41"
    assert client.get("/api/ideas/performance/summary", params={"period": "bad"}).status_code == 422
    empty = PaperLedger(tmp_path / "none.sqlite3")
    assert perf.performance_view(empty)["status"] == "UNAVAILABLE" and not empty.database_path.exists()
