"""T-2958: an idea's exit / stop alert on a contract the owner holds (unlinked) is recorded CRITICAL by the alert
service, like the Desk feed shows it since T-2927 (alert_budget.mark_held_contracts in the monitor build). Before the
fix the stored alert and its history stayed INFO. Every idea, position and price is SIMULATED; fixed clock."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from ideas.alert_history import AlertHistory, default_source, default_states
from ideas.alerts import service
from ideas.alerts.model import Fact
from ideas.ideas.store import IdeaStore
from ideas.storage import Repository

T0 = datetime(2026, 11, 5, 9, 45, tzinfo=timezone.utc)   # 15:15 IST, Thursday 5 Nov 2026
DAY = "2026-11-05"
SYMBOL = "XSIM26NOV77CE"


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _exit_fact(kind="TIME_EXIT", idea="sim-idea-1", ref="time-exit-1") -> Fact:
    return Fact(kind=kind, subject=f"idea:{idea}", severity="info", producer="TEST", producer_ref=ref, at=T0,
                category="OPTION_IDEA", idea_id=idea, tradingsymbol=SYMBOL, symbol="XSIM", title=f"{kind} (SIMULATED)")


def _held(pid="pos-sim-1", symbol=SYMBOL, **kw) -> dict:
    return {"key": pid, "position_id": pid, "tradingsymbol": symbol, "exchange": "NFO", "status": "OPEN",
            "closing": False, "link": None, "hint": {"idea_ids": ["sim-idea-1"]}, **kw}


def _stored(store, aid):
    with store.connect() as conn:
        return service.get(conn, aid)


def test_the_stored_alert_of_an_exit_on_a_held_contract_is_critical(store):
    with store.connect() as conn:
        out = service.report_in(conn, _exit_fact(), T0)
    assert _stored(store, out["alert_id"])["severity"] == "info"   # recorded without the positions (the old answer)
    with store.connect() as conn:
        assert service.held_contracts_in(conn, [_held()], T0 + timedelta(seconds=5)) == 1
    row = _stored(store, out["alert_id"])
    assert row["severity"] == "critical" and row["position_id"] == "pos-sim-1"
    with store.connect() as conn:
        actions = [r[0] for r in conn.execute("SELECT action FROM alert_events WHERE alert_id=? ORDER BY id",
                                              (out["alert_id"],))]
        assert actions[-1] == "ESCALATED"
        assert service.held_contracts_in(conn, [_held()], T0 + timedelta(seconds=10)) == 0   # once only


def test_the_worker_pass_raises_it_and_the_history_says_critical(store, tmp_path):
    with store.connect() as conn:
        out = service.report_in(conn, _exit_fact(), T0)
        service.report_derived_in(conn, [_held()], T0 + timedelta(seconds=5))
    assert _stored(store, out["alert_id"])["severity"] == "critical"
    history = AlertHistory(Repository(store.database_path), default_source(store), clock=lambda: T0,
                           states=default_states(store))
    rows = {r["event_id"]: r for r in history.day(DAY)["items"]}
    assert rows["time-exit-1"]["tier"] == "critical"


def test_no_raise_for_another_contract_or_a_non_exit_kind(store):
    with store.connect() as conn:
        exit_out = service.report_in(conn, _exit_fact(), T0)
        target = service.report_in(conn, _exit_fact("TARGET_1_HIT", ref="t1"), T0)
        assert service.held_contracts_in(conn, [_held(symbol="XSIM26NOV78CE")], T0) == 0
        assert service.held_contracts_in(conn, [_held()], T0) == 1
    assert _stored(store, exit_out["alert_id"])["severity"] == "critical"
    assert _stored(store, target["alert_id"])["severity"] == "info"
