"""T-4012 (owner 19 Nov 2026: alert time 113 s at p95 against 10 s): the chain candle close -> run began -> bars -> quote ->
gates -> decision -> confirmation -> alert -> shown in a tab is read back from what the lane stored, as p50 / p95 against the
lane's target and hard limit, and carried by the System > Strategies body. Fixed instants, SIMULATED quotes."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from ideas.alerts import service
from ideas.alerts.model import Fact
from ideas.ideas.option_lane import timing_read
from ideas.ideas.store import IdeaStore
from ideas.system_view import strategies
from ideas.tests import test_option_lane_runner as base


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _alerted(store):
    lane = base.Lane(store, base._good)
    (result,) = base._run(lane, 10)
    assert result.state == "ALERTED"
    return result


def _send_and_show(store, result, sent_after_s: float, shown_after_s: float):
    """The alert service's two records of the lane alert: sent (first fired) and first shown in a tab."""
    fired = result.fired_at
    sent = fired + timedelta(seconds=sent_after_s)
    with store.connect() as conn:
        fact = Fact(kind="NEW_IDEA", subject=f"idea:{result.idea_id}", severity="action", producer="IDEAS:OPTION_IDEA",
                    producer_ref=result.event_id, at=sent, symbol="RELIANCE", title="RELIANCE 1520 CE", category="OPTION_IDEA",
                    idea_id=result.idea_id, entry=True)
        out = service.report_in(conn, fact, sent)
        service.record_delivery(conn, out["alert_id"], service.NOTIFY_SHOWN, now=sent + timedelta(seconds=shown_after_s))


def test_every_decision_stores_its_stage_record_and_the_chain_reads_back(store):
    result = _alerted(store)
    _send_and_show(store, result, sent_after_s=11.0, shown_after_s=1.5)
    (row,) = timing_read.alert_rows(store, base.DAY.isoformat())
    assert row["stages"]["seconds"]["wait"] == 5.0 and row["sent_at"] and row["shown_at"]
    body = timing_read.build([row], base.DAY.isoformat(), 10.0, 20.0)
    assert body["alerts"] == 1 and body["stage_records"] == 1
    assert body["candle_to_decision"]["p50_s"] == 5.0                  # the candle close to the decision (delay_s)
    assert body["candle_to_alert"]["p50_s"] == 16.0                    # + the 11 s confirmation step
    assert body["over_target"] == 1 and body["over_hard"] == 0         # 16 s is over the 10 s target, inside the 20 s limit
    chain = {c["key"]: c for c in body["chain"]}
    assert chain["confirmation"]["p50_s"] == 11.0 and chain["shown"]["p50_s"] == 1.5 and chain["wait"]["p50_s"] == 5.0
    assert "UNCALIBRATED" in body["label"] and "half arrived within 16 s" in body["text"]


def test_an_alert_still_confirming_has_no_total_and_is_never_counted_as_zero(store):
    _alerted(store)   # held for the confirmation step: no alert sent yet
    body = timing_read.build(timing_read.alert_rows(store, base.DAY.isoformat()), base.DAY.isoformat(), 10.0, 20.0)
    assert body["alerts"] == 1 and body["candle_to_alert"] == {"n": 0, "p50_s": None, "p95_s": None, "max_s": None}
    assert body["text"] == "no alert with a recorded time in this session yet"


def test_percentiles_use_the_nearest_rank_and_a_missing_value_is_left_out():
    assert timing_read.percentile([], 50) is None
    assert timing_read.percentile([1.0, 2.0, 3.0, 4.0, 100.0], 50) == 3.0
    assert timing_read.percentile([1.0, 2.0, 3.0, 4.0, 100.0], 95) == 100.0
    rows = [{"candle_close": "2026-11-06T09:25:00+05:30", "decided_at": "2026-11-06T09:25:05+05:30", "stages": None,
             "sent_at": None, "shown_at": None}]
    assert timing_read.build(rows, "2026-11-06", 10.0, 20.0)["candle_to_alert"]["n"] == 0


def test_the_strategies_body_carries_the_timing_block_when_given_and_leaves_it_out_otherwise(store):
    from datetime import datetime, timezone
    result = _alerted(store)
    _send_and_show(store, result, 11.0, 1.0)
    block = strategies.timing_block(store, base.DAY.isoformat())
    assert block["target_s"] == 10.0 and block["hard_s"] == 20.0 and block["candle_to_alert"]["n"] == 1
    assert strategies.timing_block(store, None) is None
    args = dict(phase="closed", engine=None, engine_error=None, resting=None, session=base.DAY.isoformat(), rows=[],
                open_rows=[], book=None, registry_entries={"strategies": [], "experiments": []})
    now = datetime(2026, 11, 6, 12, 0, tzinfo=timezone.utc)
    assert "timing" not in strategies.build(now, **args)
    assert strategies.build(now, **args, timing=block)["timing"]["candle_to_alert"]["n"] == 1
    json.dumps(block)   # a plain body
