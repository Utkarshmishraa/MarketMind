"""T-1037 (approve-to-track AT-3): approving a BUY stock idea creates a WAITING_ENTRY link on its NSE cash symbol, and
the user's NSE BUY of that symbol links it (AUTO_SYMBOL). Option links are unchanged. SIMULATED positions, no Kite."""
from __future__ import annotations

from datetime import date, datetime, time

from orchestrator.ideas import monitor
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore

DAY = date(2026, 10, 5)


def at(hm: str) -> datetime:
    return datetime.combine(DAY, time.fromisoformat(hm), IST)


def live_store(tmp_path, ideas: dict) -> IdeaStore:
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    store.ideas_by_id = lambda ids: {i: ideas[i] for i in ids if i in ideas}   # the stored idea rows, as read
    return store


def card(event_id: str, category: str, idea_id: str, side: str = "BUY", contract=None) -> dict:
    return {"event_id": event_id, "category": category, "segment": "STOCK" if category == "STOCK_IDEA" else "FNO",
            "payload": {"idea_id": idea_id, "event_type": "IDEA", "symbol": "RELIANCE" if contract is None else "X",
                        "side": side, "contract": contract}}


def position(pid: str, symbol: str, exchange: str, opened: str) -> dict:
    return {"id": pid, "tradingsymbol": symbol, "exchange": exchange, "side": "BUY", "status": "OPEN",
            "opened_at": at(opened).isoformat(), "first_seen": at(opened).isoformat()}


def test_a_buy_stock_idea_waits_on_its_nse_symbol_and_an_nse_buy_links_it(tmp_path):
    store = live_store(tmp_path, {"s1": {"idea_id": "s1", "symbol": "RELIANCE", "side": "BUY", "contract": None}})
    link = monitor.create_link_on_approval(store, card("e1", "STOCK_IDEA", "s1"), at("10:00"))
    assert (link["state"], link["tradingsymbol"], link["exchange"], link["segment"]) == \
        ("WAITING_ENTRY", "RELIANCE", "NSE", "STOCK")
    cfg = monitor.load_monitoring()
    # an NFO position on another symbol never links; the NSE buy of the exact symbol does
    monitor.auto_link(store, [position("p0", "RELIANCE26OCTFUT", "NFO", "10:04"),
                              position("p1", "RELIANCE", "NSE", "10:05")], at("10:06"), cfg)
    entered = store.link(link["link_id"])
    assert (entered["state"], entered["position_id"], entered["link_basis"]) == ("ENTERED", "p1", "AUTO_SYMBOL")


def test_a_sell_stock_idea_never_waits(tmp_path):
    store = live_store(tmp_path, {"s2": {"idea_id": "s2", "symbol": "RELIANCE", "side": "SELL", "contract": None}})
    assert monitor.create_link_on_approval(store, card("e2", "STOCK_IDEA", "s2", side="SELL"), at("10:00")) is None
    assert store.links() == []


def test_option_links_are_unchanged(tmp_path):
    contract = {"tradingsymbol": "X26OCT100CE", "instrument_token": 7, "exchange": "NFO", "underlying": "X"}
    store = live_store(tmp_path, {"o1": {"idea_id": "o1", "symbol": "X", "side": "BUY", "contract": contract}})
    link = monitor.create_link_on_approval(store, card("e3", "OPTION_IDEA", "o1", contract=contract), at("10:00"))
    assert (link["tradingsymbol"], link["exchange"], link["segment"], link["underlying"]) == \
        ("X26OCT100CE", "NFO", "FNO", "X")
