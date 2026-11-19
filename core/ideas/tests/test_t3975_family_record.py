"""T-3975 slice: the verified record per idea family (ideas/alert_record.py family_record): EVERY alert that was sent, counted by how
it ended (reached target 1, stopped, cancelled before entry, ended another way, still open), losers and cancelled included, with
the net after costs of the ones the ledger priced. Fixed fake outcome records (the T-3768 shape); no network. Fails on the old
code: the record counted only priced, closed results and only "reached target 1", so stopped and cancelled alerts were invisible."""
from __future__ import annotations

import json

from ideas import alert_record as ar
from ideas.tests.test_t3768_alert_record import rec


def with_stages(i, types, **kw):
    return {**rec(i, **kw), "stages_json": json.dumps([{"type": t} for t in types])}


def test_every_sent_alert_is_counted_by_how_it_ended_and_net_is_only_over_the_priced_ones():
    rows = [rec(1, net=1000),                                                          # reached target 1, priced
            with_stages(2, ["ACTIVATED", "STOP_HIT"], net=-400),                       # stopped, priced
            with_stages(3, ["IDEA_CANCELLED"], paper="NONE", state="CANCELLED", net=None),    # cancelled before entry: unpriced
            with_stages(4, ["ACTIVATED", "TIME_EXIT"], net=50),                        # ended by the plan's time
            with_stages(5, ["ACTIVATED"], paper="OPEN", state="PAPER_OPEN", net=None),   # still open
            with_stages(6, ["SIGNAL_INVALIDATED"], paper="NONE", state="CANCELLED", net=None)]
    cell = ar.family_record(rows)["BREAKOUT"]
    assert (cell["sent"], cell["reached_target_1"], cell["stopped"], cell["cancelled_before_entry"],
            cell["ended_other"], cell["still_open"]) == (6, 1, 1, 2, 1, 1)
    assert cell["priced"] == 3 and cell["net_after_costs"] == 650.0                   # 1000 - 400 + 50; unpriced ones add nothing
    assert cell["last"] == "2026-11-16"


def test_held_back_paper_replay_and_test_records_are_never_a_sent_alert():
    rows = [rec(1), rec(2, sent=False), rec(3, filtered="loss_filter"), rec(4, provenance="REPLAY"), rec(5, provenance="TEST")]
    assert ar.family_record(rows)["BREAKOUT"]["sent"] == 1
    assert ar.family_record([rec(1, family="")]) == {}


def test_a_stop_after_target_1_is_still_a_target_1_alert_and_families_are_kept_apart():
    both = ar.family_record([with_stages(1, ["ACTIVATED", "TARGET_1_HIT", "STOP_HIT"]), rec(2, family="PULLBACK", t1=False, net=-100)])
    assert both["BREAKOUT"]["reached_target_1"] == 1 and both["BREAKOUT"]["stopped"] == 0
    assert both["PULLBACK"]["stopped"] == 1


def test_the_words_state_every_outcome_with_its_count_and_say_when_nothing_is_priced():
    rows = [rec(1, net=1000), with_stages(2, ["ACTIVATED", "STOP_HIT"], net=-400), with_stages(3, ["IDEA_CANCELLED"], paper="NONE", net=None)]
    cell = ar.family_record(rows)["BREAKOUT"]
    assert ar.family_words(cell, "Index breakout") == ("Index breakout: 3 sent, 1 reached target 1, 1 stopped, 1 cancelled before entry; "
                                                      "net after costs +₹600 over 2 priced (one lot each)")
    open_only = ar.family_record([with_stages(9, ["ACTIVATED"], paper="OPEN", state="PAPER_OPEN", net=None)])["BREAKOUT"]
    assert ar.family_words(open_only, "X") == "X: 1 sent, 1 still open; none priced yet, so no net figure"
