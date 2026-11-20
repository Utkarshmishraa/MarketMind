"""T-4276 (live review 20 Nov 2026): Home's morning brief said "Held overnight 1: BANKNIFTY DEC 62700 CE, against" for a live
IDEA that holds to the next open while Trades showed no position. The list names only open positions of the trades service.
Synthetic rows, no Kite, no order."""
from __future__ import annotations

from ideas import premarket_plan as pp
from ideas.ideas.lifecycle import HOLD_TO_NEXT_OPEN


def idea(symbol="BANKNIFTY25DEC62700CE") -> dict:
    return {"idea_id": "i1", "symbol": "BANKNIFTY", "opened_session": "2026-11-19", "exit_state": {HOLD_TO_NEXT_OPEN: True},
            "contract": {"label": "BANKNIFTY DEC 62700 CE", "tradingsymbol": symbol, "option_type": "CE"}}


def body(*items) -> dict:
    return {"items": list(items)}


def test_a_live_idea_with_no_position_in_trades_is_not_listed():
    rows = pp.rows_held_in_trades([idea()], body())
    assert rows == []
    assert pp.held_overnight_block(rows, None) == {"count": 0, "rows": []}


def test_a_closed_position_or_another_contract_does_not_count():
    other = {"tradingsymbol": "NIFTY25NOV25400CE", "status": "OPEN"}
    closed = {"tradingsymbol": "BANKNIFTY25DEC62700CE", "status": "CLOSED"}
    assert pp.rows_held_in_trades([idea()], body(other, closed)) == []


def test_an_open_position_keeps_its_idea_row():
    held = {"tradingsymbol": "BANKNIFTY25DEC62700CE", "status": "OPEN"}
    rows = pp.rows_held_in_trades([idea()], body(held))
    assert [r["idea_id"] for r in rows] == ["i1"]
    assert pp.held_overnight_block(rows, None)["count"] == 1


def test_the_held_line_uses_the_plain_contract_name_and_names_the_account():
    """T-4307 item 2 (live 20 Nov: 'BANKNIFTY DEC 62700 CE' with no account while Trades says 'Bank NIFTY Dec 62700 Call')."""
    held = {"tradingsymbol": "BANKNIFTY25DEC62700CE", "status": "OPEN", "account": {"id": "primary"}}
    rows = pp.rows_held_in_trades([idea()], body(held))
    line = pp.held_overnight_block(rows, None)["rows"][0]["line"]
    assert line.startswith("Bank NIFTY Dec 62700 Call (Account ")
    assert "DEC 62700 CE" not in line


def test_an_unreadable_trades_body_lists_nothing_instead_of_guessing_from_ideas():
    assert pp.rows_held_in_trades([idea()], None) == []
    assert pp.rows_held_in_trades([idea()], {"detail": "down"}) == []
