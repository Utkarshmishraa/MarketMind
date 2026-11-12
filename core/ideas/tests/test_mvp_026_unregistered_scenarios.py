"""MM-MVP-026 (T-3299): System > Strategies flags a scenario config hash with no research record. Fails on the old code:
the strategies part had no registration block and its scenario rows no ``registered`` flag, so an alert whose scenario
settings were never recorded looked the same as one that was.

* an alert of the session whose audit scenario hash has no strategy record is 'unregistered' (act);
* a switched-on scenario with no record is listed (watch); with every hash recorded the block is calm (info);
* a registry that could not be read says so; the scenario rows then carry registered None, never False.
Every row is SIMULATED; a fixed clock, a temporary store.
"""
from __future__ import annotations

from ideas.system_view import strategies as st
from ideas.tests.test_mvp_028_strategy_status import TODAY, _book, _build, _log, store  # noqa: F401


def _alert(store, trigger, sid, digest, minute):
    _log(store, trigger, "ALERTED", None, source="scenario", family=f"SCENARIO_{sid}", scenario=sid, regime="uptrend",
         current="uptrend", minute=minute, idea_id=f"idea-{trigger}", scenario_hash=digest)


def _entries(hashes):
    return {"strategies": [{"id": f"lane-scenario-{i}", "config_hash": h, "maturity": "EXPERIMENTAL", "version": 1}
                           for i, h in enumerate(hashes)], "experiments": []}


def test_an_alert_whose_scenario_hash_has_no_record_is_unregistered(store):
    book = _book(on=("B2",))
    b2 = book.scenarios["B2"].config_hash
    configured = [s.config_hash for s in book.scenarios.values() if s.enabled]
    _alert(store, "a1", "B2", b2, 1)
    _alert(store, "a2", "B2", "0123456789ab", 2)          # settings that were never recorded
    body = _build(store, book=book, entries=_entries(configured))
    reg = body["registration"]
    assert reg["tone"] == "act" and reg["unregistered"] == [{"scenario": "B2", "config_hash": "0123456789ab", "alerts": 1}]
    assert "0123456789ab" in reg["text"] and reg["unregistered_configured"] == []
    rows = {r["id"]: r for r in body["scenarios"]["rows"]}
    assert rows["B2"]["registered"] is True


def test_a_switched_on_scenario_with_no_record_is_listed_and_all_recorded_is_calm(store):
    book = _book(on=("R1",))
    on = {s.scenario_id: s.config_hash for s in book.scenarios.values() if s.enabled}
    missing = _build(store, book=book, entries=_entries([h for sid, h in on.items() if sid != "R1"]))
    reg = missing["registration"]
    assert reg["tone"] == "watch" and reg["unregistered"] == []
    assert reg["unregistered_configured"] == [{"id": "R1", "config_hash": on["R1"]}]
    assert {r["id"]: r for r in missing["scenarios"]["rows"]}["R1"]["registered"] is False
    calm = _build(store, book=book, entries=_entries(list(on.values())))["registration"]
    assert calm["tone"] == "info" and calm["unregistered"] == [] and calm["unregistered_configured"] == []


def test_a_registry_that_cannot_be_read_says_so_and_never_claims_unregistered(store):
    _alert(store, "a1", "B2", "0123456789ab", 1)
    body = _build(store, book=_book(on=("B2",)), entries=st.Failed("FileNotFoundError: no research registry"))
    assert body["registration"]["status"] == "unavailable"
    assert "could not be read" in body["registration"]["reason"]
    assert all(r["registered"] is None for r in body["scenarios"]["rows"])
