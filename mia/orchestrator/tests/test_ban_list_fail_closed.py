"""Alert-quality gates fail CLOSED on the F&O ban list (CLAUDE.md; D-006): when today's list was never loaded, the idea
engine's slow and staged passes create no NEW stock-option ideas (the old code read an empty set as "nothing banned"),
while index derivatives (no market wide position limit, SEBI master circular ch. 5 clauses 1.3.2.1 / 2.3.2.1) are
never affected. Signal-gateway and picks-board cases are in test_signal_router.py and test_picks.py."""
from __future__ import annotations

import asyncio
from datetime import timezone

from orchestrator.ban_list import BanListStore
from orchestrator.ideas import ban_gate, risk_gate
from orchestrator.ideas.service import PassTuning
from orchestrator.tests.fake_kite import SESSION, at_ist, build_service

UTC = timezone.utc


def _service(tmp_path, monkeypatch, *, load: list[str] | None):
    service, kite, names = build_service(tmp_path, symbols=12, watch=4, scale=100.0, monkeypatch=monkeypatch)
    service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0, quote_screen=False)
    store = BanListStore(tmp_path / "ban.sqlite3")
    store.initialize()
    if load is not None:
        store.set_ban_list(load, as_of=SESSION, source="NSE")
    service.ban_list = store
    return service, kite, names


def _five_minute_tokens(kite):
    return {r[0] for r in kite.requests if r[1] == "5m" and r[0] < 100_000}


def test_staged_pass_keeps_only_the_index_when_the_list_is_not_loaded(tmp_path, monkeypatch):
    service, _, _ = _service(tmp_path, monkeypatch, load=None)
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert service.state["timeliness"]["fast_universe"] == 1                       # NIFTY 50 only
    assert service.state["ban_list"] == {"date": SESSION.isoformat(), "loaded": False,
                                         "unknown": ban_gate.unknown_reason(SESSION)}


def test_staged_pass_with_a_loaded_list_skips_only_the_banned_stock(tmp_path, monkeypatch):
    service, _, names = _service(tmp_path, monkeypatch, load=[])
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    everyone = service.state["timeliness"]["fast_universe"]
    assert everyone == 1 + len(names) and service.state["ban_list"]["unknown"] is None
    banned, _, _ = _service(tmp_path / "b", monkeypatch, load=[names[0]])
    asyncio.run(banned.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert banned.state["timeliness"]["fast_universe"] == everyone - 1


def test_slow_pass_requests_no_stock_option_series_when_the_list_is_not_loaded(tmp_path, monkeypatch):
    loaded, kite_ok, _ = _service(tmp_path, monkeypatch, load=[])
    asyncio.run(loaded.slow_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert _five_minute_tokens(kite_ok)                                              # option candidates were scanned
    unknown, kite, _ = _service(tmp_path / "u", monkeypatch, load=None)
    asyncio.run(unknown.slow_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert _five_minute_tokens(kite) == set()                                       # none: ban status unknown


def test_no_ban_store_keeps_the_old_disabled_behaviour(tmp_path, monkeypatch):
    service, _, names = _service(tmp_path, monkeypatch, load=None)
    service.ban_list = None
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert service.state["timeliness"]["fast_universe"] == 1 + len(names)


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
    monkeypatch.setattr(risk_gate, "load_config", lambda path=None: ({}, None))
    assert {"NIFTY", "BANKNIFTY", "NIFTY 50"} <= ban_gate.index_underlyings()



def test_ban_unknown_mid_session_keeps_exits_of_active_staged_ideas_but_blocks_new_entries(tmp_path, monkeypatch):
    """Alert-flow audit 9 Oct: the ban gate blocks NEW entries only. When the status turns unknown (or a stock enters
    the list) while a staged idea on that stock is ACTIVE, the stock is still simulated so the held idea's stop /
    target / exit events keep coming (the slow pass already exempted active option ideas); no new idea is stored."""
    from orchestrator.ideas.lifecycle import Idea, stable_id
    from orchestrator.tests.fake_kite import at_ist as at
    from orchestrator.tests.test_monitor_links import contract
    service, _, names = _service(tmp_path, monkeypatch, load=None)   # ban status unknown all along (fail closed)
    held = names[0]
    idea = Idea(idea_id=stable_id("STAGED", held, "CE", SESSION, 1), kind="OPTION", symbol=held, side="BUY",
                family="STAGED_BREAKOUT", horizon="OPTION", entry=10.0, entry_at=at(SESSION, "10:00"), stop=8.0,
                targets=[11.0, 12.0, 13.0], reasons=["SIMULATED"], opened_session=SESSION,
                contract={**contract(f"{held}SIMCE", 990001), "expiry": "2026-12-31", "underlying": held},
                status="ACTIVE")
    idea.emit("IDEA", at(SESSION, "09:50"), 10.0, horizon="OPTION", stop=8.0, targets=[11.0, 12.0, 13.0],
              reasons=["SIMULATED"], underlying_invalidation=None, score=None, condition="above", cycle=1)
    idea.emit("ACTIVATED", at(SESSION, "10:00"), 10.0, stop=8.0, targets=[11.0, 12.0, 13.0])
    service.store.save_ideas([idea])
    before = {i["idea_id"] for i in service.store.ideas(None, 5000, SESSION.isoformat(), False, 0, "none")}
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert service.state["timeliness"]["fast_universe"] == 2   # NIFTY 50 + the held stock (was NIFTY only)
    after = service.store.ideas(None, 5000, SESSION.isoformat(), False, 0, "none")
    assert not [i for i in after if i["idea_id"] not in before and i["symbol"] != "NIFTY"]   # no new stock entry
