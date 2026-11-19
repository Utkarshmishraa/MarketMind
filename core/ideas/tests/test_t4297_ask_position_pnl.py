"""T-4297 (live review 20 Nov 2026): the Ask facts about open positions carry the Trades page's open P&L and its total.
SIMULATED trades view, no Kite."""
from __future__ import annotations

from ideas import ask_subject


def open_row(name, pnl, pnl_pct=None, help_=None):
    return {"name": name, "tradingsymbol": name, "side": "BUY", "qty": 75, "entry": 100.0, "now": {"price": 150.0}, "stop": 90.0,
            "target": 170.0, "word": "hold", "pnl": pnl, "pnl_pct": pnl_pct, "pnl_help": help_, "targets": []}


def view(*rows):
    return {"parts": {"open": {"state": "ok", "rows": list(rows)}}}


def test_the_open_pnl_of_each_position_is_picked_with_the_row():
    rows, why = ask_subject.position_rows(view(open_row("A", 735.0, 3.1), open_row("B", -182.0)))
    assert why is None and [r["pnl"] for r in rows] == [735.0, -182.0] and rows[0]["pnl_pct"] == 3.1


def test_the_total_is_the_sum_and_missing_when_any_pnl_is_not_known():
    rows, _ = ask_subject.position_rows(view(open_row("A", 735.0), open_row("B", -182.0)))
    assert ask_subject.pnl_total(rows) == {"pnl_total": 553.0}
    rows, _ = ask_subject.position_rows(view(open_row("A", 735.0), open_row("B", None, help_="No price read yet, so no P&L.")))
    assert ask_subject.pnl_total(rows) == {}
    assert rows[1]["pnl_help"] == "No price read yet, so no P&L."
