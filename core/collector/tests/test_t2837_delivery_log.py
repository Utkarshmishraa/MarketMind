"""T-2837 (T-2136, found 29 Oct, live check 5 Nov): every delivered signal was stored in full twice, in the collector's
``signals`` and in ideas' ``engine_signals``. Now, for a signal ideas recorded, the collector writes a delivery log; a
signal ideas never saw keeps its payload here. No schema change and no stored row touched.
Old code: every row holds the payload. SIMULATED signals; no Kite, no network."""
from __future__ import annotations

import json
import sqlite3

import pytest

from collector.state import RECORDED_BY_IDEAS, StateStore, step
from collector.types import SymbolState

from .b_fixtures import at, make_cfg, trigger_ctx

SESSION = "2026-10-06"
COLUMNS = ["signal_id", "session", "symbol", "side", "trigger_ts_open", "trigger_ts_close", "trigger_close",
           "invalidation", "config_hash", "delivery", "response_json", "payload_json", "created_at"]


def _signal():
    _, _, sig = step(SymbolState("NIFTY"), trigger_ctx(at(10, 20)), make_cfg())
    return sig


def _store(tmp_path):
    return StateStore(tmp_path / "e.sqlite3", cooldown_minutes=30)


@pytest.mark.parametrize("delivery", sorted(RECORDED_BY_IDEAS))
def test_a_signal_ideas_recorded_is_only_a_delivery_row_here(tmp_path, delivery):
    store, sig = _store(tmp_path), _signal()
    assert store.save_signal(sig, delivery, {"status": delivery.lower(), "would_be": {"status": "blocked"}}) is True
    row = store.signals(SESSION)[0]
    assert row["payload"] == {} and row["response"] is None
    assert (row["signal_id"], row["side"], row["delivery"]) == (sig.signal_id, sig.side, delivery)
    assert row["trigger_close"] == sig.trigger_close and row["invalidation"] == sig.invalidation
    assert row["config_hash"] == sig.config_hash
    store.close()


@pytest.mark.parametrize("delivery", ["FAILED", "STALE", "REFUSED"])
def test_a_signal_ideas_never_saw_keeps_its_evidence_here(tmp_path, delivery):
    store, sig = _store(tmp_path), _signal()
    assert store.save_signal(sig, delivery, {"error": "ConnectError"}) is True
    row = store.signals(SESSION)[0]
    assert row["payload"]["signal_id"] == sig.signal_id and row["response"] == {"error": "ConnectError"}
    store.close()


def test_a_row_stored_before_stays_readable_and_the_schema_is_unchanged(tmp_path):
    store, sig = _store(tmp_path), _signal()
    conn = sqlite3.connect(tmp_path / "e.sqlite3")
    conn.execute("INSERT INTO signals(signal_id,session,symbol,side,trigger_ts_open,trigger_ts_close,trigger_close,"
                 "invalidation,config_hash,delivery,response_json,payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 ("old-row", SESSION, "NIFTY", "CE", "2026-10-06T10:15:00+05:30", "2026-10-06T10:20:00+05:30", 100.0, 99.0,
                  "hash", "OBSERVED", json.dumps({"status": "observed"}), json.dumps({"signal_id": "old-row", "pdc": 98.0})))
    conn.commit()
    assert [r[1] for r in conn.execute("PRAGMA table_info(signals)")] == COLUMNS
    conn.close()
    store.save_signal(sig, "OBSERVED")
    rows = {r["signal_id"]: r for r in store.signals(SESSION)}
    assert rows["old-row"]["payload"] == {"signal_id": "old-row", "pdc": 98.0}
    assert rows["old-row"]["response"] == {"status": "observed"}
    assert rows[sig.signal_id]["payload"] == {}
    store.close()
