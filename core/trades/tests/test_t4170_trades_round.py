"""T-4170 (Trades round from the 19 Nov 2026 live check), the served part: a closed row read "Net not known: no
fills-based P&L for this leg (entry, exit or quantity unknown)" beside "In 34.00 · Out 30.00 · 275 qty". The three
things the reason called unknown were on the row. What is missing is the trade's Kite fills, so its charges and exact
result; the row now says that and what the In and Out shown come to before charges, labelled an estimate. A reason that
is about something else (a carried leg's earlier part) stays the tracker's own.

Fixed rows shaped like the tracker's closed legs (the live HYUNDAI and NIFTY rows of 19 Nov); pure, no clock."""
from __future__ import annotations

from trades import fills_basis, view_parts

LEG = {"id": "0521d973610d", "name": "HYUNDAI NOV 2160 CE", "tradingsymbol": "HYUNDAI26NOV2160CE", "side": "BUY",
       "quantity": 275, "entry_price": 34.0, "exit_price": 30.0, "net_since_entry": None,
       "net_since_entry_reason": fills_basis.NO_FILLS_PNL_REASON, "exit_at": "2026-11-19T04:54:26+00:00"}


def test_a_row_that_shows_in_out_and_quantity_never_calls_them_unknown():
    row = view_parts.closed_row(LEG)
    assert row["net"] is None and row["word"] == "not known" and (row["entry"], row["exit"], row["qty"]) == (34.0, 30.0, 275)
    assert "entry, exit or quantity unknown" not in row["help"]               # old: exactly that, beside the three
    assert row["help"] == ("its Kite fills were not read, so its charges and exact result are not known. From the In and "
                           "Out shown: about -₹1,100 before charges (an estimate)")


def test_the_estimate_is_side_signed_and_never_a_net():
    sold = view_parts.closed_row({**LEG, "side": "SELL", "quantity": -275})    # sold at 34, bought back at 30: a gain
    assert "about +₹1,100 before charges (an estimate)" in sold["help"] and sold["net"] is None


def test_without_a_price_or_quantity_the_trackers_reason_stays():
    assert view_parts.closed_row({**LEG, "exit_price": None})["help"] == fills_basis.NO_FILLS_PNL_REASON
    assert view_parts.closed_row({**LEG, "quantity": None})["help"] == fills_basis.NO_FILLS_PNL_REASON


def test_another_reason_is_said_as_it_is_and_a_known_net_has_no_reason():
    carried = "the realised part booked in an earlier session is unknown (carried leg)"
    assert view_parts.closed_row({**LEG, "net_since_entry_reason": carried})["help"] == carried
    assert view_parts.closed_row({**LEG, "net_since_entry": -1181.4})["help"] is None


def test_the_contract_still_gives_that_reason_for_a_leg_without_fills():
    c = fills_basis.pnl_contract({"status": "CLOSED", "realised": None, "side": "BUY"}, None, False)
    assert c["gross_since_entry_reason"] == fills_basis.NO_FILLS_PNL_REASON
