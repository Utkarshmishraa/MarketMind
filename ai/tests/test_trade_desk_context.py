"""T-409 (8 Oct 2026): NIFTY CONTEXT cycles are not decisions; the trade desk must not count or show them as trades."""
from aiad.intelligence import trade_desk


def _d(kind):
    return {"decision": kind, "blocks": [], "created_at": "2026-10-09T10:00:00+05:30"}


def test_context_cycles_are_not_trades():
    assert "CONTEXT" in trade_desk.NOT_A_TRADE and "NO_TRADE" in trade_desk.NOT_A_TRADE
    ev = trade_desk.gather([_d("CONTEXT"), _d("CONTEXT"), _d("NO_TRADE"), _d("WATCH_CE")], [], None, "2026-10-09")
    shown = [d.get("decision") for d in ev.get("decisions", [])] if isinstance(ev.get("decisions"), list) else []
    assert "CONTEXT" not in shown
