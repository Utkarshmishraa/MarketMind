"""T-3197 (owner 7 Nov 2026): a research card shows how far the share has moved since the list, with or against its call,
and where its level stands. Old code: the list only said what could happen, never what did.

SIMULATED candles and quotes, fixed clocks, the real session schedule: the list for Thu 5 Nov 2026 made from Wed 4 Nov."""
from __future__ import annotations

import sqlite3
from contextlib import nullcontext
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import shared.session
from ideas import premarket_plan_router as prr, tomorrow_watchlist_read as twr, tomorrow_watchlist_result as res
from shared.contracts.bar import Bar

IST = shared.session.IST
WED, THU = "2026-11-04", "2026-11-05"


def _at(iso: str, h: int = 0, m: int = 0) -> datetime:
    d = date.fromisoformat(iso)
    return datetime(d.year, d.month, d.day, h, m, tzinfo=IST)


def _bar(iso: str, o: float, h: float, l: float, c: float) -> Bar:
    d = date.fromisoformat(iso)
    return Bar(datetime(d.year, d.month, d.day, tzinfo=IST), o, h, l, c, 1e6)


def _type(family="INTRADAY_BREAKDOWN", level=98.0) -> dict:
    return {"family": family, "side": "BUY", "kind": "OPTION", "level": level}


def _pick(symbol="PIIND", types=None, **more) -> dict:
    return {"symbol": symbol, "daily_key": symbol, "segment": "STOCK", "close": 100.0, "day_high": 101.0, "day_low": 97.5,
            "types": [_type()] if types is None else types, **more}


def _inputs(*picks, bars=None) -> dict:
    return {"row": {"body": {"target_session": THU, "built_from": WED, "picks": list(picks)}, "fired": None},
            "bars": {"PIIND": [_bar(WED, 99.0, 101.0, 97.5, 100.0)]} if bars is None else bars}


def _quote(last, high=None, low=None, name="NSE:PIIND", status="VALID", at="2026-11-05T10:20:00+05:30", **more) -> dict:
    return {"instrument": name, "last_price": last, "high": high, "low": low, "status": status, "timestamp": at, **more}


IN_SESSION = _at(THU, 10, 21)


def _one(inputs, quotes, now=IN_SESSION, crossings=None, symbol="PIIND") -> dict:
    return twr.live_view(inputs, quotes, crossings or {}, now)["picks"][symbol]


def test_a_fall_on_a_bearish_pick_is_with_the_call_with_the_price_time_shown():
    live = _one(_inputs(_pick()), [_quote(98.8, 100.5, 98.5)])
    assert live["state"] == twr.LIVE and live["call"] == "PE, bearish"
    assert live["pct"] == -1.2 and live["since"] == "since Wed close" and live["word"] == res.WITH_CALL
    assert live["price"] == 98.8 and live["at"] == "at 10:20"


def test_a_rise_on_a_bearish_pick_is_against_the_call():
    assert _one(_inputs(_pick()), [_quote(101.5, 101.8, 99.0)])["word"] == res.AGAINST_CALL


def test_a_stretched_pick_is_treated_like_any_other():
    assert _one(_inputs(_pick(stretched=True)), [_quote(98.8, 100.5, 98.5)])["word"] == res.WITH_CALL


def test_the_reference_is_the_corrected_close_not_the_evening_read_the_list_saw():
    """CUMMINSIND's shape: the list saw 104 and Kite corrected that close to 100; the move is from 100."""
    assert _one(_inputs(_pick(close=104.0)), [_quote(99.0, 100.5, 98.8)])["pct"] == -1.0


def test_a_pick_with_no_side_or_both_sides_says_no_call():
    assert _one(_inputs(_pick(types=[])), [_quote(99.0)])["word"] == res.NO_CALL
    mixed = _pick(types=[_type("INTRADAY_BREAKOUT", 102.0), _type()], direction_note="Mixed day")
    live = _one(_inputs(mixed), [_quote(99.0, 100.0, 98.5)])
    assert live["word"] == res.NO_CALL and live["pct"] == -1.0 and len(live["triggers"]) == 2


def test_level_not_reached_then_crossed_at_the_recorded_minute():
    assert _one(_inputs(_pick()), [_quote(99.0, 100.5, 98.2)])["triggers"] == [{"level": 98.0, "state": "not reached yet", "side": "PE"}]
    assert _one(_inputs(_pick()), [_quote(97.9, 100.5, 97.8)], crossings={("PIIND", 98.0): "10:12"})["triggers"][0]["state"] == "crossed at 10:12"
    assert _one(_inputs(_pick()), [_quote(97.9, 100.5, 97.8)])["triggers"][0]["state"] == "crossed, the time was not recorded"


def test_the_first_minute_that_reached_the_level_is_named():
    bars = [SimpleNamespace(open_time=_at(THU, 10, m).astimezone(timezone.utc), high=99.5, low=low) for m, low in ((11, 98.5), (12, 97.9), (13, 97.0))]
    assert twr.first_crossing(bars, 98.0, "down") == "10:12"
    assert twr.first_crossing(bars, 90.0, "down") is None


def test_a_share_with_no_quote_or_only_a_delayed_one_says_so_and_shows_no_number():
    none = _one(_inputs(_pick()), [{"instrument": "NSE:PIIND", "status": "MISSING"}])
    assert none["pct"] is None and none["price"] is None and "No quote" in none["note"] and none["word"] == ""
    late = _one(_inputs(_pick()), [_quote(98.0, 99.0, 97.0, status="STALE", at="2026-11-05T10:02:00+05:30")])
    assert late["pct"] is None and late["price"] is None and late["note"] == "Only a delayed quote (at 10:02), so no figure here."
    assert _one(_inputs(_pick()), None)["pct"] is None


def test_a_quiet_stream_price_keeps_its_last_trade_label():
    assert _one(_inputs(_pick()), [_quote(99.0, 100.0, 98.5, price_label="last trade 10:05")])["at"] == "last trade 10:05"


def test_an_index_card_reads_the_index():
    assert twr.quote_name(_pick("NIFTY", segment="INDEX")) == "NSE:NIFTY 50"
    assert twr.quote_name(_pick("GVT&D")) == "NSE:GVT&D"


def test_before_the_open_no_quote_is_asked_and_the_card_says_it_waits():
    now = _at(THU, 8, 0)
    assert twr.quotes_wanted(_inputs(_pick()), now) == []
    live = _one(_inputs(_pick()), None, now)
    assert live["state"] == twr.WAITING and live["pct"] is None and live["word"] == ""
    assert live["note"] == "Waits for Thu 5 Nov to open" and live["price"] == 100.0 and live["at"] == "Wed 4 Nov close"
    assert live["triggers"] == [{"level": 98.0, "state": "not reached yet", "side": "PE"}]


def test_off_market_it_shows_the_session_close_from_the_stored_candle_with_no_quote_read():
    inputs = _inputs(_pick(), bars={"PIIND": [_bar(WED, 99.0, 101.0, 97.5, 100.0), _bar(THU, 99.0, 100.0, 97.0, 98.0)]})
    now = _at("2026-11-07", 11, 0)   # Saturday
    assert twr.quotes_wanted(inputs, now) == []
    live = _one(inputs, None, now)
    assert live["state"] == twr.CLOSED and live["pct"] == -2.0 and live["word"] == res.WITH_CALL
    assert live["at"] == "Thu 5 Nov close" and live["price"] == 98.0
    assert live["triggers"][0]["state"] == "crossed, the time was not recorded"


def test_a_later_sessions_price_is_never_called_the_lists_result():
    now = _at("2026-11-07", 11, 0)
    assert twr.quotes_wanted(_inputs(_pick()), now) == []
    assert "not recorded yet" in _one(_inputs(_pick()), None, now)["note"]


def test_the_evening_of_the_session_uses_the_quote_until_the_candle_is_stored():
    now = _at(THU, 17, 0)
    assert twr.quotes_wanted(_inputs(_pick()), now) == ["NSE:PIIND"]
    live = _one(_inputs(_pick()), [_quote(98.0, 99.0, 97.0, status="STALE", at="2026-11-05T15:29:59+05:30")], now)
    assert live["pct"] == -2.0 and live["at"] == "Thu 5 Nov close"


def test_a_day_the_calendar_cannot_confirm_fails_closed(monkeypatch):
    monkeypatch.setattr(twr.shared.session, "session_of", lambda *_a, **_k: None)
    live = _one(_inputs(_pick()), [_quote(98.8, 100.5, 98.5)])
    assert live["state"] == twr.UNVERIFIED and live["pct"] is None and "cannot confirm" in live["note"]
    assert twr.quotes_wanted(_inputs(_pick()), IN_SESSION) == []


def test_a_split_after_the_list_is_said_on_the_level():
    bars = {"PIIND": [_bar(WED, 49.5, 50.5, 48.75, 50.0)]}
    live = _one(_inputs(_pick(), bars=bars), [_quote(49.0, 50.0, 48.0)])
    assert live["pct"] == -2.0 and "cannot be compared" in live["triggers"][0]["state"]


def test_the_plan_gives_the_waiting_answer_and_leaves_the_session_to_the_live_read():
    row = _inputs(_pick())["row"]
    before = twr.view(row, None, None, _at(THU, 8, 0), recent=[], bars=_inputs(_pick())["bars"])
    assert before["picks"][0]["live"]["note"] == "Waits for Thu 5 Nov to open"
    during = twr.view(row, None, None, IN_SESSION, recent=[], bars=_inputs(_pick())["bars"])
    assert during["picks"][0]["live"]["note"] == "Reading the live price"


@pytest.fixture
def client(monkeypatch):
    calls = SimpleNamespace(batches=[])

    async def quotes(names):
        calls.batches.append(list(names))
        return [_quote(98.8, 100.5, 98.5)]

    store = SimpleNamespace(database_path="x", daily_bars_since=None)
    app = FastAPI()
    app.include_router(prr.build_router(SimpleNamespace(), store, None, None, SimpleNamespace(fetch_zerodha_quotes=quotes),
                                        SimpleNamespace(insight_data_url=""), market_context=object()))
    monkeypatch.setattr(prr.clk, "now", lambda tz=None: IN_SESSION)
    monkeypatch.setattr(twr, "live_inputs", lambda *_a: _inputs(_pick()))
    calls.client = TestClient(app)
    return calls


def test_every_read_within_the_shared_period_is_one_batch_for_all_the_cards(client, monkeypatch):
    first = client.client.get("/api/ideas/premarket-plan/watchlist-live").json()
    client.client.get("/api/ideas/premarket-plan/watchlist-live")
    assert client.batches == [["NSE:PIIND"]]
    assert first["picks"]["PIIND"]["pct"] == -1.2 and first["label"] == "RESEARCH"
    # T-4038: past the stale limit the read waits for a new batch (younger answers are served at once, see the next test)
    moved = prr.clk.monotonic() + prr.WATCHLIST_LIVE_STALE_S + timedelta(seconds=1).total_seconds()
    monkeypatch.setattr(prr.clk, "monotonic", lambda: moved)
    client.client.get("/api/ideas/premarket-plan/watchlist-live")
    assert len(client.batches) == 2


def test_t4038_an_answer_past_the_shared_period_is_served_at_once_while_one_read_replaces_it(monkeypatch):
    """Old code: every read after the 5 s period waited for the quote batch (live 1.0 s under a lock, 32-47 browser reads per
    15 min). Now an answer up to WATCHLIST_LIVE_STALE_S old is served at once and ONE background read replaces it."""
    import asyncio

    import httpx
    gate = asyncio.Event()
    batches: list = []

    async def slow_quotes(names):
        batches.append(list(names))
        if len(batches) > 1:
            await gate.wait()           # the background read waits here
        return [_quote(98.8 + len(batches) / 10, 100.5, 98.5)]
    app = FastAPI()
    app.include_router(prr.build_router(SimpleNamespace(), SimpleNamespace(database_path="x", daily_bars_since=None), None, None,
                                        SimpleNamespace(fetch_zerodha_quotes=slow_quotes), SimpleNamespace(insight_data_url=""),
                                        market_context=object()))
    clock = {"t": 1000.0}
    monkeypatch.setattr(prr.clk, "now", lambda tz=None: IN_SESSION)
    monkeypatch.setattr(prr.clk, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(twr, "live_inputs", lambda *_a: _inputs(_pick()))

    async def until(done, seconds: float = 10.0) -> None:
        """The background read takes its inputs on a worker thread, so a loop turn is not enough: wait (bounded) for it."""
        async def poll():
            while not done():
                await asyncio.sleep(0.01)
        await asyncio.wait_for(poll(), seconds)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://x") as c:
            first = (await c.get("/api/ideas/premarket-plan/watchlist-live")).json()
            clock["t"] += prr.WATCHLIST_LIVE_CACHE_S + 1               # past the shared period, inside the stale limit
            second = await asyncio.wait_for(c.get("/api/ideas/premarket-plan/watchlist-live"), 1)   # old code: waits for the gate
            await until(lambda: len(batches) == 2)                      # ONE read started behind the served answer
            assert second.json() == first
            again = await asyncio.wait_for(c.get("/api/ideas/premarket-plan/watchlist-live"), 1)
            assert again.json() == first and len(batches) == 2          # a second read starts no second background read
            gate.set()

            async def renewed_body():
                while True:     # the read that was started behind the served answer lands: the next read has its answer
                    body = (await c.get("/api/ideas/premarket-plan/watchlist-live")).json()
                    if body["picks"]["PIIND"]["price"] != first["picks"]["PIIND"]["price"]:
                        return body
                    await asyncio.sleep(0.01)
            return first, await asyncio.wait_for(renewed_body(), 10)
    first, renewed = asyncio.run(run())
    assert renewed["picks"]["PIIND"]["price"] != first["picks"]["PIIND"]["price"]   # the next read has the new answer
    assert len(batches) == 2


def test_a_failed_quote_batch_is_said_on_the_card_never_an_error(monkeypatch):
    async def broken(_names):
        raise RuntimeError("market data down")

    app = FastAPI()
    app.include_router(prr.build_router(SimpleNamespace(), SimpleNamespace(database_path="x", daily_bars_since=None), None, None,
                                        SimpleNamespace(fetch_zerodha_quotes=broken), SimpleNamespace(insight_data_url=""), market_context=object()))
    monkeypatch.setattr(prr.clk, "now", lambda tz=None: IN_SESSION)
    monkeypatch.setattr(twr, "live_inputs", lambda *_a: _inputs(_pick()))
    reply = TestClient(app).get("/api/ideas/premarket-plan/watchlist-live")
    assert reply.status_code == 200 and "No quote" in reply.json()["picks"]["PIIND"]["note"]

def test_home_pick_status_uses_the_latest_lane_decision_in_plain_words():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE option_lane_log (id INTEGER PRIMARY KEY, mode TEXT, session TEXT, source TEXT, symbol TEXT, side TEXT, state TEXT, failed_check TEXT, words TEXT, event_id TEXT)")
    conn.executemany("INSERT INTO option_lane_log(mode,session,source,symbol,side,state,failed_check,words,event_id) VALUES(?,?,?,?,?,?,?,?,?)", [
        ("LIVE", THU, "watchlist", "INFY", "CE", "ALERTED", None, "Breakout confirmed", "event-1"),
        ("LIVE", THU, "watchlist", "TCS", "PE", "REFUSED", "paper", "Paper: this rule is being measured before it alerts", None),
        ("LIVE", THU, "watchlist", "SBIN", "CE", "REFUSED", "spread", "The option spread was too wide", None),
        ("LIVE", "2026-11-04", "watchlist", "OLD", "CE", "ALERTED", None, "Old session", "event-old"),
    ])
    store = SimpleNamespace(mode="LIVE", connect=lambda: nullcontext(conn))
    try:
        got = prr._watchlist_statuses(store, THU, [{"symbol": s} for s in ("INFY", "TCS", "SBIN", "OLD")])
    finally:
        conn.close()
    assert got[("INFY", "CE")] == {"word": "Triggered", "reason": "Notice recorded"}
    assert got[("TCS", "PE")]["word"] == "On paper"
    assert got[("SBIN", "CE")] == {"word": "Refused", "reason": "The option spread was too wide"}
    assert ("OLD", "CE") not in got


def test_unrecorded_crossing_is_not_claimed_as_a_sent_notice():
    got = prr._fallback_watchlist_status({"state": twr.LIVE, "triggers": [{"state": "crossed, the time was not recorded"}]})
    assert got == {"word": "Triggered", "reason": "Level reached; notice status not recorded"}
    closed = prr._fallback_watchlist_status({"state": twr.CLOSED, "triggers": [{"state": "not reached yet"}]})
    assert closed == {"word": "Not triggered", "reason": "The level was not reached in that session"}
