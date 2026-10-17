"""T-928: the OPENING phase that the legacy NIFTY RiskEngine hard-blocks (OPENING_SESSION_NO_TRADE) was the literal
session._OPENING_MINUTES = 15 that no setting controlled, while Settings said the opening window was NOT_ENFORCED. It is a
house CONVENTION (no NSE / SEBI rule restricts 09:15-09:30), so its length now comes from risk.yaml
session_rules.opening_phase_minutes (labelled CONVENTION, value unchanged), an invalid value fails closed (UNKNOWN), and
the settings registry shows it as ENFORCED with evidence that names the real code. Fixed clocks, SIMULATED contexts."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from orchestrator import risk as risk_module
from orchestrator import session as session_module
from orchestrator import settings_overview as so
from orchestrator.risk import RiskContext, RiskEngine
from orchestrator.session import MarketSession, MarketSessionEngine

IST = timezone(timedelta(hours=5, minutes=30))
MIA = Path(__file__).resolve().parents[2]
RISK_YAML = MIA / "config" / "risk.yaml"
DAY = (2026, 10, 15)    # a verified trading day (Thursday; INDEX 09:15-15:15 in the closing-auction era)


def at(hh: int, mm: int) -> datetime:
    return datetime(*DAY, hh, mm, tzinfo=IST)


def risk_config(tmp_path, line: str | None) -> Path:
    path = tmp_path / "risk.yaml"
    path.write_text("session_rules:\n  opening_session_no_trade_minutes: null\n" + (line or ""), encoding="utf-8")
    return path


def test_the_committed_value_is_15_and_labelled_convention():
    cfg = yaml.safe_load(RISK_YAML.read_text(encoding="utf-8"))
    assert cfg["session_rules"]["opening_phase_minutes"] == 15        # value unchanged (no behaviour change)
    lines = RISK_YAML.read_text(encoding="utf-8").splitlines()
    key = next(i for i, ln in enumerate(lines) if ln.strip().startswith("opening_phase_minutes:"))
    comment = []
    for ln in reversed(lines[:key]):
        if not ln.strip().startswith("#"):
            break
        comment.append(ln)
    text = " ".join(comment)
    assert "CONVENTION" in text and "T-928" in text and "T-874" in text and "D-006" in text
    assert "t928-opening-block.md" in text
    assert session_module.opening_phase_minutes() == 15


def test_session_py_has_no_opening_literal():
    source = (MIA / "orchestrator" / "session.py").read_text(encoding="utf-8")
    assert "_OPENING_MINUTES" not in source


def test_the_committed_config_keeps_09_15_to_09_30():
    engine = MarketSessionEngine()
    assert engine.current_session(at(9, 15)) is MarketSession.OPENING
    assert engine.current_session(at(9, 29)) is MarketSession.OPENING
    assert engine.current_session(at(9, 30)) is MarketSession.ACTIVE


def test_the_opening_phase_follows_the_config(tmp_path):
    # Fails on the old code: 15 was a literal, so 09:31 was ACTIVE whatever the config said.
    engine = MarketSessionEngine(risk_config_path=risk_config(tmp_path, "  opening_phase_minutes: 20\n"))
    assert engine.opening_minutes == 20
    assert engine.current_session(at(9, 31)) is MarketSession.OPENING
    assert engine.is_opening_period(at(9, 34))
    assert engine.current_session(at(9, 35)) is MarketSession.ACTIVE


def test_zero_means_no_opening_phase(tmp_path):
    engine = MarketSessionEngine(risk_config_path=risk_config(tmp_path, "  opening_phase_minutes: 0\n"))
    assert engine.current_session(at(9, 15)) is MarketSession.ACTIVE
    assert not engine.is_opening_period(at(9, 15))


@pytest.mark.parametrize("line", [None, "  opening_phase_minutes: null\n", "  opening_phase_minutes: '15'\n",
                                  "  opening_phase_minutes: true\n", "  opening_phase_minutes: 61\n",
                                  "  opening_phase_minutes: -1\n", "  opening_phase_minutes: 15.5\n"])
def test_a_missing_or_invalid_value_fails_closed(tmp_path, line):
    engine = MarketSessionEngine(risk_config_path=risk_config(tmp_path, line))
    assert engine.opening_minutes is None
    assert engine.current_session(at(11, 0)) is MarketSession.UNKNOWN
    assert engine.minutes_to_close(at(11, 0)) is None     # -> RiskEngine MARKET_SESSION_UNAVAILABLE


def test_an_unreadable_file_fails_closed(tmp_path):
    bad = tmp_path / "risk.yaml"
    bad.write_text("session_rules: [unclosed\n", encoding="utf-8")
    assert session_module.opening_phase_minutes(bad) is None
    assert session_module.opening_phase_minutes(tmp_path / "missing.yaml") is None


def _ctx() -> RiskContext:
    return RiskContext(instrument="NIFTY", direction="CE", regime="TRENDING_BULLISH", regime_confidence="STRONG",
                       direction_strength="STRONG", data_confidence="HIGH", provider_agreement=True,
                       bid_ask_spread_pct=1, option_volume=1000, option_oi=1000, premium=100,
                       entry_trigger_level=25000, current_price=25000, vwap=24900, atr=50, is_opening_period=True,
                       is_expiry_day=False, minutes_to_close=300, now=at(9, 20))


def test_the_risk_engine_block_is_hard_and_names_the_convention():
    result = RiskEngine().evaluate(_ctx())
    assert "OPENING_SESSION_NO_TRADE" in result.blocks
    assert "OPENING_SESSION_NO_TRADE" not in risk_module._SOFT_CODES
    text = " ".join(result.reasons)
    assert "15 minutes after the open" in text and "CONVENTION" in text and "opening_phase_minutes" in text
    assert "None" not in text
    assert "OPENING_SESSION_NO_TRADE" not in RiskEngine().evaluate(replace(_ctx(), is_opening_period=False)).blocks


def test_settings_show_the_block_as_enforced_and_the_removed_window_as_not():
    rows = {e["id"]: e for e in so.load_registry()["settings"]}
    row = rows["limits.opening_phase"]
    assert row["source"] == {"kind": "yaml", "file": "mia/config/risk.yaml", "path": "session_rules.opening_phase_minutes"}
    assert row["default"] == 15
    assert row["enforcement"] == "ENFORCED"
    assert row["status"] == "UNVALIDATED"
    assert "CONVENTION" in row["meaning"]
    ev = row["enforcement_evidence"]
    for name in ("orchestrator/session.py", "orchestrator/risk.py", "OPENING_SESSION_NO_TRADE", "opening_phase_minutes"):
        assert name in ev
    source = (MIA / "orchestrator" / "session.py").read_text(encoding="utf-8")
    assert "def opening_phase_minutes" in source and "def session_boundaries" in source
    # the two rows do not contradict: the removed setting points at the enforced one, not at a literal
    old = rows["limits.no_trade_opening"]
    assert old["enforcement"] == "NOT_ENFORCED"
    assert "limits.opening_phase" in old["enforcement_evidence"]
    assert "_OPENING_MINUTES" not in old["enforcement_evidence"]
