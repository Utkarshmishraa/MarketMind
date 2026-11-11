"""T-3092 / T-3093 (owner decision 6 Nov 2026, reversing T-2953 and T-2014; docs/DECISIONS.md): every new idea notifies with
sound and banner whatever its verification, which the alert states in plain words; no count blocks an idea; a stated
exposure fact replaces the same-side limit. Ideas and times are SIMULATED (fixed clock via ``at``); no Kite, no orders.
Each test fails on the code before the change."""
from __future__ import annotations

from datetime import datetime, timezone

from ideas import alert_budget
from ideas.alerts import facts, feed, service
from ideas.ideas import desk_action, direction_arbiter, idea_rank, policy
from ideas.tests.test_monitor_links import at
from ideas.tests.test_t2014_side_cap_and_direction import _config, _inbox, _option, _save, store  # noqa: F401

NOW = datetime(2026, 11, 6, 5, 0, tzinfo=timezone.utc)   # 10:30 IST
CFG = alert_budget.load_config()


def _row(kind="IDEA", status="PENDING_APPROVAL", **pay) -> dict:
    return {"event_id": f"e-{kind}-{status}", "source": "IDEAS", "category": "OPTION_IDEA", "status": status, "symbol": "NIFTY",
            "title": f"{kind} · NIFTY 24500 CE", "event_at": NOW.isoformat(),
            "payload": {"event_type": kind, "idea_id": "i1", "kind": "OPTION", "side": "BUY",
                        "contract": {"tradingsymbol": "NIFTY26N1724500CE", "option_type": "CE", "display_name": "NIFTY 24500 CE"},
                        **pay}}


def test_a_new_unverified_idea_is_action_tier_and_names_its_status():
    fact = facts.from_inbox(_row("IDEA"), CFG, NOW)
    assert fact.severity == "action" and fact.entry            # old: info (no sound, no banner, not counted)
    assert fact.detail["verification"]["ready"] is False
    assert fact.detail["verification"]["text"].startswith("Not verified: ")
    assert fact.detail["label"] == "NIFTY 24500 CE"


def test_its_entry_being_reached_is_action_tier_too():
    fact = facts.from_inbox(_row("ACTIVATED"), CFG, NOW)
    assert fact.severity == "action" and fact.detail["verification"]["text"].startswith("Not verified: ")


def test_an_information_only_or_held_entry_still_raises_its_alert_and_says_why():
    market = facts.from_inbox(_row("ACTIVATED", "ALERT_ONLY", detail={"market_now": {"held": True, "label": "Against the market now"}}), CFG, NOW)
    assert market.severity == "action" and "Against the market now" in market.detail["verification"]["text"]   # old: None
    held = facts.from_inbox(_row("IDEA", "HELD_BACKTEST", backtest_hold={"reason": "loses"}), CFG, NOW)
    assert held.severity == "action" and "held by the backtest" in held.detail["verification"]["text"]         # old: None


def test_a_held_follow_up_and_a_decided_entry_stay_out():
    assert facts.from_inbox(_row("TARGET_1_HIT", "HELD_BACKTEST"), CFG, NOW) is None
    assert facts.from_inbox(_row("IDEA", "LAPSED"), CFG, NOW) is None     # a backfill of history is no new alert


def test_a_ready_idea_is_distinct():
    fact = desk_action.fact_of(_row("ACTIVATED"), NOW)
    assert fact.kind == "READY_TO_TAKE" and fact.severity == "action"
    assert fact.detail["verification"] == {"ready": True, "text": "Ready, verified"}


def test_the_alert_says_the_status_of_the_desk_row_now():
    assert desk_action.alert_verification("IDEA", {"desk_action": "TAKE"}, None)["text"] == "Ready, verified"
    said = desk_action.alert_verification("ACTIVATED", {"desk_action": "WATCH", "watch_reason": "No live price"}, None)
    assert said == {"ready": False, "text": "Not verified: No live price"}
    gone = desk_action.alert_verification("READY_TO_TAKE", {"desk_action": "WATCH", "watch_reason": "Premium ran"}, None)
    assert gone["text"] == "No longer ready: Premium ran"


def test_tier_of_every_idea_notification_is_action_held_or_not():
    for kind in ("IDEA", "NEW_IDEA", "ACTIVATED", "READY_TO_TAKE"):
        assert alert_budget.tier_of({"category": "STOCK_IDEA", "idea_id": "i", "event_type": kind}, CFG) == "action"
    assert alert_budget.tier_of({"category": "OPTION_IDEA", "idea_id": "i", "event_type": "IDEA_EXPIRED"}, CFG) == "info"


def test_ideas_never_push_your_trades_into_flood_mode():
    ideas = [{"category": "OPTION_IDEA", "idea_id": str(n), "event_type": "IDEA", "event_at": NOW.isoformat()} for n in range(30)]
    stats = alert_budget.compute_stats(ideas, NOW, CFG)
    assert stats["by_tier"]["action"] == 30 and stats["flood"] is False       # counted, and no flood silence


def test_a_pending_entry_alert_and_a_ready_alert_reach_the_feed(store):
    with store.connect() as conn:
        service.report_inbox_row(conn, _row("IDEA"), NOW)
        service.report_in(conn, desk_action.fact_of(_row("ACTIVATED"), NOW), NOW)
        rows = feed.service_only(conn, NOW)
    assert {r["event_type"] for r in rows} == {"IDEA", "READY_TO_TAKE"}       # old: neither row existed in the feed
    assert all(r["name"] for r in rows)


def test_one_notification_per_idea_per_event():
    fact = facts.from_inbox(_row("IDEA"), CFG, NOW)
    assert fact.alert_id == facts.from_inbox({**_row("IDEA"), "event_id": "again"}, CFG, NOW).alert_id


def test_a_fourth_bullish_idea_is_approvable_and_raises_its_alert(store, monkeypatch):
    _config(monkeypatch)
    ces = [_option(n, side="CE") for n in range(1, 5)]
    _save(store, *ces)
    etype, status, title, payload = _inbox(store, ces[3].idea_id)[0]
    assert status == "PENDING_APPROVAL" and "SIDE CAP" not in title           # old: ALERT_ONLY, "SIDE CAP"
    assert "side_cap" not in payload
    with store.connect() as conn:
        rows = service.read(conn, open_only=False, limit=50)
    assert ces[3].idea_id in {r["idea_id"] for r in rows if r["severity"] == "action"}
    with store.connect() as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "idea_side_cap" not in tables                                       # a new store no longer makes it


def test_exposure_is_stated_never_a_gate():
    live = [{"idea_id": str(n), "kind": "OPTION", "side": "BUY", "option_type": "CE"} for n in range(5)]
    live.append({"idea_id": "pe", "kind": "OPTION", "side": "BUY", "option_type": "PE"})
    held = [{"tradingsymbol": "SBIN26NOV800CE", "side": "BUY"}, {"tradingsymbol": "X26NOV100CE", "side": "BUY", "closing": True}]
    facts_of = direction_arbiter.exposure_of(live, held)
    assert facts_of["4"]["text"] == "5th bullish idea open now; you hold 1 bullish position: these tend to win or lose together."
    assert facts_of["pe"]["text"] == "1st bearish idea open now."


def test_the_order_is_one_pure_function_of_config_weights_and_not_quality():
    weights = CFG["idea_flow"]["rank_weights"]
    ready, cheap, plain = ({"verified": True}, {"low_cost": True}, {})
    assert idea_rank.rank_of(ready, weights) > idea_rank.rank_of(cheap, weights) > idea_rank.rank_of(plain, weights)
    assert idea_rank.rank_of({"shown_last": True}, weights) < idea_rank.rank_of(plain, weights)
    assert idea_rank.rank_of({"low_cost": True}, {"low_cost": 2.5}) == 2.5
    # evidence review: nothing else orders them, except (owner 12 Nov 2026, T-3310) a setup on the nightly paper priority list,
    # the one input with a measured record behind it (backtest/research/priority.py), labelled with that evidence
    assert set(idea_rank.INPUTS) == {"priority", "verified", "low_cost", "shown_last"}
    assert idea_rank.rank_of({"priority": True}, weights) > idea_rank.rank_of(ready, weights)


def test_tier_and_rank_are_stamped_when_the_alert_fires_and_late_entries_are_labelled():
    late = datetime(2026, 11, 6, 9, 5, tzinfo=timezone.utc)                   # 14:35 IST
    stock = _row("IDEA")
    stock["symbol"] = stock["payload"]["symbol"] = "RELIANCE"   # T-3147: a late NIFTY or BANKNIFTY idea is not pushed last
    stock["payload"]["contract"] = {**stock["payload"].get("contract", {}), "underlying": "RELIANCE"}
    fact = facts.from_inbox({**stock, "event_at": late.isoformat()}, CFG, late)
    fired = fact.detail["fired"]
    assert fired["tier"] == "action" and fired["inputs"]["shown_last"] is True and fired["note"].startswith("Shown last")
    early = facts.from_inbox(_row("IDEA"), CFG, NOW).detail["fired"]
    assert early["inputs"]["shown_last"] is False and early["rank"] > fired["rank"]
    assert desk_action.fact_of(_row("ACTIVATED"), NOW).detail["fired"]["inputs"]["verified"] is True


def test_a_missing_count_limit_key_means_off():
    assert policy.fno_count_limits({"notifications": {}}) is False            # old: True, the caps came back on
    assert policy.equity_count_limits({"notifications": {}}) is False


def test_the_flow_values_reach_the_browser_from_config():
    assert alert_budget.public_policy(CFG, NOW)["idea_flow"] == {"window_seconds": 300.0, "rings_per_window": 6}
    assert at("10:00") is not None
