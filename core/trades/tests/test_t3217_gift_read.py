"""T-3217 (owner 7 Nov 2026: "not seeing any prediction based on GIFT Nifty on trades page"): the positions read builds a
GIFT NIFTY read of the next open for the book and for every open leg (option bought / sold, CE / PE, future, shares:
with it or against it), with its held-back record and the GIFT quote's time; a stale, missing or passed read says so
and gives no direction. Old code: with the estimate not OK no leg had any GIFT line, and an OK one gave only rupees
(no direction, no with / against, no record). Fixed clock, fake estimate reader, no network."""
from __future__ import annotations

from datetime import datetime

from shared.contracts.session_date import IST
from trades import gift_read
from trades.personal_trades import PersonalTracker

NOW = datetime(2026, 11, 4, 20, 0, tzinfo=IST)          # Wed evening: the read is for the 5 Nov open
RECORD = {"slot": "preopen", "side": "DOWN", "all": {"right": 215, "of": 249}, "this_side": {"right": 91, "of": 98},
          "held_back_after": "2025-10-31", "study": "2026-11-07-gift-holdout", "label": "RESEARCH"}
DOWN = {"status": "OK", "label": "RESEARCH", "implied_gap_pct": -0.42, "gap_side": "DOWN", "target_session": "2026-11-05",
        "gift_at": "2026-11-04T19:58:00+05:30", "read_slot": "preopen", "held_back": RECORD}
STALE = {"status": "STALE", "label": "RESEARCH", "reason": "last GIFT NIFTY quote 21:30 IST is too old",
         "target_session": "2026-11-05", "gift_at": "2026-11-03T21:30:00+05:30",
         "last_quote": {"at": "2026-11-03T21:30:00+05:30", "ltp": 25300.0}}


def leg(**kw):
    return {"id": kw.pop("id", "x"), "status": "OPEN", "kind": "OPTION", "side": "BUY", "quantity": 75,
            "underlying": "NIFTY", "option_type": "CE", **kw}


def test_every_kind_of_leg_is_read_with_or_against_the_open():
    items = [leg(id="ce"), leg(id="pe", option_type="PE"), leg(id="sold_ce", side="SELL", quantity=-75),
             leg(id="sold_pe", side="SELL", quantity=-75, option_type="PE"),
             {"id": "fut", "status": "OPEN", "kind": "FUTURE", "side": "SELL", "quantity": -75, "underlying": "NIFTY"},
             {"id": "eq", "status": "OPEN", "kind": "EQUITY", "side": "BUY", "quantity": 10, "tradingsymbol": "INFY"},
             {"id": "shut", "status": "CLOSED", "kind": "EQUITY", "quantity": 10, "tradingsymbol": "INFY"}]
    book = gift_read.attach(items, DOWN, NOW)
    assert book["state"] == "READ" and book["side"] == "DOWN" and book["gap_pct"] == -0.42
    assert book["as_of"] == DOWN["gift_at"] and book["label"] == "PLANNING READ" and "not advice" in book["note"]
    effect = {i["id"]: i.get("gift_read", {}).get("effect") for i in items}
    assert effect == {"ce": "AGAINST", "pe": "WITH", "sold_ce": "WITH", "sold_pe": "AGAINST", "fut": "WITH",
                      "eq": "AGAINST", "shut": None}
    assert items[0]["gift_read"]["words"].startswith("Against this bought CE: NIFTY is read to open lower")
    assert "short future" in items[4]["gift_read"]["words"]
    assert "if INFY follows NIFTY" in items[5]["gift_read"]["words"]       # a stock: NIFTY's read, said as such


def test_the_measured_record_is_the_held_back_count_in_words():
    book = gift_read.book_read(DOWN, NOW)
    assert book["record"] == RECORD
    assert book["record_words"] == ("Right 91 of 98 times when the pre-open read pointed lower (215 of 249 pre-open "
                                    "reads), held-back sessions after 31 Oct 2025.")
    assert gift_read.record_words(None) is None                                       # no record: no figure


def test_a_flat_read_gives_no_lean():
    items = [leg()]
    gift_read.attach(items, {**DOWN, "implied_gap_pct": 0.03, "gap_side": "FLAT"}, NOW)
    assert items[0]["gift_read"]["effect"] == "NO_LEAN"


def test_stale_or_missing_says_so_and_gives_no_direction():
    items = [leg()]
    book = gift_read.attach(items, STALE, NOW)
    assert book["state"] == "NOT_AVAILABLE" and "side" not in book and "record" not in book
    assert book["reason"] == "last GIFT NIFTY quote 21:30 IST is too old"
    assert book["last_quote_at"] == "2026-11-03T21:30:00+05:30"
    assert items[0]["gift_read"] == {"effect": "NOT_AVAILABLE",
                                     "words": "No GIFT NIFTY read: last GIFT NIFTY quote 21:30 IST is too old."}
    assert gift_read.book_read(None, NOW)["state"] == "NOT_AVAILABLE"
    assert gift_read.book_read({**DOWN, "gap_side": None}, NOW)["state"] == "NOT_AVAILABLE"   # incomplete: fail closed


def test_a_read_for_an_open_that_has_happened_is_not_shown():
    """shared.session decides: before the 5 Nov open the read stands; after it the same read is history."""
    before = datetime(2026, 11, 5, 9, 0, tzinfo=IST)
    after = datetime(2026, 11, 5, 9, 20, tzinfo=IST)
    assert gift_read.book_read(DOWN, before)["state"] == "READ"
    late = gift_read.book_read(DOWN, after)
    assert late["state"] == "NOT_AVAILABLE" and "has already happened" in late["reason"]


def test_the_positions_read_builds_the_read_per_leg(monkeypatch):
    class Reader:
        def get(self, *_):
            return DOWN

    class Spots:
        def get(self, _names):
            return {}

    monkeypatch.setattr(PersonalTracker, "_at_open_reader", Reader())
    monkeypatch.setattr(PersonalTracker, "_at_open_spots", Spots())
    items = [leg(id="pe", option_type="PE", underlying_ltp=25000.0, strike=25000.0, expiry="2026-11-10", ltp=110.0)]
    block = PersonalTracker._at_open(PersonalTracker.__new__(PersonalTracker), items, NOW, {})   # its class-level readers
    assert block["gift_read"]["state"] == "READ" and block["gift_read"]["record"]["this_side"]["right"] == 91
    assert items[0]["gift_read"]["effect"] == "WITH"
