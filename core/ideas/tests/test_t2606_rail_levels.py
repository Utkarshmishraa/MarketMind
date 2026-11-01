"""T-2606: the alerts rail shows a new idea's "Entry · Stop · Risk 1 lot" line on every page, not only on a Desk tab.

The rail builds the line from the queue row (core/web/components/alerts-global/alert-box.js ideaLevelsLine: the
entry is payload.price, the stop payload.detail.stop, the risk the server's risk_1_lot.text). After T-2592 a Desk tab's
rail reads view=desk, which carries them, and every other tab reads view=alerts, which did not: the same idea had the
line on the Desk only. view=alerts now carries those three small fields (chosen over dropping the line: a few numbers
per waiting idea). Old code: payload.price, payload.detail and risk_1_lot were not in view=alerts. SIMULATED rows."""
from __future__ import annotations

import copy

from ideas.ideas import read_views

ITEM = {"event_id": "q1", "status": "PENDING_APPROVAL", "category": "OPTION_IDEA", "desk_action": "TAKE",
        "payload": {"event_type": "ACTIVATED", "side": "BUY", "underlying": "NIFTY", "price": 121.68,
                    "detail": {"stop": 100.0, "targets": [140.0], "evidence": {"big": "x" * 400}},
                    "contract": {"tradingsymbol": "NIFTY26N0324400CE", "option_type": "CE", "underlying": "NIFTY"}},
        "risk_1_lot": {"text": "Risk 1 lot: ₹1,626 (to the stop, with charges)", "rupees": 1626.0, "basis": "x" * 200}}
BODY = {"mode": "LIVE", "as_of": "2026-11-02T05:40:00+00:00", "alerts": [], "alerts_derived": [], "active": [],
        "queue": {"items": [ITEM]}, "alerts_policy": {}, "alert_stats": {"flood": False}}


def test_the_alerts_view_carries_the_rail_levels_line():
    row = read_views.alerts_view(copy.deepcopy(BODY))["queue"]["items"][0]
    assert row["payload"]["price"] == 121.68                        # old code: KeyError
    assert row["payload"]["detail"] == {"stop": 100.0}
    assert row["risk_1_lot"] == {"text": "Risk 1 lot: ₹1,626 (to the stop, with charges)"}
    assert "evidence" not in str(row) and "basis" not in row["risk_1_lot"]   # only what the line reads


def test_a_row_without_levels_gains_nothing():
    bare = {**BODY, "queue": {"items": [{"event_id": "q2", "payload": {"event_type": "APPROACHING", "detail": {"spot": 1}}}]}}
    row = read_views.alerts_view(copy.deepcopy(bare))["queue"]["items"][0]
    assert row == {"event_id": "q2", "payload": {"event_type": "APPROACHING"}}


def test_the_etag_ignores_detail_the_rail_does_not_read():
    _, etag, _ = read_views.render_monitor(copy.deepcopy(BODY), "alerts")
    other = copy.deepcopy(BODY)
    other["queue"]["items"][0]["payload"]["detail"]["targets"] = [150.0]
    other["queue"]["items"][0]["risk_1_lot"]["rupees"] = 1700.0
    assert read_views.render_monitor(other, "alerts")[1] == etag
    other["queue"]["items"][0]["payload"]["detail"]["stop"] = 99.0
    assert read_views.render_monitor(other, "alerts")[1] != etag
