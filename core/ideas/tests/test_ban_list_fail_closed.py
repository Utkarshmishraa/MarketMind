"""Alert-quality gates fail CLOSED on the F&O ban list (CLAUDE.md; D-006): when today's list was never loaded, no NEW
stock-option entry is allowed (the old code read an empty set as "nothing banned"), while index derivatives (no market
wide position limit, SEBI master circular ch. 5 clauses 1.3.2.1 / 2.3.2.1) are never affected. Signal-gateway and picks-board cases are in test_signal_router.py and test_picks.py."""
from __future__ import annotations

from ideas.ideas import ban_gate, risk_gate
from shared.contracts import risk_rules
from ideas.tests.fake_kite import SESSION


def test_new_entry_block_rules():
    day = SESSION
    unloaded = {"date": day.isoformat(), "loaded": False, "symbols": frozenset()}
    loaded = {"date": day.isoformat(), "loaded": True, "symbols": frozenset({"SAIL"})}
    indices = ban_gate.index_underlyings()
    assert ban_gate.new_entry_block(unloaded, "RELIANCE", indices) == ban_gate.unknown_reason(day)
    for index in ("NIFTY", "BANKNIFTY", "NIFTY 50", "SENSEX"):
        assert ban_gate.new_entry_block(unloaded, index, indices) is None
    assert ban_gate.new_entry_block(loaded, "sail", indices) == "SAIL is in the F&O ban period (no new positions)"
    assert ban_gate.new_entry_block(loaded, "RELIANCE", indices) is None
    assert ban_gate.new_entry_block(None, "RELIANCE", indices) is None


def test_unknown_wording_matches_the_approval_gate():
    gate = {"ban_exempt_underlyings": ["NIFTY"]}
    check = risk_gate._fo_ban({"contract": {"underlying": "SAIL"}},
                              {"ban": {"date": "2026-10-06", "loaded": False, "symbols": set()}}, {}, gate)
    assert check["status"] == "UNAVAILABLE" and check["reason"] == ban_gate.unknown_reason("2026-10-06")


def test_status_treats_an_unreadable_store_as_unknown():
    class Broken:
        def loaded(self, day):
            raise OSError("locked")

        def banned_symbols(self, day):
            return frozenset()
    assert ban_gate.status(Broken(), SESSION)["loaded"] is False


def test_index_exemption_survives_an_unreadable_risk_config(monkeypatch):
    monkeypatch.setattr(risk_rules, "load_config", lambda path=None: ({}, None))
    assert {"NIFTY", "BANKNIFTY", "NIFTY 50"} <= ban_gate.index_underlyings()


