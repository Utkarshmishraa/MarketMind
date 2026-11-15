"""T-2802 (owner decision 12 Nov 2026): a multi-day stock idea (FLASH / SHORT_TERM) whose card comes on the session's
last bar fills at the next session's open, labelled an overnight gap entry; an intraday idea keeps the same-day rule (no
bar left in its session: no fill). One rule in the backtest (outcomes.entry_fill ``next_open``) and the paper ledger
(the idea's walk records that open, lifecycle.note_overnight_gap_entry; paper_ledger.entry_fill reads it).
SIMULATED bars and ideas on the verified 2026 calendar; no Kite, no network, no orders. Each test fails on the old code
(the last-bar card had no fill in the backtest, and the paper ledger filled it at the close the card came at)."""
from __future__ import annotations

from datetime import date, datetime, time

from backtest.core import engine
from backtest.tests.test_t2645_coverage_and_audit import COSTS, LABELLING, MON, TUE, at
from ideas import paper_ledger
from ideas.ideas import lifecycle
from ideas.ideas.lifecycle import OVERNIGHT_GAP_BASIS, OVERNIGHT_GAP_ENTRY, open_idea
from shared.session import IST
from shared.contracts.bar import Bar

FRI_BEFORE = date(2026, 10, 2)   # Gandhi Jayanti, an NSE holiday (verified 2026 calendar): Thu 1 Oct -> Mon 5 Oct


def test_a_multi_day_card_on_the_last_bar_fills_at_the_next_sessions_open():
    nxt = [Bar(at(TUE, 9, 15), 101, 106, 100, 105, 1)]
    out = engine.label_equity("BUY", 100.0, 95.0, 105.0, 10, nxt, at(MON, 15, 30), COSTS, LABELLING, 15,
                              next_open=True)
    assert out["entry"] == 101 and out["planned_entry"] == 100.0 and out["fill_basis"] == OVERNIGHT_GAP_BASIS
    assert out["outcome"] != "NO_DATA" and out["gross_rupees"] == round((105 - 101) * 10, 2)   # old code: NO_DATA
    # an intraday idea keeps the same-day rule
    intraday = engine.label_equity("BUY", 100.0, 95.0, 105.0, 10, nxt, at(MON, 15, 30), COSTS, LABELLING, 15)
    assert intraday["outcome"] == "NO_DATA"
    # a hole in the data: the next bar held is not the next session's, so still no fill (never a later day's price)
    later = [Bar(datetime.combine(date(2026, 10, 7), time(9, 15), IST), 101, 106, 100, 105, 1)]
    assert engine.label_equity("BUY", 100.0, 95.0, 105.0, 10, later, at(MON, 15, 30), COSTS, LABELLING, 15,
                               next_open=True)["outcome"] == "NO_DATA"
    # the next session after a holiday is the next one the calendar trades
    over = engine.label_equity("BUY", 100.0, 95.0, 105.0, 10, [Bar(at(MON, 9, 15), 99, 106, 98, 105, 1)],
                               datetime.combine(date(2026, 10, 1), time(15, 30), IST), COSTS, LABELLING, 15,
                               next_open=True)
    assert over["entry"] == 99 and over["fill_basis"] == OVERNIGHT_GAP_BASIS


def test_the_backtest_and_the_paper_ledger_name_the_fill_the_same():
    from backtest.outcomes import OVERNIGHT_GAP_OPEN
    assert OVERNIGHT_GAP_OPEN == OVERNIGHT_GAP_BASIS == "OVERNIGHT_GAP_OPEN"


def test_which_ideas_fill_at_the_next_open():
    assert lifecycle.fills_next_open("EQUITY", "FLASH") and lifecycle.fills_next_open("EQUITY", "SHORT_TERM")
    assert not lifecycle.fills_next_open("EQUITY", "INTRADAY")   # the cash short: flat the same session
    assert not lifecycle.fills_next_open("OPTION", "OPTION")     # an option card: flat by the plan exit
    # continuous trading ends 15:15 since the closing auction (3 Aug 2026): a 15:15 card has no bar left that day
    assert lifecycle.on_last_bar(at(MON, 15, 15)) and not lifecycle.on_last_bar(at(MON, 15, 0))


def _flash(entry_at: datetime):
    return open_idea(idea_id="sim-flash", kind="EQUITY", symbol="SIM", side="BUY", family="BREAKOUT", horizon="FLASH",
                     entry=100.0, entry_at=entry_at, stop=95.0, targets=[110.0], reasons=["SIMULATED"],
                     opened_session=entry_at.date(), score=9.0)


def test_the_walk_records_the_next_open_and_the_paper_ledger_fills_there():
    idea = _flash(at(MON, 15, 30))
    lifecycle.note_overnight_gap_entry(idea, Bar(at(TUE, 9, 15), 101.5, 103, 100, 102, 1))
    lifecycle.note_overnight_gap_entry(idea, Bar(at(TUE, 9, 30), 102, 104, 101, 103, 1))   # once only
    assert idea.exit_state[OVERNIGHT_GAP_ENTRY] == {"price": 101.5, "at": at(TUE, 9, 15).isoformat(),
                                                    "label": "overnight gap entry"}
    row = {"side": "BUY", "kind": "EQUITY", "horizon": "FLASH", "entry": 100.0, "entry_at": at(MON, 15, 30).isoformat(),
           OVERNIGHT_GAP_ENTRY: idea.exit_state[OVERNIGHT_GAP_ENTRY]}
    assert paper_ledger.entry_fill(row, None) == (101.5, OVERNIGHT_GAP_BASIS, at(TUE, 9, 15).isoformat())
    # the next open is not recorded yet: no fill (old code: FALLBACK at the 100.0 close the card came at)
    assert paper_ledger.entry_fill({**row, OVERNIGHT_GAP_ENTRY: None}, None) == (None, "OVERNIGHT_GAP_PENDING", None)
    # a card earlier in the session and an intraday idea keep their fills
    early = {**row, "entry_at": at(MON, 11, 0).isoformat(), OVERNIGHT_GAP_ENTRY: None}
    assert paper_ledger.entry_fill(early, None) == (100.0, "FALLBACK", None)
    assert paper_ledger.entry_fill({**row, "horizon": "INTRADAY"}, None) == (100.0, "FALLBACK", None)
    # a card before the last bar never records one
    other = _flash(at(MON, 11, 0))
    lifecycle.note_overnight_gap_entry(other, Bar(at(TUE, 9, 15), 101.5, 103, 100, 102, 1))
    assert OVERNIGHT_GAP_ENTRY not in other.exit_state
