"""T-2809 (follow-ups of T-2804, 5 Nov 2026).

(1) A leg carried from an earlier session said "entry is your Kite average (an estimate)": Kite's GET /trades lists only
the day's trades (https://kite.trade/docs/connect/v3/orders/, retrieved 2026-11-05), so the carried quantity was seeded
at a carry price derived from Kite's net average (fills_basis.carry_price) and its entry fill was never listed. The
broker service's store (broker_fills, served read-only by GET /kite/trade-journal?session_date=) holds every earlier
session's fills. Now the carried quantity is seeded with its own entry fills from that store (FIFO remainder, each lot
at its fill's price, listed with its session), so today's exits are FIFO against them and P&L / charges / risk are
fills-based. The leg's start is proven by the fills (net quantity added up backwards to Kite's overnight quantity).

(2) The Tracker's journal read had no date, which the server reads as its CALENDAR day: after midnight IST that is the
new day's empty journal while Kite still lists the previous session's book. Now the read names the broker session
(shared.session on the Tracker calendar; after Kite's ~06:00-08:00 reset, the next session).

Anonymised option legs, fixed clocks (00:30, 07:45, 09:20 IST), a mocked server store (no Kite call)."""
import json
from datetime import datetime

import httpx
import pytest

from trades import fills_basis
from trades.personal_trades import IST, PersonalConfig, PersonalTracker
from trades.personal_config import FILLS_EARLIER_SESSION
from trades.storage import TradeRepository
from trades.tests.test_personal_trades import Upstream, fill, kite_row, run, sync

SYMBOL = "IDXB26NOV24500CE"
KEY = f"NFO|{SYMBOL}|NRML"
D3, D4, D5 = (datetime(2026, 11, d, tzinfo=IST) for d in (3, 4, 5))


def at(day, h, m, s=0):
    return day.replace(hour=h, minute=m, second=s)


def row(qty, avg, ltp, overnight=0, close=None):
    return {**kite_row(qty, avg, ltp, overnight=overnight, close=close), "tradingsymbol": SYMBOL,
            "instrument_token": 9, "lot_size": 65, "lots": qty // 65 if qty and qty % 65 == 0 else None,
            "underlying": "IDXB", "strike": 24500.0, "option_type": "CE", "expiry": "2026-11-24"}


# 3 Nov: a round trip (flat), then 130 bought in two orders and held overnight
FILLS_3 = [fill("BUY", 65, 31.4, at(D3, 9, 15), "a1", SYMBOL), fill("SELL", 65, 45.05, at(D3, 10, 9), "a2", SYMBOL),
           fill("BUY", 65, 49.2, at(D3, 11, 25), "b1", SYMBOL), fill("BUY", 65, 66.2, at(D3, 13, 42), "b2", SYMBOL)]


class Server(Upstream):
    """The broker service as the Tracker reads it: GET /kite/trade-journal?session_date= serves the stored fills of
    that session (broker_fills); ``journal_sessions`` records the session each read named."""

    def __init__(self):
        super().__init__()
        self.store: dict[str, list[dict]] | None = {}   # None: the server is down (404)
        self.journal_sessions: list[str | None] = []
        self.captured_at: str | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path != "/kite/trade-journal":
            return super().handler(request)
        session = request.url.params.get("session_date")
        self.calls.append((request.method, request.url.path, None))
        self.journal_sessions.append(session)
        if self.store is None or session is None:   # old code: no date (the server's calendar day)
            return httpx.Response(404) if self.store is None else httpx.Response(200, json={
                "status": "AVAILABLE", "items": self.store.get(self.calendar_day, [])})
        items = self.store.get(session) or []   # the server's own day is AVAILABLE even when empty (trade_journal)
        return httpx.Response(200, json={"status": "AVAILABLE" if items or session == self.calendar_day
                                         else "NO_CAPTURED_HISTORY",
                                         "session_date": session, "items": items, "captured_at": self.captured_at})

    calendar_day = None


@pytest.fixture
def env(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    server = Server()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/ideas/inbox/personal-events", 0
    return PersonalTracker(repo, cfg, transport=httpx.MockTransport(server.handler)), server


def read(server, tracker, now, rows):
    server.positions_body = {"open": [r for r in rows if r["quantity"]], "net": rows, "day": []}
    server.calendar_day = now.astimezone(IST).date().isoformat()
    server.journal_sessions.clear()
    run(sync(server, tracker, now, price_alerts=False))


def item_of(tracker, now):
    items = [i for i in tracker.positions(now, "open")["items"] if i["tradingsymbol"] == SYMBOL]
    assert len(items) == 1, items
    return items[0]


def session_3(tracker, server):
    server.store = {"2026-11-03": FILLS_3}
    read(server, tracker, at(D3, 13, 43), [row(130, 57.7, 66.0)])
    assert item_of(tracker, at(D3, 13, 43, 5))["fill_count"] == 2   # leg 2 (leg 1 closed at 10:09)


# ── (1) carried legs list their own entry fills from the store ────────────────────────────────────────────────────

def test_a_carried_leg_lists_its_entry_fills_from_the_store_labelled_with_their_session(env):
    tracker, server = env
    session_3(tracker, server)
    # 4 Nov 09:20 after Kite's reset: 130 carried; Kite's net average (52.0 here) is not the fills' 57.7
    read(server, tracker, at(D4, 9, 20), [row(130, 52.0, 70.0, overnight=130, close=60.0)])
    item = item_of(tracker, at(D4, 9, 20, 5))
    # old: fills None, fills_reason "bought in an earlier session ... your Kite average price (an estimate)"
    assert item["fills_reason"] is None and item["fill_count"] == 2
    assert [(f["trade_id"], f["qty"], f["price"], f["session"], f["carried"]) for f in item["fills"]] == \
        [("b1", 65, 49.2, "2026-11-03", True), ("b2", 65, 66.2, "2026-11-03", True)]
    assert item["avg_price"] == 57.7                       # old: 52.0 (Kite's net average)
    with tracker.repo.connect() as conn:
        pos = json.loads(conn.execute("SELECT payload FROM personal_positions WHERE status='OPEN'").fetchone()[0])
    assert pos["carry_basis"] == fills_basis.STORED_CARRY_BASIS == "STORED_SESSION_FILLS_FIFO_V1"
    assert item["pnl_basis"] == fills_basis.BASIS
    assert item["unrealised"] == round((70.0 - 49.2) * 65 + (70.0 - 66.2) * 65, 2)
    assert server.journal_sessions.count("2026-11-03") == 1     # the store read once (the live read is the 4th's)


def test_a_todays_exit_is_fifo_against_the_carried_entry_fills_and_charges_count_each_entry_order(env):
    tracker, server = env
    session_3(tracker, server)
    sell = fill("SELL", 65, 75.0, at(D4, 11, 0), "s1", SYMBOL)
    server.store["2026-11-04"] = [sell]
    read(server, tracker, at(D4, 11, 0, 30), [row(65, 52.0, 75.0, overnight=130, close=60.0)])
    with tracker.repo.connect() as conn:
        pos = next(p for p in (json.loads(r["payload"]) for r in conn.execute("SELECT payload FROM personal_positions"))
                   if p["status"] == "OPEN")
    assert pos["realised"] == round((75.0 - 49.2) * 65, 2)   # FIFO: the oldest carried lot (old: (75 - 52) x 65)
    assert pos["avg_price"] == 66.2                          # the remaining lot
    assert pos["entry_value_today"] == 0.0                   # the carried entries are not today's entry charges
    assert sorted(pos["fill_list"][i]["effect"] for i in range(3)) == ["CLOSE", "OPEN", "OPEN"]
    assert pos["carry_day"]["carry_price"] == 57.7


def test_a_carried_leg_the_store_does_not_hold_keeps_the_labelled_estimate_with_the_reason(env):
    tracker, server = env
    session_3(tracker, server)
    server.store = {}                                        # the earlier session's fills are not in the store
    read(server, tracker, at(D4, 9, 20), [row(130, 52.0, 70.0, overnight=130, close=60.0)])
    item = item_of(tracker, at(D4, 9, 20, 5))
    assert item["fills"] is None and item["fills_reason"].startswith(FILLS_EARLIER_SESSION)
    assert "do not add up" in item["fills_reason"] and item["avg_price"] == 52.0


def test_carried_entries_proves_the_legs_start_and_takes_the_fifo_remainder():
    # 3 Nov ends long 195; 4 Nov: +260 -325 (flat at 13:08) then +390: Kite carries 390 into the 5th (the live shape)
    d3 = [fill("BUY", 195, 50.0, at(D3, 14, 0), "x1", SYMBOL)]
    d4 = [fill("BUY", 260, 75.0, at(D4, 11, 0), "y1", SYMBOL), fill("SELL", 455, 85.05, at(D4, 13, 8), "y2", SYMBOL),
          fill("BUY", 195, 79.75, at(D4, 14, 10), "y3", SYMBOL), fill("BUY", 195, 79.85, at(D4, 14, 10, 1), "y4", SYMBOL)]
    found = fills_basis.carried_entries([("2026-11-04", d4), ("2026-11-03", d3)], KEY, 390)
    assert [(l["row"]["trade_id"], l["qty"], l["row"]["session"]) for l in found["lots"]] == \
        [("y3", 195, "2026-11-04"), ("y4", 195, "2026-11-04")]
    assert found["price"] == 79.8 and found["sessions"] == ["2026-11-04"]
    # one session alone does not add up to the carried quantity: an older one is asked for
    assert fills_basis.carried_entries([("2026-11-04", d4)], KEY, 390).get("more") is True
    # the fills leave the other side open: never a guess
    assert "lots" not in fills_basis.carried_entries([("2026-11-04", d4), ("2026-11-03", d3)], KEY, -390)


# ── (2) the journal read names the broker session, not the calendar day ──────────────────────────────────────────

def test_b_after_midnight_the_journal_read_is_the_sessions_not_the_new_calendar_days(env):
    tracker, server = env
    server.store = {"2026-11-03": FILLS_3[:3]}                           # 13:43: the journal lags the second buy
    read(server, tracker, at(D3, 13, 43), [row(130, 57.7, 66.0)])
    assert item_of(tracker, at(D3, 13, 43, 5))["fill_count"] is None     # fills and Kite disagree: no fills yet
    server.store = {"2026-11-03": FILLS_3}                               # the capture after the close has it
    read(server, tracker, at(D4, 0, 30), [row(130, 57.7, 66.0)])          # Kite still lists the 3rd's book
    assert server.journal_sessions[0] == "2026-11-03"                    # old: no date = the 4th (empty)
    item = item_of(tracker, at(D4, 0, 30, 5))
    # old: the 4th's empty journal -> no fills leg, nothing kept -> the estimate from Kite's average
    assert item["fill_count"] == 2 and item["pnl_basis"] == fills_basis.BASIS


def test_b_at_0745_before_the_reset_it_is_the_previous_session_after_the_reset_the_new_one(env):
    tracker, server = env
    session_3(tracker, server)
    read(server, tracker, at(D4, 7, 45), [row(130, 57.7, 66.0)])          # the 3rd's book is still listed
    assert server.journal_sessions[0] == "2026-11-03"
    read(server, tracker, at(D4, 7, 46), [row(130, 52.0, 66.0, overnight=130, close=60.0)])   # Kite reset its book
    assert server.journal_sessions[0] == "2026-11-04"


def test_b_a_session_the_server_captured_without_fills_is_an_empty_journal_not_unavailable(env):
    tracker, server = env
    server.store = {}
    server.captured_at = at(D4, 0, 10).isoformat()        # captured after the 3rd's session: it had no fills
    read(server, tracker, at(D4, 0, 30), [])
    assert server.journal_sessions[0] == "2026-11-03"
    assert tracker._last_fills == []
    server.captured_at = None                             # never captured by this server process: unknown
    tracker._last_fills = None
    read(server, tracker, at(D4, 0, 31), [])
    assert tracker._last_fills is None


# ── (3) T-2812: before the pre-open, after Kite's reset, the session that ended holds the carried leg's entry ────────

def session_4_buys(tracker, server):
    """4 Nov: 130 bought in two orders and held overnight (the session that ended); 3 Nov: nothing in this contract."""
    d4 = [fill("BUY", 65, 49.2, at(D4, 11, 25), "c1", SYMBOL), fill("BUY", 65, 66.2, at(D4, 13, 42), "c2", SYMBOL)]
    server.store = {"2026-11-03": [], "2026-11-04": d4}
    read(server, tracker, at(D4, 13, 43), [row(130, 57.7, 66.0)])
    assert item_of(tracker, at(D4, 13, 43, 5))["fill_count"] == 2


def test_c_at_0745_after_the_reset_the_carried_leg_takes_its_entry_from_the_session_that_ended(env):
    tracker, server = env
    session_4_buys(tracker, server)
    for minute in (45, 46, 47):   # every read after Kite's reset, not only the first
        read(server, tracker, at(D5, 7, minute), [row(130, 52.0, 66.0, overnight=130, close=60.0)])
        item = item_of(tracker, at(D5, 7, minute, 5))
        # old: "bought in an earlier session ... do not show this trade's entry", Kite's average 52.0
        assert item["fills_reason"] is None, (minute, item["fills_reason"])
        assert [(f["trade_id"], f["session"]) for f in item["fills"]] == [("c1", "2026-11-04"), ("c2", "2026-11-04")]
        assert item["avg_price"] == 57.7 and item["fill_count"] == 2   # never counted twice
        assert item["pnl_basis"] == fills_basis.BASIS


def test_c_at_0030_before_the_reset_the_session_that_ended_is_still_todays_book(env):
    tracker, server = env
    session_4_buys(tracker, server)
    read(server, tracker, at(D5, 0, 30), [row(130, 57.7, 66.0)])   # Kite still lists the 4th's book
    assert server.journal_sessions[0] == "2026-11-04"
    item = item_of(tracker, at(D5, 0, 30, 5))
    assert item["fill_count"] == 2 and item["avg_price"] == 57.7 and item["pnl_basis"] == fills_basis.BASIS
