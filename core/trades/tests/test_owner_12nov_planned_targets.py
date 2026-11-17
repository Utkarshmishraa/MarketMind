"""Owner 12 Nov 2026 ("Nifty fut targets are not available"): NIFTY JAN FUT (entry 25,324, stop 24,810, T1 25,955) showed
Target 2 and Target 3 blank on the Trades price ladder, while BANKNIFTY JAN FUT past its T1 showed T2-T4 in +1 R steps:
the further targets came only from the rule's extension (trades.target_extension, config/ideas.yaml
exits.extend_targets), made once every target was reached. Now the same rule's grid is known from the start and served
labelled planned; the futures risk tile shows side x (stop - entry) x qty before charges instead of "Risk not known".
Old behaviour: no ``planned`` function, the file's targets were T1 only, the risk was "Risk not known". SIMULATED prices,
mocked server, fixed clock; no Kite, no orders."""
from __future__ import annotations

from datetime import timedelta

from trades import target_extension, view_file, view_parts
from trades.tests.test_owner_5nov_targets_extend import at_price, env, opened  # noqa: F401 - the fixture
from trades.tests.test_t400_alerts import NOW

CFG = {"step_r": 1.0, "count": 3, "tick": 0.05}
NIFTY_FUT = {"tradingsymbol": "NIFTY27JANFUT", "side": "BUY", "anchor_entry": 25324.0,
             "levels_at_entry": {"stop": 24810.0},
             "levels": {"status": "AVAILABLE", "stop": 24810.0, "targets": [25955.0]}}


def test_planned_targets_of_the_nifty_future_are_the_extension_grid():
    plan = target_extension.planned(NIFTY_FUT, CFG)
    assert plan["targets"] == [26469.0, 26983.0, 27497.0] and plan["from_n"] == 2 and plan["r"] == 514.0
    assert plan["label"].startswith("planned: after T1, +1 R steps")


def test_planned_is_exactly_what_the_runner_extension_makes_after_t1():
    """The BANKNIFTY JAN FUT runner: entry 59,636.6, stop 58,350, T1 61,130 -> extended T2-T4 62,416.6 / 63,703.2 /
    64,989.8 live. The planned grid before T1 is the same list the extension adds once T1 is reached."""
    pos = {"tradingsymbol": "BANKNIFTY27JANFUT", "side": "BUY", "anchor_entry": 59636.6,
           "levels_at_entry": {"stop": 58350.0}, "levels": {"status": "AVAILABLE", "stop": 58350.0, "targets": [61130.0]}}
    planned = target_extension.planned(pos, CFG)["targets"]
    ext = target_extension.extend({**pos, "targets_hit": 1}, 61146.4, NOW, CFG)
    assert planned == ext["targets"][1:] == [62416.6, 63703.2, 64989.8]


def test_nothing_planned_once_extended_while_a_signal_is_followed_or_without_the_rule():
    assert target_extension.planned({**NIFTY_FUT, "levels": {**NIFTY_FUT["levels"], "extended": {"from_n": 2}}}, CFG) is None
    assert target_extension.planned({**NIFTY_FUT, "levels_source": {"kind": "SIGNAL"}}, CFG) is None
    assert target_extension.planned(NIFTY_FUT, None) is None
    assert target_extension.planned({**NIFTY_FUT, "levels_at_entry": {}, "levels": {**NIFTY_FUT["levels"], "stop": None},
                                     "anchor_entry": None}, CFG) is None


def test_the_trade_file_serves_t2_t3_planned_from_the_start():
    item = {"status": "OPEN", "side": "BUY", "avg_price": 25324.0, "quantity": 65, "levels": {
        "status": "AVAILABLE", "stop": 24810.0, "targets": [25955.0], "planned": target_extension.planned(NIFTY_FUT, CFG)}}
    targets = view_parts.open_row(item)["file"]["targets"]
    assert [(t["n"], t["price"], t.get("planned", False)) for t in targets] == [
        (1, 25955.0, False), (2, 26469.0, True), (3, 26983.0, True), (4, 27497.0, True)]   # old: T1 only
    assert targets[1]["label"].startswith("planned:")


def test_the_tracker_view_carries_the_planned_grid_until_it_extends(env):  # noqa: F811
    tracker, up = env
    opened(up)
    view = at_price(tracker, up, 0, 121.5)                      # entry 120, stop 96 (R 24), T1-T3 150 / 170 / 190
    assert view["levels"]["planned"]["targets"] == [214.0, 238.0, 262.0]   # old: no "planned" key
    view = at_price(tracker, up, 1, 200.0)                      # every target reached: the real extension
    assert view["levels"]["targets"][3:] == [214.0, 238.0, 262.0] and view["levels"]["planned"] is None


def test_futures_risk_at_the_stop_before_charges():
    reason = "exit charges at the stop are modelled for options only (NIFTY JAN FUT)"
    r = view_file.risk({"risk_now": {"stop": 24810.0, "gross_at_stop": -33410.0, "reason": reason, "r_multiple_now": 0.68}})
    assert r["state"] == "at_risk" and r["value"] is None and r["text"] == "₹33,410 lost at stop 24,810.00 before charges"   # old: Risk not known
    assert reason in r["help"]
    kept = view_file.risk({"risk_now": {"stop": 26000.0, "gross_at_stop": 43940.0, "reason": reason}})
    assert kept["state"] == "keeps" and kept["text"] == "Stop 26,000.00 keeps ₹43,940 before charges"
    assert view_file.risk({"risk_now": {"stop": 92.0, "reason": "entry unknown"}})["text"] == "Risk not known"
