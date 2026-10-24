"""T-793 RECURRING root cause (16 Oct 10:25 / 10:47 / 12:13 IST: the Orchestrator hung, every writer 'database is locked').

The lapse sweep checked each item's contract INSIDE the write transaction that lapsed an earlier item, and that check
writes the contract memory through a NEW connection (IdeaStore.remember_valid_contract): the second connection waited on
its own thread's lock for the 30 s busy timeout, per contract. The sweep now decides every lapse first and applies them
in one short transaction. SIMULATED items; no network."""
import time
from datetime import date

from orchestrator.ideas import monitor
from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_runtime import make_settings
from orchestrator.tests.test_t229_inbox import DAY, accept, ist
import pytest

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase


def test_contract_memory_writes_during_a_sweep_never_wait_on_the_sweep_itself(tmp_path, monkeypatch):
    store = IdeaStore(make_settings(tmp_path / "o.sqlite3", insight=False).database_path, "LIVE")
    store.initialize()
    accept(store, "early", ist(DAY, "10:00"))
    accept(store, "late", ist(DAY, "12:00"))
    writes = []

    def checking_contract(item, rows, today):   # as live: a VALID check records itself in the contract memory
        store.remember_valid_contract(f"X26OCT{len(writes) + 1}CE", 100 + len(writes), today, "SIMULATED valid")
        writes.append(item["event_id"])
        return None
    monkeypatch.setattr(monitor, "_item_contract", checking_contract)
    started = time.monotonic()
    lapsed = monitor.sweep(store, ist(DAY, "15:01"))
    elapsed = time.monotonic() - started
    assert [e for e, _ in lapsed] == ["early", "late"]
    assert writes == ["early", "late"]                       # both memory writes went through (old code: locked)
    assert elapsed < 5, f"the sweep waited on itself ({elapsed:.1f} s)"
    assert store.inbox.get("late")["status"] == "LAPSED"
