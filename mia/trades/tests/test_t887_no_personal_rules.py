"""T-887 (owner 16 Oct 2026: "there should be no such personal rules (this is a market standard application)").

T-882 removed the personal 1R / daily budget / capital cap on the server; T-887 removes the Tracker code paths that still
judged a leg against a 1R (OVER_BUDGET / SKIP_SIZE, the "above_1r" advisory rule, give-back and exit slip in account R,
the DAILY_BUDGET_LOW / DAILY_BUDGET_USED alerts). Even when an older Orchestrator still serves a 1R, nothing personal is
produced. The facts stay: risk at the stop and per lot, open risk, realised net, a trade's OWN R multiple.
"""
from __future__ import annotations

import json
import re
from datetime import timedelta

from trades.personal_trades import ALERT_CLASS, EVENT_TYPES, PersonalConfig

from trades.personal_rules import peak_give_back, sizing_for
from trades.tests.test_personal_trades import NOW, fill, kite_row, run, scenario, setup, sync  # noqa: F401

PERSONAL = re.compile(r"\b1R\b|OVER_BUDGET|SKIP_SIZE|DAILY_BUDGET|daily (loss )?budget|above_1r|capital cap", re.I)
# an older Orchestrator that still serves a personal 1R / daily R: the Tracker must not use it
OLD_BUDGET = {"one_r": 3000.0, "daily_limit_r": 2, "daily_budget_rupees": 6000.0, "equity": 150000.0}


def test_sizing_is_facts_only_even_when_a_1r_is_passed():
    """One lot risks 46.75 x 65 = 3,038.75 at the entry stop: the old code said SKIP_SIZE "one lot is above 1R"."""
    base = {"levels": {"stop": 73.25}, "avg_price": 120.0, "quantity": 650, "lot_size": 65, "kind": "OPTION"}
    s = sizing_for({**base, "risk": {"one_r": 1000.0}})
    assert s == {"risk_at_stop": round(46.75 * 650, 2), "one_lot_risk": round(46.75 * 65, 2)}
    assert not PERSONAL.search(json.dumps(s))


def test_give_back_is_rupees_and_percent_of_the_peak_only():
    legs = [{"status": "CLOSED", "realised": 1000.0, "costs": 50.0, "closed_at": NOW.isoformat()},
            {"status": "CLOSED", "realised": -400.0, "costs": 50.0, "closed_at": (NOW + timedelta(minutes=5)).isoformat()}]
    out = peak_give_back(legs)
    assert out["peak_realised_net"] == 950.0 and out["given_back_from_peak"] == 450.0
    assert out["given_back_pct_of_peak"] == 47.4 and out["give_back_reason"] is None
    assert "given_back_from_peak_r" not in out and "give_back_one_r" not in out


def test_daily_budget_alerts_and_their_switch_are_gone(monkeypatch):
    monkeypatch.setenv("PERSONAL_DAILY_LIMIT_ALERT", "true")
    cfg = PersonalConfig()
    assert not hasattr(cfg, "daily_limit_alert") and not hasattr(cfg, "budget_refresh_seconds")
    assert not {"DAILY_BUDGET_LOW", "DAILY_BUDGET_USED"} & set(EVENT_TYPES) & set(ALERT_CLASS)
    assert "DAILY_BUDGET_USED" not in ALERT_CLASS and "DAILY_BUDGET_LOW" not in ALERT_CLASS


def test_open_leg_above_an_old_1r_gets_no_personal_flag_rule_or_r_and_the_budget_is_not_read(setup, monkeypatch):
    """700 x (51 - 42) = 6,300 at the stop against an (old) 1R of 3,000: the old code flagged OVER_BUDGET / SKIP_SIZE,
    listed "above_1r" (= 2.10 R) and printed account R. Now only the facts, and /risk-budget is never asked."""
    monkeypatch.setenv("PERSONAL_DAILY_LIMIT_ALERT", "true")
    tracker, upstream, _ = setup
    upstream.budget = dict(OLD_BUDGET)
    run(sync(upstream, tracker, NOW))
    upstream.ltp = 41.0                                            # through the stop: STOP_HIT with the loss text
    run(sync(upstream, tracker, NOW + timedelta(minutes=1)))
    body = tracker.positions(NOW, "all")
    item = body["items"][0]
    assert item["sizing"] == {"risk_at_stop": 6300.0, "one_lot_risk": 3150.0}
    assert "one_r" not in item["risk"] and item["risk"]["rupees_to_stop"] == 6300.0
    assert "risk_at_stop_r" not in (item.get("risk_now") or {})
    assert "above_1r" not in [r["rule"] for r in item["verdict"]["rules_broken"]]
    assert not PERSONAL.search(json.dumps(body)), PERSONAL.search(json.dumps(body))
    assert not PERSONAL.search(json.dumps(upstream.inbox))
    assert upstream.count("/api/orchestrator/risk-budget") == 0


def test_realised_loss_past_an_old_daily_budget_raises_no_daily_budget_alert(setup, monkeypatch):
    """Realised -2,800 net of charges against an old daily budget of 2 x 1,000: the old code raised DAILY_BUDGET_USED
    (CRITICAL) and DAILY_BUDGET_LOW when the switch was on. The day block keeps the facts (realised net, open risk)."""
    monkeypatch.setenv("PERSONAL_DAILY_LIMIT_ALERT", "true")
    tracker, upstream, _ = setup
    if hasattr(tracker.cfg, "daily_limit_alert"):
        tracker.cfg.daily_limit_alert = True
    upstream.budget = {"one_r": 1000.0, "daily_limit_r": 2, "equity": 100000.0}
    t = [NOW, NOW + timedelta(minutes=5)]
    scenario(upstream, [kite_row(350, 51.0, 52.0)], [fill("BUY", 350, 51.0, t[0], "a")])
    run(sync(upstream, tracker, t[0]))
    scenario(upstream, [kite_row(0, 0.0, 43.0, realised=-2800.0)],
             [fill("BUY", 350, 51.0, t[0], "a"), fill("SELL", 350, 43.0, t[1], "b")])
    run(sync(upstream, tracker, t[1]))
    run(sync(upstream, tracker, t[1] + timedelta(minutes=1)))
    assert not [e for e in upstream.inbox if e["event_type"].startswith("DAILY_")]
    day = tracker.positions(NOW)["day"]
    assert day["realised"] == -2800.0 and day["budget"]["realised_net"] < -2800.0
    assert day["budget"]["open_risk"] == 0.0
    for key in ("one_r", "daily_limit_r", "daily_budget", "remaining", "one_r_available", "used_pct",
                "daily_budget_pct_of_base", "given_back_from_peak_r", "give_back_one_r"):
        assert key not in day["budget"] and key not in day, key
    assert not PERSONAL.search(json.dumps(day))


def test_the_tracker_never_reads_the_warning_only_daily_loss_limit():
    """T-2509 (owner 31 Oct 2026): the daily-loss limit only colours the Desk's Room today (D-006). The Tracker raises
    no alert from it and never reads it: no Tracker source names the limit, its route or the risk-day room block."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    hits = [p.name for p in root.glob("*.py")
            if re.search(r"room_today|ui-prefs/day-loss|day_loss_rupees", p.read_text(encoding="utf-8"))]
    assert hits == []
    assert not [e for e in EVENT_TYPES if "LOSS_LIMIT" in e or "ROOM" in e]
