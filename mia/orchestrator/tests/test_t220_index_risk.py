"""T-220: index (NIFTY) reward:risk / rupee risk checks, the full release-gate ALERT guard and the trading-mode
source. All prices, lots and decisions here are SIMULATED test values, never market data."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import logging
import pytest
import yaml

from orchestrator.contracts import DataMode, DataStatus, RiskDecision, Source
from orchestrator.engine import DecisionEngine, risk_yaml_mode_check
from orchestrator.instruments import ContractFactsStore, parse_contract_facts
from orchestrator.risk import RiskEngine
from orchestrator.storage import Repository
from orchestrator.tests.test_contract_facts_refresh import body
from orchestrator.tests.test_risk_entry_evidence import context
from orchestrator.tests.test_runtime import make_settings

RISK_YAML = Path(__file__).resolve().parents[2] / "config" / "risk.yaml"
T220_CODES = ("OPTION_STOP_UNAVAILABLE", "OPTION_TARGET_UNAVAILABLE", "OPTION_LEVELS_INVALID",
              "RISK_REWARD_BELOW_MIN", "RISK_PER_TRADE_EXCEEDED", "DAILY_LOSS_REMAINING_EXCEEDED",
              "DAILY_LOSS_REMAINING_UNAVAILABLE", "RISK_REWARD_LIMIT_UNCONFIGURED",
              "RISK_PER_TRADE_LIMIT_UNCONFIGURED", "RISK_LOTS_UNCONFIGURED")
LOT = 65   # SIMULATED Kite lot size


def nifty_facts(lot=LOT):
    now = context().now
    store = ContractFactsStore()
    expiry = (now + timedelta(days=3)).date().isoformat()
    store.put(parse_contract_facts('NIFTY', body(lot=lot, fetched=now - timedelta(minutes=1), expiries=(expiry,)),
                                   loaded_at=now - timedelta(minutes=1)))
    return store


def day(engine, rupees=0.0, **extra):
    state = {"trade_date": engine._stats.date, "trades_taken": 0, "consecutive_losses": 0,
             "daily_loss_premium_points": 0.0, "daily_loss_rupees": rupees, **extra}
    if rupees is None:
        state.pop("daily_loss_rupees")
    engine.sync_daily_state(state)
    return engine


def engine(rupees=0.0, facts=None):
    return day(RiskEngine(contract_facts=facts if facts is not None else nifty_facts()), rupees)


def plan(**levels):
    # premium 100 (context), stop 90, T1 120: RR 2.0, one-lot risk 10 x 65 = Rs 650
    return replace(context(), **{"option_stop": 90, "option_target_1": 120, **levels})


def test_limits_come_from_risk_yaml():
    cfg = yaml.safe_load(RISK_YAML.read_text(encoding="utf-8"))
    loaded = RiskEngine()._config
    assert loaded["entry"]["min_risk_reward"] == cfg["entry"]["min_risk_reward"]
    assert loaded["trading"]["max_risk_per_trade_rupees"] == cfg["trading"]["max_risk_per_trade_rupees"]
    assert loaded["trading"]["max_daily_loss_rupees"] == cfg["trading"]["max_daily_loss_rupees"]
    assert loaded["idea_gate"]["lots"] == cfg["idea_gate"]["lots"]


def test_complete_index_plan_within_limits_is_allowed():
    result = engine().evaluate(plan())
    assert result.decision is RiskDecision.ALLOWED, result.blocks


@pytest.mark.parametrize("field,code", [("option_stop", "OPTION_STOP_UNAVAILABLE"),
                                        ("option_target_1", "OPTION_TARGET_UNAVAILABLE")])
@pytest.mark.parametrize("value", [None, float("nan"), float("inf"), -1, 0, True])
def test_missing_plan_level_blocks_by_name(field, code, value):
    result = engine().evaluate(plan(**{field: value}))
    assert result.decision is RiskDecision.BLOCKED
    assert code in result.blocks
    assert "RISK_REWARD_BELOW_MIN" not in result.blocks and "RISK_PER_TRADE_EXCEEDED" not in result.blocks


@pytest.mark.parametrize("levels", [{"option_stop": 100}, {"option_stop": 110, "option_target_1": 130},
                                    {"option_target_1": 95}])
def test_inverted_levels_block(levels):
    assert "OPTION_LEVELS_INVALID" in engine().evaluate(plan(**levels)).blocks


def test_reward_risk_below_minimum_blocks():
    result = engine().evaluate(plan(option_target_1=110))      # RR 1.0 < 1.5
    assert result.decision is RiskDecision.BLOCKED
    assert result.blocks == ["RISK_REWARD_BELOW_MIN"]


def test_reward_risk_limit_is_read_from_config():
    e = engine()
    e._config["entry"]["min_risk_reward"] = 0.9                 # test-only value
    assert e.evaluate(plan(option_target_1=110)).decision is RiskDecision.ALLOWED


def test_one_lot_rupee_risk_over_limit_blocks():
    result = engine().evaluate(plan(option_stop=70, option_target_1=160))   # 30 x 65 = Rs 1,950 > 1,500
    assert result.blocks == ["RISK_PER_TRADE_EXCEEDED"]


def test_rupee_risk_uses_the_kite_lot_size():
    assert engine(facts=nifty_facts(lot=150)).evaluate(plan()).decision is RiskDecision.ALLOWED   # Rs 1,500 = limit
    assert engine(facts=nifty_facts(lot=151)).evaluate(plan()).blocks == ["RISK_PER_TRADE_EXCEEDED"]   # Rs 1,510


def test_daily_loss_remaining_blocks_a_trade_that_could_breach_the_day_limit():
    result = engine(rupees=2000).evaluate(plan())          # Rs 650 at risk, Rs 500 left of Rs 2,500
    assert result.blocks == ["DAILY_LOSS_REMAINING_EXCEEDED"]
    assert engine(rupees=1850).evaluate(plan()).decision is RiskDecision.ALLOWED   # Rs 650 left


@pytest.mark.parametrize("state", ["missing_rupees", "tracker_down"])
def test_unknown_realised_loss_blocks(state):
    e = RiskEngine(contract_facts=nifty_facts())
    if state == "missing_rupees":
        day(e, rupees=None)
    blocks = e.evaluate(plan()).blocks
    assert "DAILY_LOSS_REMAINING_UNAVAILABLE" in blocks


def test_missing_kite_lot_size_blocks_rupee_checks():
    result = engine(facts=ContractFactsStore()).evaluate(plan())
    assert result.decision is RiskDecision.BLOCKED
    assert "LOT_SIZE_UNVERIFIED_CONTRACT_FACTS_MISSING" in result.blocks


@pytest.mark.parametrize("section,key,code", [
    ("entry", "min_risk_reward", "RISK_REWARD_LIMIT_UNCONFIGURED"),
    ("trading", "max_risk_per_trade_rupees", "RISK_PER_TRADE_LIMIT_UNCONFIGURED"),
    ("trading", "max_daily_loss_rupees", "DAILY_LOSS_REMAINING_UNAVAILABLE"),
    ("idea_gate", "lots", "RISK_LOTS_UNCONFIGURED"),
])
@pytest.mark.parametrize("value", ["drop", None, "1.5", 0, -1, float("nan")])
def test_missing_or_invalid_limit_blocks(section, key, code, value):
    e = engine()
    if value == "drop":
        e._config[section].pop(key)
    else:
        e._config[section][key] = value
    result = e.evaluate(plan())
    assert result.decision is RiskDecision.BLOCKED
    assert code in result.blocks


def test_stock_path_is_not_given_index_plan_blocks():
    blocks = engine().evaluate(replace(context(), instrument="RELIANCE")).blocks
    assert not set(blocks) & set(T220_CODES)


def _today_like_context():
    # What the live pipeline produces today: no option plan and no provider agreement.
    return replace(context(), provider_agreement=False)


def test_today_no_trade_risk_only_gains_named_reasons(monkeypatch):
    e = engine()
    after = e.evaluate(_today_like_context())
    monkeypatch.setattr(RiskEngine, "_index_plan_blocks", lambda self, ctx: [])
    before = e.evaluate(_today_like_context())
    assert before.decision is after.decision is RiskDecision.BLOCKED
    added = [b for b in after.blocks if b not in before.blocks]
    assert [b for b in after.blocks if b in before.blocks] == before.blocks
    assert added == ["OPTION_STOP_UNAVAILABLE", "OPTION_TARGET_UNAVAILABLE"]
    assert after.warnings == before.warnings


def test_pipeline_index_decision_blocks_without_an_option_plan(tmp_path, monkeypatch):
    from orchestrator.tests.test_contract_facts_refresh import _fresh_nifty_store, _pipeline_inputs
    result, _payload, _atm = _pipeline_inputs(tmp_path, _fresh_nifty_store(), monkeypatch)
    assert result["status"] == "OK"
    assert result["insight_option_evidence"]["status"] == "VALID"
    assert result["risk"]["decision"] == "BLOCKED"
    assert {"OPTION_STOP_UNAVAILABLE", "OPTION_TARGET_UNAVAILABLE"} <= set(result["risk"]["blocks"])


# ---- (2) ALERT guard uses the full release gate set -------------------------------------------------------

def _agreeing_results(now):
    results = []
    for source, price in [(Source.ZERODHA, 25000), (Source.FYERS, 25001)]:
        meta = SimpleNamespace(source=source, upstream_source=source.value, observed_at=now, instrument="NIFTY",
                               mode=DataMode.LIVE, status=DataStatus.VALID)
        results.append({"source": source.value, "status": "VALID", "latency_ms": 0, "error": None,
                        "snapshot": SimpleNamespace(metadata=meta, price=price)})
    return results


def _entry_analysis(now, candles=True):
    analysis = {"status": "OK", "forecast": {"status": "ENTRY_TRIGGERED"}, "direction": {"bias": "CE_BIAS"},
        "risk": {"decision": "ALLOWED"}, "regime": {},
        "trade_setup": {"trade_id": "test-trade", "forecast_id": "test-forecast", "underlying": "NIFTY",
            "provider_symbol": "test-contract", "instrument_token": "123", "option_type": "CE",
            "expiry": (now + timedelta(days=1)).isoformat(), "triggered_at": now.isoformat(),
            "entry": 100, "stop": 90, "target_1": 120, "target_2": 140,
            "underlying_invalidation": 24900, "lot_size": LOT}}
    if candles:
        analysis["underlying_candles"] = {"5m": [{"open_time": now.isoformat(), "close": 25000}]}
    return analysis


def _decide(tmp_path, mode, analysis=None, results=None):
    now = datetime.now(timezone.utc)
    settings = replace(make_settings(tmp_path / "t220.db"), trading_mode=mode, config_dir=tmp_path)
    repo = Repository(settings.database_path)
    repo.initialize()
    return DecisionEngine(settings, repo).create_decision(
        _agreeing_results(now) if results is None else results,
        _entry_analysis(now) if analysis is None else analysis)


@pytest.fixture
def gates_pass(monkeypatch):
    """Make the file/calendar-dependent release gates pass, so each test can fail exactly one gate."""
    from orchestrator import release
    monkeypatch.setattr(release, "strategy_validation",
                        lambda config_dir=None: {"passed": True, "code": "STRATEGY_VALIDATED",
                                                 "configuration_version": "test"})
    monkeypatch.setattr(release.MarketSessionEngine, "calendar_verified", lambda self, d: True)


def test_alert_passes_only_when_every_release_gate_passes(tmp_path, gates_pass):
    decision = _decide(tmp_path, "ALERT")
    assert decision["decision"] == "ALERT_CE", decision["risk"]


def test_alert_without_strategy_report_still_blocks(tmp_path, monkeypatch):
    from orchestrator import release
    monkeypatch.setattr(release.MarketSessionEngine, "calendar_verified", lambda self, d: True)
    decision = _decide(tmp_path, "ALERT")           # tmp config dir: no release_approval.json
    assert decision["decision"] == "NO_TRADE"
    assert "STRATEGY_VALIDATION_REPORT_MISSING" in decision["risk"]["reasons"]


def test_alert_blocks_without_frozen_trigger_candles(tmp_path, gates_pass):
    now = datetime.now(timezone.utc)
    decision = _decide(tmp_path, "ALERT", analysis=_entry_analysis(now, candles=False))
    assert decision["decision"] == "NO_TRADE"
    assert decision["risk"]["status"] == "BLOCKED"
    assert "RELEASE_GATE_FAILED_IMMUTABLE_TRIGGER_CANDLES" in decision["risk"]["reasons"]


def test_alert_blocks_on_unverified_exchange_calendar(tmp_path, gates_pass, monkeypatch):
    from orchestrator import release
    monkeypatch.setattr(release.MarketSessionEngine, "calendar_verified", lambda self, d: False)
    decision = _decide(tmp_path, "ALERT")
    assert decision["decision"] == "NO_TRADE"
    assert "RELEASE_GATE_FAILED_EXCHANGE_CALENDAR" in decision["risk"]["reasons"]


def test_alert_blocks_when_release_gates_cannot_be_evaluated(tmp_path, gates_pass, monkeypatch):
    from orchestrator import release

    def boom(*args, **kwargs):
        raise RuntimeError("simulated failure")
    monkeypatch.setattr(release, "release_status", boom)
    decision = _decide(tmp_path, "ALERT")
    assert decision["decision"] == "NO_TRADE"
    assert "RELEASE_GATES_UNAVAILABLE" in decision["risk"]["reasons"]


def test_shadow_decision_is_not_changed_by_the_alert_guard(tmp_path, monkeypatch):
    from orchestrator import release
    called = []
    monkeypatch.setattr(release, "release_status", lambda *a, **k: called.append(1))
    decision = _decide(tmp_path, "SHADOW")
    assert decision["decision"] == "ALERT_CE" and decision["mode"] == "SHADOW"
    assert called == []


def test_shadow_no_trade_without_agreement_is_unchanged(tmp_path):
    decision = _decide(tmp_path, "SHADOW", results=[])
    assert decision["decision"] == "NO_TRADE"
    assert "Two independent fresh live sources must agree before issuing a signal." in decision["reasons"]


# ---- (3) trading mode comes from ORCHESTRATOR_TRADING_MODE only ---------------------------------------------

def _settings_with_yaml(tmp_path, yaml_mode, env_mode="SHADOW"):
    if yaml_mode is not None:
        (tmp_path / "risk.yaml").write_text(f"mode: {yaml_mode}\n", encoding="utf-8")
    return replace(make_settings(tmp_path / "mode.db"), trading_mode=env_mode, config_dir=tmp_path)


@pytest.mark.parametrize("yaml_mode,env_mode,status", [
    ("SHADOW", "SHADOW", "MATCH"), ("ALERT", "SHADOW", "MISMATCH"), ("PAPER", "SHADOW", "MISMATCH"),
    ("SHADOW", "ALERT", "MISMATCH"), ("LIVE", "SHADOW", "INVALID"), (None, "SHADOW", "ABSENT")])
def test_risk_yaml_mode_never_changes_the_effective_mode(tmp_path, yaml_mode, env_mode, status):
    check = risk_yaml_mode_check(_settings_with_yaml(tmp_path, yaml_mode, env_mode))
    assert check["effective_mode"] == env_mode
    assert check["source"] == "ORCHESTRATOR_TRADING_MODE"
    assert check["status"] == status


def test_load_settings_ignores_risk_yaml_mode(tmp_path, monkeypatch):
    from orchestrator.config import load_settings
    (tmp_path / "risk.yaml").write_text("mode: ALERT\n", encoding="utf-8")
    monkeypatch.setenv("ORCHESTRATOR_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("ORCHESTRATOR_TRADING_MODE", raising=False)
    assert load_settings().trading_mode == "SHADOW"


def test_mode_mismatch_is_logged_once(tmp_path, caplog):
    settings = _settings_with_yaml(tmp_path, "ALERT")
    repo = Repository(settings.database_path)
    repo.initialize()
    engine_ = DecisionEngine(settings, repo)
    with caplog.at_level(logging.WARNING, logger="orchestrator.engine"):
        engine_.create_decision([], None)
        engine_.create_decision([], None)
    hits = [r for r in caplog.records if "ORCHESTRATOR_TRADING_MODE" in r.getMessage()]
    assert len(hits) == 1
    assert engine_.settings.trading_mode == "SHADOW"


def test_repo_risk_yaml_mode_matches_the_default_env_mode():
    cfg = yaml.safe_load(RISK_YAML.read_text(encoding="utf-8"))
    assert cfg["mode"] == "SHADOW"


# ── T-349: the engine measures reward:risk on entry.rr_basis, like the idea gate ──────────────────────────────
def test_rr_basis_t2_uses_the_second_target_and_t1_basis_keeps_the_old_check():
    e = engine()
    e._config["entry"]["rr_basis"] = "t2"
    p = plan(option_target_1=110, option_target_2=115)           # T1 1.0R, T2 1.5R: passes on T2
    assert "RISK_REWARD_BELOW_MIN" not in e.evaluate(p).blocks
    e._config["entry"]["rr_basis"] = "t1"
    assert e.evaluate(p).blocks == ["RISK_REWARD_BELOW_MIN"]


def test_rr_basis_t2_without_t2_falls_back_to_the_highest_available_target_and_says_so():
    e = engine()
    e._config["entry"]["rr_basis"] = "t2"
    result = e.evaluate(plan(option_target_1=110))
    assert result.blocks == ["RISK_REWARD_BELOW_MIN"]


def test_unknown_rr_basis_is_unavailable_not_pass():
    e = engine()
    e._config["entry"]["rr_basis"] = "bogus"
    assert "RISK_REWARD_UNAVAILABLE" in e.evaluate(plan(option_target_1=115)).blocks


def test_shared_reward_risk_helper():
    from orchestrator import reward_risk as rr
    assert rr.per_target(100, 90, [110, 115, 123.3]) == [1.0, 1.5, 2.33]
    assert rr.measure(100, 90, [110, 115, 123.3], "t2")["value"] == 1.5
    assert rr.measure(100, 100, [110], "t2")["status"] == "UNAVAILABLE"
    assert rr.basis_of({}) == "t1"
