"""T-181 risk gate on every idea; T-362 (D-006): alert-quality checks only, fail closed. Limits from config/risk.yaml."""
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
CONTRACT = {"label": "SWIGGY 27 OCT 255 PE", "lot_size": 1300, "option_type": "PE", "underlying": "SWIGGY",
            "expiry": "2026-10-27"}
BAN_LOADED = {"date": "2026-10-01", "loaded": True, "symbols": set()}   # a ban list was loaded and bans nothing


def item(event_type="ACTIVATED", price=10.0, stop=8.1046, targets=(11.62, 13.0), at="2026-10-01T10:30:00+05:30",
         kind="OPTION", contract=CONTRACT, idea_id="i1"):
    return {"event_id": f"{idea_id}-{event_type}", "event_at": at, "category": "OPTION_IDEA",
            "payload": {"idea_id": idea_id, "event_type": event_type, "price": price, "kind": kind,
                        "detail": {"stop": stop, "targets": list(targets)}, "contract": contract}}


def ctx(day_ideas=(), loss=0.0, **extra):
    minimum = CONFIG['idea_gate']['min_backtest_trades']
    synthetic_history = {'status': 'OK', 'source': 'SIMULATED_TEST_FIXTURE', 'layers': {
        'REAL_OPTION|minute': {'symbol': {'development': {'n': minimum, 'expectancy_rupees': 10}}}}}
    return {"day_ideas": list(day_ideas), "day_state": None if loss is None else {"daily_loss_rupees": loss,
                                                                                     "source": "test"},
            "config_version": VERSION, "ban": BAN_LOADED, "backtest": synthetic_history, **extra}


def by_name(result):
    return {c["name"]: c for c in result["checks"]}


def other(idea_id, events, kind="OPTION", silent=(), entry=20.0, lot=100):
    return {"idea_id": idea_id, "kind": kind, "symbol": idea_id.upper(), "entry": entry, "notify": True,
            "silent_events": list(silent), "contract": {"lot_size": lot},
            "events": [{"event_id": f"{idea_id}-{n}", "type": t, "at": at, "price": p, "detail": d or {}}
                       for n, (t, at, p, d) in enumerate(events)]}


def test_risk_yaml_has_no_personal_limits_and_the_gate_no_personal_checks():
    """T-362 / D-006: no trading.* personal limits; no per-trade/daily/trades/cooldown check name in any kind."""
    assert "trading" not in CONFIG
    for names in CONFIG["idea_gate"]["checks"].values():
        assert not set(names) & {"per_trade_risk", "daily_loss_remaining", "trades_per_day", "cooldown_after_stop"}
    assert CONFIG["idea_gate"]["mode"] == "enforce" and "lots" not in CONFIG["idea_gate"]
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


def test_swiggy_card_shows_reward_risk_but_no_rupee_limit_blocks_it():
    # Replay example: reward:risk 0.85 to T1 and Rs 2,464 at risk for one lot. T-362: reward:risk is shown (non-blocking)
    # and the per-trade rupee limit is not a gate any more (D-006).
    result = risk_gate.evaluate(item(), ctx(), with_basis("t1"))
    checks = by_name(result)
    assert checks["risk_reward"]["status"] == "FAIL" and checks["risk_reward"]["value"] == 0.85
    assert checks["risk_reward"]["non_blocking"] is True and "per_trade_risk" not in checks
    assert result["verdict"] == "PASS", result["reasons"]
    assert result["config_source"]["version"] == VERSION and result["config_source"]["mode"] == CONFIG["idea_gate"]["mode"]


def test_good_idea_passes_and_quote_checks_wait_for_the_approval_quote():
    result = risk_gate.evaluate(item(price=10.0, stop=9.0, targets=(12.0,)), ctx(), CONFIG)
    checks = by_name(result)
    assert result["verdict"] == "PASS", result["reasons"]
    for name in ("bid_ask_spread", "option_volume", "option_oi", "premium_chase", "quote_vs_levels"):
        assert checks[name]["status"] == "N/A"
    required = risk_gate.evaluate(item(price=10.0, stop=9.0, targets=(12.0,)), ctx(quote_required=True), CONFIG)
    assert required["verdict"] == "UNAVAILABLE"   # required but missing: fail closed
    assert by_name(required)["premium_chase"]["reason"] == risk_gate.QUOTE_REASON


def test_quote_checks_use_a_supplied_quote():
    from datetime import datetime
    now = datetime.fromisoformat("2026-10-01T10:31:00+05:30")
    quote = {"bid": 9.0, "ask": 10.0, "volume": 50, "oi": 800, "ltp": 11.5, "as_of": "2026-10-01T10:30:50+05:30"}
    result = risk_gate.evaluate(item(price=10.0, stop=9.0, targets=(12.0, 13.0)),
                                ctx(quote=quote, quote_required=True, now=now,
                                    approval_quote={"max_entry_drift_percent": 10, "max_quote_age_seconds": 60}), CONFIG)
    checks = by_name(result)
    assert checks["bid_ask_spread"]["status"] == "FAIL" and checks["option_volume"]["status"] == "FAIL"
    assert checks["option_oi"]["status"] == "PASS" and checks["premium_chase"]["status"] == "PASS"   # ask 10 = entry
    assert checks["quote_vs_levels"]["status"] == "FAIL"   # ltp 11.5 is 15 percent from the entry 10
    assert result["verdict"] == "BLOCK" and "quote_vs_levels" in result["hard_failures"]


def test_missing_limit_is_unavailable_not_pass():
    config = copy.deepcopy(CONFIG)
    del config["entry"]["last_new_entry_time_ist"]
    result = risk_gate.evaluate(item(price=10.0, stop=9.0, targets=(12.0,)), ctx(), config)
    check = by_name(result)["last_entry_time"]
    assert check["status"] == "UNAVAILABLE" and "last_new_entry_time_ist" in check["reason"]
    assert result["verdict"] == "UNAVAILABLE" and result["unavailable"] == ["last_entry_time"]
    assert risk_gate.evaluate(item(), ctx(), {"entry": {}})["verdict"] == "UNAVAILABLE"  # no idea_gate section


def test_exit_and_update_events_are_not_gated():
    for event_type in ("TARGET_1_HIT", "STOP_HIT", "IDEA_EXPIRED", "EXPIRY_EXIT"):
        result = risk_gate.evaluate(item(event_type=event_type), ctx(), CONFIG)
        assert result["verdict"] == "N/A" and result["checks"] == []


def test_watchlist_skips_level_checks_but_keeps_session_checks():
    result = risk_gate.evaluate(item(event_type="WATCHLIST", stop=None, targets=()), ctx(), CONFIG)
    checks = by_name(result)
    assert checks["risk_reward"]["status"] == "N/A"
    assert checks["last_entry_time"]["status"] == "PASS" and result["verdict"] == "PASS"


def test_session_time_rules():
    # T-874: the option cut-off is the sourced spot freeze (INDEX.close, 15:15 in the CAS era), not the owner's 14:45;
    # the owner's opening no-trade window is retired
    ok = by_name(risk_gate.evaluate(item(price=10, stop=9, targets=(12,), at="2026-10-01T14:50:00+05:30"), ctx(), CONFIG))
    assert ok["last_entry_time"]["status"] == "PASS"
    late = by_name(risk_gate.evaluate(item(price=10, stop=9, targets=(12,), at="2026-10-01T15:15:00+05:30"), ctx(), CONFIG))
    assert late["last_entry_time"]["status"] == "FAIL" and late["last_entry_time"]["limit"] == "15:15"
    early = by_name(risk_gate.evaluate(item(price=10, stop=9, targets=(12,), at="2026-10-01T09:20:00+05:30"), ctx(), CONFIG))
    assert "opening_window" not in early


def test_personal_limit_names_are_ignored_even_if_an_old_config_lists_them():
    """T-362 / X-risk order rule: a stale risk.yaml that still lists the personal checks (and has no trading block)
    must neither block nor turn the verdict UNAVAILABLE."""
    config = copy.deepcopy(CONFIG)
    config["idea_gate"]["checks"]["OPTION"] = [*config["idea_gate"]["checks"]["OPTION"], "per_trade_risk",
                                               "daily_loss_remaining", "trades_per_day", "cooldown_after_stop"]
    result = risk_gate.evaluate(item(price=10.0, stop=9.0, targets=(12.0,), contract={**CONTRACT, "lot_size": 100000}),
                                ctx(loss=99999), config)
    names = {c["name"] for c in result["checks"]}
    assert not names & risk_gate.REMOVED_CHECKS and result["verdict"] == "PASS", result["reasons"]


def test_equity_ideas_only_get_the_configured_equity_checks():
    result = risk_gate.evaluate(item(event_type="NEW_IDEA", kind="EQUITY", contract=None, price=100, stop=95,
                                     targets=(103,)), ctx(), CONFIG)
    assert [c["name"] for c in result["checks"]] == CONFIG["idea_gate"]["checks"]["EQUITY"]
    assert by_name(result)["risk_reward"]["status"] == "FAIL"   # 0.6 reward:risk, shown
    assert result["verdict"] == "PASS"                          # T-362: reward:risk is display, not a gate


def test_a_broken_check_reports_unavailable():
    config = copy.deepcopy(CONFIG)
    config["idea_gate"]["checks"]["OPTION"] = ["risk_reward", "no_such_check"]
    config["entry"]["last_new_entry_time_ist"] = "late"
    result = risk_gate.evaluate(item(price=10, stop=9, targets=(12,)), ctx(), config)
    assert by_name(result)["no_such_check"]["status"] == "UNAVAILABLE" and result["verdict"] == "UNAVAILABLE"


def test_inbox_items_carry_the_verdict_and_config_exposes_the_limits(tmp_path: Path, monkeypatch):
    from datetime import datetime
    from orchestrator.ideas import monitor
    from orchestrator.ideas.series import IST
    monkeypatch.setattr(monitor, "clock", lambda: datetime(2026, 10, 5, 10, 35, tzinfo=IST))
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    store.save_ideas([option_idea()])   # entry 51, stop 42, T1 60 (1.0R), T2 about 1.56R, lot 350 (Rs 3,150 at risk)
    with TestClient(create_app(settings)) as client:
        # T-566: the row is LAPSED (1 Oct event), so the list carries its light shape; view=full has the verdict
        items = client.get("/api/orchestrator/inbox", params={"view": "full"}).json()["items"]
        gate = items[0]["risk_gate"]
        assert gate["verdict"] in ("BLOCK", "UNAVAILABLE", "PASS")
        assert items[0]["approval"]["state"] in ("OK", "OVERRIDE", "REFUSED")
        checks = by_name(gate)
        assert "per_trade_risk" not in checks and checks["risk_reward"]["value"] == 1.56   # T2 basis (T-349)
        limits = client.get("/api/orchestrator/ideas/config").json()["risk_limits"]
        # T-400: no rupee ceiling; the per-trade figure is the computed 1R (null without Kite margins), ADVISORY
        assert "max_risk_per_trade_rupees" not in limits and "one_r_rupees" in limits
        assert limits["limits_enforcement"] == "ADVISORY"
        assert "mode" not in limits   # T-2134: no trading mode (old code served risk.get("mode"), None since T-2122)
        assert limits["idea_gate"]["mode"] in ("annotate", "enforce")
        assert limits["config_version"] == VERSION

        def broken(*_):
            raise RuntimeError("boom")
        monkeypatch.setattr(risk_gate, "evaluate", broken)
        response = client.get("/api/orchestrator/inbox", params={"view": "full"})   # T-566: full annotation
        assert response.status_code == 200
        assert response.json()["items"][0]["risk_gate"]["verdict"] == "UNAVAILABLE"


def test_enforce_mode_refuses_a_blocked_idea_even_with_a_written_reason(tmp_path, monkeypatch):
    """T-198: with idea_gate.mode enforce, approving a BLOCKed idea needs a written reason; it is recorded."""
    from orchestrator.tests.test_t1775_essential_unavailable import essentials_verified
    essentials_verified(monkeypatch)   # T-1775: this test isolates the override path; the essentials are verified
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
    from orchestrator.tests.test_monitor_links import simulated_eligible_evidence
    from replay_lab.backtest.gate_store import gate_config_version
    simulated_eligible_evidence(monkeypatch)  # labelled evidence fixture; this test isolates risk override mechanics

    risk, _ = risk_gate.load_config()
    assert risk["idea_gate"]["mode"] == "enforce"
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    contract = {"label": "X 27 OCT 100 CE", "lot_size": 1000, "option_type": "CE", "tradingsymbol": "X26OCT100CE"}
    store.inbox.accept(event_id="blocked-1", source="IDEAS", category="OPTION_IDEA", title="NEW IDEA · X",
                       message="SIMULATED test idea", symbol="X", event_at="2026-10-05T10:30:00+05:30",
                       payload={"idea_id": "i-blocked", "kind": "OPTION", "event_type": "IDEA", "price": 10.0,
                                "backtest_gate": {"verdict": "ELIGIBLE", "source": "SIMULATED_TEST_FIXTURE",
                                                  "config_version": gate_config_version()},
                                "contract": contract, "detail": {"stop": 8.0, "targets": [10.5, 11.0, 12.0]}})
    with TestClient(create_app(settings)) as client:
        # T-2127: a gate that cannot pass makes the card a WATCH row (desk_action.py); the written reason that used to
        # release it is refused with the watch reason, and the card stays pending
        for body in ({"note": ""}, {"override_reason": "SIMULATED: testing the override path"}):
            refused = client.post("/api/orchestrator/inbox/blocked-1/approve", json=body)
            assert refused.status_code == 409 and "Watch only - do not trade: Risk checks" in refused.json()["detail"]
        assert store.inbox.get("blocked-1")["status"] == "PENDING_APPROVAL"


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
        # T-566: a lapsed row in the list is light; view=full (and GET /inbox/{event_id}) carry every gate check
        item = client.get("/api/orchestrator/inbox", params={"view": "full"}).json()["items"][0]
        assert item["rr_basis"] == "t2" and item["reward_risk"] == item["rr_t2"] == by_name(item["risk_gate"])["risk_reward"]["value"]
        assert item["rr_t1"] == 1.0 and item["rr_used"] == "T2"
        assert client.get("/api/orchestrator/ideas/config").json()["risk_limits"]["rr_basis"] == "t2"
