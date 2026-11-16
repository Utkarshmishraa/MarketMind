"""DB audit 17 Nov 2026: ``alerts.service.ack_state`` resolved the same keys three times (resolve_keys, then key_names
which resolves again, and the alert rows read twice): 8 batched reads where 4 do. It now resolves once.

Fails on the old code: the statement count of one ack_state call is 8. SIMULATED alert, fixed clock, no network."""
from __future__ import annotations

from ideas.alerts import service
from ideas.alerts.model import alert_key
from ideas.tests.test_t911_alert_service import CFG, T0, _fact, store  # noqa: F401


def test_ack_state_resolves_its_keys_once_and_says_the_same(store):  # noqa: F811
    with store.connect() as conn:
        out = service.report_in(conn, _fact(ref="ack-1"), T0, cfg=CFG)
    aid = out["alert_id"]
    with store.connect() as conn:
        service.record_ack(conn, "ack-1", "ACK", now=T0)
        rows = service.ack_rows_for(conn, [aid])
        statements: list[str] = []
        conn.set_trace_callback(statements.append)
        try:
            state = service.ack_state(conn, [aid, alert_key(aid, 2), "ack-1", "unknown-key"], rows)
        finally:
            conn.set_trace_callback(None)
    reads = [s for s in statements if s.lstrip().upper().startswith("SELECT") and "sqlite_master" not in s]
    assert len(reads) <= 4, reads                     # old code: 8 (keys resolved 3 times, rows read twice)
    assert set(state) == {aid, alert_key(aid, 2), "ack-1"}            # an unknown key names no alert
    assert all(v["alert_id"] == aid and v["acked"] for v in state.values())   # the ACK under the producer ref counts
