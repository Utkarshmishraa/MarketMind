"""T-181 risk gate on every idea (phase 1: annotate, never hide). Limits come from config/risk.yaml."""
import copy
from pathlib import Path

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas import risk_gate
from orchestrator.ideas.store import IdeaStore
from orchestrator.risk import RiskEngine
from orchestrator.tests.test_ideas_engine import option_idea
from orchestrator.tests.test_runtime import make_settings

CONFIG, VERSION = risk_gate.load_config()
CONTRACT = {"label": "SWIGGY 27 OCT 255 PE", "lot_size": 1300, "option_type": "PE", "underlying": "SWIGGY"}
BAN_LOADED = {"date": "2026-10-01", "loaded": True, "symbols": set()}   # a ban list was loaded and bans nothing


def item(event_type="ACTIVATED", price=10.0, stop=8.1046, targets=(11.62, 13.0), at="2026-10-01T10:30:00+05:30",
         kind="OPTION", contract=CONTRACT, idea_id="i1"):
    return {"event_id": f"{idea_id}-{event_type}", "event_at": at, "category": "OPTION_IDEA",
            "payload": {"idea_id": idea_id, "event_type": event_type, "price": price, "kind": kind,
                        "detail": {"stop": stop, "targets": list(targets)}, "contract": contract}}


def ctx(day_ideas=(), loss=0.0, **extra):
    return {"day_ideas": list(day_ideas), "day_state": None if loss is None else {"daily_loss_rupees": loss,
                                                                                     "source": "test"},
            "config_version": VERSION, "ban": BAN_LOADED, **extra}


def by_name(result):
    return {c["name"]: c for c in result["checks"]}


def other(idea_id, events, kind="OPTION", silent=(), entry=20.0, lot=100):
    return {"idea_id": idea_id, "kind": kind, "symbol": idea_id.upper(), "entry": entry, "notify": True,
            "silent_events": list(silent), "contract": {"lot_size": lot},
            "events": [{"event_id": f"{idea_id}-{n}", "type": t, "at": at, "price": p, "detail": d or {}}
                       for n, (t, at, p, d) in enumerate(events)]}


def test_risk_yaml_keeps_engine_keys_and_adds_the_user_limits():
    assert CONFIG["trading"]["max_risk_per_trade_rupees"] == 1500  # user decision 5 Oct 2026
    assert CONFIG["trading"]["max_daily_loss_rupees"] == 2500
    assert CONFIG["idea_gate"]["mode"] in ("annotate", "enforce") and CONFIG["idea_gate"]["lots"] == 1
    assert RiskEngine()._config["entry"]["min_risk_reward"] == CONFIG["entry"]["min_risk_reward"]


def with_basis(basis):
    entry = {k: v for k, v in CONFIG["entry"].items() if k != "rr_basis"}
    return {**CONFIG, "entry": {**entry, **({} if basis is None else {"rr_basis": basis})}}


def rr_check(targets, basis, price=10.0, stop=9.0):
    return by_name(risk_gate.evaluate(item(price=price, stop=stop, targets=targets), ctx(), with_basis(basis)))["risk_reward"]


def test_rr_basis_default_is_t2_and_limit_unchanged():
    assert CONFIG["entry"]["rr_basis"] == "t2" and CONFIG["entry"]["min_risk_reward"] == 1.5


def test_rr_t1_basis_fails_a_one_r_option_card():
    c = rr_check((11.0, 11.5, 12.33), "t1")
    assert c["status"] == "FAIL" and c["value"] == 1.0 and "gate uses T1" in c["reason"]


def test_rr_t2_basis_passes_at_exactly_the_limit_and_shows_every_target():
    c = rr_check((11.0, 11.5, 12.33), "t2")
    assert c["status"] == "PASS" and c["value"] == 1.5 and c["limit"] == 1.5
    assert "T1 1.00, T2 1.50, T3 2.33; gate uses T2" in c["reason"]


def test_rr_t2_rounding_does_not_fail_the_threshold():
    assert rr_check((10.6666, 11.4999, 12.33), "t2")["status"] == "PASS"   # 1.4999R rounds to 1.50


def test_rr_t2_falls_back_to_the_highest_available_target_and_says_so():
    c = rr_check((11.0,), "t2")
    assert c["status"] == "FAIL" and c["value"] == 1.0 and "no T2" in c["reason"] and "T1" in c["reason"]
    c = rr_check((11.0, None, 12.5), "t2")
    assert c["status"] == "PASS" and c["value"] == 2.5 and "falls back" in c["reason"] and "T3" in c["reason"]


def test_rr_blended_is_the_mean_of_available_targets():
    c = rr_check((11.0, 11.5, 12.33), "blended")
    assert c["value"] == 1.61 and c["status"] == "PASS" and "gate uses blended" in c["reason"]
    c = rr_check((11.0, 13.33), "blended")
    assert c["value"] == 2.17 and c["status"] == "PASS"


def test_rr_missing_targets_or_bad_basis_are_unavailable_never_pass():
    assert rr_check((), "t2")["status"] == "UNAVAILABLE"
    assert rr_check((None, 11.5), "t1")["status"] == "UNAVAILABLE"
    assert rr_check((11.0, 11.5), "bogus")["status"] == "UNAVAILABLE"


def test_rr_missing_basis_key_keeps_the_old_t1_behaviour():
    assert rr_check((11.0, 11.5), None)["value"] == 1.0


def test_swiggy_card_blocks_on_reward_risk_and_rupee_risk():
    # Replay example: reward:risk 0.85 to T1 and Rs 2,464 at risk for one lot (T1 basis pinned: T-349 default is t2).
    result = risk_gate.evaluate(item(), ctx(), with_basis("t1"))
    checks = by_name(result)
    assert result["verdict"] == "BLOCK"
    assert checks["risk_reward"]["status"] == "FAIL" and checks["risk_reward"]["value"] == 0.85
    assert checks["risk_reward"]["limit"] == CONFIG["entry"]["min_risk_reward"]
    assert checks["per_trade_risk"]["status"] == "FAIL" and checks["per_trade_risk"]["value"] == 2464.02
    assert checks["per_trade_risk"]["limit"] == 1500
    assert any("Reward : risk" in r for r in result["reasons"]) and any("Risk per trade" in r for r in result["reasons"])
    assert result["config_source"]["version"] == VERSION and result["config_source"]["mode"] == CONFIG["idea_gate"]["mode"]


def test_good_idea_passes_while_quote_checks_stay_listed_as_unavailable():
    result = risk_gate.evaluate(item(price=10.0, stop=9.0, targets=(12.0,)), ctx(), CONFIG)
    checks = by_name(result)
    assert result["verdict"] == "PASS", result["reasons"]
    for name in ("bid_ask_spread", "option_volume", "option_oi", "premium_chase"):
        assert checks[name]["status"] == "UNAVAILABLE" and checks[name]["reason"] == risk_gate.QUOTE_REASON


def test_quote_checks_use_a_supplied_quote():
    quote = {"bid": 9.0, "ask": 10.0, "volume": 50, "oi": 800, "ltp": 11.5}
    result = risk_gate.evaluate(item(price=10.0, stop=9.0, targets=(12.0,)), ctx(quote=quote), CONFIG)
    checks = by_name(result)
    assert checks["bid_ask_spread"]["status"] == "FAIL" and checks["option_volume"]["status"] == "FAIL"
    assert checks["option_oi"]["status"] == "PASS" and checks["premium_chase"]["status"] == "FAIL"
    assert result["verdict"] == "BLOCK"


def test_missing_limit_is_unavailable_not_pass():
    config = copy.deepcopy(CONFIG)
    del config["trading"]["max_risk_per_trade_rupees"]
    result = risk_gate.evaluate(item(price=10.0, stop=9.0, targets=(12.0,)), ctx(), config)
    check = by_name(result)["per_trade_risk"]
    assert check["status"] == "UNAVAILABLE" and "max_risk_per_trade_rupees" in check["reason"]
    assert result["verdict"] == "UNAVAILABLE"
    assert risk_gate.evaluate(item(), ctx(), {"entry": {}})["verdict"] == "UNAVAILABLE"  # no idea_gate section


def test_exit_and_update_events_are_not_gated():
    for event_type in ("TARGET_1_HIT", "STOP_HIT", "IDEA_EXPIRED", "EXPIRY_EXIT"):
        result = risk_gate.evaluate(item(event_type=event_type), ctx(), CONFIG)
        assert result["verdict"] == "N/A" and result["checks"] == []


def test_watchlist_skips_level_checks_but_keeps_session_checks():
    result = risk_gate.evaluate(item(event_type="WATCHLIST", stop=None, targets=()), ctx(), CONFIG)
    checks = by_name(result)
    assert {checks[n]["status"] for n in ("risk_reward", "per_trade_risk", "daily_loss_remaining")} == {"N/A"}
    assert checks["last_entry_time"]["status"] == "PASS" and result["verdict"] == "PASS"


def test_session_time_rules():
    late = by_name(risk_gate.evaluate(item(price=10, stop=9, targets=(12,), at="2026-10-01T14:50:00+05:30"), ctx(), CONFIG))
    assert late["last_entry_time"]["status"] == "FAIL" and late["last_entry_time"]["limit"] == "14:45"
    early = by_name(risk_gate.evaluate(item(price=10, stop=9, targets=(12,), at="2026-10-01T09:20:00+05:30"), ctx(), CONFIG))
    assert early["opening_window"]["status"] == "FAIL" and early["opening_window"]["limit"] == "09:30"


def test_trades_per_day_counts_earlier_notified_activations_only():
    earlier = [other("a", [("ACTIVATED", "2026-10-01T09:45:00+05:30", 20, None)]),
               other("b", [("NEW_IDEA", "2026-10-01T10:00:00+05:30", 20, None)]),
               other("c", [("ACTIVATED", "2026-10-01T10:05:00+05:30", 20, None)], silent=["c-0"]),
               other("d", [("ACTIVATED", "2026-10-01T11:00:00+05:30", 20, None)]),       # after the subject
               other("e", [("NEW_IDEA", "2026-10-01T10:00:00+05:30", 20, None)], kind="EQUITY")]
    limit2 = {**CONFIG, "trading": {**CONFIG["trading"], "max_trades_per_day": 2}}   # the committed limit is 5 since 5 Oct night
    check = by_name(risk_gate.evaluate(item(price=10, stop=9, targets=(12,)), ctx(earlier), limit2))["trades_per_day"]
    assert check["value"] == 2 and check["status"] == "FAIL"
    check = by_name(risk_gate.evaluate(item(price=10, stop=9, targets=(12,)), ctx(earlier[:1]), limit2))["trades_per_day"]
    assert check["value"] == 1 and check["status"] == "PASS"


def test_cooldown_after_a_stop_today():
    stopped = [other("a", [("ACTIVATED", "2026-10-01T09:40:00+05:30", 20, None),
                           ("STOP_HIT", "2026-10-01T10:20:00+05:30", 15, None)])]
    check = by_name(risk_gate.evaluate(item(price=10, stop=9, targets=(12,)), ctx(stopped), CONFIG))["cooldown_after_stop"]
    assert check["status"] == "FAIL" and check["value"] == 10.0
    later = item(price=10, stop=9, targets=(12,), at="2026-10-01T11:00:00+05:30")
    assert by_name(risk_gate.evaluate(later, ctx(stopped), CONFIG))["cooldown_after_stop"]["status"] == "PASS"


def test_daily_loss_remaining_uses_realised_loss_and_fails_safe_when_unknown():
    subject = item(price=10, stop=9, targets=(12,), contract={"lot_size": 700})   # Rs 700 at risk
    check = by_name(risk_gate.evaluate(subject, ctx(loss=2000), CONFIG))["daily_loss_remaining"]
    assert check["status"] == "FAIL" and check["value"] == 700 and check["limit"] == 500
    check = by_name(risk_gate.evaluate(subject, ctx(loss=None, day_state_reason="Trade Tracker day state unavailable"),
                                       CONFIG))["daily_loss_remaining"]
    assert check["status"] == "UNAVAILABLE" and check["reason"] == "Trade Tracker day state unavailable"


def test_realised_loss_rebuilt_from_idea_exits():
    gate = CONFIG["idea_gate"]
    day = [other("a", [("ACTIVATED", "2026-10-01T09:40:00+05:30", 20, None),
                       ("STOP_HIT", "2026-10-01T10:00:00+05:30", 15, None)]),            # -5 x 100 = -500
           other("b", [("ACTIVATED", "2026-10-01T09:50:00+05:30", 20, None),
                       ("TARGET_3_HIT", "2026-10-01T10:10:00+05:30", 22, {"final": True})]),  # +200
           other("c", [("STOP_HIT", "2026-10-01T12:00:00+05:30", 10, None)])]            # after the subject
    subject = risk_gate.subject_from_item(item())
    assert risk_gate.realised_loss_from_ideas(subject, {"day_ideas": day}, gate, 1) == 300.0


def test_tracker_day_state_validation():
    from datetime import date
    state, reason = risk_gate.day_state_from_tracker({"trade_date": "2026-10-01", "daily_loss_rupees": 400}, date(2026, 10, 1))
    assert state["daily_loss_rupees"] == 400 and reason is None
    assert risk_gate.day_state_from_tracker(None, date(2026, 10, 1))[0] is None
    assert risk_gate.day_state_from_tracker({"trade_date": "2026-09-30", "daily_loss_rupees": 0}, date(2026, 10, 1))[0] is None


def test_equity_ideas_only_get_the_configured_equity_checks():
    result = risk_gate.evaluate(item(event_type="NEW_IDEA", kind="EQUITY", contract=None, price=100, stop=95,
                                     targets=(103,)), ctx(), CONFIG)
    assert [c["name"] for c in result["checks"]] == CONFIG["idea_gate"]["checks"]["EQUITY"]
    assert result["verdict"] == "BLOCK"   # 0.6 reward:risk


def test_a_broken_check_reports_unavailable():
    config = copy.deepcopy(CONFIG)
    config["idea_gate"]["checks"]["OPTION"] = ["risk_reward", "no_such_check"]
    config["entry"]["last_new_entry_time_ist"] = "late"
    result = risk_gate.evaluate(item(price=10, stop=9, targets=(12,)), ctx(), config)
    assert by_name(result)["no_such_check"]["status"] == "UNAVAILABLE" and result["verdict"] == "UNAVAILABLE"


def test_inbox_items_carry_the_verdict_and_config_exposes_the_limits(tmp_path: Path, monkeypatch):
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    store.save_ideas([option_idea()])   # entry 51, stop 42, T1 60 (1.0R), T2 about 1.56R, lot 350 (Rs 3,150 at risk)
    with TestClient(create_app(settings)) as client:
        items = client.get("/api/orchestrator/inbox").json()["items"]
        gate = items[0]["risk_gate"]
        assert gate["verdict"] == "BLOCK"
        checks = by_name(gate)
        assert checks["per_trade_risk"]["value"] == 3150 and checks["risk_reward"]["value"] == 1.56   # T2 basis (T-349)
        assert checks["daily_loss_remaining"]["status"] == "UNAVAILABLE"
        limits = client.get("/api/orchestrator/ideas/config").json()["risk_limits"]
        assert limits["max_risk_per_trade_rupees"] == 1500 and limits["idea_gate"]["mode"] in ("annotate", "enforce")
        assert limits["config_version"] == VERSION

        def broken(*_):
            raise RuntimeError("boom")
        monkeypatch.setattr(risk_gate, "evaluate", broken)
        response = client.get("/api/orchestrator/inbox")
        assert response.status_code == 200
        assert response.json()["items"][0]["risk_gate"]["verdict"] == "UNAVAILABLE"


def test_enforce_mode_requires_an_override_reason_to_approve_a_blocked_idea(tmp_path, monkeypatch):
    """T-198: with idea_gate.mode enforce, approving a BLOCKed idea needs a written reason; it is recorded."""
    # T-229: these fixtures are dated in the past; pin the lapse clock inside their session so the queue rules
    # (which would otherwise lapse them) do not change what this test checks.
    from orchestrator.ideas import monitor
    from datetime import datetime
    from orchestrator.ideas.series import IST
    monkeypatch.setattr(monitor, "clock", lambda: datetime(2026, 10, 5, 10, 35, tzinfo=IST))
    from fastapi.testclient import TestClient

    from orchestrator.api import create_app
    from orchestrator.ideas import risk_gate
    from orchestrator.ideas.store import IdeaStore
    from orchestrator.tests.test_runtime import make_settings

    risk, _ = risk_gate.load_config()
    assert risk["idea_gate"]["mode"] == "enforce"
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    contract = {"label": "X 27 OCT 100 CE", "lot_size": 1000, "option_type": "CE", "tradingsymbol": "X26OCT100CE"}
    store.inbox.accept(event_id="blocked-1", source="IDEAS", category="OPTION_IDEA", title="NEW IDEA · X",
                       message="SIMULATED test idea", symbol="X", event_at="2026-10-05T10:30:00+05:30",
                       payload={"idea_id": "i-blocked", "kind": "OPTION", "event_type": "IDEA", "price": 10.0,
                                "contract": contract, "detail": {"stop": 8.0, "targets": [10.5, 11.0, 12.0]}})
    with TestClient(create_app(settings)) as client:
        refused = client.post("/api/orchestrator/inbox/blocked-1/approve", json={"note": ""})
        assert refused.status_code == 409 and "override reason" in refused.json()["detail"]
        ok = client.post("/api/orchestrator/inbox/blocked-1/approve",
                         json={"override_reason": "SIMULATED: testing the override path"})
        assert ok.status_code == 200
        assert store.inbox.get("blocked-1")["decision_note"].startswith("OVERRIDE of risk gate BLOCK")


def test_fo_ban_check_unknown_when_list_not_loaded_and_fails_for_a_banned_stock(tmp_path):
    """Committee 5 Oct: an empty ban list must not read as 'nothing banned'."""
    from datetime import date
    from orchestrator.ban_list import BanListStore
    from orchestrator.ideas.risk_gate import CHECKS
    store = BanListStore(tmp_path / "ban.sqlite3")
    store.initialize()
    day = date(2026, 10, 5)
    gate = {"ban_exempt_underlyings": ["NIFTY"]}
    stock = {"contract": {"underlying": "SAIL"}}
    def ban():
        return {"date": day.isoformat(), "loaded": store.loaded(day), "symbols": set(store.banned_symbols(day))}
    assert CHECKS["fo_ban"](stock, {"ban": ban()}, {}, gate)["status"] == "UNAVAILABLE"
    store.set_ban_list([], as_of=day, source="NSE")                    # loaded, bans nothing
    assert CHECKS["fo_ban"](stock, {"ban": ban()}, {}, gate)["status"] == "PASS"
    store.set_ban_list(["SAIL"], as_of=day, source="NSE")
    assert CHECKS["fo_ban"](stock, {"ban": ban()}, {}, gate)["status"] == "FAIL"
    assert CHECKS["fo_ban"]({"contract": {"underlying": "NIFTY"}}, {"ban": None}, {}, gate)["status"] == "PASS"


def test_inbox_card_carries_the_gate_basis_and_per_target_rr(tmp_path: Path):
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    store.save_ideas([option_idea()])
    with TestClient(create_app(settings)) as client:
        item = client.get("/api/orchestrator/inbox").json()["items"][0]
        assert item["rr_basis"] == "t2" and item["reward_risk"] == item["rr_t2"] == by_name(item["risk_gate"])["risk_reward"]["value"]
        assert item["rr_t1"] == 1.0 and item["rr_used"] == "T2"
        assert client.get("/api/orchestrator/ideas/config").json()["risk_limits"]["rr_basis"] == "t2"
