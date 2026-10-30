"""T-220: index (NIFTY) reward:risk / rupee risk checks and the CONTEXT-only NIFTY decision. All prices, lots and
decisions here are SIMULATED test values, never market data."""
from pathlib import Path

import yaml


RISK_YAML = Path(__file__).resolve().parents[2] / "config" / "risk.yaml"


# ---- (2) ALERT guard uses the full release gate set -------------------------------------------------------


# T-409 / U1 + U5 (user 8 Oct 2026): the NIFTY engine has no ALERT path any more. Even a complete, risk-ALLOWED
# ENTRY_TRIGGERED analysis with a trade_setup records CONTEXT. T-2122 (owner 28 Oct): the trading mode and the NIFTY
# ALERT release gates are deleted; a decision carries no mode and the release module has no gate set.


# ---- (3) T-2122: no trading mode anywhere (owner 28 Oct: decision support only, MarketMind never places orders) ----

def test_settings_and_risk_yaml_carry_no_trading_mode(tmp_path, monkeypatch):
    from orchestrator.config import load_settings
    monkeypatch.setenv("ORCHESTRATOR_CONFIG_DIR", str(tmp_path))
    assert not hasattr(load_settings(), "trading_mode")
    assert "mode" not in yaml.safe_load(RISK_YAML.read_text(encoding="utf-8"))


# ── T-349: the engine measures reward:risk on entry.rr_basis, like the idea gate ──────────────────────────────


def test_shared_reward_risk_helper():
    from orchestrator import reward_risk as rr
    assert rr.per_target(100, 90, [110, 115, 123.3]) == [1.0, 1.5, 2.33]
    assert rr.measure(100, 90, [110, 115, 123.3], "t2")["value"] == 1.5
    assert rr.measure(100, 100, [110], "t2")["status"] == "UNAVAILABLE"
    assert rr.basis_of({}) == "t1"
