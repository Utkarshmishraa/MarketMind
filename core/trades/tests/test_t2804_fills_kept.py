"""T-2804 (live 5 Nov 2026 05:08 IST, /api/trades/personal/positions): all four open legs (NIFTY 23450 CE opened 3 Nov,
M&M 3000 CE and BANKNIFTY 55700 CE opened 4 Nov, NIFTY 24500 CE carried) had fill_count null and pnl_basis
KITE_NET_AVERAGE_NO_FILLS, so P&L, charges and risk fell back to estimates from the average entry, although the 4 Nov
closing day net (kept 15:54 IST) had their open gross from fills. The only read since was at 03:49 IST.

Root cause: ``_overlay_leg`` treated "this read has no fills leg for the contract" as "the leg has no fills" and wrote
fill_list / realised / order values = None on every such read; the last read wins. Off-market such reads are routine:
a freshly started server serves NOT_CAPTURED_YET until its first capture, and after midnight IST the stored journal
read (no session_date) is the new calendar day's empty journal while Kite still lists the session's book, so a leg
opened that session has no fills leg. Fixed: such a read rebuilds the leg from the fills the record kept from the same
session (fills_basis.leg_from_stored) while they add up to Kite's held quantity; otherwise the estimate stays, labelled.
A leg bought in an earlier session says in plain words why its entry fill cannot be listed (Kite /trades is today only).

Anonymised option legs, fixed clock, mocked server answers (no Kite call)."""
from datetime import datetime

import httpx
import pytest

from trades import fills_basis
from trades.personal_trades import IST, PersonalConfig, PersonalTracker
from trades.personal_config import FILLS_EARLIER_SESSION, FILLS_NOT_READ_YET
from trades.storage import TradeRepository
from trades.tests.test_personal_trades import Upstream, fill, kite_row, run, sync

SYMBOL = "IDXA26NOV23450CE"
D3, D4, D5 = (datetime(2026, 11, d, tzinfo=IST) for d in (3, 4, 5))


def at(day, h, m, s=0):
    return day.replace(hour=h, minute=m, second=s)


def row(qty, avg, ltp, overnight=0, close=None):
    return {**kite_row(qty, avg, ltp, overnight=overnight, close=close), "tradingsymbol": SYMBOL,
            "instrument_token": 7, "lot_size": 65, "lots": qty // 65 if qty and qty % 65 == 0 else None,
            "underlying": "IDXA", "strike": 23450.0, "option_type": "CE", "expiry": "2026-11-24"}


@pytest.fixture
def env(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    upstream = Upstream()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/ideas/inbox/personal-events", 0
    return PersonalTracker(repo, cfg, transport=httpx.MockTransport(upstream.handler)), upstream


def read(upstream, tracker, now, rows, fills, status="AVAILABLE"):
    upstream.positions_body = {"open": [r for r in rows if r["quantity"]], "net": rows, "day": []}
    upstream.fills, upstream.journal_status = fills, status
    run(sync(upstream, tracker, now, price_alerts=False))


def open_item(tracker, now):
    items = [i for i in tracker.positions(now, "open")["items"] if i["tradingsymbol"] == SYMBOL]
    assert len(items) == 1, items
    return items[0]


BUY = fill("BUY", 65, 519.6, at(D4, 14, 0), "b1", SYMBOL)


def opened_on_the_4th(tracker, upstream):
    read(upstream, tracker, at(D4, 14, 0, 5), [row(65, 519.6, 520.0)], [])        # the journal lags the new buy
    assert open_item(tracker, at(D4, 14, 0, 5))["fills_reason"] == FILLS_NOT_READ_YET
    read(upstream, tracker, at(D4, 14, 0, 20), [row(65, 519.6, 521.0)], [BUY])    # the next read has it
    item = open_item(tracker, at(D4, 14, 0, 20))
    assert item["fill_count"] == 1 and item["pnl_basis"] == fills_basis.BASIS
    read(upstream, tracker, at(D4, 15, 40), [row(65, 519.6, 600.0)], [BUY])


@pytest.mark.parametrize("fills, status", [(None, "AVAILABLE"),           # the journal endpoint down
                                           ([], "NOT_CAPTURED_YET"),       # a restarted server before its capture
                                           ([], "AVAILABLE")])             # after midnight: the new day's empty journal
def test_an_overnight_read_without_fills_keeps_the_legs_fills_and_figures(env, fills, status):
    tracker, upstream = env
    opened_on_the_4th(tracker, upstream)
    read(upstream, tracker, at(D5, 3, 49), [row(65, 519.6, 621.75)], fills, status)   # Kite still lists the 4th's book
    item = open_item(tracker, at(D5, 3, 50))
    # old: fill_count None, pnl_basis KITE_NET_AVERAGE_NO_FILLS, unrealised None (an estimate from the average)
    assert item["fill_count"] == 1 and item["fills"][0]["trade_id"] == "b1" and item["fills_reason"] is None
    assert item["pnl_basis"] == fills_basis.BASIS
    assert item["unrealised"] == round((621.75 - 519.6) * 65, 2)
    assert item["gross_since_entry_basis"] != fills_basis.GROSS_NO_FILLS_BASIS


def test_the_kept_fills_are_used_only_while_they_add_up_to_kites_quantity(env):
    """An exit no fills read saw (Kite holds less than the kept fills): never figures from the kept fills."""
    tracker, upstream = env
    opened_on_the_4th(tracker, upstream)
    read(upstream, tracker, at(D4, 15, 41), [row(65, 519.6, 600.0)], None)            # same quantity: kept
    assert open_item(tracker, at(D4, 15, 41))["fill_count"] == 1
    read(upstream, tracker, at(D4, 15, 42), [row(130, 540.0, 600.0)], None)           # an add no read has the fill of
    item = open_item(tracker, at(D4, 15, 42))
    assert item["pnl_basis"] == fills_basis.NO_FILLS_BASIS and item["fill_count"] is None
    assert item["fills_reason"] == FILLS_NOT_READ_YET


def test_a_carried_leg_says_why_its_entry_fill_cannot_be_listed_and_keeps_its_carry_figures(env):
    tracker, upstream = env
    opened_on_the_4th(tracker, upstream)
    # 5 Nov after Kite reset its book: the 4th's buy is carried overnight; Kite /trades lists today's trades only
    read(upstream, tracker, at(D5, 9, 20), [row(65, 519.6, 610.0, overnight=65, close=600.0)], [])
    item = open_item(tracker, at(D5, 9, 20, 5))
    assert item["carried"] or item.get("carried_into") == "2026-11-05"
    # the server's store (this mock serves the empty live journal for every session) does not hold the entry either
    assert item["fills"] is None and item["fill_count"] == 0 and item["fills_reason"].startswith(FILLS_EARLIER_SESSION)
    assert "earlier session" in item["fills_reason"] and "T-" not in item["fills_reason"]
    assert item["pnl_basis"] == fills_basis.BASIS
    # a later read of the same session without the journal keeps the carried leg's figures (old: estimate)
    read(upstream, tracker, at(D5, 9, 30), [row(65, 519.6, 615.0, overnight=65, close=600.0)], None)
    item = open_item(tracker, at(D5, 9, 30, 5))
    assert item["pnl_basis"] == fills_basis.BASIS and item["unrealised"] == round((615.0 - 519.6) * 65, 2)
    assert item["fills_reason"].startswith(FILLS_EARLIER_SESSION)


def test_leg_from_stored_refuses_another_session_or_side():
    pos = {"position_key": f"NFO|{SYMBOL}|NRML", "side": "BUY", "leg_no": 1,
           "fill_list": [{"time": BUY["at"], "side": "BUY", "qty": 65, "price": 519.6, "trade_id": "b1",
                          "order_id": "b1", "effect": "OPEN"}],
           "session_realised": {"session": "2026-11-04"}}
    leg = fills_basis.leg_from_stored(pos, 65, "2026-11-04")
    assert leg["open_avg"] == 519.6 and leg["fills_source"] == fills_basis.STORED_FILLS_SOURCE
    assert fills_basis.leg_from_stored(pos, 65, "2026-11-05") is None      # the kept fills are of another session
    assert fills_basis.leg_from_stored(pos, -65, "2026-11-04") is None     # Kite holds the other side
    assert fills_basis.leg_from_stored({**pos, "fill_list": None}, 65, "2026-11-04") is None
