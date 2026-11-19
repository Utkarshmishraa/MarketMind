"""T-3774: the research notebook, one register of every rule the library tested or waits to test, from the library's own
body: hypothesis, source, data window, costs, trades, net after costs, grade, the library's holdout count and the next step.
SIMULATED library body (the shape backtest.research_rules.view() serves); no files, no clock. Fails on the old code (no
notebook): the page could only list the rules the library had graded, with no window, cost words, verdict or search."""
from __future__ import annotations

from ideas import research_notebook as nb


def rule(name, title, tier=None, state="OK", *, n=120, mean=0.2, win=55.0, span=("2018-01-01", "2024-04-25"), reasons=None,
         universe=("BANKNIFTY",), costs="futures"):
    line = {"tier": tier, "primary": {"n": n, "win_pct": win, "mean": mean, "t": 3.2}, "forward": {"n": 3},
            "cost_words": f"gross +0.2 % a trade, cost 0.02 % ({costs})", "evidence_reasons": reasons or []}
    return {"name": name, "title": title, "ticket": "T-1", "state": state, "reason": None if state == "OK" else f"{state} because",
            "status": "NOT CERTIFIED", "universe": list(universe), "timeframe": "5minute", "sides": "long", "costs": costs,
            "registered": "2026-11-08", "development": {"span": list(span) if span else None, "sessions": 1556, "symbols": 1, "signals": n},
            "forward": {"signals": 3}, "tiers": {"signal": line} if tier else {}, "lines": {}}


LIBRARY = {"state": "OK", "session": "2026-11-18", "built_at": "2026-11-18T15:39:17+00:00", "tries_counted": 1000,
           "fo_stock_universe": {"basis": "POINT_IN_TIME_FO_MEMBERSHIP"},
           "development": {"holdout": "never read", "holdout_from": "2024-04-30",
                           "holdout_reads": [{"window": "PREREGISTERED_STUDIES", "reads": 11, "words": "holdout spent on 2026-11-05 by T-2736"},
                                             {"window": "BACKTEST_HOLDOUT", "reads": 2, "words": "holdout spent on 2026-11-14"}]},
           "rules": [rule("R_NO", "Gap fade on stocks", "NO EDGE", universe=("FNO_STOCKS",), mean=-0.1,
                          reasons=["not most neighbours>0", "t 1.1 below 2"]),
                     rule("MY_X", "My strategy (live): BANKNIFTY calls, trend up", "SMALL EDGE"),
                     rule("R_PRO", "Overnight drift", "PROVEN", mean=0.4),
                     rule("R_WAIT", "Expiry fade", None, "WAITING_BUDGET"),
                     rule("R_NA", "Contract by IV", None, "UNAVAILABLE", span=None, universe=()),
                     rule("CONTROL_1", "No-signal control", None, "CONTROL")]}


def test_every_rule_is_a_row_with_its_window_costs_result_and_grade_proven_first_controls_left_out():
    out = nb.build(LIBRARY)
    assert out["state"] == "OK" and out["count"] == 5
    assert [r["key"] for r in out["rows"]] == ["R_PRO", "MY_X", "R_NO", "R_NA", "R_WAIT"]   # grade, then name; ungraded last
    pro = out["rows"][0]
    assert (pro["grade_word"], pro["trades"], pro["mean_net_pct"], pro["win_pct"]) == ("Proven", 120, 0.4, 55.0)
    assert pro["window"] == {"from": "2018-01-01", "to": "2024-04-25", "sessions": 1556} and "cost 0.02 % (futures)" in pro["costs"]
    assert pro["scope"] == "BANKNIFTY" and pro["source"] == nb.SOURCE_LIBRARY and pro["forward_trades"] == 3
    assert out["rows"][1]["source"] == nb.SOURCE_LIVE


def test_a_dead_idea_stays_visible_with_why_and_an_ungraded_rule_says_what_it_waits_for():
    rows = {r["key"]: r for r in nb.build(LIBRARY)["rows"]}
    dead = rows["R_NO"]
    assert dead["grade_word"] == "No edge yet" and "do not test it again" in dead["verdict"] and dead["scope"] == "F&O stocks"
    assert dead["next_step"] == "not most neighbours>0"             # the library's own first reason
    assert rows["R_WAIT"]["grade"] is None and rows["R_WAIT"]["verdict"].startswith("Not graded yet")
    assert rows["R_NA"]["window"] is None and rows["R_NA"]["verdict"] == "Cannot be tested yet."


def test_the_holdout_is_the_librarys_own_count_and_the_gap_is_said():
    out = nb.build(LIBRARY)
    assert out["holdout"]["reads"] == 13 and out["holdout"]["state"] == "never read" and out["holdout"]["from"] == "2024-04-30"
    assert {w["window"]: w["reads"] for w in out["holdout"]["windows"]} == {"PREREGISTERED_STUDIES": 11, "BACKTEST_HOLDOUT": 2}
    assert any("per rule" in g for g in out["gaps"]) and "RESEARCH" in out["label"] and out["orders"].startswith("none")
    assert out["counts"] == {"Proven": 1, "Small edge": 1, "No edge yet": 1, "Not graded": 2}


def test_search_text_carries_the_words_a_trader_would_type_and_no_ticket_number():
    rows = {r["key"]: r for r in nb.build(LIBRARY)["rows"]}
    assert "gap fade" in rows["R_NO"]["search"] and "no edge" in rows["R_NO"]["search"]
    assert "banknifty" in rows["MY_X"]["search"] and "t-1" not in rows["MY_X"]["search"]
    assert not any("ticket" in r for r in rows.values())


def test_the_decay_monitors_state_is_said_in_words_never_as_a_switch():
    def with_decay(state):
        r = rule("R_PRO", "Overnight drift", "PROVEN")
        r["tiers"]["signal"]["decay"] = {"state": state}
        return nb.build({**LIBRARY, "rules": [r]})["rows"][0]["decay"]
    assert with_decay("OK") == "No decay warning"
    assert with_decay("DECAY WARNING").startswith("Decay warning: its forward results fell")
    assert with_decay("NO CONTROL").startswith("Not watched")
    assert nb.build(LIBRARY)["rows"][0]["decay"] is None      # a line the monitor has not judged says nothing


def test_no_ticket_number_reaches_a_served_word():
    """The library's own reasons name tickets ('night 3 (T-3634: the heaviest rules ...)'); none is served."""
    lib = {**LIBRARY, "rules": [{**rule("R_WAIT", "Expiry fade", None, "WAITING_BUDGET"),
                                 "reason": "scheduled for night 3 of the next 7 (T-3634: the heaviest rules spread across nights)"}]}
    out = nb.build(lib)
    assert out["rows"][0]["next_step"] == "scheduled for night 3 of the next 7 (the heaviest rules spread across nights)"
    assert not any("T-3" in str(v) for v in out["rows"][0].values())
    assert all("words" not in w for w in out["holdout"]["windows"])


def test_a_library_that_has_not_run_is_unavailable_with_its_reason_never_an_empty_register():
    out = nb.build({"state": "UNAVAILABLE", "reason": "the night has not run"})
    assert out["state"] == "UNAVAILABLE" and out["reason"] == "the night has not run" and out["rows"] == []
    assert nb.build(None)["state"] == "UNAVAILABLE"


def test_the_backtest_view_serves_the_notebook_tab_slim_beside_the_library(tmp_path):
    import asyncio

    import httpx
    from fastapi import FastAPI

    from ideas import backtest_view as bv
    view = bv.BacktestView(tmp_path / "t.sqlite3", None, summary=lambda: {"state": "UNAVAILABLE", "reason": "no cache"},
                           research=lambda: LIBRARY)
    api = FastAPI()
    api.include_router(bv.build_router(tmp_path / "t.sqlite3", view=view))

    async def get(path):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://x") as c:
            return await c.get(path)
    body = asyncio.run(get("/api/ideas/backtest/view/notebook")).json()
    assert body["tab"] == "notebook" and body["notebook"]["count"] == 5 and "research_rules" not in body   # old: a 404 tab
    assert asyncio.run(get("/api/ideas/backtest/view/nope")).status_code == 404
