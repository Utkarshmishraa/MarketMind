"""T-3632 (follow-up of T-3627): a pullback read alert that sounded BEFORE the first stop hit of the dip. The stop alert at the
line carries the read, so with the committed alerts.yaml the read alert is ended (SUPERSEDED) and one alert stays open for
the dip; later hits in the dip are folded. SIMULATED position and prices, fixed clock; no Kite, no orders."""
from __future__ import annotations

from datetime import timedelta

import pytest

from ideas.alerts import config as service_config
from ideas.alerts import service
from ideas.alerts.service import OPEN_STATES, effective_state
from ideas.tests.test_t911_alert_service import T0, _fact, store  # noqa: F401
from trades import position_state

LINE = "5m"
CFG = {"deeper_r": 0.5}
DAY = "2026-10-19"


@pytest.mark.parametrize("stop_kind", ["STOP_HIT", "TRAILING_STOP_HIT"])
def test_a_stop_alert_after_a_sounded_read_leaves_one_open_alert_for_the_position(store, stop_kind):
    cfg = service_config.load()
    assert cfg["error"] is None
    with store.connect() as conn:
        read = service.report_in(conn, _fact(kind="PULLBACK_READ", severity="action", ref="read1"), T0, cfg=cfg)
        stop = service.report_in(conn, _fact(kind=stop_kind, severity="critical", ref="hit1"), T0 + timedelta(seconds=40), cfg=cfg)
        rows = {r["alert_id"]: dict(r) for r in conn.execute("SELECT * FROM alerts")}
    assert rows[read["alert_id"]]["resolve_reason"] == "SUPERSEDED"
    open_now = [r for r in rows.values() if effective_state(r, T0 + timedelta(seconds=41)) in OPEN_STATES]
    assert [r["alert_id"] for r in open_now] == [stop["alert_id"]]


def test_the_stop_after_a_sounded_read_carries_the_read_and_the_rest_of_the_dip_is_folded():
    memory = None
    sounded = []
    for kind, level, line in (("PULLBACK_READ", None, None), ("TRAILING_STOP_HIT", 650.0, LINE),
                              ("TRAILING_STOP_HIT", 655.0, LINE), ("PULLBACK_FAILING", None, None)):
        sounds, _why, memory = position_state.decide(memory, kind, level, DAY, at_line=line, cfg=CFG)
        sounded.append(sounds)
    # the read sounded first; the stop at the line is the dip's one further alert (it carries the read); the rest is History
    assert sounded[:3] == [True, True, False]
