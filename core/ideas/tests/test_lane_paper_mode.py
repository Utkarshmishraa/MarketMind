"""17 Nov 2026: a per-source ``mode`` for the options lane's own-rule sources (option_lane.index_expansion and
option_lane.shock: ``alert`` | ``paper``). The index breakout / breakdown watch caught 23 of 32 index moves on 16 Nov but
the 6 alerts that could be priced all missed target 1 (local-data/live-checks/2026-11-17-index-expansion-replay.md), so it
starts in paper: a decision that passes every check is recorded and tracked exactly as an alert (the idea at the quoted
ask plus slippage, its paper-ledger row, the lane log) and shown on Ideas as a Watch row labelled Paper, but raises no
alert fact, takes no budget, list room or cap slot and never goes through the confirmation step. Shock stays alert.

The 16 Nov NIFTY candles of test_index_expansion_lane (recorded) on BANKNIFTY's token; earlier sessions and every quote
SIMULATED; fixed instants. Fails on the code before: no ``mode``, the paper decision was an ALERTED alert."""
from __future__ import annotations

import asyncio

from ideas import desk_view
from ideas import desk_view_words
from ideas.alerts import facts
from ideas.ideas import desk_action, paper_only
from ideas.ideas.option_lane import execution, expansion, fire, record, runner, shock, watch
from ideas.paper_ledger import build_rows, load_costs_config
from ideas.tests.test_index_expansion_lane import DAY, _at, _deps, store  # noqa: F401
from shared.contracts.ideas_params import load_params

AT = _at(10, 35, 2)


def _expansion(results):
    (result,) = [r for r in results if r.source == watch.INDEX_EXPANSION]
    return result


def _count(store, table: str) -> int:
    with store.connect() as conn:
        has = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] if has else 0


def test_the_config_alerts_the_index_watch_and_the_shock_and_an_absent_mode_stays_paper():
    params = load_params()
    assert expansion.settings(params)["mode"] == watch.ALERT_MODE   # owner 11 Dec 2026: no restrictions
    assert shock.settings(params)["mode"] == watch.ALERT_MODE
    block = params["option_lane"]["index_expansion"]
    assert expansion.settings({"option_lane": {"index_expansion": {k: v for k, v in block.items() if k != "mode"}}})[
        "mode"] == watch.PAPER_MODE                                     # absent: paper first
    sblock = params["option_lane"]["shock"]
    assert shock.settings({"option_lane": {"shock": {k: v for k, v in sblock.items() if k != "mode"}}})[
        "mode"] == watch.ALERT_MODE                                     # absent: as before
    for bad in ("silent", None, True):
        try:
            expansion.settings({"option_lane": {"index_expansion": {**block, "mode": bad}}})
        except expansion.ExpansionConfigError:
            continue
        raise AssertionError(f"mode {bad!r} accepted")
    assert watch.paper_sources((watch.SHOCK, shock.settings(params)),
                               (watch.INDEX_EXPANSION, expansion.settings(params))) == frozenset()   # nothing is shipped on paper


def test_in_paper_mode_a_passing_decision_is_tracked_as_an_alert_but_raises_none(store):
    pending: dict = {}
    deps = _deps(store, AT, pending, mode=watch.PAPER_MODE)
    result = _expansion(asyncio.run(runner.run_bar_close(AT, deps)))
    assert result.state == record.PAPER and result.check["passed"]
    assert result.contract == "BANKNIFTY26NOV25200PE" and result.idea_id
    # entered exactly as an alert: the quoted ask plus the configured slippage, stop and targets from the same pricing
    tick = 0.05
    assert result.entry == execution.entry_price(200.0, tick, execution.settings(deps.params))
    assert result.stop is not None and result.stop < result.entry and result.targets
    # the lane log keeps the decision (its state list unchanged: REFUSED with the paper check) with the idea and levels
    with store.connect() as conn:
        (state, failed, idea_id, words), = conn.execute(
            "SELECT state, failed_check, idea_id, words FROM option_lane_log WHERE source=?",
            (watch.INDEX_EXPANSION,)).fetchall()
        notify = conn.execute("SELECT json_extract(payload_json, '$.notify') FROM ideas WHERE idea_id=?",
                              (idea_id,)).fetchone()[0]
    assert (state, failed, idea_id, words) == ("REFUSED", fire.PAPER, result.idea_id, paper_only.LANE_REASON)
    assert notify == 0                                                  # its later events stay silent too
    # no alert, no confirmation step, no budget: nothing ALERTED anywhere
    assert _count(store, "alerts") == 0 and _count(store, "alert_lifecycle") == 0
    recorder = record.StoreRecorder(store)
    assert recorder.alerted(DAY) == 0 and recorder.alerts(DAY) == [] and recorder.counts(DAY)["decided"] == 0
    assert recorder.decided(DAY)[next(iter(recorder.decided(DAY)))] == fire.PAPER
    # tracked: the lane's own walk follows it, and the paper ledger prices it
    assert result.idea_id in {r["idea_id"] for r in store.own_levels_open()}
    rows, _ = build_rows(store, DAY, load_costs_config())
    assert result.idea_id in {r["idea_id"] for r in rows}
    # on Ideas: a Watch row labelled Paper with its reason; never an alert fact, never Ready, never approvable
    (item,) = store.inbox.items(category="OPTION_IDEA")
    assert paper_only.applies(item) and facts.from_inbox(item, None, AT) is None
    verdict = desk_action.verdict(item, "items")
    assert verdict["desk_action"] == desk_action.WATCH and verdict["watch_reason"] == paper_only.LANE_REASON
    row = desk_view.idea_row({**paper_only.stamp(dict(item)), **verdict}, "items")
    assert row["status"] == "Paper" and row["band"] == desk_view_words.WATCH and row["why"].startswith("Paper: this rule")
    # one record per leg, as an alert: the next close decides nothing again
    assert [r for r in asyncio.run(runner.run_bar_close(_at(10, 36, 2), _deps(store, _at(10, 36, 2), pending,
                                                                               mode=watch.PAPER_MODE)))
            if r.source == watch.INDEX_EXPANSION] == []


def test_a_paper_decision_needs_no_room_in_a_full_alert_list(store):
    """The session's list full (max_alerts_per_session reached by alerting sources): paper still records."""
    deps = _deps(store, AT, {}, mode=watch.PAPER_MODE)
    deps.params["option_lane"]["qualification"]["max_alerts_per_session"] = 1
    deps.recorder.alerted = lambda day: 1
    assert _expansion(asyncio.run(runner.run_bar_close(AT, deps))).state == record.PAPER


def test_flipped_to_alert_the_full_list_refuses_it_as_before(store):
    deps = _deps(store, AT, {}, mode=watch.ALERT_MODE)
    deps.params["option_lane"]["qualification"]["max_alerts_per_session"] = 1
    deps.recorder.alerted = lambda day: 1
    result = _expansion(asyncio.run(runner.run_bar_close(AT, deps)))
    assert result.state == record.REFUSED and result.check["failed_check"] == "daily_list_full"


def test_flipped_to_alert_it_alerts_and_holds_for_confirmation_as_before(store):
    result = _expansion(asyncio.run(runner.run_bar_close(AT, _deps(store, AT, {}, mode=watch.ALERT_MODE))))
    assert result.state == record.ALERTED
    (item,) = store.inbox.items(category="OPTION_IDEA")
    assert not paper_only.applies(item) and facts.from_inbox(item, None, AT) is not None
    assert record.StoreRecorder(store).alerted(DAY) == 1


def test_its_own_per_side_rule_counts_a_paper_decision_as_an_alert_would():
    from ideas.tests.test_index_expansion_lane import _bucket, _cfg, _hit, _win
    times = [_at(10, 35), _at(11, 0), _at(11, 30)]
    found = [_hit(times[0]), _hit(times[2])]
    candles = [_bucket(times[0], 25240.0), _bucket(times[1], 25275.0), _bucket(times[2], 25240.0)]
    tid = expansion.trigger_id(DAY, "NIFTY", "PE", times[0])
    cfg = {**_cfg(rearm_minutes=20), "max_per_side_session": 1}
    assert expansion.triggers(found, candles, {tid: fire.PAPER}, DAY, _at(11, 31), _win(), cfg) == []
    assert len(expansion.triggers(found, candles, {tid: "spread"}, DAY, _at(11, 31), _win(), cfg)) == 1
