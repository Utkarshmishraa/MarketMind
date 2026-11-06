"""T-3100 (owner 6 Nov 2026, "why many says not tested and watch only, we should fix it"): the register says for every
family what was tested, why not, and the next step. Fails on the old code: the register read only the long-run rows, so a
family with hundreds of recent modelled trades read "no backtest cell", and it carried no status. Fixtures; a label only:
nothing here changes a proof rule or a verdict."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import backtest_summary, strategy_register as sr

RECENT_ROW = {"family": "INTRADAY_BREAKOUT", "side": "CE", "basis": "RECENT_ONLY", "trades": 405, "expectancy_rs": 402.87,
              "t1_rate": 0.3, "sessions": 16, "enough": False, "minimum": {"min_trades": 200, "min_sessions": 40},
              "window": {"sessions": 60}, "certification": "NOT_CERTIFIED", "owner_go_live": {"switch": "OFF"}}
LONG_ROW = {"family": "STAGED_BREAKOUT", "side": "CE", "trades": 1755, "expectancy_rs": -293.2, "t1_rate": 0.13,
            "certification": "NOT_CERTIFIED", "from_session": "2016-10-18", "to_session": "2024-08-01"}
SUMMARY = {"state": "OLDER_VERSION", "families": [LONG_ROW], "recent_only_families": [RECENT_ROW],
           "older_note": "built for an older version"}


def rows(summary=SUMMARY) -> dict:
    return {r["family"]: r for r in sr.build(backtest=lambda: summary)["families"]}


def test_a_recent_only_family_shows_its_figures_and_the_owners_data_step():
    row = rows()["INTRADAY_BREAKOUT"]
    assert row["backtest"]["state"] == "RECENT_ONLY"
    side = row["backtest"]["sides"][0]
    assert (side["trades"], side["sessions"], side["basis"]) == (405, 16, "RECENT_ONLY")
    status = row["test_status"]
    assert status["state"] == sr.RECENT and "recent sessions only" in status["why"]
    assert "NSE F&O bhavcopy" in status["owner"] and status["owner"] == status["next"]
    assert row["stage"] == sr.UNCALIBRATED             # a recent-only row never certifies anything


def test_each_equity_family_names_the_cash_market_files():
    summary = {**SUMMARY, "recent_only_families": [{**RECENT_ROW, "family": "BREAKOUT", "side": "SELL"}]}
    assert "NSE CM bhavcopy" in rows(summary)["BREAKOUT"]["test_status"]["owner"]


def test_a_long_run_family_on_older_rules_clears_by_itself_and_says_why_it_cannot_pass():
    status = rows()["STAGED_BREAKOUT"]["test_status"]
    assert status["state"] == sr.LONG_RUN and status["next_short"] == "Rebuild running" and status["owner"] is None
    assert "older version" in status["why"] and "published research" in status["why"]


def test_a_family_new_in_this_version_waits_for_the_rebuild():
    status = rows()[sr.ENGINE_FAMILY]["test_status"]
    assert status["state"] == sr.WAITING and "rebuild" in status["next"]


def test_a_finished_run_without_trades_does_not_blame_the_rebuild():
    current = {"state": "OK", "families": [LONG_ROW], "recent_only_families": []}
    assert rows(current)[sr.ENGINE_FAMILY]["test_status"]["state"] == sr.NO_TRADES


def test_the_index_plan_says_it_has_no_replay_engine_and_off_says_off():
    got = rows()
    assert got["INDEX_LEVELS"]["test_status"]["state"] == sr.NO_ENGINE
    assert "no replay engine" in got["INDEX_LEVELS"]["test_status"]["why"]
    assert got["POSITIONAL_FOLLOWUP"]["test_status"]["state"] == sr.SWITCHED_OFF


def test_a_watched_rule_says_watched_and_a_silent_one_says_why():
    got = {r["family"]: r for r in sr.build(backtest=lambda: SUMMARY, research=lambda: {"S01_ORB": {"s01-orb-1": {"decisions": 9}}},
                                            observed=lambda: {"S01_ORB": {"observed": 3, "outcomes": {"n": 0}}})["families"]}
    assert got["S01_ORB"]["test_status"]["short"] == "Watched live only"
    silent = got["S02_TREND_PULLBACK"]["test_status"]
    assert silent["state"] == sr.WATCH_ONLY and "15-minute trend" in silent["why"]


def test_the_status_text_carries_no_code_or_hash():
    for row in rows().values():
        status = row["test_status"]
        text = " ".join(str(status[k]) for k in ("short", "why", "next", "next_short"))
        assert "@" not in text and "UNCALIBRATED" not in text and "HOLD" not in text


def test_the_route_reads_the_pages_one_kept_answer(tmp_path, monkeypatch):
    async def kept():
        return SUMMARY
    monkeypatch.setattr(backtest_summary, "kept_page_summary", kept)
    app = FastAPI()
    app.include_router(sr.build_router(tmp_path / "trading.sqlite3"))
    body = TestClient(app).get("/api/ideas/strategy-register").json()
    row = next(r for r in body["families"] if r["family"] == "INTRADAY_BREAKOUT")
    assert row["backtest"]["state"] == "RECENT_ONLY" and row["test_status"]["state"] == sr.RECENT
