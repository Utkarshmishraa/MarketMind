"""T-1587: the owner's own trades reach the alert review and the paper ledger through the RECORDED idea-position links.

Live evidence (23 Oct 2026 backup, read only): CHASED_FILL was UNAVAILABLE on all 311 rows of 15-22 Oct (and 153 of
23 Oct) with "Trade Tracker historical read failed (ConnectError)" (the jobs container read 127.0.0.1:8002, fixed by
T-1470). Underneath, three defects kept the links from feeding the review even with a Tracker read:
* the review matched by contract and time only (SESSION_MATCH) and never read idea_position_links, and only for SHOWN
  alerts: COALINDIA26NOV395PE (idea 2dd81c1be05c39b3, HELD_BACKTEST, never shown) was bought in Kite and AUTO_ALERT
  linked, yet reviewed as CLEAR "the entry alert was not shown";
* two shown ideas on one contract made the session match ambiguous although one of them held the recorded link;
* the journal dropped the link's position_id and link_basis, so the paper ledger could not carry the take.
SIMULATED fixtures (numbers from the 23 Oct backup); no Kite, no network, no orders."""
from __future__ import annotations

import json
import sqlite3

import pytest

from ideas import alert_review as ar
from ideas import alert_review_tags
from ideas import paper_ledger as pl
from ideas.ideas import journal
from ideas.tests.test_t1343_alert_review import (CUTS, DAY, ISO, Fixture, evidence, ledger_row, tags,
                                                        write_minutes, PLAIN_BARS)

COAL = "2dd81c1be05c39b3"
HAVELLS = "64980b41ced3208c"


def link(fx: Fixture, idea_id: str, position_id: str | None, state="CLOSED", basis="AUTO_ALERT", ts="X"):
    with fx.store.connect() as conn:
        conn.execute("INSERT INTO idea_position_links (link_id, idea_id, inbox_event_id, category, segment, tradingsymbol,"
                     " session, state, state_reason, link_basis, position_id, approved_at, entered_at, updated_at,"
                     " history_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (f"l-{idea_id}", idea_id, f"e-{idea_id}", "OPTION_IDEA", "FNO", ts, ISO, state,
                      "linked automatically", basis, position_id, None, "2026-10-22T06:54:20+00:00",
                      "2026-10-22T08:09:26+00:00", "[]"))


def add_coal(fx: Fixture, shown=0):
    ev = evidence(11.45, 8.0, [13.9], 0.7, as_of="2026-10-22T06:50:00+00:00")
    fx.idea(COAL, "COALINDIA", "STAGED_BREAKDOWN", "COALINDIA26NOV395PE", [
        ("ACTIVATED", "2026-10-22T12:20:00+05:30", 11.45, {"evidence": ev}, "2026-10-22T06:50:30+00:00")],
        shown=shown, ledger=ledger_row(COAL, "COALINDIA", "COALINDIA26NOV395PE", "STAGED_BREAKDOWN", 11.45, 8.0, 13.9,
                                       "2026-10-22T12:20:00+05:30"))
    write_minutes(fx.minutes, "COALINDIA", PLAIN_BARS)


@pytest.fixture
def coal(tmp_path):
    fx = Fixture(tmp_path)
    add_coal(fx)
    fx.build_ledger()
    link(fx, COAL, "f2dd8790b9bc61ea", ts="COALINDIA26NOV395PE")
    fx.trades.append({"id": "f2dd8790b9bc61ea", "tradingsymbol": "COALINDIA26NOV395PE", "side": "BUY",
                      "entry_at": "2026-10-22T06:54:20+00:00", "entry_price": 12.30})
    return fx


def test_a_held_card_bought_in_kite_is_reviewed_from_its_recorded_link(coal):
    tag = tags(coal.run(), COAL)["CHASED_FILL"]
    assert tag["status"] == alert_review_tags.TAGGED, "old code: the unshown (held) alert was CLEAR 'the entry alert was not shown'"
    assert tag["value"]["basis"] == "RECORDED_LINK (AUTO_ALERT)" and tag["value"]["position_id"] == "f2dd8790b9bc61ea"
    assert tag["value"]["fill"] == 12.30 and tag["value"]["pct_past_entry"] == 7.42


def test_without_a_tracker_read_the_linked_idea_names_its_position_and_the_failure(coal, tmp_path):
    other = "81141d5be4efc713"
    coal.idea(other, "RADICO", "INTRADAY_BREAKDOWN", "RADICO26NOV4200PE", [
        ("NEW_IDEA", "2026-10-22T13:30:00+05:30", 121.15, {"evidence": evidence(121.15, 99.9, [142.4], 1.0)},
         "2026-10-22T08:01:51+00:00")],
        ledger=ledger_row(other, "RADICO", "RADICO26NOV4200PE", "INTRADAY_BREAKDOWN", 121.15, 99.9, 142.4,
                          "2026-10-22T13:30:00+05:30"))
    coal.build_ledger()
    out = coal.run(trades=None)
    linked = tags(out, COAL)["CHASED_FILL"]
    assert linked["status"] == alert_review_tags.UNAVAILABLE
    assert "f2dd8790b9bc61ea" in linked["reason"] and "Trade Tracker URL not configured" in linked["reason"]
    assert tags(out, other)["CHASED_FILL"]["reason"] == "Trade Tracker URL not configured"


def test_a_recorded_link_resolves_the_ambiguous_session_match(tmp_path):
    fx = Fixture(tmp_path)
    for idea_id, minute in ((COAL, "12:20"), (HAVELLS, "12:25")):
        fx.idea(idea_id, "COALINDIA", "STAGED_BREAKDOWN", "COALINDIA26NOV395PE", [
            ("ACTIVATED", f"2026-10-22T{minute}:00+05:30", 11.45, {"evidence": evidence(11.45, 8.0, [13.9], 0.7)},
             "2026-10-22T06:50:30+00:00")], shown=1,
            ledger=ledger_row(idea_id, "COALINDIA", "COALINDIA26NOV395PE", "STAGED_BREAKDOWN", 11.45, 8.0, 13.9,
                              f"2026-10-22T{minute}:00+05:30"))
    write_minutes(fx.minutes, "COALINDIA", PLAIN_BARS)
    fx.build_ledger()
    fx.trades.append({"id": "p1", "tradingsymbol": "COALINDIA26NOV395PE", "side": "BUY",
                      "entry_at": "2026-10-22T07:00:00+00:00", "entry_price": 11.60})
    before = tags(fx.run(), COAL)["CHASED_FILL"]
    assert before["status"] == alert_review_tags.UNAVAILABLE and "ambiguous" in before["reason"]   # no link: never guessed
    link(fx, HAVELLS, "p1", state="ENTERED", basis="MANUAL")
    out = fx.run()
    assert tags(out, HAVELLS)["CHASED_FILL"]["value"]["basis"] == "RECORDED_LINK (MANUAL)"
    assert tags(out, COAL)["CHASED_FILL"]["status"] == alert_review_tags.CLEAR   # the linked position is not credited twice
    assert tags(out, COAL)["CHASED_FILL"]["value"]["match"] == "NONE"


def test_a_lapsed_approval_link_falls_back_to_the_session_match(coal):
    with coal.store.connect() as conn:
        conn.execute("UPDATE idea_position_links SET state='LAPSED', position_id=NULL")
    with coal.store.connect() as conn:
        conn.execute("UPDATE idea_notify_log SET shown=1")
    tag = tags(coal.run(), COAL)["CHASED_FILL"]
    assert tag["status"] == alert_review_tags.TAGGED and "SESSION_MATCH" in tag["value"]["basis"]


def test_the_journal_link_carries_the_position_and_its_basis(coal):
    found = journal.load(coal.store, [COAL])[COAL]["link"]
    assert found["position_id"] == "f2dd8790b9bc61ea" and found["link_basis"] == "AUTO_ALERT", \
        "old code: the journal kept state and times only, so no reader could join a link to the owner's trade"
    assert journal.taken(journal.load(coal.store, [COAL])[COAL]) is True


def test_the_paper_ledger_row_carries_the_owners_take():
    take = pl.take_of({"journal": {"link": {"state": "CLOSED", "position_id": "f2dd", "link_basis": "AUTO_ALERT"}}})
    assert take == {"taken": 1, "take_basis": "RECORDED_LINK:AUTO_ALERT", "position_id": "f2dd"}
    assert pl.take_of({"journal": {"link": {"state": "SKIPPED", "link_basis": "AUTO_ALERT"}}})["taken"] == 0
    assert pl.take_of({"journal": {}}) == {"taken": None, "take_basis": None, "position_id": None}   # unknown, not 0


def test_an_old_ledger_file_gets_the_take_columns_and_keeps_its_rows(tmp_path):
    path = tmp_path / "x-paper-ledger.sqlite3"
    old = pl.TABLE.split("CREATE TABLE IF NOT EXISTS paper_ledger_runs")[0]
    with sqlite3.connect(path) as conn:
        conn.executescript(old)
        conn.execute("INSERT INTO paper_ledger (idea_id, session, provenance, rule_version, gate_verdict, targets_json, "
                     "levels_valid, outcome, status) VALUES ('old', ?, 'LIVE', 'v', 'HOLD', '[]', 1, 'OPEN', 'OPEN')",
                     (ISO,))
    ledger = pl.PaperLedger(path)
    row = ledger_row(COAL, "COALINDIA", "COALINDIA26NOV395PE", "STAGED_BREAKDOWN", 11.45, 8.0, 13.9,
                     "2026-10-22T12:20:00+05:30", session="2026-10-23")
    row.update(taken=1, take_basis="RECORDED_LINK:AUTO_ALERT", position_id="f2dd")
    pl.write_session(ledger, "2026-10-23", [row], None, None)
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT taken, take_basis, position_id FROM paper_ledger WHERE idea_id=?",
                            (COAL,)).fetchone() == (1, "RECORDED_LINK:AUTO_ALERT", "f2dd")
        assert conn.execute("SELECT taken FROM paper_ledger WHERE idea_id='old'").fetchone() == (None,)


def test_the_board_counts_the_owners_takes(coal):
    row = ledger_row(COAL, "COALINDIA", "COALINDIA26NOV395PE", "STAGED_BREAKDOWN", 11.45, 8.0, 13.9,
                     "2026-10-22T12:20:00+05:30", net=-345.0)
    row.update(taken=1, take_basis="RECORDED_LINK:AUTO_ALERT", position_id="f2dd8790b9bc61ea")
    coal.rows = [row]
    coal.build_ledger()
    coal.run()
    view = ar.board_view(coal.ledger, 1, CUTS, {"min_n": 30, "ci_level": 0.95, "bootstrap_samples": 200,
                                                "bootstrap_seed": 293})
    assert view["your_takes"]["taken"] == 1 and view["your_takes"]["by_basis"] == {"RECORDED_LINK:AUTO_ALERT": 1}
    assert view["your_takes"]["taken_paper_net_rupees_1_lot"] == -345.0
    assert view["held_track"]["status"] == "UNAVAILABLE"   # no held track stored in this ledger
