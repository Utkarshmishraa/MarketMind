"""T-446 (01 F1, F2, F10, D10): operational events for Kite transitions, missed snapshot minutes and outbox conflicts."""
import asyncio
import hashlib
import json
from datetime import datetime
from pathlib import Path

from orchestrator.inbox import Inbox
from orchestrator.operations import KiteTransitions

ROOT = Path(__file__).resolve().parents[1]


# -- kite_state_changed {from, to, host} -----------------------------------------------------------------------------

def test_one_event_per_kite_transition_never_per_read():
    watch = KiteTransitions(host="live-laptop")
    seen = [watch.observe(s) for s in ("connected", "connected", "expired", "expired", "expired", "connected", None)]
    events = [e for e in seen if e]
    assert events == [{"from": "connected", "to": "expired", "host": "live-laptop"},
                      {"from": "expired", "to": "connected", "host": "live-laptop"}]


def test_first_state_after_start_is_the_baseline_and_host_defaults_to_this_machine():
    watch = KiteTransitions()
    assert watch.observe("unverified") is None
    assert watch.host and watch.observe("connected")["host"] == watch.host


def test_health_route_emits_kite_state_changed():
    src = (ROOT / "api.py").read_text(encoding="utf-8")
    assert "kite_transitions.observe(zerodha)" in src
    assert 'telemetry.emit("kite_state_changed"' in src


# -- outbox_conflict keeps both payload hashes ----------------------------------------------------------------------

def test_outbox_conflict_keeps_both_payload_hashes(tmp_path):
    inbox = Inbox(tmp_path / "live.db")
    inbox.initialize()
    first = {"event_id": "ev1", "price": 100}
    inbox.accept(event_id="ev1", source="ORCHESTRATOR", category="TRADE", title="t", message="m", payload=first)
    second = {"event_id": "ev1", "price": 101}
    record = inbox.conflict_record("ev1", second)
    canon = lambda p: hashlib.sha256(json.dumps(p, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()  # noqa: E731
    assert record["event_id"] == "ev1"
    assert record["existing_payload_hash"] != record["incoming_payload_hash"]
    with inbox.connect() as conn:
        stored = conn.execute("SELECT payload_json FROM notification_inbox WHERE event_id='ev1'").fetchone()[0]
    assert record["existing_payload_hash"] == hashlib.sha256(stored.encode()).hexdigest()
    assert record["existing_payload_hash"] == canon(first) and record["incoming_payload_hash"] == canon(second)


def test_deliver_outbox_records_the_conflict_instead_of_dropping_it():
    src = (ROOT / "api.py").read_text(encoding="utf-8")
    block = src.split("async def deliver_outbox")[1].split("async def deliver_equity_handoffs")[0]
    assert "conflict_record" in block and 'telemetry.emit("outbox_conflict"' in block


# -- snapshot_minute_missed {minute} --------------------------------------------------------------------------------

def _recorder(monkeypatch, fail=False):
    from insight_data import snapshots
    from insight_data.kite import KiteError

    class Data:
        async def option_chain(self, symbol):
            if fail:
                raise KiteError("SIMULATED outage")
            return {"symbol": symbol}

        async def indices(self):
            raise KeyError("SIMULATED")

    class Store:
        def save_chain(self, minute, chain):
            return 1

        def save_indices(self, minute, indices):
            return None

    monkeypatch.setattr(snapshots, "SYMBOLS", ("NIFTY",))
    recorder = snapshots.Recorder(Data(), Store())
    events = []
    recorder.on_event = lambda event, **fields: events.append((event, fields))
    return recorder, events


def test_missed_session_minutes_are_marked(monkeypatch):
    from insight_data.options import IST
    recorder, events = _recorder(monkeypatch)
    asyncio.run(recorder.record_once(datetime(2026, 10, 5, 11, 0, 5, tzinfo=IST)))   # Monday, in session
    asyncio.run(recorder.record_once(datetime(2026, 10, 5, 11, 1, 3, tzinfo=IST)))
    assert events == []
    asyncio.run(recorder.record_once(datetime(2026, 10, 5, 11, 4, 2, tzinfo=IST)))   # 11:02 and 11:03 never ran
    assert [e for e, _ in events] == ["snapshot_minute_missed"] * 2
    assert [f["minute"] for _, f in events] == ["2026-10-05T11:02:00+05:30", "2026-10-05T11:03:00+05:30"]
    assert recorder.missed == ["2026-10-05T11:02:00+05:30", "2026-10-05T11:03:00+05:30"]


def test_a_minute_where_every_chain_failed_is_marked_missed(monkeypatch):
    from insight_data.options import IST
    recorder, events = _recorder(monkeypatch, fail=True)
    asyncio.run(recorder.record_once(datetime(2026, 10, 5, 11, 0, 5, tzinfo=IST)))
    assert events == [("snapshot_minute_missed", {"minute": "2026-10-05T11:00:00+05:30",
                                                  "reason": "every option chain failed"})]


def test_insight_data_wires_the_event_to_its_telemetry():
    src = (ROOT.parent / "insight_data" / "api.py").read_text(encoding="utf-8")
    assert "recorder.on_event" in src and "missed_minutes" in src
