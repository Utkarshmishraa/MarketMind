"""Owner 8 Nov 2026 (Trades rebuild): the Trades page's ONE prepared read, GET /api/trades/personal/view.

Built by the trades service when its data changes (the tracker's change hook, at most once a second), served from
memory (a read never builds once a view exists), only the changed parts after ``?since=``, a part that fails says
"could not be read" with the reason, and the numbers are the tracker's on fixed data. SIMULATED bodies with the
tracker's shapes; a fixed clock; no network. Fails on the old code: there was no view module and no route (404)."""
from __future__ import annotations

import asyncio
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.contracts.session_date import IST
from trades import kite_check, view_parts
from trades.tests.test_t977_order_history import _store_leg, world  # noqa: F401 (fixture: one stored closed leg)
from trades.trades_view import TradesView, trades_view_router

NOW = datetime(2026, 11, 6, 11, 0, tzinfo=IST)   # Fri 6 Nov 2026 11:00 IST, in session
AT = lambda d, hm: datetime.fromisoformat(f"{d}T{hm}:00+05:30").isoformat()   # noqa: E731

OPEN = {"id": "o1", "status": "OPEN", "tradingsymbol": "NIFTY26N1124500CE", "name": "NIFTY 11th w NOV 24500 CE (SIMULATED)",
        "exchange": "NFO", "side": "BUY", "product": "NRML", "quantity": 150, "lots": 2, "avg_price": 100.0, "ltp": 110.0,
        "pnl": 1500.0, "pnl_pct": 10.0, "opened_at": AT("2026-11-06", "09:40"),
        "price": {"ltp": 110.0, "price_at": AT("2026-11-06", "10:59"), "state": "live", "stale": False,
                  "label": "live · Kite stream"},
        "levels": {"stop": 90.0, "targets": [105.0, 120.0, 135.0], "current_stop": 92.0},
        "risk_now": {"stop": 92.0, "stop_source": "MIA_RULE"}, "user_plan": {"exit_at": "15:00"},
        "verdict": {"reason": "WITHIN_RULES", "headline": "Hold with the stop 92.00"}}
CLOSED_TODAY = {"id": "c1", "status": "CLOSED", "tradingsymbol": "BANKNIFTY26NOV52000PE", "closed_at": AT("2026-11-06", "10:30"),
                "realised": 2000.0, "quantity": 30, "avg_price": 300.0}


def leg(i, day, net, entry=10.0, exit_=12.0):
    return {"id": f"c{i}", "rev": f"r{i}", "tradingsymbol": f"SIM{i}", "name": f"SIM {i} (SIMULATED)", "side": "BUY",
            "product": "MIS", "quantity": 100, "entry_price": entry, "exit_price": exit_, "net_since_entry": net,
            "net_pnl": net, "gross_pnl": None if net is None else net + 40, "costs": {"total": 40.0}, "hold_minutes": 30,
            "r_net": 1.5 if net and net > 0 else -1.0, "entry_at": AT(day, "10:00"), "exit_at": AT(day, "10:30")}


CLOSED = [leg(1, "2026-11-06", 2000.0), leg(2, "2026-11-04", -500.0, 10.0, 9.0), leg(3, "2026-11-03", 250.0),
          leg(4, "2026-10-30", 9999.0), leg(5, "2026-11-05", None)]


def positions_body(ltp=110.0, pnl=1500.0):
    o = {**OPEN, "ltp": ltp, "pnl": pnl, "price": {**OPEN["price"], "ltp": ltp}}
    return {"as_of": NOW.isoformat(), "items": [o, CLOSED_TODAY], "sync": {"last_ok_sync_at": NOW.isoformat(),
                                                                         "last_sync_status": "OK", "market": "OPEN"},
            "day": {"date": "2026-11-06", "trades": 1, "wins": 1, "losses": 0, "open_legs": 1,
                    "view": {"session": "2026-11-06", "is_today": True, "words": "Fri 6 Nov"},
                    "day_net": {"value": 3400.0, "charges": 100.0, "state": "LIVE", "stale": False, "label": "live"},
                    "kite_book": {"session": "2026-11-06", "booked": 2000.0, "gross": 3500.0}}}


class FakeRepo:
    """No idea matches recorded (every trade is "not checked" in the types table)."""
    @contextmanager
    def connect(self):
        conn = sqlite3.connect(":memory:")   # a real (empty) store: the reads run packed, which needs SQLite itself
        conn.execute("CREATE TABLE personal_idea_match (position_id TEXT, state TEXT, idea_id TEXT, idea_type TEXT, "
                     "basis TEXT, idea_entry REAL, nearby_label TEXT)")
        try:
            yield conn
        finally:
            conn.close()


class FakeTracker:
    repo = FakeRepo()

    def __init__(self):
        self.on_change, self.body, self.closed_items, self.marker = [], positions_body(), list(CLOSED), (1,)
        self.kite_read = {"at": NOW.isoformat(), "error": None, "body": {"book_current": True, "net": [
            {"tradingsymbol": "NIFTY26N1124500CE", "quantity": 150, "pnl": 1200.0, "last_price": 108.0,
             "average_price": 100.0, "sell_quantity": 0},
            {"tradingsymbol": "BANKNIFTY26NOV52000PE", "quantity": 0, "pnl": 2000.0, "last_price": 0, "average_price": 0}]}}
        self.calls = {"positions": 0, "closed": 0}
        self.fail_closed = False

    def positions(self, now, status):
        assert status == "all"
        self.calls["positions"] += 1
        return self.body

    def closed_trades(self, start, end):
        assert (end - start).days >= view_parts.CLOSED_DAYS   # the trade-types lookback may reach further back
        self.calls["closed"] += 1
        if self.fail_closed:
            raise RuntimeError("store locked")
        return {"items": self.closed_items}

    def _closed_marker(self):
        return self.marker


def make(tracker=None):
    t = tracker or FakeTracker()
    return t, TradesView(t, clock=lambda: NOW)


def test_the_numbers_are_the_trackers_on_fixed_data():
    _, view = make()
    view.build()
    p = view.body()["parts"]   # T-3419: the served (main book's) parts
    [row] = p["open"]["rows"]
    assert (row["entry"], row["now"]["price"], row["now"]["word"], row["pnl"], row["pnl_pct"]) == (100.0, 110.0, "live", 1500.0, 10.0)
    assert (row["stop"], row["target"], row["plan_exit"], row["qty"], row["lots"], row["word"]) == (92.0, 120.0, "15:00", 150, 2, "hold")
    today, week = p["totals"]["today"], p["totals"]["week"]
    assert (today["net"], today["trades"], today["won"], today["lost"], today["open"]) == (3400.0, 1, 1, 0, 1500.0)
    # this week = Mon 2 Nov .. Fri 6 Nov: 2000 - 500 + 250 known, one leg with no net yet; 30 Oct is last week
    assert (week["from"], week["net"], week["trades"], week["won"], week["lost"], week["unknown"]) == ("2026-11-02", 1750.0, 4, 2, 1, 1)
    assert week["word"] == "not known" and "no net yet" in week["help"]
    first = p["closed"]["rows"][0]
    assert (first["id"], first["net"], first["pct"], first["word"]) == ("c1", 2000.0, 20.0, "won")
    assert [r["word"] for r in p["closed"]["rows"]] == ["won", "not known", "lost", "won", "won"]   # newest exit first


def test_the_check_against_kite_reprices_kite_and_matches():
    _, view = make()
    view.build()
    k = view.body()["parts"]["kite"]
    # Kite's open row re-priced from 108 to the live 110: 1200 + 150 x 2 = 1500; + the closed 2000 = 3500 = record
    assert (k["state"], k["word"], k["kite_total"], k["mm_total"], k["difference"]) == ("match", "match", 3500.0, 3500.0, 0.0)
    assert {r["symbol"]: r["word"] for r in k["rows"]} == {"NIFTY26N1124500CE": "match", "BANKNIFTY26NOV52000PE": "match"}


def test_a_difference_and_a_failed_kite_read_are_said_as_such():
    t, view = make()
    t.kite_read["body"]["net"][1]["pnl"] = 1000.0
    view.build()
    assert view.body()["parts"]["kite"]["state"] == "differences" and view.body()["parts"]["kite"]["difference"] == 1000.0
    t.kite_read = {**t.kite_read, "error": "HTTP 503"}
    assert kite_check.check(t.kite_read, t.body)["state"] == "not_compared"
    unread = kite_check.check(None, t.body)
    assert unread["word"] == "could not be read" and unread["reason"]


def test_owner_10nov_the_kite_side_is_kites_own_book_never_the_record():
    """Owner 10 Nov 2026: 'Kite' must be Kite's own positions figures, compared with our record. Fixed Kite figures that
    differ from the record show the difference; changing only Kite's book moves only the Kite side; each side's source
    is said behind the ?. Fails if both sides came from one source."""
    t, view = make()
    view.build()
    before = view.body()["parts"]["kite"]
    t.kite_read["body"]["net"][0]["pnl"] = (t.kite_read["body"]["net"][0]["pnl"] or 0.0) - 725.5
    t.kite_read["body"]["net"][0]["average_price"] = 99.0
    view.build()
    k = view.body()["parts"]["kite"]
    assert k["mm_total"] == before["mm_total"], "the record side never reads Kite's book"
    assert k["kite_total"] == before["kite_total"] - 725.5 and k["difference"] == 725.5 and k["state"] == "differences"
    sym = str(t.kite_read["body"]["net"][0]["tradingsymbol"]).upper()
    row = next(r for r in k["rows"] if r["symbol"] == sym)
    assert row["word"] == "differs" and row["kite_avg"] == 99.0 and row["difference"] == 725.5
    assert "Kite's own positions book" in k["sources"] and "built from your Kite fills" in k["sources"]


def test_a_failing_part_is_labelled_and_the_others_still_show():
    t, view = make()
    t.fail_closed = True
    view.build()
    closed = view.parts["closed"]
    assert closed["state"] == "unreadable" and closed["word"] == "could not be read" and "store locked" in closed["reason"]
    assert view.parts["open"]["state"] == "ok" and view.parts["totals"]["state"] == "ok"
    t.body = None   # positions unreadable: open, sync and totals each say so
    view.build()
    assert {view.parts[k]["word"] for k in ("open", "sync", "totals")} == {"could not be read"}


def test_off_market_now_is_the_last_close_with_its_time():
    row = view_parts.open_row({**OPEN, "price": {"ltp": 108.5, "price_at": AT("2026-11-06", "15:29"),
                                                 "state": "market closed", "label": "Fri 6 Nov close · traded 15:29"}})
    assert row["now"] == {"price": 108.5, "at": AT("2026-11-06", "15:29"), "word": "last close",
                          "help": "Fri 6 Nov close · traded 15:29"}
    blank = view_parts.open_row({**OPEN, "price": {"ltp": None, "label": "no Kite read yet"}, "pnl": None})
    assert blank["now"]["word"] == "not known" and blank["now"]["help"] and blank["pnl_help"]


def app_of(view):
    app = FastAPI()
    app.include_router(trades_view_router(view))
    return TestClient(app)


def test_the_route_serves_memory_and_since_sends_only_changed_parts():
    t, view = make()
    client = app_of(view)
    first = client.get("/api/trades/personal/view")
    assert first.status_code == 200 and first.json()["full"] and set(first.json()["parts"]) == {"open", "totals", "closed", "kite", "sync", "results", "notes", "gtt", "quiet"}   # T-3922: + the quiet targets
    rev = first.json()["rev"]
    for _ in range(5):
        assert client.get("/api/trades/personal/view").status_code == 200
    assert t.calls == {"positions": 1, "closed": 1}   # served from memory: one build for six reads
    same = client.get(f"/api/trades/personal/view?since={rev}").json()
    assert same["rev"] == rev and same["parts"] == {} and not same["full"]
    assert client.get("/api/trades/personal/view", headers={"If-None-Match": first.headers["etag"]}).status_code == 304
    # a price tick: open, totals and the check against Kite change; the closed legs are not rebuilt (store unchanged)
    t.body = positions_body(ltp=112.0, pnl=1800.0)
    view.build()
    delta = client.get(f"/api/trades/personal/view?since={rev}").json()
    assert set(delta["parts"]) == {"open", "totals", "kite"} and t.calls["closed"] == 1
    assert delta["parts"]["open"]["rows"][0]["pnl"] == 1800.0
    # a rev of another process (a restart) is answered in full
    assert client.get("/api/trades/personal/view?since=dead-3").json()["full"] is True


def test_changes_build_once_a_second_from_the_trackers_hook():
    t, view = make()

    async def main():
        view.attach(asyncio.get_running_loop())
        assert t.on_change == [view.on_change]
        for reason in ("sync", "price", "price", "price", "plan"):
            t.on_change[0](reason)   # five changes in the same moment
        for _ in range(10):   # let the loop run the scheduled callbacks (yields, no timed wait)
            await asyncio.sleep(0)
        await asyncio.wait_for(view.task, 5)
        first = view.task
        t.on_change[0]("price")   # within the second after that build: it waits for the gap, then builds once
        assert view.task is first
        for _ in range(10):
            await asyncio.sleep(0)
        assert view.task is first   # not yet: the gap of MIN_GAP_SECONDS holds it
    asyncio.run(main())
    assert view.builds == 1 and t.calls["positions"] == 1


def test_a_sale_from_holdings_is_said_as_such():
    row = view_parts.closed_row({**leg(9, "2026-11-06", 1790.12), "close_kind": "SOLD_FROM_HOLDINGS"})
    assert row["word"] == "sold from holdings" and row["net"] == 1790.12


def test_week_starts_on_monday():
    assert view_parts.week_start("2026-11-06") == date(2026, 11, 2)
    assert view_parts.week_start("2026-11-02") == date(2026, 11, 2)


def test_the_real_tracker_builds_the_view(world):  # noqa: F811 - the real PersonalTracker with one stored closed leg
    tracker = world[3]
    _store_leg(tracker)
    view = TradesView(tracker, clock=lambda: datetime(2026, 10, 16, 16, 10, tzinfo=IST))
    view.build()
    [row] = view.parts["closed"]["rows"]
    assert row["id"] == "iex" and row["entry"] == 2.31 and row["exit"] == 2.05 and row["word"] in ("lost", "not known")
    assert view.parts["open"] == {"state": "ok", "rows": [], "groups": []}   # T-3356: no hedged pair
    assert view.body()["parts"]["totals"]["state"] == "ok" and view.body()["parts"]["totals"]["week"]["from"] == "2026-10-12"
    assert view.body()["parts"]["kite"]["word"] == "could not be read"   # no Kite read in this process yet: said, never empty
    assert view.parts["sync"]["word"] == "not read yet"
    assert view.body()["parts"]["results"]["state"] == "ok" and view.body()["parts"]["results"]["row"]["trades"] == 1


def test_results_are_one_row_of_numbers_and_the_types_tables():
    _, view = make()
    view.build()
    r = view.body()["parts"]["results"]
    assert r["state"] == "ok"
    # the last 30 days: 2000, -500, 250, 9999 known, one leg with no net yet
    assert (r["row"]["trades"], r["row"]["win_pct"], r["row"]["best"], r["row"]["worst"], r["row"]["avg_hold_min"]) == \
        (5, 75.0, 9999.0, -500.0, 30.0)
    assert r["row"]["net"] is None and r["row"]["net_partial"] == 11749.0 and r["row"]["net_unknown"] == 1
    assert r["by_type"] == [] and r["not_checked"] == 5 and r["losing"] == []   # no idea match recorded yet


def test_gift_keep_and_alert_lines():
    t, view = make()
    t.body["at_open"] = {"status": "OK", "implied_gap_pct": 0.2, "gift_ltp": 25040.0, "gift_at": AT("2026-11-06", "07:45"),
                         "line": "GIFT NIFTY implies NIFTY opens about +0.2%", "gift_read": {"state": "READ", "side": "UP"}}
    o = t.body["items"][0]
    o["verdict"] = {**o["verdict"], "advised_stop": 105.0, "headline": "Hold; move the stop to 105.00 to keep gains"}
    o["gift_read"] = {"effect": "WITH", "words": "With this bought call: NIFTY is read to open higher."}
    o["events"] = [{"type": "PERSONAL_OPENED", "at": AT("2026-11-06", "09:40")},
                   {"type": "STOP_NEAR", "at": AT("2026-11-06", "10:42"), "message": "Near the stop 92.00."},
                   {"type": "PULLBACK_HOLDING", "at": AT("2026-11-06", "10:50"), "summary": "Pullback holding the line"}]
    view.build()
    assert "gift" not in view.parts, "owner 10 Nov 2026: the book's GIFT NIFTY line is the header's, not the page's"
    [row] = view.parts["open"]["rows"]
    assert row["keep"] == {"word": "trail", "stop": 105.0, "locks": 750.0, "help": "Hold; move the stop to 105.00 to keep gains"}
    assert row["alert"] == {"type": "PULLBACK_HOLDING", "at": AT("2026-11-06", "10:50"), "help": "Pullback holding the line", "action": None}
    assert row["gift"]["word"] == "with"
