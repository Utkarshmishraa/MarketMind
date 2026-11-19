"""Owner 11 Nov 2026 ("Trades used to show more information; much went missing after edits"): the Trades view serves
again what the old page showed (before the 8 Nov rebuild, e2cc54be4^): the money at each open position's stop, its
expiry / square-off / carried chips, the lots already booked, an estimated P&L said so, the trade file's targets with
the ones reached, stop moves, profit steps, carry facts, GTT, time facts and events; the closed trades' broken rules
and no-stop marks (the old Rule broken / No stop chips); and the day's advisory lines, entries count, given back from
today's best and the after-exit record. Old behaviour: none of these keys existed on the view (the page could not show
them). SIMULATED bodies with the tracker's shapes; no clock, no network."""
from __future__ import annotations

from trades import view_file, view_lines, view_parts
from trades.tests.test_trades_view import OPEN, positions_body

ITEM = {**OPEN, "carried": True, "booked_today": 1200.0, "booked_earlier": -300.0, "lot_size": 75, "expiry": "2026-11-11",
        "risk_now": {"stop": 92.0, "risk_at_stop": 4200.4, "r_multiple_now": 0.8},
        "time_facts": {"expires_today": False, "dte_trading": 2, "mis_applies": True, "mis_square_off_at": "2026-11-06T15:20:00+05:30",
                       "plan_exit_applies": False, "carry": {"expiry": "2026-11-11", "sessions_left": 2}, "theta_label": "x"},
        # the tracker's shape (personal_rules.recorded_hits): a list of hits, each with its target number
        "level_hits": {"targets_hit": 1, "targets": [{"n": 1, "at": "2026-11-06T10:05:00+05:30", "level": 105.0,
                                                      "traded": 105.4}]},
        "user_plan": {"exit_at": "15:00", "moves": [{"from": 90.0, "to": 92.0, "at": "2026-11-06T10:10:00+05:30", "who": "you"}]},
        "profit_steps": {"steps": [{"label": "T1", "premium": 105.0, "net_per_lot": 310.0}], "underlying_label": "approx."},
        "broker_gtt": {"status": "ACTIVE", "triggers": [92.0, 135.0], "secret": "no"},
        "state_line": "Holding above the stop; T1 reached",
        "events": [{"type": "OPENED", "at": "2026-11-06T09:40:00+05:30", "price": 100.0}] * 25,
        "gross_since_entry_basis": "ESTIMATE_FROM_AVERAGE", "net_since_entry_estimate": 1405.0,
        "verdict": {"reason": "RULES_BROKEN_ADVISORY", "headline": "Hold", "rules_broken": [{"id": "size"}]}}


def test_open_row_carries_the_old_cards_facts():
    row = view_parts.open_row(ITEM)
    assert row["risk"] == {"state": "at_risk", "value": 4200.4, "stop": 92.0, "text": "₹4,200 lost at stop 92.00", "r_now": 0.8,
                           "help": "If the stop 92.00 fills: the result from your average entry 100.00, charges and slippage in."}
    assert [c["text"] for c in row["chips"]] == ["Expires in 2 sessions", "Square-off 15:20", "Carried"]
    assert row["booked"] == "booked +₹1,200 today, -₹300 earlier"
    assert row["estimate"].startswith("Estimate from your average entry") and "+₹1,405" in row["estimate"]
    assert row["broken_count"] == 1
    f = row["file"]
    assert f["targets"] == [{"n": 1, "price": 105.0, "hit_at": "2026-11-06T10:05:00+05:30"},
                            {"n": 2, "price": 120.0, "hit_at": None}, {"n": 3, "price": 135.0, "hit_at": None}]
    assert f["stop_moves"][0]["to"] == 92.0 and f["profit_steps"]["steps"][0]["label"] == "T1"
    assert f["time"]["carry"]["sessions_left"] == 2 and "theta_label" not in f["time"]
    assert f["gtt"] == {"status": "ACTIVE", "triggers": [92.0, 135.0]}
    assert f["state_line"] == "Holding above the stop; T1 reached" and len(f["events"]) == view_file.EVENTS_KEPT


def test_risk_words_for_every_state():
    assert view_file.risk({"risk_now": {"stop": None}})["state"] == "no_stop"
    assert view_file.risk({"risk_now": {"stop": 92.0, "reason": "charges unknown"}})["help"] == "charges unknown"
    assert view_file.risk({"risk_now": {"stop": 102.0, "risk_at_stop": -1800.0}})["text"] == "Stop 102.00 keeps ₹1,800"
    assert view_file.chips({"time_facts": {"expires_today": True}}) == [{"key": "expiry", "text": "Expires today", "tone": "act"}]
    assert view_file.chips({"time_facts": {"dte_trading": 9}}) == []


def test_partial_exit_line_of_a_position_partly_sold():
    """Round 2 (owner 11 Nov 2026): the old file's partial-exit line: lots held of the most held, the sold lots' result
    after their exit charges, the open part; nothing for a position never sold from."""
    item = {"status": "OPEN", "quantity": 75, "max_quantity": 225, "lot_size": 75, "realised": 2200.0, "unrealised": 600.0,
            "risk_inputs": {"partial_exit_charges": 60.0}}
    assert view_file.partial_exit(item) == "held 1 of 3 lots · realised +₹2,140 net · open +₹600 gross"
    assert view_file.partial_exit({**item, "risk_inputs": {}}) == "held 1 of 3 lots · realised +₹2,200 gross (exit charges not known) · open +₹600 gross"
    assert view_file.partial_exit({"status": "OPEN", "quantity": 75, "max_quantity": 75, "lot_size": 75, "realised": 0}) is None
    assert view_parts.open_row({**ITEM, **item})["file"]["partial"].startswith("held 1 of 3 lots")


def test_closed_row_marks_broken_rules_and_no_stop():
    row = view_parts.closed_row({"id": "c9", "entry_price": 10.0, "exit_price": 9.0, "net_since_entry": -100.0,
                                 "outcome": "NO_STOP_RECORDED", "stop": None,
                                 "review": {"checks": [{"id": "chase", "label": "Chased the entry", "status": "BROKEN"},
                                                       {"id": "window", "label": "Entry window", "status": "KEPT"}]}})
    assert row["broken"] == ["Chased the entry"] and row["no_stop"] is True
    kept = view_parts.closed_row({"id": "c8", "entry_price": 10.0, "exit_price": 11.0, "net_since_entry": 100.0,
                                  "outcome": "T1_BEFORE_STOP", "stop": 9.0, "review": {"checks": []}})
    assert kept["broken"] == [] and kept["no_stop"] is False


def test_day_notes_from_the_trackers_day_block():
    body = positions_body()
    body["day"].update(
        keep_advisories=[{"kind": "give_back", "text": "Advisory: today's P&L has given back 40% of its best."}],
        entries_advisory={"text": "10th entry today — your advisory limit is 10. Information only: nothing is blocked."},
        kept_today={"state": "OK", "best": 5600.0, "given_back": 2200.0, "best_at": "2026-11-06T10:20:00+05:30"},
        after_exit={"name": "NIFTY NOV 24500 CE", "underlying": "NIFTY", "exit_at": "2026-11-06T10:30:00+05:30",
                    "show_until": "2026-11-06T10:45:00+05:30", "record": {"reentries": 7, "won": 1, "net": -3400.0,
                                                                          "window_minutes": 15, "lookback_days": 30}})
    notes = view_lines.day_notes(body)
    assert notes["advisories"] == ["Advisory: today's P&L has given back 40% of its best."]
    assert notes["entries"].startswith("10th entry today")
    assert notes["given_back"] == 2200.0 and notes["best"] == 5600.0
    assert notes["after_exit"]["reentries"] == 7 and notes["after_exit"]["net"] == -3400.0
    assert view_lines.day_notes({"day": {}}) == {"state": "ok", "advisories": [], "advisories_for": None, "entries": None, "given_back": None,
                                                 "best": None, "best_at": None, "after_exit": None}
