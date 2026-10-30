"""T-2450 Ask MarketMind: the facts card (GET /api/orchestrator/ask/evidence, no AI, read-only) and the ask relay
(POST /api/orchestrator/ask: the facts first, then AIAD's checked answer). Old code: both routes were 404.
SIMULATED data only; no model, no Kite, no orders."""
from __future__ import annotations

import asyncio

from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import ask_evidence_router as router_mod

DAY = "2026-10-30"
CTX = {"symbol": "SIMSTOCK", "available": True, "spot": 812.5, "previous_close": 801.3, "spot_change": 11.2,
       "spot_change_pct": 1.4, "source": "KITE_SIMULATED", "as_of": "2026-10-30T09:02:00+00:00", "live": True,
       "walls": {"support": {"strike": 800}, "resistance": {"strike": 840}}, "max_pain": {"strike": 820},
       "pcr": {"value": 0.92, "band": "NEUTRAL"}, "confluence": {"bias": "BULLISH", "score": 3}, "expiry": "2026-11-26"}
IDEA = {"idea_id": "i-1", "symbol": "SIMSTOCK", "family": "SIMFAM", "status": "IDEA", "side": "BUY", "entry": 815.0,
        "stop": 799.0, "targets": [830.0], "opened_session": DAY, "reasons": ["SIMULATED breakout"],
        "gate": {"checks": [{"name": "liquidity", "passed": True}]}, "events": [{"type": "WATCHLIST"}]}
FAMILY = {"families": {"SIMFAM": {"label": "SIMULATED family", "edge": {"verdict": "NOT_MEASURED", "n": 12,
                                                                     "verdict_reason": "too few"}}}}


class Ideas:
    def ideas(self, status=None, limit=200, session=None, events="full"):
        return [IDEA, {**IDEA, "symbol": "OTHER", "idea_id": "i-2"}]


class Ban:
    def load_for(self, day):
        return {"as_of_date": DAY, "names": ["BANNEDCO"], "count": 1}


async def ctx_fn(symbol):
    return CTX if symbol == "SIMSTOCK" else {"symbol": symbol, "available": False, "reason": "NOT_READ_YET"}


async def family_fn():
    return FAMILY


async def news_fn(symbol):
    return {"results": [{"title": "SIMULATED Ltd wins order", "publishedAt": "2026-10-30T04:00:00+00:00",
                         "sourceName": "SIMULATED wire"},
                        {"title": "SIMULATED Ltd results", "publishedAt": "2026-10-30T06:00:00+00:00",
                         "sourceName": "SIMULATED wire"}]}


def client(**kw) -> TestClient:
    app = FastAPI()
    args = {"context_fn": ctx_fn, "family_fn": family_fn, "news_fn": news_fn, "today_fn": lambda: DAY, **kw}
    app.include_router(router_mod.build_router(Ideas(), Ban(), **args))
    return TestClient(app)


def test_the_facts_card_carries_every_part_with_its_source_and_no_ai():
    body = client().get("/api/orchestrator/ask/evidence", params={"symbol": "simstock"}).json()
    items = body["items"]
    assert body["symbol"] == "SIMSTOCK" and body["ai"] is False and body["session"] == DAY
    assert items["price"] == {"available": True, "last": 812.5, "previous_close": 801.3, "change": 11.2,
                              "change_pct": 1.4, "source": "KITE_SIMULATED", "as_of": CTX["as_of"], "live": True,
                              "stale": False, "refreshing": False}
    assert (items["levels"]["support"], items["levels"]["resistance"], items["levels"]["max_pain"]) == (800, 840, 820)
    assert items["trend"]["bias"] == "BULLISH"
    idea = items["idea"]
    assert idea["idea_id"] == "i-1" and idea["entered"] is False and idea["view"] == "bullish view (stock)"
    assert idea["rule_checks"] == [{"name": "liquidity", "passed": True}] and "side" not in idea
    assert items["backtest"]["family"] == "SIMULATED family" and items["backtest"]["n"] == 12
    assert items["ban_list"] == {"available": True, "date": DAY, "count": 1, "source": "NSE F&O ban list",
                                 "in_ban": False}
    assert [s["title"] for s in items["news"]["stories"]] == ["SIMULATED Ltd results", "SIMULATED Ltd wins order"]


def test_missing_parts_say_not_available_and_why():
    async def no_news(symbol):
        return {"results": []}
    items = client(news_fn=no_news).get("/api/orchestrator/ask/evidence", params={"symbol": "NOIDEA"}).json()["items"]
    assert items["price"]["available"] is False and items["price"]["reason"].startswith("not available")
    assert items["idea"] == {"available": False, "reason": "no MarketMind idea for NOIDEA in the latest session"}
    assert items["backtest"]["available"] is False and "no live idea" in items["backtest"]["reason"]
    assert items["news"]["available"] is False


def test_a_slow_part_is_cut_at_its_deadline_and_the_card_still_answers():
    async def hang(symbol):
        await asyncio.sleep(5)
    body = client(news_fn=hang, part_timeout=0.2).get("/api/orchestrator/ask/evidence",
                                                     params={"symbol": "SIMSTOCK"}).json()
    assert body["items"]["news"] == {"available": False, "reason": "not available: the news library did not answer within 0.2 s"}
    assert body["items"]["price"]["available"] is True


def test_a_bad_symbol_is_refused():
    assert client().get("/api/orchestrator/ask/evidence", params={"symbol": "../etc"}).status_code == 422


def test_the_ask_relay_sends_the_facts_and_returns_the_checked_answer():
    sent = []

    async def ask_fn(request):
        sent.append(request)
        return {"available": True, "sentences": ["SIMSTOCK last traded at 812.5."], "conversation_id": "a" * 32,
                "provider": {"label": "Local AI (qwen3:8b) · explanation only · not advice"}}
    body = client(ask_fn=ask_fn).post("/api/orchestrator/ask", json={"question": "How is SIMSTOCK?",
                                                                      "symbol": "SIMSTOCK"}).json()
    assert body["facts"]["items"]["price"]["last"] == 812.5
    assert body["answer"]["sentences"] == ["SIMSTOCK last traded at 812.5."]
    assert sent[0]["facts"]["symbol"] == "SIMSTOCK" and sent[0]["question"] == "How is SIMSTOCK?"
    assert client(ask_fn=ask_fn).post("/api/orchestrator/ask", json={"question": "x"}).status_code == 422


def test_without_an_aiad_token_the_answer_says_so(monkeypatch):
    monkeypatch.setattr(router_mod, "_aiad", lambda: ("http://127.0.0.1:1", ""))
    out = asyncio.run(router_mod.aiad_ask({"question": "How?"}))
    assert out["available"] is False and "AIAD client token" in out["reason"]


NIFTY_CONTEXT = {"as_of": "2026-10-30T09:50:00+00:00", "summary": {"bias": "BULLISH", "text": "Trend up", "regime": "TREND_UP"}}


async def no_conf(symbol):
    return {"symbol": symbol, "available": True, "spot": 25000.0, "as_of": CTX["as_of"]}


async def nifty_fn():
    return NIFTY_CONTEXT


def test_nifty_trend_is_read_from_the_nifty_context_when_the_market_read_has_none():   # T-2475 item 2
    trend = client(context_fn=no_conf, nifty_fn=nifty_fn).get("/api/orchestrator/ask/evidence",
                                                            params={"symbol": "NIFTY"}).json()["items"]["trend"]
    assert trend["available"] is True and trend["bias"] == "BULLISH" and trend["regime"] == "TREND_UP"
    assert trend["as_of"] == NIFTY_CONTEXT["as_of"] and "NIFTY context" in trend["source"]
    market = client(context_fn=no_conf, nifty_fn=nifty_fn).get("/api/orchestrator/ask/evidence").json()["items"]["trend"]
    assert market["bias"] == "BULLISH"   # "the market" reads the NIFTY context too


def test_a_stock_without_a_trend_read_says_not_available_and_never_borrows_the_nifty_trend():
    trend = client(context_fn=no_conf, nifty_fn=nifty_fn).get("/api/orchestrator/ask/evidence",
                                                            params={"symbol": "SIMSTOCK"}).json()["items"]["trend"]
    assert trend == {"available": False, "reason": "not available: no market trend read for this symbol"}


def test_a_cold_news_library_finishes_behind_the_deadline_and_the_next_card_is_served_from_the_kept_answer():   # item 3
    import httpx
    calls = []

    async def slow_news(symbol):
        calls.append(symbol)
        await asyncio.sleep(0.3)
        return await news_fn(symbol)

    async def go():
        app = FastAPI()
        app.include_router(router_mod.build_router(Ideas(), Ban(), context_fn=ctx_fn, family_fn=family_fn,
                                                   news_fn=slow_news, today_fn=lambda: DAY, part_timeout=0.1))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as http:
            first = (await http.get("/api/orchestrator/ask/evidence", params={"symbol": "SIMSTOCK"})).json()
            await asyncio.sleep(0.5)
            second = (await http.get("/api/orchestrator/ask/evidence", params={"symbol": "SIMSTOCK"})).json()
        return first, second
    first, second = asyncio.run(go())
    assert first["items"]["news"]["available"] is False
    assert second["items"]["news"]["available"] is True and len(second["items"]["news"]["stories"]) == 2
    assert calls == ["SIMSTOCK"]   # one library read served both cards


def test_t2478_the_news_read_asks_the_library_for_news_only_and_shows_newest_first(monkeypatch):
    """Live 30 Oct: 'orchestrator decision' records showed as stories. The AIAD call now carries news_only (the
    library's one rule, applied in AIAD); the answer is shown newest first."""
    seen = {}

    class Resp:
        status_code = 200

        def json(self):
            return {"results": [{"title": "SIMULATED older", "publishedAt": "2026-10-29T06:00:00+00:00", "sourceName": "w"},
                                {"title": "SIMULATED newer", "publishedAt": "2026-10-30T06:00:00+00:00", "sourceName": "w"}]}

    class Http:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None, headers=None):
            seen.update(url=url, params=params)
            return Resp()

    import orchestrator.loopback_url as lb
    monkeypatch.setattr(lb, "service_client", lambda timeout: Http())
    monkeypatch.setattr(router_mod, "_aiad", lambda: ("http://aiad", "tok"))
    found = asyncio.run(router_mod.aiad_news("NIFTY", 2.0))
    assert seen["url"].endswith("/v1/knowledge/search") and seen["params"]["news_only"] == "true"
    assert [s["title"] for s in router_mod.news_part(found)["stories"]] == ["SIMULATED newer", "SIMULATED older"]
