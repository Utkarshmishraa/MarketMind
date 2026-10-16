"""Review S6 (8 Oct 2026): GET /api/orchestrator/personal/summary gives AIAD's trade desk a compact, read-only,
advisory summary of the user's own trades: counts, realised gross/net/charges, open legs with R now and the advisory
rules broken, exit sources, today's 1R and daily budget. Nothing outside the projection (fills, ids, account) leaves."""
from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator.personal_summary_router import build_router, summarise, summarise_past_day

BODY = {"as_of": "2026-10-08T06:00:00+00:00",
        "day": {"date": "2026-10-08", "trades": 2, "open_legs": 1, "entries_today": 3, "entries_limit": 10, "wins": 1,
                "losses": 1, "realised": 450.0, "unrealised": -120.0, "costs": 95.5, "closed_gross": 400.0,
                "closed_net": 304.5},
        "items": [
            {"id": "a", "status": "CLOSED", "name": "SIM 22550 PE", "kind": "OPTION", "side": "BUY",
             "closed_at": "2026-10-08T05:00:00+00:00", "realised": 700.0, "exit_source": "USER",
             "instrument_token": 12345, "fills": [{"order_id": "SIM-ORDER-1", "trade_id": "SIM-T-1"}]},
            {"id": "b", "status": "CLOSED", "name": "SIM 22600 CE", "kind": "OPTION", "side": "BUY",
             "closed_at": "2026-10-08T05:30:00+00:00", "realised": -300.0, "exit_source": "BROKER_SQUARE_OFF"},
            {"id": "c", "status": "OPEN", "name": "SIM 22500 CE", "kind": "OPTION", "side": "BUY", "quantity": 75,
             "lots": 1, "avg_price": 120.0, "ltp": 118.4, "unrealised": -120.0, "levels": {"stop": 101.0},
             "risk_now": {"stop": 101.0, "r_multiple_now": -0.08, "risk_at_stop": 1550.0, "risk_at_stop_r": 1.55},
             "verdict": {"action": "HOLD", "rules_broken": [{"rule": "above_1r", "text": "risk at the stop 1.55R",
                                                              "source": "personal_rules"}]},
             "account": {"api_key": "SIM-never-passed-on"}}]}
RISK = {"one_r": 1002.59, "daily_limit_r": 3, "daily_budget": 3007.77, "realised_net": 304.5, "open_risk": 1550.0,
        "used": 1245.5, "remaining": 1762.27, "used_pct": 41.4, "enforcement": "ADVISORY", "blocking": False,
        "unavailable": {}, "legs": [{"name": "SIM 22500 CE"}], "method": "long text not needed"}


def test_summary_has_counts_money_open_legs_rules_exit_sources_and_the_advisory_budget():
    s = summarise(BODY, RISK)
    assert s["available"] is True and "ADVISORY" in s["label"] and "never places" in s["label"]
    d = s["day_totals"]
    assert (d["completed_trades"], d["open_legs"], d["closed_realised_gross"], d["closed_charges"],
            d["closed_realised_net"]) == (2, 1, 400.0, 95.5, 304.5)
    assert s["exit_source_counts"] == {"USER": 1, "BROKER_SQUARE_OFF": 1}
    leg = s["open_legs"][0]
    assert leg["r_multiple_now"] == -0.08 and leg["current_stop"] == 101.0 and "risk_at_stop_r" not in leg   # T-887
    assert leg["rules_broken_advisory"] == [{"rule": "above_1r", "text": "risk at the stop 1.55R"}]
    assert leg["position"] == "long (bought)"
    assert [c["realised_gross"] for c in s["closed_legs_latest"]] == [-300.0, 700.0]       # latest first
    # T-887: facts only, even when an old risk-day body still carries a 1R and a daily budget
    assert s["risk_today"]["realised_net"] == 304.5 and s["risk_today"]["open_risk"] == 1550.0
    assert not {"one_r", "daily_limit_r", "daily_budget", "remaining", "used_pct"} & set(s["risk_today"])
    assert s["risk_today"]["enforcement"] == "ADVISORY" and "legs" not in s["risk_today"]
    text = json.dumps(s)
    for leaked in ("SIM-never-passed-on", "api_key", "order_id", "trade_id", "SIM-ORDER-1", "instrument_token", "HOLD"):
        assert leaked not in text


def test_past_day_summary_uses_date_filtered_closed_trade_figures():
    day = "2026-10-07"
    past = summarise_past_day({"from": day, "to": day, "items": [
        {"id": "hidden", "name": "SIM NIFTY CE", "kind": "OPTION", "side": "BUY", "exit_at": f"{day}T10:00:00+05:30",
         "gross_pnl": 150.0, "net_pnl": 120.0, "r_multiple": 0.5},
        {"id": "hidden-2", "name": "SIM NIFTY PE", "kind": "OPTION", "side": "BUY", "exit_at": f"{day}T11:00:00+05:30",
         "gross_pnl": -50.0, "net_pnl": -80.0, "r_multiple": -0.2}]}, day)

    assert past["date"] == day and past["day_totals"] == {
        "completed_trades": 2, "wins": 1, "losses": 1, "unknown_net": 0,
        "closed_realised_gross": 100.0, "closed_realised_net": 40.0}
    text = json.dumps(past)
    assert "hidden" not in text and "SIM NIFTY" in text and "current risk-day budget" in past["note"]


def _client(body, reason=None, risk=(RISK, None)):
    async def fetch(_url):
        return body, reason

    async def risk_fn(_body):
        return risk

    app = FastAPI()
    app.include_router(build_router("http://127.0.0.1:8002", fetch=fetch, risk=risk_fn))
    return TestClient(app)


def test_route_is_read_only_and_says_unknown_honestly():
    d = _client(BODY).get("/api/orchestrator/personal/summary").json()
    assert d["available"] is True and d["mode"] == "READ_ONLY" and d["day_totals"]["completed_trades"] == 2
    gone = _client(None, "Trade Tracker unreachable (ConnectError)").get("/api/orchestrator/personal/summary").json()
    assert gone == {"available": False, "reason": "Trade Tracker unreachable (ConnectError)", "label": gone["label"],
                    "mode": "READ_ONLY"}
    no_risk = _client(BODY, risk=(None, "risk budget unavailable (RuntimeError)")).get(
        "/api/orchestrator/personal/summary").json()
    assert no_risk["risk_today"] == {"available": False, "reason": "risk budget unavailable (RuntimeError)",
                                     "enforcement": "ADVISORY"}
    assert summarise({"items": None}, RISK)["available"] is False


def test_t613_budget_is_the_trackers_day_budget_and_the_route_skips_the_risk_day_read():
    budget = {**RISK, "realised_net": 19493.0, "used": 0.0, "remaining": 3007.77, "used_pct": 0.0}
    body = {**BODY, "day": {**BODY["day"], "budget": budget}}
    s = summarise(body, RISK)
    assert (s["risk_today"]["used"], s["risk_today"]["realised_net"]) == (0.0, 19493.0)
    assert "remaining" not in s["risk_today"]   # T-887: no personal daily budget
    assert "today's basis" in s["risk_today"]["source"]
    assert "Orchestrator risk-day" in summarise(BODY, RISK)["risk_today"]["source"]   # fallback when missing
    d = _client(body, risk=(None, "must not be read")).get("/api/orchestrator/personal/summary").json()
    assert d["risk_today"]["used"] == 0.0 and "must not be read" not in json.dumps(d)
