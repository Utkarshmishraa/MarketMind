"""D-41 (owner decision 21 Nov 2026): a trade leg linked to a live idea that was open BEFORE the fill, with the idea's stop
still unmoved, has THE IDEA'S STOP as its stop at entry, not the stop worked out at the fill. Said on screen ("stop from
the idea's signal"). When the idea's stop is on the wrong side of the fill price, or the idea carries none, the fill-time
stop is kept and the label says why. Past legs (no recorded basis) are unchanged.

Example (live 17 Nov, MIDCPNIFTY call 10:37): 87.25 worked out at the fill, 111.20 the idea's stop. The T-2792 fixture leg
(bought at 51.00, its own fill-time stop 42.00, the idea out at 09:50, the leg opened 10:00) stands for it: mocked server and
ideas service, fixed clock, SIMULATED prices, no Kite, no orders.

D-42 (recording only): after an add the leg keeps the first entry's ladder and the add's event records it (target, stop,
average, quantity at that moment) so a later study can decide how an add should move it."""
from __future__ import annotations

from datetime import timedelta

from shared.contracts import stop_words
from trades import view_parts
from trades.signal_levels import LEVELS_UPDATED, SIGNAL_STOP_NOT_APPLIED
from trades.tests.test_personal_trades import NOW
from trades.tests.test_t2792_follow_signal_levels import of, poll, setup, view  # noqa: F401

SIGNAL_WORDS = "stop from the idea's signal"
TARGETS = [60.0, 65.0, 72.0]


def note(tracker) -> str | None:
    return view(tracker)["level_sources"]["mia"]["stop_note"]


def test_the_ideas_stop_is_the_stop_at_entry_even_when_it_is_looser_than_the_fill_stop(setup):
    tracker, upstream = setup
    upstream.plan = {"stop": 38.0, "targets": TARGETS}            # looser than the fill-time 42.00 (old: refused)
    poll(tracker, upstream, NOW)
    item = view(tracker)
    mia = item["level_sources"]["mia"]
    assert (mia["initial_stop"], mia["stop"], mia["trailed"]) == (38.0, 38.0, False)
    assert item["levels"]["stop"] == 38.0 and item["levels"]["current_stop"] == 38.0
    assert item["level_sources"]["in_force"]["stop"] == 38.0
    assert mia["stop_note"] == SIGNAL_WORDS
    [event] = of(tracker, LEVELS_UPDATED)
    assert event["summary"] == "Stop updated 10:00 · stop is the idea's 38.00 (the rule stop for your own entry was 42.00)"
    assert not of(tracker, SIGNAL_STOP_NOT_APPLIED)
    pos = next(iter(tracker._stored_open().values()))
    assert pos["levels_at_entry"]["stop"] == 38.0                  # the trade file and trade R read this
    assert pos["stop_basis"]["kind"] == "IDEA_SIGNAL" and pos["stop_basis"]["fill_stop"] == 42.0
    assert pos["levels_before_signal"]["stop"] == 42.0             # the fill-time stop is kept for audit


def test_a_tighter_ideas_stop_is_labelled_and_the_trades_row_and_the_ideas_card_say_one_stop(setup):
    from ideas.ideas.level_check import stop_pair
    tracker, upstream = setup
    upstream.plan = {"stop": 46.0, "targets": TARGETS}
    poll(tracker, upstream, NOW)
    item = view(tracker)
    row = view_parts.open_row(item)
    assert row["stop"] == 46.0 and row["stop_first"] is None and row["stop_note"] == SIGNAL_WORDS
    # the Ideas card says the idea's stop through stop_pair + the one phrase: the same number, no basis of its own
    card = stop_words.stop_words(stop_pair({"stop": 46.0, "side": "BUY", "status": "ACTIVE", "events": []}))
    assert card == "46.00"
    trades = stop_words.stop_words({"stop_now": row["stop"], "stop_initial": 46.0, "stop_trailed": False,
                                    "stop_basis": {"kind": "IDEA_SIGNAL"}})
    assert trades == f"46.00 ({SIGNAL_WORDS})" and trades.startswith(card)


def test_a_wrong_side_ideas_stop_falls_back_to_the_fill_stop_and_says_so(setup):
    tracker, upstream = setup
    upstream.plan = {"stop": 55.0, "targets": TARGETS}            # above the long's entry 51.00
    poll(tracker, upstream, NOW)
    item = view(tracker)
    assert item["levels"]["stop"] == 42.0 and item["levels"]["current_stop"] == 42.0
    assert note(tracker) == ("stop from your fill (the idea's stop 55.00 is at or above your entry 51.00: a stop for a "
                             "long sits below it)")
    [event] = of(tracker, SIGNAL_STOP_NOT_APPLIED)
    assert "signal stop ₹55.00 not applied: the idea's stop 55.00 is at or above your entry 51.00" in event["summary"]
    assert not of(tracker, LEVELS_UPDATED)


def test_an_idea_without_a_usable_stop_leaves_the_fill_stop_and_says_so(setup):
    tracker, upstream = setup
    upstream.plan = {"stop": None, "targets": TARGETS}
    poll(tracker, upstream, NOW)
    assert view(tracker)["levels"]["current_stop"] == 42.0
    assert note(tracker) == "stop from your fill (the idea's signal carried no usable stop)"
    first = next(iter(tracker._stored_open().values()))["stop_basis"]["at"]
    poll(tracker, upstream, NOW + timedelta(minutes=1))            # said once, not rewritten
    assert next(iter(tracker._stored_open().values()))["stop_basis"]["at"] == first


def test_an_idea_out_after_the_fill_or_with_a_moved_stop_never_decides_the_stop_at_entry(setup, monkeypatch):
    import trades.tests.test_t2792_follow_signal_levels as fixture
    tracker, upstream = setup
    monkeypatch.setattr(fixture, "SIGNAL_AT", (NOW + timedelta(minutes=30)).isoformat())   # the idea is newer than the leg
    upstream.plan = {"stop": 38.0, "targets": TARGETS}
    poll(tracker, upstream, NOW)
    item = view(tracker)
    assert note(tracker) is None                                   # past / newer: no label, nothing re-read
    assert item["levels"]["stop"] == 42.0 and item["levels"]["current_stop"] == 42.0   # looser: still refused
    [event] = of(tracker, SIGNAL_STOP_NOT_APPLIED)
    assert "looser than your stop in force" in event["summary"]


def test_the_closed_trade_file_says_where_its_stop_came_from(setup):
    from trades.personal_rules import closed_rule_review
    tracker, upstream = setup
    upstream.plan = {"stop": 46.0, "targets": TARGETS}
    poll(tracker, upstream, NOW)
    pos = {**next(iter(tracker._stored_open().values())), "status": "CLOSED", "closed_at": NOW.isoformat(),
           "exit_price": 60.0}
    review = closed_rule_review(pos, event_types=[], idea_linked=True, limits={}, slip=None)
    stop = next(c for c in review["checks"] if c["id"] == "stop")
    assert stop["detail"] == f"rule stop 46.00 · {SIGNAL_WORDS}"


def test_the_one_stop_phrase_names_the_basis_beside_the_trail():
    pair = {"stop_now": 48.0, "stop_initial": 46.0, "stop_trailed": True, "stop_moved_at": "2026-11-20T05:00:00+00:00",
            "stop_basis": stop_words.stop_basis(stop_words.IDEA_SIGNAL)}
    assert stop_words.stop_words(pair) == f"48.00 (trailed up from 46.00 at 10:30 · {SIGNAL_WORDS})"
    assert stop_words.stop_words({"stop_now": 46.0, "stop_initial": 46.0}) == "46.00"      # no basis: as before
    assert stop_words.basis_words(None) == ""
    fill = stop_words.stop_basis(stop_words.FILL, why="wrong_side", signal_stop=40.0, entry=45.0, side="SELL")
    assert stop_words.basis_words(fill) == ("stop from your fill (the idea's stop 40.00 is at or below your entry "
                                            "45.00: a stop for a short sits above it)")
