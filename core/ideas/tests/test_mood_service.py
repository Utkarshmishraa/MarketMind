"""T-3747: the mood routes on fixture inputs and a fixed clock: the closed-market label, the stock read's honest
missing parts, the Insights page model, and that a mood read never touches an idea. Review 17 Nov (alert safety): every
store read runs off the event loop, the chain comes from the market context's own cached read, breadth is read only at
the fixed read points, stock moods are F&O only and cached per symbol, the watch names are read server-side."""
from __future__ import annotations

import asyncio
import threading
from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import clock as clk
from ideas import market_context as mc
from ideas.clock import IST
from ideas.mood import record as rec
from ideas.mood import service as ms

FRI_CLOSE = "2026-11-13T15:29:00+05:30"
MON_LIVE = "2026-11-16T10:19:00+05:30"
LIVE_AT = datetime(2026, 11, 16, 10, 20, tzinfo=IST)


def leg(oi, chg, iv):
    return {"openInterest": oi, "changeinOpenInterest": chg, "totalTradedVolume": oi // 2, "impliedVolatility": iv,
            "change": -1.0}


def nifty_chain(stamp):
    strikes = [{"strikePrice": k, "CE": leg(100 * (i + 1), 10, 15.0), "PE": leg(100 * (5 - i), 40, 17.0)}
               for i, k in enumerate((24900, 24950, 25000, 25050, 25100))]
    analytics = {"spot_price": 25010.0, "atm_strike": 25000, "pcr": 1.0, "max_pain": 25000, "timestamp": stamp,
                 "source": "KITE_LIVE"}
    chain = {"strikes": strikes, "timestamp": stamp, "source": "KITE_LIVE", "atm_strike": 25000}
    return analytics, chain


class FakeInputs:
    def __init__(self, stamp):
        self.stamp = stamp
        self.quoted: list[list[str]] = []
        self.threads: list[bool] = []   # True = called on the main (event loop) thread
        self.chain_reads: list[str] = []

    def _on_loop(self):
        self.threads.append(threading.current_thread() is threading.main_thread())

    async def option_context(self, root):
        self.chain_reads.append(root)
        if root != "NIFTY":
            return {"symbol": root, "available": False, "reason": "CHAIN_NOT_SERVED"}, None
        analytics, chain = nifty_chain(self.stamp)
        ctx = mc.build_context(root, analytics, chain, {"previous_close": 25000.0}, None, None, mc.load_config(), clk.now())
        return ctx, chain

    async def indices(self):
        return {"indices": [{"symbol": "NIFTY", "last": 25010.0, "percent_change": 0.04, "timestamp": self.stamp}],
                "vix": {"current": 13.0, "percent_change": -4.0},
                "gift_nifty": {"status": "OK", "implied_gap_pct": 0.1, "target_session": "2026-11-16"}}

    async def quotes(self, names):
        self.quoted.append(list(names))
        return [{"symbol": n, "last_price": 101.0, "close": 100.0, "open": 100.0, "average_price": 100.5,
                 "high": 101.0, "low": 99.5} for n in names]

    async def atm_iv_history(self, root, before):
        return []

    async def news_items(self, window_hours, pages, limit):
        return [{"symbols": ["TCS"], "mentions": [], "marks": {"event_type": "RESULTS", "sentiment": "POSITIVE",
                                                                "category": "COMPANY"}},
                {"symbols": [], "mentions": [], "marks": {"event_type": "MONETARY_POLICY", "sentiment": "NEGATIVE",
                                                          "category": "MACRO"}}]

    async def watch_names(self):
        return ["TCS", "NOTFNO"]

    async def extractions(self, symbol, since):
        return [{"kind": "ORDER", "state": "ACCEPTED", "title": "Order win", "url": "https://example.invalid/a", "label": "AI",
                 "record": {"kind": "ORDER", "order": {"order_value": 120.0, "customer": None}}}]

    def daily_closes(self, key):
        self._on_loop()
        return []

    def daily_bars(self, key):
        self._on_loop()
        return []

    def fno_names(self):
        self._on_loop()
        return [f"S{i}" for i in range(20)] + ["TCS", "INFY"]

    def nifty50(self):
        self._on_loop()
        return [f"N{i}" for i in range(50)], "FRESH"


def service(tmp_path, stamp):
    return ms.MoodService(FakeInputs(stamp), store=rec.MoodStore(tmp_path / "mood.sqlite3"),
                          history=rec.MoodStore(tmp_path / "none" / "h.sqlite3", read_only=True))


def client(tmp_path, stamp):
    svc = service(tmp_path, stamp)
    app = FastAPI()
    app.include_router(ms.build_router(service=svc))
    return TestClient(app), svc


def test_off_market_the_last_read_is_labelled_as_of_the_close(tmp_path):
    api, _ = client(tmp_path, FRI_CLOSE)
    with clk.use(clk.ManualClock(datetime(2026, 11, 14, 11, 0, tzinfo=IST))):   # Saturday
        body = api.get("/api/ideas/mood", params={"symbol": "NIFTY"}).json()
    assert body["market_closed"] is True and body["as_of_label"] == "As of the close, Fri 13 Nov"
    assert body["information_only"] is True and body["status"] == "UNCALIBRATED"
    cue = next(p for p in body["parts"] if p["key"] == "cues")
    assert cue["reading"] is None                     # the overnight cue never counts outside the first hour
    assert "read at the last close" in body["parts"][1]["reason"]


def test_in_session_read_is_live_and_lists_its_parts(tmp_path):
    api, svc = client(tmp_path, MON_LIVE)
    with clk.use(clk.ManualClock(LIVE_AT)):
        body = api.get("/api/ideas/mood", params={"symbol": "NIFTY"}).json()
    assert body["market_closed"] is False and body["as_of_label"] == "Live, 10:19"
    assert [p["key"] for p in body["parts"]] == ["positioning", "breadth", "volatility", "cues", "news"]
    breadth = body["parts"][1]
    assert breadth["facts"]["basis"].startswith("NIFTY 50 constituents") and breadth["reason"].endswith("(read at 10:15)")
    assert body["chip"].startswith("Market mood: ") and body["confidence"].endswith("parts")
    assert body["record"]["label"]["text"].startswith("Not measured yet")
    assert svc.store.mark("2026-11-16", "NIFTY", "open")["call_wall"] == 25100   # the day's first walls kept


def test_an_index_without_a_chain_and_breadth_across_fno_is_said_so(tmp_path):
    api, _ = client(tmp_path, MON_LIVE)
    with clk.use(clk.ManualClock(LIVE_AT)):
        body = api.get("/api/ideas/mood", params={"symbol": "SENSEX50"}).json()
    pos = body["parts"][0]
    assert pos["status"] == "UNAVAILABLE" and pos["reason"] == "no option chain is served for this index"
    assert "all F&O stocks" in body["parts"][1]["facts"]["basis"]


def test_stock_mood_counts_only_parts_that_apply_and_main_subject_news(tmp_path):
    api, _ = client(tmp_path, MON_LIVE)
    with clk.use(clk.ManualClock(LIVE_AT)):
        items = api.get("/api/ideas/mood/stocks", params={"symbols": "TCS,NIFTY,NOTFNO,bad sym"}).json()["items"]
    assert [i["symbol"] for i in items] == ["TCS"]    # indices, non-F&O and invalid names are no stock reads
    parts = {p["key"]: p for p in items[0]["parts"]}
    assert set(parts) == {"breadth", "volatility", "news", "price"} and items[0]["confidence"].endswith("of 4 parts")
    assert items[0]["not_applicable"][0]["reason"] == ms.STOCK_POSITIONING_GAP
    assert parts["news"]["facts"]["stories"] == 1
    assert parts["news"]["facts"]["class_effects"]["RESULTS"]["status"] == "NOT_ENOUGH_DATA"
    assert parts["breadth"]["reason"].startswith("market backdrop")


def test_insights_reads_the_watch_names_server_side(tmp_path):
    api, _ = client(tmp_path, MON_LIVE)
    with clk.use(clk.ManualClock(LIVE_AT)):
        body = api.get("/api/ideas/mood/insights").json()
    assert len(body["indices"]) == len(ms.index_roots())
    assert body["news_flow"]["by_category"] == {"COMPANY": 1, "MACRO": 1}
    assert [s["symbol"] for s in body["stocks"]] == ["TCS"]     # the watch list's F&O names
    fact = body["extracted"][0]["items"][0]
    assert fact["facts"] == {"order_value": 120.0, "customer": "unknown"} and fact["url"].startswith("https://")
    assert fact["by"] == "AI"


# ── review 17 Nov, group A ──────────────────────────────────────────────────────────────────────────────────────────

def test_a1_store_and_file_reads_never_run_on_the_event_loop(tmp_path, monkeypatch):
    svc = service(tmp_path, MON_LIVE)
    on_loop = []
    real_reads, real_mark = svc.store.reads, svc.store.mark
    monkeypatch.setattr(svc.store, "reads", lambda *a: on_loop.append(threading.current_thread() is threading.main_thread()) or real_reads(*a))
    monkeypatch.setattr(svc.store, "mark", lambda *a: on_loop.append(threading.current_thread() is threading.main_thread()) or real_mark(*a))
    with clk.use(clk.ManualClock(LIVE_AT)):
        asyncio.run(svc.index_mood("NIFTY"))
        asyncio.run(svc.stocks(["TCS"]))
    assert on_loop and not any(on_loop)
    assert svc.inputs.threads and not any(svc.inputs.threads)


def test_a2_breadth_is_read_once_per_read_point(tmp_path):
    svc = service(tmp_path, MON_LIVE)
    for hh, mm in ((10, 20), (10, 40), (12, 5)):
        svc._cache.clear()   # a new minute's index read
        with clk.use(clk.ManualClock(datetime(2026, 11, 16, hh, mm, tzinfo=IST))):
            asyncio.run(svc.index_mood("NIFTY"))
    assert len(svc.inputs.quoted) == 2   # 10:15 point read once (10:20 and 10:40), the 12:00 point once


def test_a2_stock_moods_are_cached_per_symbol(tmp_path):
    svc = service(tmp_path, MON_LIVE)
    with clk.use(clk.ManualClock(LIVE_AT)):
        asyncio.run(svc.stocks(["TCS"]))
        got = asyncio.run(svc.stocks(["TCS", "INFY"]))
    stock_reads = [q for q in svc.inputs.quoted if len(q) <= 2]
    assert stock_reads == [["TCS"], ["INFY"]] and [m["symbol"] for m in got] == ["TCS", "INFY"]


def test_a2_the_chain_comes_from_the_market_context_read_no_second_request(monkeypatch):
    analytics, chain = nifty_chain(MON_LIVE)

    class Ctx:
        def answered(self, symbol):
            return True

        async def get(self, symbol, wait=True):
            return {"symbol": symbol, "available": True}
    monkeypatch.setattr(mc, "shared_context", lambda: Ctx())
    monkeypatch.setitem(mc._CHAINS, "NIFTY", chain)

    def no_client(_timeout):
        raise AssertionError("the mood made its own market-data request")
    ctx, got = asyncio.run(ms.Inputs(client_factory=no_client).option_context("NIFTY"))
    assert ctx["available"] is True and got is chain


def test_a4_a_config_error_turns_the_mood_off_without_failing(tmp_path):
    from ideas.mood import config as mood_config
    api = FastAPI()

    def broken(*_a, **_k):
        raise mood_config.MoodConfigError("mood config lacks weights")
    import ideas.mood.service as svc_mod
    old = svc_mod._SHARED
    svc_mod._SHARED = None
    try:
        import unittest.mock as um
        with um.patch.object(svc_mod, "MoodService", side_effect=broken):
            api.include_router(ms.build_router())
            body = TestClient(api).get("/api/ideas/mood", params={"symbol": "NIFTY"}).json()
    finally:
        svc_mod._SHARED = old
    assert body["available"] is False and "settings could not be read" in body["reason"]


def test_the_mood_module_never_writes_an_idea_or_alert():
    """Information only: nothing in ideas/mood imports the alert, approval, risk or sizing paths."""
    import pathlib
    import re
    root = pathlib.Path(ms.__file__).parent
    banned = re.compile(r"ideas\.(alerts|ideas\.risk_gate|ideas\.service|guardrails|risk_budget|inbox)")
    for f in root.glob("*.py"):
        assert not banned.search(f.read_text(encoding="utf-8")), f.name


def test_c3_a_stock_read_off_market_is_as_of_the_last_close_not_today(tmp_path):
    svc = service(tmp_path, FRI_CLOSE)
    with clk.use(clk.ManualClock(datetime(2026, 11, 14, 11, 0, tzinfo=IST))):   # Saturday
        got = asyncio.run(svc.stocks(["TCS"]))
    assert got[0]["as_of_label"] == "As of the close, Fri 13 Nov"

def test_review2_non_warm_indices_read_their_chain_once_per_read_point(tmp_path, monkeypatch):
    """A minute of /mood/indices builds outside a read point makes no option-context (or collector) read for an index
    the market context does not warm; at a read point each is read once; the warmed ones go through the shared context."""
    monkeypatch.setattr(mc, "warm_symbols", lambda: ("NIFTY", "BANKNIFTY"))
    svc = service(tmp_path, MON_LIVE)
    cold = [r for r in ms.index_roots() if r not in ("NIFTY", "BANKNIFTY")]

    def build(hh, mm):
        svc._cache.clear()
        with clk.use(clk.ManualClock(datetime(2026, 11, 16, hh, mm, tzinfo=IST))):
            return asyncio.run(svc.all_indices())
    build(10, 16)                                        # the 10:15 point: every root read once
    assert sorted(svc.inputs.chain_reads) == sorted(ms.index_roots())
    svc.inputs.chain_reads.clear()
    for minute in range(20, 26):                         # six minutes outside a read point
        moods = build(10, minute)
    assert all(r in ("NIFTY", "BANKNIFTY") for r in svc.inputs.chain_reads)
    assert len(svc.inputs.chain_reads) == 6 * 2          # only the warmed two, through the shared context
    assert "(read at 10:15)" in next(m for m in moods if m["symbol"] == "FINNIFTY")["parts"][0]["reason"] or \
        next(m for m in moods if m["symbol"] == "FINNIFTY")["parts"][0]["status"] != "OK"
    svc.inputs.chain_reads.clear()
    build(12, 1)                                         # the 12:00 point: each cold root once more
    assert sorted(r for r in svc.inputs.chain_reads if r in cold) == sorted(cold)


def test_review2_before_the_first_read_point_a_cold_index_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "warm_symbols", lambda: ("NIFTY", "BANKNIFTY"))
    svc = service(tmp_path, MON_LIVE)
    with clk.use(clk.ManualClock(datetime(2026, 11, 16, 9, 20, tzinfo=IST))):
        mood = asyncio.run(svc.index_mood("FINNIFTY"))
    assert svc.inputs.chain_reads == []
    assert mood["parts"][0]["reason"] == "this index's option chain is read at the fixed read times, the first at 09:30"