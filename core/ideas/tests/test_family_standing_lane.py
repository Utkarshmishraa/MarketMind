"""Paper only families (owner 19 Nov 2026 21:00) in the options lane: a decision of a paper only family is recorded and
tracked as an alert would be (idea, paper ledger row, lane log) but raises no alert: no inbox alert fact, no sound, no
confirmation step, no Take now row, no list room or cap slot. The expansion test's recorded 16 Nov candles, quotes
SIMULATED, fixed instants. Fails on the code before: ``LaneDeps.paper_families`` did not exist, the decision ALERTED."""
from __future__ import annotations

import asyncio

from ideas.alerts import facts
from ideas.ideas import paper_only
from ideas.ideas.option_lane import fire, record, runner, watch
from ideas.paper_ledger import build_rows, load_costs_config
from ideas.tests.test_index_expansion_lane import DAY, _at, _deps, store  # noqa: F401

AT = _at(10, 35, 2)
FAMILY = "INDEX_BREAKDOWN"   # the family the expansion source gives a BANKNIFTY put (the source itself stays in ALERT mode)


def _result(results):
    (result,) = [r for r in results if r.source == watch.INDEX_EXPANSION]
    return result


def test_a_paper_only_family_is_recorded_as_paper_and_raises_no_alert_though_its_source_alerts(store):
    deps = _deps(store, AT, {}, mode=watch.ALERT_MODE)
    deps.paper_families = lambda: frozenset({FAMILY})
    result = _result(asyncio.run(runner.run_bar_close(AT, deps)))
    assert result.family == FAMILY and result.state == record.PAPER and result.check["passed"] and result.idea_id
    with store.connect() as conn:
        (state, failed), = conn.execute("SELECT state, failed_check FROM option_lane_log WHERE source=?",
                                        (watch.INDEX_EXPANSION,)).fetchall()
        notify = conn.execute("SELECT json_extract(payload_json, '$.notify') FROM ideas WHERE idea_id=?",
                              (result.idea_id,)).fetchone()[0]
    assert (state, failed) == ("REFUSED", fire.PAPER) and notify == 0
    recorder = record.StoreRecorder(store)
    assert recorder.alerted(DAY) == 0 and recorder.alerts(DAY) == []
    (item,) = store.inbox.items(category="OPTION_IDEA")
    assert paper_only.applies(item) and facts.from_inbox(item, None, AT) is None     # no alert fact: no sound, no banner
    rows, _ = build_rows(store, DAY, load_costs_config())
    assert result.idea_id in {r["idea_id"] for r in rows}                            # the evidence keeps growing


def test_another_family_still_alerts_exactly_as_before(store):
    deps = _deps(store, AT, {}, mode=watch.ALERT_MODE)
    deps.paper_families = lambda: frozenset({"MY_EMA_9_20_30_BREAKOUT", "INTRADAY_44EMA_PULLBACK"})
    result = _result(asyncio.run(runner.run_bar_close(AT, deps)))
    assert result.state == record.ALERTED
    (item,) = store.inbox.items(category="OPTION_IDEA")
    assert not paper_only.applies(item) and facts.from_inbox(item, None, AT) is not None


def test_a_family_promoted_back_alerts_again(store):
    deps = _deps(store, AT, {}, mode=watch.ALERT_MODE)
    deps.paper_families = lambda: frozenset()
    assert _result(asyncio.run(runner.run_bar_close(AT, deps))).state == record.ALERTED
