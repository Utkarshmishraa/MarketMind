"""T-3747: the mood routes on fixture inputs and a fixed clock: the closed-market label, the stock read's honest
missing parts, the Insights page model, and that a mood read never touches an idea."""
from __future__ import annotations

from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import clock as clk
from ideas.clock import IST
from ideas.mood import record as rec
from ideas.mood import service as ms

FRI_CLOSE = "2026-11-13T15:29:00+05:30"
MON_LIVE = "2026-11-16T10:19:00+05:30"


def leg(oi, chg, iv):
    return {"openInterest": oi, "changeinOpenInterest": chg, "totalTradedVolume": oi // 2, "impliedVolatility": iv,
            "change": -1.0}


class FakeInputs:
    def __init__(self, stamp):
        self.stamp = stamp
        self.asked = []

    async def option_context(self, root):
        self.asked.append(("chain", root))
        if root != "NIFTY":
            return None
        strikes = [{"strikePrice": k, "CE": leg(100 * (i + 1), 10, 15.0), "PE": leg(100 * (5 - i), 40, 17.0)}
                   for i, k in enumerate((24900, 24950, 25000, 25050, 25100))]
        return {"analytics": {"spot_price": 25010.0, "atm_strike": 25000, "pcr": 1.0, "max_pain": 25000,
                              "timestamp": self.stamp, "source": "KITE_LIVE"},
                "chain": {"strikes": strikes, "timestamp": self.stamp, "source": "KITE_LIVE", "atm_strike": 25000},
                "index": {"symbol": "NIFTY", "previous_close": 25000.0}}

    async def indices(self):
        return {"indices": [{"symbol": "NIFTY", "last": 25010.0, "percent_change": 0.04, "timestamp": self.stamp}],
                "vix": {"current": 13.0, "percent_change": -4.0},
                "gift_nifty": {"status": "OK", "implied_gap_pct": 0.1, "target_session": "2026-11-16"}}

    async def quotes(self, names):
        return [{"symbol": n, "last_price": 101.0, "close": 100.0, "open": 100.0, "average_price": 100.5,
                 "high": 101.0, "low": 99.5} for n in names]

    async def atm_iv_history(self, root, before):
        return []

    async def news_items(self, window_hours, pages, limit):
        return [{"symbols": ["TCS"], "mentions": [], "marks": {"event_type": "RESULTS", "sentiment": "POSITIVE",
                                                                "category": "COMPANY"}},
                {"symbols": [], "mentions": [], "marks": {"event_type": "MONETARY_POLICY", "sentiment": "NEGATIVE",
                                                          "category": "MACRO"}}]

    async def extractions(self, symbol, since):
        return [{"kind": "ORDER", "state": "ACCEPTED", "title": "Order win", "url": "https://example.invalid/a", "label": "AI",
                 "record": {"kind": "ORDER", "order": {"order_value": 120.0, "customer": None}}}]

    def daily_closes(self, key):
        return []

    def daily_bars(self, key):
        return []

    @staticmethod
    def fno_names():
        return [f"S{i}" for i in range(20)] + ["TCS"]

    @staticmethod
    def nifty50():
        return [f"N{i}" for i in range(50)], "FRESH"


def client(tmp_path, stamp):
    svc = ms.MoodService(FakeInputs(stamp), store=rec.MoodStore(tmp_path / "mood.sqlite3"),
                         history=rec.MoodStore(tmp_path / "none" / "h.sqlite3", read_only=True))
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


def test_in_session_read_is_live_and_lists_its_parts(tmp_path):
    api, svc = client(tmp_path, MON_LIVE)
    with clk.use(clk.ManualClock(datetime(2026, 11, 16, 10, 20, tzinfo=IST))):
        body = api.get("/api/ideas/mood", params={"symbol": "NIFTY"}).json()
    assert body["market_closed"] is False and body["as_of_label"] == "Live, 10:19"
    keys = [p["key"] for p in body["parts"]]
    assert keys == ["positioning", "breadth", "volatility", "cues", "news"]
    breadth = body["parts"][1]
    assert breadth["facts"]["basis"].startswith("NIFTY 50 constituents")
    assert body["label"] in ("Strongly bullish", "Bullish", "Mixed", "Quiet", "Bearish", "Strongly bearish")
    assert body["chip"].startswith("Market mood: ") and body["confidence"].endswith("parts")
    assert body["record"]["label"]["text"].startswith("Not measured yet")
    assert svc.store.mark("2026-11-16", "NIFTY", "open")["call_wall"] == 25100   # the day's first walls kept


def test_an_index_without_a_chain_and_breadth_across_fno_is_said_so(tmp_path):
    api, _ = client(tmp_path, MON_LIVE)
    with clk.use(clk.ManualClock(datetime(2026, 11, 16, 10, 20, tzinfo=IST))):
        body = api.get("/api/ideas/mood", params={"symbol": "SENSEX50"}).json()
    pos = body["parts"][0]
    assert pos["status"] == "UNAVAILABLE" and pos["reading"] is None
    assert "all F&O stocks" in body["parts"][1]["facts"]["basis"]


def test_stock_mood_names_its_missing_chain_and_counts_main_subject_news(tmp_path):
    api, _ = client(tmp_path, MON_LIVE)
    with clk.use(clk.ManualClock(datetime(2026, 11, 16, 10, 20, tzinfo=IST))):
        items = api.get("/api/ideas/mood/stocks", params={"symbols": "TCS,NIFTY,bad sym"}).json()["items"]
    assert [i["symbol"] for i in items] == ["TCS"]    # indices and invalid names are not stock reads
    parts = {p["key"]: p for p in items[0]["parts"]}
    assert parts["positioning"]["reason"] == ms.STOCK_POSITIONING_GAP
    assert parts["news"]["facts"]["stories"] == 1 and parts["news"]["facts"]["class_effects"]["RESULTS"]["status"] == "NOT_ENOUGH_DATA"
    assert parts["breadth"]["reason"].startswith("market backdrop")


def test_insights_model_has_indices_news_flow_stocks_and_extracted_facts(tmp_path):
    api, _ = client(tmp_path, MON_LIVE)
    with clk.use(clk.ManualClock(datetime(2026, 11, 16, 10, 20, tzinfo=IST))):
        body = api.get("/api/ideas/mood/insights", params={"symbols": "TCS"}).json()
    assert len(body["indices"]) == len(ms.index_roots())
    assert body["news_flow"]["by_category"] == {"COMPANY": 1, "MACRO": 1}
    fact = body["extracted"][0]["items"][0]
    assert fact["facts"] == {"order_value": 120.0, "customer": "unknown"} and fact["url"].startswith("https://")
    assert fact["by"] == "AI"


def test_the_mood_module_never_writes_an_idea_or_alert():
    """Information only: nothing in ideas/mood imports the alert, approval, risk or sizing paths."""
    import pathlib
    import re
    root = pathlib.Path(ms.__file__).parent
    banned = re.compile(r"ideas\.(alerts|ideas\.risk_gate|ideas\.service|guardrails|risk_budget|inbox)")
    for f in root.glob("*.py"):
        assert not banned.search(f.read_text(encoding="utf-8")), f.name
