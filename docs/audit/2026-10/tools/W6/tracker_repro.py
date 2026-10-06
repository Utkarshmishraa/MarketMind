"""W6 reproductions (T-376) against the COMMITTED PersonalTracker (read-only import from a `git archive HEAD` copy,
argv[1]). Mocked Athena/Orchestrator, temp SQLite; synthetic contract, never the user's data. No network.
Usage: python tracker_repro.py <path-to-HEAD-copy>/mia
"""
import asyncio
import json
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx

sys.path.insert(0, sys.argv[1])
from trade_tracker.personal_trades import IST, PersonalConfig, PersonalTracker  # noqa: E402
from trade_tracker.storage import TradeRepository  # noqa: E402

SYM, LOT = "SYN26OCT100CE", 65


class Up:
    def __init__(self):
        self.net, self.fills, self.clock, self.levels_ok = [], [], None, True

    def row(self, qty, overnight=0, avg=100.0, ltp=110.0, realised=None):
        return {"tradingsymbol": SYM, "exchange": "NFO", "instrument_token": 1, "product": "NRML", "quantity": qty,
                "overnight_quantity": overnight, "average_price": avg, "last_price": ltp, "kind": "OPTION",
                "underlying": "SYN", "expiry": "2026-10-27", "strike": 100.0, "option_type": "CE", "lot_size": LOT,
                "lots": abs(qty) // LOT if qty else None, "realised": realised}

    def handler(self, req):
        p = req.url.path
        if p == "/broker/kite/positions":
            return httpx.Response(200, json={"status": "AVAILABLE", "as_of": self.clock.astimezone(timezone.utc).isoformat(),
                                             "open": [r for r in self.net if r["quantity"]], "net": self.net, "day": []})
        if p == "/broker/kite/trade-journal":
            return httpx.Response(200, json={"status": "AVAILABLE", "items": self.fills})
        if p == "/api/orchestrator/levels":
            if not self.levels_ok:
                return httpx.Response(200, json={"status": "UNAVAILABLE", "reasons": ["synthetic"]})
            return httpx.Response(200, json={"status": "AVAILABLE", "stop": 80.0, "targets": [130.0, 150.0],
                                             "trailing": {"mode": "off"}, "risk": {"daily_limit": 100000}})
        if p.endswith("personal-events"):
            return httpx.Response(200, json={"status": "accepted"})
        return httpx.Response(404)


def fill(tid, side, qty, price, at):
    return {"trade_id": tid, "order_id": tid, "symbol": SYM, "exchange": "NFO", "product": "NRML", "side": side,
            "quantity": qty, "price": price, "at": at.astimezone(timezone.utc).isoformat()}


def tracker(tmp):
    repo = TradeRepository(Path(tmp) / "t.sqlite3")
    repo.initialize()
    up = Up()
    cfg = PersonalConfig()
    cfg.session_open, cfg.session_close = "09:15", "15:30"
    return PersonalTracker(repo, cfg, transport=httpx.MockTransport(up.handler)), up


def poll(t, up, now):
    up.clock = now
    return asyncio.run(t.sync_once(now, price_alerts=True))


def records(t):
    with t.repo.connect() as c:
        return [json.loads(r["payload"]) for r in c.execute("SELECT payload FROM personal_positions ORDER BY rowid")]


def events(t):
    with t.repo.connect() as c:
        return [r["type"] for r in c.execute("SELECT type FROM personal_events ORDER BY at, rowid")]


D1 = datetime(2026, 10, 5, 10, 0, tzinfo=IST)
D2 = datetime(2026, 10, 6, 10, 0, tzinfo=IST)

print("A) Overnight carry of a RE-ENTERED leg (leg 2 on day 1) -> day 2 first poll")
with tempfile.TemporaryDirectory() as tmp:
    t, up = tracker(tmp)
    up.fills = [fill("1", "BUY", LOT, 100.0, D1), fill("2", "SELL", LOT, 105.0, D1 + timedelta(minutes=5)),
                fill("3", "BUY", LOT, 102.0, D1 + timedelta(minutes=20))]
    up.net = [up.row(LOT, avg=102.0, ltp=104.0, realised=325.0)]
    poll(t, up, D1 + timedelta(minutes=30))
    up.fills, up.net = [], [up.row(LOT, overnight=LOT, avg=102.0, ltp=106.0)]   # day 2: carried, no fills yet
    poll(t, up, D2)
    print("  events:", events(t))
    print("  records:", [(r["status"], r.get("leg_no"), r.get("session_date"), r.get("realised"), r.get("pnl_basis"))
                         for r in records(t)])

print("B) Exit fill not yet in the trade journal when Kite positions already show the contract flat")
with tempfile.TemporaryDirectory() as tmp:
    t, up = tracker(tmp)
    up.fills = [fill("1", "BUY", LOT, 100.0, D1)]
    up.net = [up.row(LOT, ltp=110.0)]
    poll(t, up, D1 + timedelta(minutes=1))
    up.net = [up.row(0, avg=0.0, ltp=120.0, realised=1300.0)]           # sold @120; journal still cached
    poll(t, up, D1 + timedelta(minutes=2))
    up.fills = up.fills + [fill("2", "SELL", LOT, 120.0, D1 + timedelta(minutes=1, seconds=50))]
    for k in range(3, 6):
        poll(t, up, D1 + timedelta(minutes=k))
    print("  records:", [(r["status"], r.get("leg_no"), r.get("realised"), r.get("pnl_basis")) for r in records(t)])
    print("  day:", {k: t.positions(D1 + timedelta(minutes=6))["day"][k] for k in ("trades", "realised", "total")})

print("C) Leg carried from day 1 (leg 1) and closed on day 2")
with tempfile.TemporaryDirectory() as tmp:
    t, up = tracker(tmp)
    up.fills = [fill("1", "BUY", LOT, 100.0, D1)]
    up.net = [up.row(LOT, ltp=104.0)]
    poll(t, up, D1 + timedelta(minutes=30))
    up.fills, up.net = [], [up.row(LOT, overnight=LOT, avg=100.0, ltp=106.0)]
    poll(t, up, D2)
    print("  day 2 open, day block:", {k: t.positions(D2)["day"][k] for k in ("open_legs", "unrealised", "total")},
          "| open items:", len(t.positions(D2)["items"]))
    up.fills = [fill("9", "SELL", LOT, 110.0, D2 + timedelta(minutes=1))]
    up.net = [up.row(0, overnight=LOT, avg=0.0, ltp=110.0, realised=650.0)]
    poll(t, up, D2 + timedelta(minutes=2))
    print("  records:", [(r["status"], r.get("leg_no"), r.get("session_date"), r.get("realised")) for r in records(t)])
    day = t.positions(D2 + timedelta(minutes=3))["day"]
    ct = t.closed_trades(date(2026, 10, 6), date(2026, 10, 6))["items"]
    print("  day block trades/realised:", day["trades"], day["realised"],
          "| closed-trades table rows/gross:", len(ct), [i["gross_pnl"] for i in ct])

print("D) Scalp opened and closed between two polls; and levels UNAVAILABLE at first ask")
with tempfile.TemporaryDirectory() as tmp:
    t, up = tracker(tmp)
    up.fills = [fill("1", "BUY", LOT, 100.0, D1), fill("2", "SELL", LOT, 104.0, D1 + timedelta(seconds=40))]
    up.net = [up.row(0, avg=0.0, ltp=104.0, realised=260.0)]
    poll(t, up, D1 + timedelta(minutes=1))
    ct = t.closed_trades(date(2026, 10, 5), date(2026, 10, 5))["items"]
    print("  scalp outcome:", [i["outcome"] for i in ct], "events:", events(t))
