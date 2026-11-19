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
        self.fresh: list[bool] = []
        self.lists = {"NIFTY": [f"N{i}" for i in range(50)], "BANKNIFTY": [f"B{i}" for i in range(12)]}

    def _on_loop(self):
        self.threads.append(threading.current_thread() is threading.main_thread())

    async def option_context(self, root, fresh=False):
        self.chain_reads.append(root)
        self.fresh.append(fresh)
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

    async def drishti_reads(self, symbols, days, aggregate):
        # T-4119: the AI service's stored Drishti reads, simulated: TCS and the index's members have 4 negative stories and
        # the label record is not kept yet (so the part is shown and not counted)
        one = {"stories": 4, "counts": {"positive": 0, "negative": 4, "neutral": 0}, "lean": "negative",
               "strong": True, "weighted_score": -1.0, "newest_at": self.stamp, "text": "4 stories in 3 days: 4 negative"}
        body = {"names": {s: one for s in symbols if s == "TCS"}, "record": {"state": "NONE", "values": {}}}
        return {**body, "aggregate": {**one, "names_asked": len(symbols), "names_with_news": 3}} if aggregate else body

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

    async def index_members(self, root):
        names = self.lists.get(root)
        if names is None:
            return {"members": [], "status": "UNSUPPORTED", "source": None}
        return {"members": [{"symbol": n, "provider_symbol": f"NSE:{n}"} for n in names], "status": "AVAILABLE",
                "quality": "FRESH"}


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
    assert body["parts"][1]["read_label"] == "as of the close" and body["stale"] is False


def test_in_session_read_is_live_and_lists_its_parts(tmp_path):
    api, svc = client(tmp_path, MON_LIVE)
    with clk.use(clk.ManualClock(LIVE_AT)):
        body = api.get("/api/ideas/mood", params={"symbol": "NIFTY"}).json()
    assert body["market_closed"] is False and body["as_of_label"] == "Read at 10:19" and body["stale"] is False
    assert [p["key"] for p in body["parts"]] == ["positioning", "breadth", "volatility", "cues", "news", "sentiment"]
    breadth = body["parts"][1]
    assert breadth["facts"]["basis"] == "NIFTY 50 members (NSE list)" and breadth["read_label"] == "read at 10:20"
    assert "weight" not in breadth
    assert body["chip"].startswith("Market mood: ") and body["confidence"].endswith("parts")
    assert body["record"]["label"]["text"].startswith("Not measured yet")
    assert svc.store.mark("2026-11-16", "NIFTY", "open")["call_wall"] == 25100   # the day's first walls kept


def test_an_index_without_a_chain_or_a_company_list_says_both_plainly(tmp_path):
    api, _ = client(tmp_path, MON_LIVE)
    with clk.use(clk.ManualClock(LIVE_AT)):
        body = api.get("/api/ideas/mood", params={"symbol": "SENSEX50"}).json()
    pos = body["parts"][0]
    assert pos["status"] == "UNAVAILABLE" and pos["reason"] == "no option chain is served for this index"
    assert body["parts"][1]["status"] == "UNAVAILABLE"
    assert body["parts"][1]["reason"] == "no verified company list for SENSEX 50, so its breadth is not counted"


def test_stock_mood_counts_only_parts_that_apply_and_main_subject_news(tmp_path):
    api, _ = client(tmp_path, MON_LIVE)
    with clk.use(clk.ManualClock(LIVE_AT)):
        body = api.get("/api/ideas/mood/stocks", params={"symbols": "TCS,NIFTY,NOTFNO,bad sym"}).json()
        items = body["items"]
    assert [i["symbol"] for i in items] == ["TCS"]    # indices, non-F&O and invalid names are no stock reads
    parts = {p["key"]: p for p in items[0]["parts"]}
    assert set(parts) == {"breadth", "volatility", "news", "sentiment", "price"} and items[0]["confidence"].endswith("of 5 parts")
    # T-4119: the provider's labels are shown with their measured state and, not being a measured edge yet, not counted
    assert parts["sentiment"]["status"] == "NOT_ENOUGH_DATA" and parts["sentiment"]["reading"] is None
    assert parts["sentiment"]["facts"]["lean"] == "negative" and "shown, not counted" in parts["sentiment"]["reason"]
    # T-4155: the parts that never apply to a stock are said once for the read, not 400 bytes in each stock's mood
    assert "not_applicable" not in items[0]
    assert body["not_applicable"][0]["reason"] == ms.STOCK_POSITIONING_GAP and body["not_applicable"][1]["key"] == "cues"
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


def test_t3924_every_asked_fno_stock_gets_its_mood_in_batches_none_dropped(tmp_path):
    """Fails on the old code: the Ideas page asks for all its stocks in one read, sorted by name, and the answer was cut
    to the first serve.max_stocks, so a later name (LICHSGFIN, POLYCAB live 17 Nov 2026) came back with no mood and the
    card said it was not an F&O stock."""
    svc = service(tmp_path, MON_LIVE)
    svc.cfg = {**svc.cfg, "serve": {**svc.cfg["serve"], "max_stocks": 5}}
    asked = sorted(svc.inputs.fno_names())            # 22 F&O names, as the page sends them: TCS is last
    with clk.use(clk.ManualClock(LIVE_AT)):
        got = asyncio.run(svc.stocks(asked))
    assert [m["symbol"] for m in got] == asked and got[-1]["symbol"] == "TCS"
    assert all(m["kind"] == "stock" and m["confidence"].endswith("of 5 parts") for m in got)
    batches = [q for q in svc.inputs.quoted if set(q) != set(asked)]   # the breadth read asks the whole list once
    assert [len(b) for b in batches] == [5, 5, 5, 5, 2]               # never more than max_stocks in one upstream read


def test_t3924_a_page_with_many_stocks_is_read_not_refused(tmp_path):
    api, _ = client(tmp_path, MON_LIVE)
    names = ",".join([f"SYM{i:04d}" for i in range(300)] + ["TCS"])   # 2,400 characters: the old limit was 1,200
    with clk.use(clk.ManualClock(LIVE_AT)):
        response = api.get("/api/ideas/mood/stocks", params={"symbols": names})
    assert response.status_code == 200 and [m["symbol"] for m in response.json()["items"]] == ["TCS"]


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
        svc._index_list.reset()   # T-4029: the kept every-index list too (each ManualClock starts its monotonic at 0)
        with clk.use(clk.ManualClock(datetime(2026, 11, 16, hh, mm, tzinfo=IST))):
            return asyncio.run(svc.all_indices())
    build(10, 16)                                        # the 10:15 point: every root read once
    assert sorted(svc.inputs.chain_reads) == sorted(ms.index_roots())
    svc.inputs.chain_reads.clear()
    for minute in range(20, 26):                         # six minutes outside a read point
        moods = build(10, minute)
    assert all(r in ("NIFTY", "BANKNIFTY") for r in svc.inputs.chain_reads)
    assert len(svc.inputs.chain_reads) == 6 * 2          # only the warmed two, through the shared context
    assert next(m for m in moods if m["symbol"] == "FINNIFTY")["parts"][0]["status"] != "OK"   # no chain served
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


# ── T-3834 (owner 17 Nov 2026, MIDCPNIFTY 14375 CE: "still says bullish"; the card said "Live, 09:30") ────────────────

TUE = (2026, 11, 17)


class IncidentInputs(FakeInputs):
    """MIDCPNIFTY at the 10:15 read point: the shared context first hands back its 09:30:04 answer (refreshing), then
    the current one."""

    def __init__(self, stamps):
        super().__init__(MON_LIVE)
        self.stamps = list(stamps)

    async def option_context(self, root, fresh=False):
        if root != "MIDCPNIFTY":
            return await super().option_context(root, fresh)
        self.chain_reads.append(root)
        self.fresh.append(fresh)
        stamp = self.stamps.pop(0) if len(self.stamps) > 1 else self.stamps[0]
        analytics, chain = nifty_chain(stamp)
        return mc.build_context(root, analytics, chain, {"previous_close": 25000.0}, None, None, mc.load_config(), clk.now()), chain


def at(hh, mm):
    return datetime(*TUE, hh, mm, tzinfo=IST)


def test_t3834_a_part_carries_one_time_and_an_old_read_point_answer_is_stale_and_read_again(tmp_path, monkeypatch):
    """Old: the reason said '(read at 10:15)' while as_of was 09:30:04, the 09:30 answer was kept until the next point,
    and the card said 'Live, 09:30'."""
    monkeypatch.setattr(mc, "warm_symbols", lambda: ("NIFTY", "BANKNIFTY"))
    inputs = IncidentInputs(["2026-11-17T09:30:04+05:30", "2026-11-17T10:15:20+05:30"])
    svc = ms.MoodService(inputs, store=rec.MoodStore(tmp_path / "mood.sqlite3"),
                         history=rec.MoodStore(tmp_path / "none" / "h.sqlite3", read_only=True))
    with clk.use(clk.ManualClock(at(10, 39))):
        mood = asyncio.run(svc.index_mood("MIDCPNIFTY"))
    pos = mood["parts"][0]
    assert pos["as_of"] == pos["read_at"] == "2026-11-17T09:30:04+05:30" and pos["read_label"] == "read at 09:30"
    assert "10:15" not in pos["reason"] and pos["refresh"] == "at the fixed read times" and pos["stale"] is True
    assert mood["as_of_label"] == "Read at 09:30, stale" and "Live" not in mood["as_of_label"]
    assert mood["stale"] is True and mood["stale_parts"] == ["Option positioning"] and inputs.fresh == [True]
    svc._cache.clear()
    with clk.use(clk.ManualClock(at(10, 40))):
        again = asyncio.run(svc.index_mood("MIDCPNIFTY"))
    assert again["parts"][0]["read_label"] == "read at 10:15" and again["parts"][0]["stale"] is False
    svc._cache.clear()
    with clk.use(clk.ManualClock(at(10, 41))):
        asyncio.run(svc.index_mood("MIDCPNIFTY"))
    assert inputs.chain_reads.count("MIDCPNIFTY") == 2       # the point's own read is kept until the next point
    assert "Market mood:" in again["chip"] and again["not_this"].startswith("The market's day so far, not this contract.")


class MorningInputs(FakeInputs):
    """Before the open on Tue 17 Nov: Midcap NIFTY's first chain read finds the source down, the later ones answer with
    Monday's close."""

    def __init__(self, first_reason):
        super().__init__("2026-11-16T15:29:00+05:30")
        self.first_reason = first_reason

    async def option_context(self, root, fresh=False):
        if root != "MIDCPNIFTY":
            return await super().option_context(root, fresh)
        self.chain_reads.append(root)
        if len(self.chain_reads) == 1:
            return {"symbol": root, "available": False, "reason": self.first_reason}, None
        analytics, chain = nifty_chain(self.stamp)
        return mc.build_context(root, analytics, chain, {"previous_close": 25000.0}, None, None, mc.load_config(), clk.now()), chain


def test_t3748_a_source_that_was_down_at_the_first_read_is_asked_again_not_kept_until_the_next_read_point(tmp_path, monkeypatch):
    """Live 19 Nov 2026 08:05 (before the open): option positioning for NIFTY and Bank NIFTY only. Old code: 'the source
    did not answer' was kept as the read point's answer, so an index the context does not warm had no positioning until
    09:30 (one chain read, still unavailable on the next build)."""
    monkeypatch.setattr(mc, "warm_symbols", lambda: ("NIFTY", "BANKNIFTY"))

    def builds(inputs, n=3):
        svc = ms.MoodService(inputs, store=rec.MoodStore(tmp_path / f"{inputs.first_reason}.sqlite3"),
                             history=rec.MoodStore(tmp_path / "none" / "h.sqlite3", read_only=True))
        out = []
        for minute in range(5, 5 + n):
            svc._cache.clear()
            with clk.use(clk.ManualClock(at(8, minute))):
                out.append(asyncio.run(svc.index_mood("MIDCPNIFTY"))["parts"][0])
        return out
    for reason, said in (("INSIGHT_UNREACHABLE", "the option chain could not be read now"),
                         ("KITE_SESSION_EXPIRED", "the option chain is not read while Kite is logged out")):
        inputs = MorningInputs(reason)
        first, second, third = builds(inputs)
        assert first["status"] == "UNAVAILABLE" and first["reason"] == said
        assert second["status"] == "OK" and second["read_label"] == "as of the close"
        assert third["status"] == "OK" and inputs.chain_reads.count("MIDCPNIFTY") == 2   # then kept: no read per build
    settled = MorningInputs("NO_OPTION_DATA")    # an answer about the index itself stays this point's answer
    assert [p["status"] for p in builds(settled)] == ["UNAVAILABLE"] * 3 and settled.chain_reads.count("MIDCPNIFTY") == 1


def test_t3748_an_index_without_a_company_list_has_no_breadth_count_never_the_whole_markets(tmp_path, monkeypatch):
    """Live 19 Nov 2026: Midcap NIFTY, SENSEX, BANKEX, NIFTY FPI 150 and SENSEX 50 each said '45 up, 172 down of 218'
    (the whole F&O market) as their breadth. Old code: the part read 'whole F&O market (...): 22 up, 0 down of 22' at
    half weight under the index's name."""
    monkeypatch.setattr(mc, "warm_symbols", lambda: ("NIFTY", "BANKNIFTY"))
    svc = service(tmp_path, MON_LIVE)
    with clk.use(clk.ManualClock(at(10, 39))):
        mood = asyncio.run(svc.index_mood("MIDCPNIFTY"))
        svc.inputs.index_members = lambda root: _no_answer()   # the broker does not answer
        failed = asyncio.run(svc.index_mood("FINNIFTY"))
    breadth = mood["parts"][1]
    assert breadth["status"] == "UNAVAILABLE" and breadth["reading"] is None and "weight" not in breadth
    assert breadth["reason"] == "no verified company list for Midcap NIFTY, so its breadth is not counted"
    assert breadth["scope"] == "not counted (no verified company list for Midcap NIFTY)" and "F&O market" not in str(breadth)
    assert svc.inputs.quoted == []   # no quote was read: nothing of the market is counted for it
    assert "Breadth" not in mood["drivers"] + mood["against"] and mood["parts_with_data"] == 2   # volatility, news
    assert failed["parts"][1]["reason"] == "the company list of Fin NIFTY could not be read, so its breadth is not counted"


async def _no_answer():
    return None


def test_t3834_an_index_with_a_member_list_reads_its_own_members(tmp_path):
    svc = service(tmp_path, MON_LIVE)
    with clk.use(clk.ManualClock(at(10, 39))):
        mood = asyncio.run(svc.index_mood("BANKNIFTY"))
    breadth = mood["parts"][1]
    assert breadth["reason"].startswith("Bank NIFTY members (NSE list): 12 up, 0 down of 12") and "weight" not in breadth
    assert [f"B{i}" for i in range(12)] in svc.inputs.quoted


def test_t4008_a_bse_index_counts_its_own_companies_and_says_whose_list_and_whose_prices(tmp_path):
    """SENSEX's breadth is its 30 companies' (the dated BSE list), priced on NSE: both said in the scope; a list past
    its re-read date says that too."""
    svc = service(tmp_path, MON_LIVE)
    names = [f"X{i}" for i in range(30)]

    async def bse_list(root):
        return {"members": [{"symbol": n, "provider_symbol": f"NSE:{n}"} for n in names], "status": "AVAILABLE",
                "quality": "STALE" if root == "BANKEX" else "FRESH", "list_owner": "BSE", "price_exchange": "NSE",
                "stale_words": "list read on 19 Nov 2026, past its 30-day re-read"}
    svc.inputs.index_members = bse_list
    with clk.use(clk.ManualClock(at(10, 39))):
        sensex = asyncio.run(svc.index_mood("SENSEX"))["parts"][1]
        bankex = asyncio.run(svc.index_mood("BANKEX"))["parts"][1]
        sensex50 = asyncio.run(svc.index_mood("SENSEX50"))["parts"][1]
    assert sensex["reason"].startswith("SENSEX members (BSE list, NSE prices): 30 up, 0 down of 30")
    assert sensex["status"] == "OK" and sensex["facts"]["names"] == 30 and names in svc.inputs.quoted
    assert bankex["scope"] == "BANKEX members (BSE list, NSE prices, list read on 19 Nov 2026, past its 30-day re-read)"
    assert sensex50["scope"].startswith("SENSEX 50 members (") and "SNSX50" not in str(sensex50)   # the plain name


def test_t3834_a_minute_part_is_stale_after_its_interval(tmp_path):
    svc = service(tmp_path, MON_LIVE)                            # NIFTY's chain stamped 10:19 Mon
    with clk.use(clk.ManualClock(datetime(2026, 11, 16, 10, 21, tzinfo=IST))):
        fresh = asyncio.run(svc.index_mood("NIFTY"))
    svc._cache.clear()
    with clk.use(clk.ManualClock(datetime(2026, 11, 16, 10, 23, tzinfo=IST))):
        old = asyncio.run(svc.index_mood("NIFTY"))
    assert fresh["parts"][0]["stale"] is False and fresh["as_of_label"] == "Read at 10:19"
    assert old["parts"][0]["stale"] is True and old["as_of_label"] == "Read at 10:19, stale"   # 4 min > 180 s


def test_t3834_before_the_open_the_close_is_named_by_its_session_not_the_read_date():
    """Old: 'As of the close, Tue 17 Nov' at 08:40 Tue for Monday's close data read that morning."""
    got = ms.as_of_label(datetime(*TUE, 8, 30, tzinfo=IST), datetime(*TUE, 8, 40, tzinfo=IST))
    assert got == {"market_closed": True, "as_of_label": "As of the close, Mon 16 Nov"}


# ── News › Insights flickered (owner 19 Nov 2026) ───────────────────────────────────────────────────────────────────

async def _none():
    return None


def test_a_failed_ai_read_keeps_the_last_good_names_news_and_facts_not_an_emptier_page():
    """Root cause: the page's model was rebuilt from three ai reads (the watch names, the news, each name's extracted
    facts), each with a 3 s deadline; a read that missed it was cached as None (or not cached at all), so every poll
    flipped between the full page (19 cards) and the bare one (no company cards, no news flow). A failed read now keeps
    the last good answer (its read time unchanged, so the part still says when it was read) and is asked again soon."""
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as tmp:
        svc = service(Path(tmp), MON_LIVE)
        ai_up = {"on": True}
        names, news, facts = svc.inputs.watch_names, svc.inputs.news_items, svc.inputs.extractions
        svc.inputs.watch_names = lambda: names() if ai_up["on"] else _none()
        svc.inputs.news_items = lambda *a: news(*a) if ai_up["on"] else _none()
        svc.inputs.extractions = lambda *a: facts(*a) if ai_up["on"] else _none()
        seen = []
        clock = clk.ManualClock(LIVE_AT)
        with clk.use(clock):
            for up in (True, False, False, True, False):
                ai_up["on"] = up
                clock.advance(ms.AI_RETRY_S + 1)   # past the retry delay: every read goes to ai again
                body = asyncio.run(svc.insights())
                seen.append(([s["symbol"] for s in body["stocks"]], bool(body["news_flow"]), body["watch_names"],
                             [e["status"] for e in body["extracted"]]))
        assert seen == [(["TCS"], True, "OK", ["OK"])] * 5


def test_a_failed_ai_read_with_nothing_kept_is_still_said_plainly():
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as tmp:
        svc = service(Path(tmp), MON_LIVE)
        svc.inputs.watch_names = _none
        svc.inputs.news_items = lambda *a: _none()
        with clk.use(clk.ManualClock(LIVE_AT)):
            body = asyncio.run(svc.insights())
        assert body["stocks"] == [] and body["news_flow"] is None and body["watch_names"] == "UNAVAILABLE"
