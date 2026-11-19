"""T-4031 reopened (live 19 Nov 2026 09:45 IST, Account B, NIFTY Nov 25150 Call: opened 09:37 at 156.35 and added to,
average entry 184.61): the card was right ("No target hit: average 184.61 after adds is above them") but a "Target 1
hit" alert still rang at 183.75 and the ladder showed "Target 1 reached 09:45" under the 184.61 entry at a negative net.

Root cause: the first fix changed only the verdict (personal_rules.verdict_for). The alert (personal_levels.
_record_target_hits) and the ladder's 'reached' mark (view_file.targets, from the recorded event) still judged a target
against the price alone. All three now share one rule, personal_rules.under_average.

Fixed clock (the test_personal_trades one), the mocked server; no network."""
from __future__ import annotations

from datetime import timedelta

from trades import view_file
from trades.personal_rules import under_average
from trades.tests.test_personal_trades import NOW, run, setup, sync, types  # noqa: F401  (fixture)


def added_to(upstream, avg: float, ltp: float, qty: int = 1400) -> None:
    """The leg after adds at worse prices, trading at ``ltp``: Kite's average moves, the rule targets (60 / 65 / 72)
    stay where they were."""
    upstream.ltp = ltp
    row = {**upstream.position(qty), "average_price": avg, "lots": qty // 350}
    upstream.positions_body = {"open": [row], "net": [row], "day": []}


def test_one_rule_side_signed_unknown_is_judged_as_before():
    assert under_average(183.75, 184.61, 1) and under_average(184.61, 184.61, 1) and not under_average(197.45, 184.61, 1)
    assert under_average(120.0, 100.0, -1) and not under_average(90.0, 100.0, -1)        # a sold leg, mirrored
    assert not under_average(60.0, None, 1) and not under_average(None, 50.0, 1)


def test_no_target_alert_for_a_target_at_or_under_the_average_entry(setup):  # noqa: F811
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))                                # opened at 51.0: stop 42, targets 60 / 65 / 72
    added_to(upstream, 62.0, ltp=61.0)                               # average 62.0 above T1 60; at 61: a loss
    run(sync(upstream, tracker, NOW + timedelta(minutes=5)))
    run(sync(upstream, tracker, NOW + timedelta(minutes=6)))
    assert "TARGET_1_HIT" not in types(tracker)                      # old: TARGET_1_HIT (the 09:45 alert)
    assert [e["event_type"] for e in upstream.inbox if e["event_type"].startswith("TARGET")] == []
    pos = tracker.positions(NOW, "all")["items"][0]
    assert pos["level_hits"]["targets"] == [] and pos["avg_price"] == 62.0
    assert all(t["hit_at"] is None for t in view_file.targets(pos))  # and no 'reached' mark on the ladder


def test_a_target_past_the_average_still_rings_once_reached(setup):  # noqa: F811
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    added_to(upstream, 62.0, ltp=66.0)                               # past T2 65, which is above the average 62
    run(sync(upstream, tracker, NOW + timedelta(minutes=5)))
    run(sync(upstream, tracker, NOW + timedelta(minutes=6)))
    hits = [t for t in types(tracker) if t.startswith("TARGET_") and t.endswith("_HIT")]
    assert hits == ["TARGET_2_HIT"]                                  # T1 (under the average) never rings; T2 does
    assert [h["n"] for h in tracker.positions(NOW, "all")["items"][0]["level_hits"]["targets"]] == [2]


def test_the_ladder_never_marks_such_a_target_reached_whatever_was_recorded():
    """A leg whose TARGET_1_HIT was recorded before this fix (the live 19 Nov leg) loses the mark too."""
    item = {"side": "BUY", "avg_price": 184.61, "levels": {"targets": [183.75, 197.45, 219.90]},
            "level_hits": {"targets": [{"n": 1, "at": "2026-11-19T04:15:00+00:00", "level": 183.75, "traded": 183.75}]}}
    rows = view_file.targets(item)
    assert rows[0] == {"n": 1, "price": 183.75, "hit_at": None, "under_average": True}    # old: hit_at 04:15
    assert rows[1] == {"n": 2, "price": 197.45, "hit_at": None}
    kept = view_file.targets({**item, "avg_price": 170.0})          # the same hit above the average keeps its time
    assert kept[0]["hit_at"] == "2026-11-19T04:15:00+00:00" and "under_average" not in kept[0]
