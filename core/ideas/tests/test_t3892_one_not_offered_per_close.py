"""T-3892 (live 17 Nov 2026: 81 NOT_OFFERED info rows in a session, often 2-3 per symbol at one close, and they pushed the alert
latency p90 to 1,043 s): one info row per underlying, side and candle close, whichever rules failed on it; every trigger's own
reason stays in the lane log. Fixed instants, SIMULATED contracts, a real ideas store. Fails on the old code: one inbox row per
trigger (three rules refused on one close gave three rows)."""
from __future__ import annotations

from datetime import timedelta

import pytest

from ideas.ideas.option_lane import check, record
from ideas.ideas.store import IdeaStore
from ideas.tests.test_t3286_lane_alert_noise import CLOSE, DAY, TATA, TATA_PE, _trigger


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _refused(trigger, contract=TATA, why="spread too wide"):
    verdict = check.Verdict(False, "spread", True, why, {"ask": 9.6})
    return record.Decision(trigger, record.REFUSED, why, trigger.bar_close_at + timedelta(seconds=10), 0.1, contract=contract,
                           verdict=verdict, entry=9.6, stop=7.9, targets=(11.3,))


def _rows(store):
    with store.connect() as conn:
        return [r[0] for r in conn.execute("SELECT event_id FROM notification_inbox WHERE json_extract(payload_json,'$.event_type')='NOT_OFFERED'")]


def test_three_rules_refused_on_one_close_make_one_info_row_and_three_log_rows(store):
    outs = [record.record(store, _refused(_trigger(fam))) for fam in ("MY_EMA_9_20_45_BREAKOUT", "MY_STOCK_EMA_9_20_45_HOLD_2_SESSIONS",
                                                                      "MY_STOCK_EMA_9_20_45_HOLD_3_SESSIONS")]
    assert [o["inbox"] is not None for o in outs] == [True, False, False]                  # old: three rows
    assert len(_rows(store)) == 1
    with store.connect() as conn:
        log = conn.execute("SELECT trigger_id, event_id FROM option_lane_log WHERE state='REFUSED' ORDER BY id").fetchall()
    assert len(log) == 3 and len({r[1] for r in log}) == 3                                  # every reason is logged, each under its own id
    assert log[0][1] in _rows(store) and log[1][1] not in _rows(store)                       # only the first has an inbox row behind it
    assert len(record.decided_ids(store, DAY.isoformat())) == 3                             # and each trigger is decided


def test_another_side_or_another_close_is_another_row(store):
    record.record(store, _refused(_trigger("MY_EMA_9_20_45_BREAKOUT")))
    record.record(store, _refused(_trigger("MY_EMA_9_20_45_BREAKDOWN", side="PE"), contract=TATA_PE))
    record.record(store, _refused(_trigger("MY_EMA_9_20_45_BREAKOUT", at=CLOSE - timedelta(minutes=45))))
    assert len(_rows(store)) == 3
