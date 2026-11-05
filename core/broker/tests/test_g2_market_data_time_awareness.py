"""Time-awareness audit G2 (24 Oct 2026): the server's market-data reads take every time decision from shared.session
(through market_state_service). Fixed clocks on the checked-in 2026 calendar (holiday Tue 20 Oct 2026, Muhurat Sun
8 Nov 2026). Each test names the old behaviour it fails on."""
from __future__ import annotations

import asyncio
import json
import os
from datetime import date, datetime, timedelta, timezone

import pytest

from src.services import broker_positions as bp
from src.services import candle_sync, data_fetcher, market_data_service
from src.services import market_state_service as ms
from src.services import ticker_intelligence_service as tis
from src.services import chart_history_service as chs
from src.services.market_data import dashboard_market

IST = timezone(timedelta(hours=5, minutes=30))


def ist(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=IST)


def bar(day: str, close=100.0):
    return {"date": day, "open": close, "high": close + 1, "low": close - 1, "close": close, "volume": 1000}


@pytest.fixture(autouse=True)
def _checked_in_calendar(monkeypatch):
    monkeypatch.delenv("MARKET_CALENDAR_FILE", raising=False)


@pytest.fixture()
def clock(monkeypatch):
    state = {"now": ist(2026, 10, 24, 11)}
    monkeypatch.setattr(data_fetcher, "_now", lambda: state["now"])
    return state


# ----------------------------------------------------------------------------- daily candles (data_fetcher)

def test_final_day_follows_the_schedule_not_calendar_days():
    assert data_fetcher.final_day(ist(2026, 10, 24, 11)) == date(2026, 10, 23)      # Saturday: Friday's bar
    assert data_fetcher.final_day(ist(2026, 10, 26, 8)) == date(2026, 10, 23)       # Monday before the open
    assert data_fetcher.final_day(ist(2026, 10, 26, 11)) == date(2026, 10, 23)      # in session: today's bar forms
    assert data_fetcher.final_day(ist(2026, 10, 26, 15, 55)) == date(2026, 10, 23)  # closed, post-close not settled
    assert data_fetcher.final_day(ist(2026, 10, 26, 16, 10)) == date(2026, 10, 26)  # settled
    assert data_fetcher.final_day(ist(2026, 10, 20, 18)) == date(2026, 10, 19)      # holiday: Monday's bar
    assert data_fetcher.final_day(ist(2026, 10, 21, 10)) == date(2026, 10, 19)      # after the holiday, in session


def test_monday_and_post_holiday_reads_are_served_from_the_cache(clock):
    """Old: fresh = newest bar at most 2 calendar days old, so Monday (3 days after Friday) and the day after a
    holiday refetched Kite then Yahoo on every read."""
    friday = [bar("2026-10-22"), bar("2026-10-23")]
    clock["now"] = ist(2026, 10, 26, 11)
    assert data_fetcher._is_fresh(friday) is True
    clock["now"] = ist(2026, 10, 26, 16, 10)          # Monday's bar has settled: now it is missing
    assert data_fetcher._is_fresh(friday) is False
    clock["now"] = ist(2026, 10, 21, 11)
    assert data_fetcher._is_fresh([bar("2026-10-19")]) is True


def test_a_mid_session_read_never_saves_the_forming_day_bar(clock, monkeypatch, tmp_path):
    """Old: an 11:00 read saved Kite's forming bar of today and later counted it fresh, so the 11:00 price stood as
    the day's close in holding analysis, analyze_ticker, backtests and the scanner."""
    monkeypatch.setattr(data_fetcher, "_CANDLE_DIR", tmp_path)
    clock["now"] = ist(2026, 10, 26, 11)
    served = [bar("2026-10-22"), bar("2026-10-23"), bar("2026-10-26", 150.0)]
    monkeypatch.setattr(data_fetcher, "_source_chain", lambda: (lambda *_a, **_k: list(served),))
    out = data_fetcher.fetch_candles("TESTSYM")
    assert [c["date"] for c in out] == ["2026-10-22", "2026-10-23"]
    stored = json.loads((tmp_path / "candles_TESTSYM_day.json").read_text(encoding="utf-8"))
    assert [c["date"] for c in stored] == ["2026-10-22", "2026-10-23"]


def test_a_stored_bar_written_before_its_day_settled_is_fetched_again(clock, monkeypatch, tmp_path):
    """A file written at 11:00 on 26 Oct by the old code holds that day's forming bar: it is dropped on load (and so
    fetched again once final), never served as the close."""
    monkeypatch.setattr(data_fetcher, "_CANDLE_DIR", tmp_path)
    path = tmp_path / "candles_OLDSYM_day.json"
    path.write_text(json.dumps([bar("2026-10-23"), bar("2026-10-26", 150.0)]), encoding="utf-8")
    written = ist(2026, 10, 26, 11).timestamp()
    os.utime(path, (written, written))
    assert [c["date"] for c in data_fetcher._load_cached("OLDSYM")] == ["2026-10-23"]
    settled = ist(2026, 10, 26, 16, 30).timestamp()
    os.utime(path, (settled, settled))
    assert [c["date"] for c in data_fetcher._load_cached("OLDSYM")] == ["2026-10-23", "2026-10-26"]


def test_market_day_is_the_ist_day_not_the_container_utc_day(clock):
    """F4: containers run on UTC; at 01:30 IST on Saturday date.today() is still Friday."""
    clock["now"] = datetime(2026, 10, 23, 20, 0, tzinfo=timezone.utc)   # Sat 24 Oct 01:30 IST
    assert data_fetcher._today() == date(2026, 10, 24)


def test_integrity_counts_sessions_from_the_schedule(clock):
    """Old: weekdays minus an estimate of 15 holidays a year, and 'stale' by calendar days (a Friday file read on a
    Monday morning was 3 days stale)."""
    assert data_fetcher._count_expected_bars(date(2026, 10, 19), date(2026, 10, 23)) == 4   # 20 Oct holiday
    clock["now"] = ist(2026, 10, 26, 9, 30)
    week = [bar(d) for d in ("2026-10-12", "2026-10-13", "2026-10-14", "2026-10-15", "2026-10-16",
                             "2026-10-19", "2026-10-21", "2026-10-22", "2026-10-23")]
    report = data_fetcher.check_candle_integrity(week)
    assert report["sessionsBehind"] == 0 and report["gapDays"] == 0 and report["findings"] == ["OK"]
    clock["now"] = ist(2026, 10, 27, 17)
    assert data_fetcher.check_candle_integrity(week)["sessionsBehind"] == 2
    # T-2496 verified NSE holiday lists for 2017-2025: a 2025 gap is counted in sessions (3-19 Jun 2025, no holiday)
    gappy = [bar("2025-06-02"), bar("2025-06-20")]
    assert data_fetcher.check_candle_integrity(gappy)["findings"][0] == "~13 trading day(s) missing within the series"
    unverified = [bar("2016-06-01"), bar("2016-06-20")]       # no verified list before 2017: said, never guessed
    assert "no verified NSE holiday list for 2016" in data_fetcher.check_candle_integrity(unverified)["findings"][0]


def test_candle_sync_skips_while_up_to_date_and_never_writes_todays_forming_bar(clock, monkeypatch, tmp_path):
    """Old: 'up to date' only when the last bar was today, so every sync in session asked Kite and wrote the forming
    bar of today (to_date = today)."""
    monkeypatch.setattr(data_fetcher, "_CANDLE_DIR", tmp_path)
    asked = []
    monkeypatch.setattr(candle_sync, "_fetch_via_kite_api",
                        lambda token, frm, to: asked.append((frm, to)) or [bar("2026-10-23"), bar("2026-10-26", 150.0)])
    (tmp_path / "candles_SYNC_day.json").write_text(json.dumps([bar("2026-10-22")]), encoding="utf-8")
    clock["now"] = ist(2026, 10, 26, 11)
    result = candle_sync.sync_symbol("SYNC", instrument_token=1)
    assert result["status"] == "ok" and result["added"] == 1
    stored = [c["date"] for c in json.loads((tmp_path / "candles_SYNC_day.json").read_text(encoding="utf-8"))]
    assert stored == ["2026-10-22", "2026-10-23"]
    asked.clear()
    assert candle_sync.sync_symbol("SYNC", instrument_token=1)["reason"] == "already_up_to_date"
    assert asked == []


# ----------------------------------------------------------------------------- dashboard quotes

def test_dashboard_quotes_are_the_close_at_night_and_live_only_in_session():
    """Old: VALID only while at most 60 s old, so the heatmap read STALE all night and weekend."""
    friday_close = {"last_price": 101.0, "ohlc": {"close": 100.0}, "timestamp": "2026-10-23T15:29:59+05:30"}
    night = ist(2026, 10, 24, 21).astimezone(timezone.utc)
    row = dashboard_market._quote_row("NSE:A", friday_close, night, dashboard_market._closed_session(night))
    assert row["status"] == "VALID" and row["price_label"] == "close 23 Oct"
    thursday = {**friday_close, "timestamp": "2026-10-22T15:29:59+05:30"}
    assert dashboard_market._quote_row("NSE:A", thursday, night, dashboard_market._closed_session(night))["status"] == "STALE"
    session = ist(2026, 10, 26, 11).astimezone(timezone.utc)
    old = {**friday_close, "timestamp": (session - timedelta(seconds=120)).isoformat()}
    assert dashboard_market._closed_session(session) is None
    assert dashboard_market._quote_row("NSE:A", old, session, None)["status"] == "STALE"


def test_t1945_heatmap_moves_reset_at_todays_open():
    """Old: from Monday's open a quote still stamped Friday kept Friday's move (change_pct vs Kite's ohlc.close), so the
    heatmap showed the previous session's moves into the new day. Fixed clock across Mon 26 Oct 2026 09:15 IST."""
    friday = {"last_price": 101.0, "ohlc": {"close": 100.0, "open": 99.0}, "timestamp": "2026-10-23T15:29:59+05:30"}

    def row(at, raw=friday):
        now = at.astimezone(timezone.utc)
        return dashboard_market._quote_row("NSE:A", raw, now, dashboard_market._closed_session(now), dashboard_market._moves_day(now))

    early = row(ist(2026, 10, 26, 8, 40))                  # before the pre-open: Friday's close, labelled
    assert early["status"] == "VALID" and early["price_label"] == "close 23 Oct" and early["change_pct"] == 1.0
    assert dashboard_market._moves_day(ist(2026, 10, 26, 9, 5)) is None   # pre-open: the page's last-close view holds
    after = row(ist(2026, 10, 26, 9, 20))                  # from the open: Friday's move is not today's
    assert after["status"] == "STALE" and after["change_pct"] is None and after["open"] is None
    assert after["price_label"] == dashboard_market.PREVIOUS_SESSION_LABEL and after["last_price"] == 101.0
    today = {**friday, "timestamp": "2026-10-26T09:19:50+05:30"}
    live = row(ist(2026, 10, 26, 9, 20), today)
    assert live["status"] == "VALID" and live["change_pct"] == 1.0 and live["price_label"] is None
    assert dashboard_market._moves_day(ist(2026, 10, 25, 11)) is None     # Sunday: no session, the close holds
    # a batch served from the held rows re-ages the same way: no Friday move after the open
    dashboard_market._HELD.clear()
    dashboard_market._HELD["NSE:A"] = (__import__("time").monotonic(), {**early, "timestamp": "2026-10-23T09:59:59+00:00"})
    held = dashboard_market._held_rows(["NSE:A"], ist(2026, 10, 26, 9, 20).astimezone(timezone.utc))[0]
    dashboard_market._HELD.clear()
    assert held["status"] == "STALE" and held["change_pct"] is None and held["price_label"] == dashboard_market.PREVIOUS_SESSION_LABEL


# ----------------------------------------------------------------------------- live price stream

def test_price_stream_off_market_sends_one_snapshot_and_takes_no_lease(monkeypatch):
    """Old: the stream always leased the Signal Engine's ticker (websocket at night) and sent ohlcFresh True."""
    from fastapi.testclient import TestClient
    from src.app_factory import create_app
    from src.controllers import prices_controller

    events = []
    quiet = iter([ist(2026, 10, 23, 15, 40), ist(2026, 10, 23, 15, 40), None])
    monkeypatch.setattr(prices_controller, "_quiet_since", lambda: next(quiet))
    monkeypatch.setattr(prices_controller, "CLOSED_HOLD_S", 0)
    monkeypatch.setattr(bp, "_fetch_catalogue", lambda exchange, client=None: [
        {"tradingsymbol": "RELIANCE", "instrument_token": 738561}])
    monkeypatch.setattr(dashboard_market, "quotes", lambda symbols, client=None: events.append(("snapshot", symbols)) or {
        "quotes": [{"instrument": "NSE:RELIANCE", "last_price": 1400.0, "status": "VALID", "price_label": "close 23 Oct",
                    "timestamp": "2026-10-23T09:59:59+00:00", "open": 1390.0}]})

    class StreamResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def aiter_lines(self):
            yield "data: " + json.dumps({"ws": {"connected": True}, "ticks": {"738561": {"ltp": 1401.0}}})

    class FakeAsyncClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        def stream(self, method, url, *, params, headers=None):
            assert method == "POST" and headers   # T-2528: the collector's subscribing route is a POST with the token
            events.append(("lease", params["tokens"]))
            return StreamResponse()

    monkeypatch.setattr(prices_controller.httpx, "AsyncClient", FakeAsyncClient)
    bp._instrument_cache.clear(); bp._instrument_failures.clear()
    response = TestClient(create_app()).get("/zerodha/prices/stream?symbols=NSE:RELIANCE")
    packets = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert packets[0]["source"] == "KITE_SNAPSHOT" and packets[0]["market"] == "CLOSED"
    assert packets[0]["prices"][0]["ltp"] == 1400.0 and packets[0]["prices"][0]["ohlcFresh"] is False
    assert ": market closed" in response.text
    assert events == [("snapshot", ["NSE:RELIANCE"]), ("lease", "738561")]   # the lease only once prices can move
    assert packets[1]["source"] == "KITE_WEBSOCKET"


# ----------------------------------------------------------------------------- instrument list

def test_instrument_list_is_kept_per_session_day(monkeypatch):
    """Old: keyed by calendar IST day, so Saturday, Sunday and a holiday each read the list again."""
    calls, day = [], {"v": "2026-10-23"}
    monkeypatch.setattr(bp, "_fetch_catalogue", lambda exchange, client=None: calls.append(day["v"]) or [
        {"tradingsymbol": "RELIANCE", "instrument_token": 738561}])
    monkeypatch.setattr(bp, "_ist_day", lambda: day["v"])
    bp._instrument_cache.clear(); bp._instrument_failures.clear()
    for d in ("2026-10-23", "2026-10-24", "2026-10-25"):
        day["v"] = d
        assert bp.instrument_catalogue("NSE")["ist_day"] == "2026-10-23"
    day["v"] = "2026-10-26"
    assert bp.instrument_catalogue("NSE")["ist_day"] == "2026-10-26"
    day["v"] = "2026-10-20"                               # a holiday reuses the Monday before it
    assert bp._list_day() == "2026-10-19"
    assert calls == ["2026-10-23", "2026-10-26"]


# ----------------------------------------------------------------------------- session page, demo rule

def test_recorder_check_reads_the_days_schedule():
    """Old: a fixed 15:35 stop and '08:50' text on every calendar day: on Muhurat (Sun 8 Nov, F&O 14:20-15:40) a dead
    recorder read 'stopped as scheduled' at 15:37, and a holiday morning read UNKNOWN."""
    from src.controllers.session_controller import _recorder_check
    assert _recorder_check(ist(2026, 11, 8, 15, 37), 200, "HEARTBEAT")["status"] == "FAIL"
    assert "13:55" in _recorder_check(ist(2026, 11, 8, 12, 0), None)["detail"]
    holiday = _recorder_check(ist(2026, 10, 20, 11), None)
    assert holiday["status"] == "PASS" and "No session today" in holiday["detail"]
    assert _recorder_check(ist(2026, 10, 26, 15, 41), 400, "HEARTBEAT")["status"] == "PASS"


def test_demo_values_follow_the_days_pre_open():
    """Old: pre-open was '09:00 or later' on every day, so the Muhurat morning (pre-open 14:05) refused demo values."""
    assert ms.demo_data_allowed(ist(2026, 11, 8, 13, 0))[0] is True
    assert ms.demo_data_allowed(ist(2026, 11, 8, 14, 10))[0] is False
    assert ms.demo_data_allowed(ist(2026, 10, 26, 9, 5))[0] is False


# ----------------------------------------------------------------------------- chart levels and 1D window

def test_opening_range_uses_the_days_own_open():
    """Old: (9*60+15) minutes after midnight on every day: Muhurat (open 14:20) never had an opening range."""
    start = int(ist(2026, 11, 8, 14, 20).timestamp())
    candles = [{"time": start + i * 300, "open": 10, "high": 10 + i, "low": 9 - i, "close": 10, "volume": 1}
               for i in range(6)]
    levels = chs.compute_levels(candles, [], "5minute")
    assert levels["or_high"] == 12 and levels["or_low"] == 7


def test_one_day_window_starts_at_the_previous_session(monkeypatch):
    """Old: 1D asked the last 4 calendar days: after a long closure (weekend + holidays) the last session fell out."""
    asked = {}

    async def fake_get_candles(symbol, interval, from_dt, to_dt, **_kw):
        asked.setdefault("from", from_dt)
        return {"candles": [], "is_index": False}

    monkeypatch.setattr(chs, "get_candles", fake_get_candles)
    asyncio.run(chs.chart_history("X", "5minute", "1D", now=ist(2026, 10, 21, 8).astimezone(timezone.utc)))
    assert asked["from"] == ist(2026, 10, 19, 0).astimezone(timezone.utc)


# ----------------------------------------------------------------------------- scanner and analysis caches

def test_scanner_scans_once_on_final_bars_per_quiet_spell():
    """Old: the post-close scan ran at the first minute after the F&O close (day bar not final), and a weekend restart
    always ran a full startup scan."""
    run, mark = tis._scanner_should_run(ist(2026, 10, 26, 15, 45), False, None, None)
    assert run is False                                                      # closed, day bar still settling
    run, mark = tis._scanner_should_run(ist(2026, 10, 26, 16, 10), False, None, None)
    assert run is True
    assert tis._scanner_should_run(ist(2026, 10, 26, 20), False, mark, None)[0] is False
    friday_scan = ist(2026, 10, 23, 16, 30)
    assert tis._scanner_should_run(ist(2026, 10, 24, 11), True, None, friday_scan)[0] is False   # Saturday restart
    assert tis._scanner_should_run(ist(2026, 10, 24, 11), True, None, ist(2026, 10, 23, 15, 50))[0] is True
    assert tis._scanner_should_run(ist(2026, 10, 26, 10), False, mark, friday_scan)[0] is True    # session


def test_analysis_cache_holds_off_market_once_computed_on_final_bars(monkeypatch):
    """Old: 300 s whatever the phase, so a weekend view recomputed every 5 minutes for data that cannot change."""
    final = ist(2026, 10, 23, 16, 5)
    monkeypatch.setattr(ms, "settled_since", lambda now=None, *, day_bars=False: final)
    from src.core.bounded_cache import BoundedCache
    cache = BoundedCache(10, market_data_service._CACHE_MAX_AGE_S, clock=lambda: ist(2026, 10, 24, 11).timestamp())
    monkeypatch.setattr(market_data_service, "_CACHE", cache)   # T-2996: bounded cache, clock on the Saturday read
    cache.put("X", {"ok": 1}, at=ist(2026, 10, 23, 17).timestamp())
    assert market_data_service._cache_get("X") == {"ok": 1}
    cache.put("Y", {"ok": 2}, at=ist(2026, 10, 23, 15, 50).timestamp())
    assert market_data_service._cache_get("Y") is None
    monkeypatch.setattr(ms, "settled_since", lambda now=None, *, day_bars=False: None)
    assert market_data_service._cache_get("X") is None
