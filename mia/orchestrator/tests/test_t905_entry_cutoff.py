"""T-905 / SSOT-01: RiskEngine's last-new-entry cut-off. risk.yaml entry.last_new_entry_time_ist is the session-schedule
anchor "INDEX.close" (T-873 / T-874). The old code split it on ':' with a '14:45' default and `except ValueError: pass`,
so the anchor never parsed and PAST_ENTRY_CUTOFF never fired in RiskEngine (pipeline.py). It now resolves the value with
market_schedule.resolve_time for the evaluation day (as ideas/risk_gate.py does) and FAILS CLOSED with a named block
when the value is missing, unparseable or unresolvable. SIMULATED contexts, fixed clocks."""
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest

import market_schedule
from orchestrator.contracts import RiskDecision
from orchestrator.ideas import options as idea_options
from orchestrator.risk import RiskContext, RiskEngine

IST = timezone(timedelta(hours=5, minutes=30))


def ctx(hh: int, mm: int, day: date = date(2026, 10, 15)) -> RiskContext:
    """A clean index entry at hh:mm IST (minutes_to_close kept large so only the cut-off rule is under test)."""
    return RiskContext(instrument="NIFTY", direction="CE", regime="TRENDING_BULLISH", regime_confidence="STRONG",
                       direction_strength="STRONG", data_confidence="HIGH", provider_agreement=True,
                       bid_ask_spread_pct=1, option_volume=1000, option_oi=1000, premium=100,
                       entry_trigger_level=25000, current_price=25000, vwap=24900, atr=50,
                       is_expiry_day=False, minutes_to_close=180,
                       now=datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST))


def engine(tmp_path, value) -> RiskEngine:
    path = tmp_path / "risk.yaml"
    entry = "" if value is None else f"  last_new_entry_time_ist: {value!r}\n"
    path.write_text("entry:\n  min_risk_reward: 1.5\n  rr_basis: t2\n" + entry, encoding="utf-8")
    return RiskEngine(config_path=path)


def test_the_shipped_value_is_the_schedule_anchor():
    assert RiskEngine()._config["entry"]["last_new_entry_time_ist"] == "INDEX.close"


def test_cas_era_1520_is_past_the_cutoff_with_the_shipped_config():
    """The audit's regression: 15:20 IST on a CAS-era day (INDEX.close = 15:15 since 3 Aug 2026). Old code: no block."""
    day = date(2026, 10, 15)
    assert market_schedule.resolve_time("INDEX.close", day).strftime("%H:%M") == "15:15"
    result = RiskEngine().evaluate(ctx(15, 20, day))
    assert "PAST_ENTRY_CUTOFF" in result.blocks
    assert result.decision is RiskDecision.BLOCKED
    assert any("15:15" in r and "INDEX.close" in r for r in result.reasons), result.reasons


@pytest.mark.parametrize("hh,mm,past", [(15, 14, False), (15, 15, True), (15, 16, True), (11, 0, False)])
def test_the_boundary_is_outside_the_session(hh, mm, past):
    """[open, close): an entry AT the anchor is past it (same rule as ideas/risk_gate.py)."""
    assert ("PAST_ENTRY_CUTOFF" in RiskEngine().evaluate(ctx(hh, mm)).blocks) is past


def test_the_anchor_is_resolved_per_day_era():
    """Before the CAS era the index close was 15:30 (config/session_schedule.yaml): 15:20 is still inside."""
    before = date(2026, 7, 1)
    if market_schedule.resolve_time("INDEX.close", before) is None:
        pytest.skip("the session schedule has no pre-CAS era row")
    assert market_schedule.resolve_time("INDEX.close", before).strftime("%H:%M") == "15:30"
    blocks = RiskEngine().evaluate(ctx(15, 20, before)).blocks
    assert "PAST_ENTRY_CUTOFF" not in blocks and "ENTRY_CUTOFF_UNAVAILABLE" not in blocks


def test_a_fixed_hhmm_value_still_works(tmp_path):
    eng = engine(tmp_path, "14:45")
    assert "PAST_ENTRY_CUTOFF" in eng.evaluate(ctx(14, 50)).blocks
    assert "PAST_ENTRY_CUTOFF" not in eng.evaluate(ctx(14, 40)).blocks


@pytest.mark.parametrize("value", [None, "", "soon", "25:99", "INDEX.lunch", "FO.close+"])
def test_missing_or_unparseable_value_fails_closed(tmp_path, value):
    """Old code: no key -> '14:45' (an old owner value); an unparseable string -> silently no check at all."""
    result = engine(tmp_path, value).evaluate(ctx(11, 0))
    assert "ENTRY_CUTOFF_UNAVAILABLE" in result.blocks, result.blocks
    assert "PAST_ENTRY_CUTOFF" not in result.blocks
    assert result.decision is RiskDecision.BLOCKED
    assert any("last_new_entry_time_ist" in r for r in result.reasons)


def test_an_anchor_with_no_schedule_row_for_the_day_fails_closed():
    """resolve_time returns None when no schedule era covers the day: block, never pass."""
    old = date(1990, 1, 2)
    assert market_schedule.resolve_time("INDEX.close", old) is None
    assert "ENTRY_CUTOFF_UNAVAILABLE" in RiskEngine().evaluate(ctx(11, 0, old)).blocks


def test_an_unreadable_schedule_fails_closed(monkeypatch):
    def broken(value, day, schedule=None):
        raise market_schedule.ScheduleError("schedule unreadable")
    monkeypatch.setattr(market_schedule, "resolve_time", broken)
    assert "ENTRY_CUTOFF_UNAVAILABLE" in RiskEngine().evaluate(ctx(11, 0)).blocks


def test_t2122_no_opening_block_and_no_stock_path():
    """T-2122 (owner 28 Oct 2026): the 15-minute OPENING block (house convention, no NSE rule), the null no-trade window
    and the stock-options block (calibrated: false) are deleted. At 09:20 nothing says OPENING; a stock gets no
    STOCK_* block; risk.yaml has neither session_rules nor stock_options."""
    import yaml
    from pathlib import Path
    from orchestrator import risk as risk_module
    from orchestrator.session import MarketSession, MarketSessionEngine
    result = RiskEngine().evaluate(ctx(9, 20))
    assert "OPENING_SESSION_NO_TRADE" not in result.blocks
    assert not [b for b in RiskEngine().evaluate(replace(ctx(11, 0), instrument="RELIANCE")).blocks if b.startswith("STOCK_")]
    assert not hasattr(risk_module, "StockRiskEvidence") and "OPENING" not in MarketSession.__members__
    assert not hasattr(MarketSessionEngine, "is_opening_period")
    cfg = yaml.safe_load((Path(__file__).resolve().parents[2] / "config" / "risk.yaml").read_text(encoding="utf-8"))
    assert "session_rules" not in cfg and "stock_options" not in cfg


def test_intraday_option_signal_has_no_1430_fallback(monkeypatch):
    """D-19: ideas.yaml options.last_signal_ist missing -> no signal (fail closed), never the old '14:30' literal."""
    seen = []
    monkeypatch.setattr(idea_options.market_schedule, "resolve_time", lambda v, d, s=None: seen.append(v))
    bar = type("B", (), {"session": date(2026, 10, 15)})()
    prev = type("P", (), {})()
    monkeypatch.setattr(idea_options, "option_bias", lambda p: "CE")
    assert idea_options.find_intraday_signal(prev, [bar], {"options": {}}) is None
    assert "14:30" not in seen
