"""T-905 / SSOT-01: RiskEngine's last-new-entry cut-off. risk.yaml entry.last_new_entry_time_ist is the session-schedule
anchor "INDEX.close" (T-873 / T-874). The old code split it on ':' with a '14:45' default and `except ValueError: pass`,
so the anchor never parsed and PAST_ENTRY_CUTOFF never fired in RiskEngine (pipeline.py). It now resolves the value with
market_schedule.resolve_time for the evaluation day (as ideas/risk_gate.py does) and FAILS CLOSED with a named block
when the value is missing, unparseable or unresolvable. SIMULATED contexts, fixed clocks."""
from datetime import date, timedelta, timezone


import market_schedule
from orchestrator.ideas import options as idea_options

IST = timezone(timedelta(hours=5, minutes=30))


def test_intraday_option_signal_has_no_1430_fallback(monkeypatch):
    """D-19: ideas.yaml options.last_signal_ist missing -> no signal (fail closed), never the old '14:30' literal."""
    seen = []
    monkeypatch.setattr(idea_options.market_schedule, "resolve_time", lambda v, d, s=None: seen.append(v))
    bar = type("B", (), {"session": date(2026, 10, 15)})()
    prev = type("P", (), {})()
    monkeypatch.setattr(idea_options, "option_bias", lambda p: "CE")
    assert idea_options.find_intraday_signal(prev, [bar], {"options": {}}) is None
    assert "14:30" not in seen
