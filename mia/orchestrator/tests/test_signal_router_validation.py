"""Audit Q-005 (C7): the gateway blocks a signal whose invalidation is on the wrong side of the trigger close.

The pydantic model only checked that both prices are positive; ``premium_levels`` then took ``min(mapped, floor)``, so
a CE signal with its invalidation ABOVE the trigger close still produced a plausible-looking premium stop (the floor)
and could enter the inbox. Now it is blocked WRONG_SIDE_INVALIDATION and recorded like any other block."""
import pytest

from orchestrator.signal_router import wrong_side_invalidation, SignalIn
from orchestrator.tests.test_signal_router import Harness, cfg_file, no_gate_block, payload  # noqa: F401 - fixtures


@pytest.mark.parametrize("side,trigger,invalidation", [
    ("CE", 24557.3, 24600.0),     # long: invalidation above the close
    ("CE", 24557.3, 24557.3),     # long: equal is not below
    ("PE", 24557.3, 24500.0),     # short: invalidation below the close
])
def test_wrong_side_invalidation_is_blocked_and_recorded(tmp_path, cfg_file, no_gate_block, side, trigger, invalidation):
    h = Harness(tmp_path, cfg_file("submit"))
    body = h.post(payload(side=side, trigger_close=trigger, invalidation=invalidation)).json()
    assert body["status"] == "blocked" and body["reason"].startswith("WRONG_SIDE_INVALIDATION"), body
    assert h.inbox() == [] and h.live.ideas(limit=10) == []
    with h.live.connect() as conn:
        row = conn.execute("SELECT status, reason FROM engine_signals").fetchone()
    assert row["status"] == "blocked" and row["reason"].startswith("WRONG_SIDE_INVALIDATION")
    assert h.premium_calls == 0          # blocked before any contract / premium lookup


def test_observe_mode_reports_the_wrong_side_block_as_would_be(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe"))
    body = h.post(payload(invalidation=24600.0)).json()
    assert body["status"] == "observed"
    assert body["would_be"]["status"] == "blocked"
    assert body["would_be"]["reason"].startswith("WRONG_SIDE_INVALIDATION")


def test_right_side_signals_pass_the_check():
    assert wrong_side_invalidation(SignalIn.model_validate(payload())) is None                       # CE below
    assert wrong_side_invalidation(SignalIn.model_validate(
        payload(side="PE", trigger_close=24557.3, invalidation=24600.0))) is None                    # PE above


# T-432 (ML Q-005, second part): the engine's own data-quality report is checked by the gateway.
from orchestrator.signal_router import failed_data_quality  # noqa: E402


@pytest.mark.parametrize("dq,why", [
    ({"gap_open": True, "warm": True}, "data gap open"),
    ({"gap_open": False, "warm": False}, "not warm"),
    ({"gap_open": False, "warm": True, "prefilter": {"enabled": True, "passed": False}}, "prefilter not passed"),
])
def test_failed_data_quality_is_blocked_and_recorded(tmp_path, cfg_file, no_gate_block, dq, why):
    h = Harness(tmp_path, cfg_file("submit"))
    body = h.post(payload(data_quality=dq)).json()
    assert body["status"] == "blocked" and body["reason"].startswith("DATA_QUALITY_FAILED") and why in body["reason"]
    assert h.inbox() == [] and h.premium_calls == 0
    with h.live.connect() as conn:
        assert conn.execute("SELECT status FROM engine_signals").fetchone()["status"] == "blocked"


def test_clean_or_absent_data_quality_passes_the_check():
    clean = {"gap_open": False, "warm": True, "bar_sources": {"5m": "TICKS"},
             "prefilter": {"enabled": True, "passed": True}, "invalidation_quality": "OK"}
    assert failed_data_quality(SignalIn.model_validate(payload(data_quality=clean))) is None
    assert failed_data_quality(SignalIn.model_validate(payload(data_quality={}))) is None
    assert failed_data_quality(SignalIn.model_validate(
        payload(data_quality={"prefilter": {"enabled": False, "passed": False}}))) is None


@pytest.mark.parametrize("dq", [{"gap_open": "true"}, {"gap_open": 1}, {"warm": "false"}, {"warm": 0},
                                {"prefilter": {"enabled": True, "passed": None}}])
def test_odd_data_quality_values_fail_closed(dq):
    assert failed_data_quality(SignalIn.model_validate(payload(data_quality=dq))).startswith("DATA_QUALITY_FAILED")
