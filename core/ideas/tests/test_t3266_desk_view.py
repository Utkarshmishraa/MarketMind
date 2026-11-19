"""T-3266 (owner 8 Nov 2026): the Desk's one prepared read, GET /api/ideas/desk/view (ideas/desk_view.py builds the rows,
ideas/desk_view_router.py keeps and pushes them).

Old behaviour: no such read; the Desk made ~18 reads on load and worked every row out in the browser. Pinned here: the
rows are ranked act now / watch / info (Ready index options first, then stock options, stocks, a new critical alert;
owner 12 Nov 2026: never a position of yours, not even one at its stop), each row is label + numbers + one status word with no ticket number or internal code; a
part that cannot be built says why; the view is built once per monitor build and served from memory; a change hint
while a Desk is open builds it again and announces ``desk_view_changed`` once. Every row is SIMULATED; no Kite."""
from __future__ import annotations

import asyncio
import json
import re
import time

import pytest

from ideas import desk_view, desk_view_router
from ideas import desk_view_words
from ideas.tests.test_t566_inbox_diet import seed
from ideas.tests.test_t602_monitor_diet import realistic  # noqa: F401 - fixture

pytestmark = pytest.mark.timing   # T-1709: two tests assert the served read's time; the release gate runs it serially
CODE = re.compile(r"\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b")


def idea(eid, sym, hm, *, kind="OPTION", action="TAKE", underlying=None, **extra):
    contract = ({"tradingsymbol": f"{sym}26N1025300CE", "display_name": f"{sym} NOV 25300 CE (SIMULATED)",
                 "underlying": underlying or sym, "lot_size": 75} if kind == "OPTION" else None)
    return {"event_id": eid, "status": "PENDING_APPROVAL", "category": "OPTION_IDEA" if kind == "OPTION" else "STOCK_IDEA",
            "segment": "FNO" if kind == "OPTION" else "STOCK", "event_at": f"2026-11-09T{hm}:00+05:30",
            "desk_action": action, "why_take": "Proven family · all checks pass · risk 1 lot Rs 1,200",
            "watch_reason": "HELD_BACKTEST: waiting for the backtest (T-1234). More words here.",
            "liquidity": {"verdict": "OK", "bid": 120.0, "ask": 121.0, "oi_lots": 1520.4, "spread_pct": 0.84},
            "payload": {"idea_id": f"I-{eid}", "kind": kind, "side": "BUY", "symbol": sym, "price": 120.5,
                        "contract": contract, "detail": {"stop": 101.25, "targets": [140.0, 160.0]}}, **extra}


def monitor_result(**over):
    body = {"as_of": "2026-11-09T05:00:00+00:00", "version": "m1", "config": {"poll_seconds": 15.0},
            "queue": {"items": [idea("S1", "RELIANCE", "10:20", kind="EQUITY"), idea("O1", "NIFTY", "10:05"),
                                idea("O2", "TATAMOTORS", "10:15"), idea("W1", "INFY", "10:30", action="WATCH"),
                                idea("E1", "TCS", "10:25", kind="EQUITY", action="WATCH")],
                      "blocked": [], "hard_to_exit": [], "held": [idea("H1", "SBIN", "09:50", action="WATCH")],
                      "notices": [], "watch": [], "why_none": {"text": "2 setups today, 1 ready."}},
            "waiting": [{"key": "L1", "idea_id": "I-X", "tradingsymbol": "HDFCBANK", "approved_at": "2026-11-09T04:40:00+00:00",
                         "lapse_at": "2026-11-09T09:45:00+00:00"}],
            "active": [{"key": "P1", "position_id": "P1", "name": "NIFTY NOV 25000 PE (SIMULATED)", "side": "BUY",
                        "avg_price": 140.0, "ltp": 99.0, "stop": 100.0, "pnl": -3075.0, "quote_state": "FRESH"},
                       {"key": "P2", "position_id": "P2", "name": "TCS (SIMULATED)", "side": "BUY", "avg_price": 3400.0,
                        "ltp": 3410.0, "stop": 3350.0, "pnl": 100.0, "quote_state": "FRESH"}],
            "alerts": [{"alert_id": "A1", "kind": "TRAILING_STOP_HIT", "severity": "critical", "alert_state": "OPEN",
                        "tradingsymbol": "NIFTY26N0924650CE", "position_id": "P9", "fired_at": "2026-11-09T04:59:00+00:00"},
                       {"alert_id": "A2", "kind": "NEW_IDEA", "severity": "action", "idea_id": "I-O1",
                        "fired_at": "2026-11-09T04:35:00+00:00"},
                       {"alert_id": "A3", "kind": "PLAN_EXIT_REACHED", "severity": "critical", "acked": True,
                        "tradingsymbol": "X", "fired_at": "2026-11-09T04:10:00+00:00"}],
            "alert_stats": {"level": "green"}}
    body.update(over)
    return body


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            if k not in ("key", "kind", "band", "group", "at", "href", "source", "version", "view", "state"):
                yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)


def test_rows_ranked_act_watch_info_newest_change_first():
    body = desk_view.build(monitor_result(), {"version": "m1"})
    keys = [r["key"] for r in body["rows"]]
    act = [r["key"] for r in body["rows"] if r["band"] == "act"]
    # T-3825 part 4 (owner 17 Nov 2026): newest change first (was index options first: O1, O2, S1); owner 12 Nov 2026:
    # P1 is through its stop, yet it is on Trades
    assert act == ["idea:S1", "idea:O2", "idea:O1"]
    watch = [r["key"] for r in body["rows"] if r["band"] == "watch"]
    assert watch == ["idea:W1", "idea:E1", "waiting:L1"]   # stock option, stock, then the approved idea
    info = [r["key"] for r in body["rows"] if r["band"] == "info"]
    assert set(info) == {"alert:A3"}
    assert keys.index("idea:O1") < keys.index("idea:W1")
    assert "alert:A2" not in keys   # an idea's own alert is its idea row, never a second row
    # T-3287 (owner 9 Nov 2026): what you entered is on Trades: a held idea, an open position (owner 12 Nov 2026: even
    # at its stop) and an alert on your own position leave the Desk
    assert not {"idea:H1", "position:P1", "position:P2", "alert:A1"} & set(keys)
    assert not [k for k in keys if k.startswith("position:")] and "positions" not in body["parts"]


def test_row_words_label_numbers_one_status_word():
    rows = {r["key"]: r for r in desk_view.build(monitor_result())["rows"]}
    o1 = rows["idea:O1"]
    assert o1["label"] == "Buy NIFTY NOV 25300 CE (SIMULATED)" and o1["status"] == "Ready"
    assert o1["numbers"] == [{"name": "Entry", "value": "120.50"}, {"name": "Stop", "value": "101.25"},
                             {"name": "T1", "value": "140.00"}, {"name": "Now", "value": "121.00"},   # T-3918: the ask, as the alert line
                             {"name": "R:R", "value": "T1 1.01 · T2 2.05"},   # owner 11 Nov; T-3909: to each target by name
                             {"name": "OI", "value": "1,520 lots"},
                             {"name": "Spread", "value": "0.8%"}]
    assert o1["why"] == "Proven family · all checks pass"
    assert [n["name"] for n in rows["idea:E1"]["numbers"]] == ["Entry", "Stop", "T1", "Now", "R:R"]   # a stock: no OI / spread
    assert rows["idea:W1"]["status"] == "Watch" and rows["idea:W1"]["why"] == "held backtest: waiting for the backtest"
    assert rows["alert:A3"]["status"] == "Seen"
    assert all(len(r["status"].split()) <= 2 for r in rows.values())


def test_no_ticket_number_or_internal_code_on_any_served_string():
    body = desk_view.build(monitor_result())
    bad = [s for s in strings(body) if CODE.search(s)]
    assert bad == [], bad
    assert desk_view_words.plain("HELD_BACKTEST (T-1234) in ideas/desk_view.py") == "held backtest in"


def test_a_part_that_cannot_be_built_says_why_never_empty():
    body = desk_view.build(monitor_result(active=None, active_reason="Tracker did not answer"))
    # the Desk reads no positions: the Tracker is Trades' part; owner 16 Nov 2026: the experimental ideas are a part
    assert set(body["parts"]) == {"ideas", "alerts", "watch", "experimental"}
    assert body["parts"]["ideas"] == {"state": "ok"} and body["rows"]
    body = desk_view.build(monitor_result(queue=None))
    assert body["parts"]["ideas"]["state"] == "error" and "no idea queue" in body["parts"]["ideas"]["reason"]
    down = desk_view.build(None, None, "Monitoring config invalid")
    assert down["rows"] == [] and {p["state"] for p in down["parts"].values()} == {"error"}
    assert down["parts"]["alerts"]["reason"] == "Monitoring config invalid"


class FakeBus:
    def __init__(self):
        self.listeners, self.sent = [], []

    def add_listener(self, fn):
        self.listeners.append(fn)

    def change(self, type_, ids=(), **extra):
        self.sent.append((type_, extra.get("version")))
        for fn in self.listeners:
            fn({"type": type_})


def test_built_once_per_monitor_build_served_from_memory_and_pushed_on_change():
    state = {"result": monitor_result(), "calls": 0}

    async def latest(_key, wait=True):
        state["calls"] += 1
        return state["result"], {"version": state["result"]["version"], "built_at": "x"}

    async def run():
        bus = FakeBus()
        view = desk_view_router.DeskView(latest, bus)
        first = await view.serve()
        t = time.perf_counter()
        for _ in range(50):
            again = await view.serve()
        served_ms = (time.perf_counter() - t) * 1000 / 50
        assert again is first and view.stats["builds"] == 1 and bus.sent == []
        assert served_ms < 50   # from memory (target < 300 ms per read on the LAN)
        # a change hint while the Desk is open: one build after the coalesce window, announced once
        state["result"] = monitor_result(version="m2", queue={**monitor_result()["queue"], "items": []})
        for _ in range(5):
            bus.listeners[0]({"type": "new_idea"})
        await asyncio.sleep(desk_view_router.COALESCE_SECONDS * 3)
        assert view.stats["builds"] == 2 and [s[0] for s in bus.sent] == ["desk_view_changed"]
        assert view.entry["version"] != first["version"]
        # our own announcement never starts another build
        await asyncio.sleep(desk_view_router.COALESCE_SECONDS * 3)
        assert view.stats["builds"] == 2
        return json.loads(view.entry["body"])
    body = asyncio.run(run())
    assert "idea:O1" not in [r["key"] for r in body["rows"]] and body["built_at"]


def test_no_desk_open_no_push_build(monkeypatch):
    async def latest(_key, wait=True):
        return monitor_result(), {"version": "m1"}

    async def run():
        bus = FakeBus()
        view = desk_view_router.DeskView(latest, bus)
        await view.serve()
        monkeypatch.setattr(desk_view_router, "monotonic", lambda: time.monotonic() + 1000)   # the lease lapsed
        bus.listeners[0]({"type": "new_idea"})
        await asyncio.sleep(desk_view_router.COALESCE_SECONDS * 2)
        return view.stats["builds"]
    assert asyncio.run(run()) == 1


def test_a_failed_monitor_read_is_served_labelled_and_retried():
    calls = []

    async def latest(_key, wait=True):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("monitor build failed")
        return monitor_result(), {"version": "m1"}

    async def run():
        view = desk_view_router.DeskView(latest)
        down = json.loads((await view.serve())["body"])
        up = json.loads((await view.serve())["body"])
        return down, up
    down, up = asyncio.run(run())
    assert down["parts"]["ideas"] == {"state": "error", "reason": "monitor build failed"}
    assert up["parts"]["ideas"] == {"state": "ok"} and len(calls) == 2


def test_route_serves_the_desk_view_from_the_monitor_build_fast(realistic, monkeypatch):  # noqa: F811
    c, store = realistic
    seed(store, lapsed=0, pending=12)
    from ideas.ideas import monitor, monitor_build
    builds = []
    real = monitor_build.build_monitor

    async def counted(*a, **k):
        builds.append(1)
        return await real(*a, **k)
    monkeypatch.setattr(monitor_build, "build_monitor", counted)
    r = c.get("/api/ideas/desk/view")
    assert r.status_code == 200
    body = r.json()
    assert body["view"] == "desk" and body["rows"] and body["parts"]["ideas"] == {"state": "ok"}
    assert all(row["label"] and row["status"] for row in body["rows"])
    n = len(builds)
    timings = []
    for _ in range(10):
        t = time.perf_counter()
        again = c.get("/api/ideas/desk/view")
        timings.append((time.perf_counter() - t) * 1000)
        assert again.json()["version"] == body["version"]
    assert len(builds) == n   # served from memory: no new monitor build, no new view
    assert sorted(timings)[len(timings) // 2] < 300, timings
    etag = again.headers["etag"]
    assert c.get("/api/ideas/desk/view", headers={"If-None-Match": etag}).status_code == 304
    print(f"desk view: first {r.elapsed.total_seconds() * 1000:.0f} ms, served p50 {sorted(timings)[5]:.1f} ms,"
          f" build {body['build_ms']} ms, {len(body['rows'])} rows")


def test_now_is_the_live_price_else_the_last_close_with_its_time_never_no_last_price():
    """Owner 8 Nov 22:00 (a Desk card said "Now: No last price"): every open row has a Now: the live price in session,
    off-market the last close with its time, and an unreadable price says why (owner 12 Nov 2026: positions are on Trades)."""
    assert desk_view.now_text(None, closed=False, reason="Kite did not answer") == "price could not be read: Kite did not answer"
    held = idea("C1", "INFY", "09:30", kind="EQUITY", action="WATCH", liquidity=None,
                equity_quote={"ltp": 1190.4, "state": "MARKET_CLOSED", "as_of": "2026-11-06T10:00:00+00:00"})
    off = desk_view.build(monitor_result(queue={**monitor_result()["queue"], "items": [held]}))
    now = {n["name"]: n["value"] for n in next(r for r in off["rows"] if r["key"] == "idea:C1")["numbers"]}["Now"]
    assert now == "1,190.40 · close 6 Nov 15:30"
    bare = idea("C2", "SBIN", "09:30", kind="EQUITY", action="WATCH", liquidity=None)
    off = desk_view.build(monitor_result(queue={**monitor_result()["queue"], "items": [bare]}))
    now = {n["name"]: n["value"] for n in next(r for r in off["rows"] if r["key"] == "idea:C2")["numbers"]}["Now"]
    assert now == "price could not be read: no quote for it yet"
    assert all("Not available" not in s and "No last price" not in s for s in strings(off) if isinstance(s, str))


def test_owner_10nov_the_kpi_line_keeps_only_the_desks_own_figures():
    """Owner 10 Nov 2026 ("show each fact once"): the Desk's KPI line is Take now · Running · Watch · Info · Alerts and updates recorded today (T-3825); open
    positions and open risk are on Trades and NIFTY / BANK NIFTY are the header ticker's, so the view serves no
    positions, risk, NIFTY day or index line. Old code: six KPIs and an index line under the header ticker."""
    body = desk_view.build(monitor_result(alert_stats={"level": "green", "total": 51}), {"version": "m1"})
    kpis = {k["key"]: (k["label"], k["value"]) for k in body["kpis"]}
    # T-3825: the two parts of Act now, then the ideas outside it (was Ready · Alerts today · Not alerted)
    in_band = lambda name: str(sum(1 for r in body["rows"] if r["band"] == name))   # noqa: E731
    assert kpis == {"take": ("Take now", "3"), "running": ("Running", "0"), "watch": ("Watch", in_band("watch")),
                    "info": ("Info", in_band("info")), "alerts": ("Alerts and updates recorded today", "51")}
    assert "index" not in body and "index" not in body["parts"]
    assert not [s for s in strings(body) if CODE.search(s)]
