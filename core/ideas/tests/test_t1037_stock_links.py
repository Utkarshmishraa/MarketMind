"""T-1037 (approve-to-track AT-3): a stock idea's WAITING_ENTRY link waits on its NSE cash symbol, and the user's NSE
BUY of that symbol links it (AUTO_SYMBOL). T-2784: the approve-time writer (BUY only, option contract) is retired with
the approve route, so its tests went with it. SIMULATED positions, no Kite."""
from __future__ import annotations

from datetime import date, datetime, time

from ideas.ideas import monitor
from ideas.ideas.series import IST
from ideas.ideas.store import IdeaStore
from ideas.tests.test_monitor_links import stored_waiting_link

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
    link = stored_waiting_link(store, card("e1", "STOCK_IDEA", "s1"), at("10:00"))
    assert (link["state"], link["tradingsymbol"], link["exchange"], link["segment"]) == \
        ("WAITING_ENTRY", "RELIANCE", "NSE", "STOCK")
    cfg = monitor.load_monitoring()
    # an NFO position on another symbol never links; the NSE buy of the exact symbol does
    monitor.auto_link(store, [position("p0", "RELIANCE26OCTFUT", "NFO", "10:04"),
                              position("p1", "RELIANCE", "NSE", "10:05")], at("10:06"), cfg)
    entered = store.link(link["link_id"])
    assert (entered["state"], entered["position_id"], entered["link_basis"]) == ("ENTERED", "p1", "AUTO_SYMBOL")
