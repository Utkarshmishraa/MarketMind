"""G1 (time-awareness audit, 24 Oct 2026): the server's Kite account loops read shared.session and remember failures.

Every case runs on a fixed clock over the real session schedule + 2026 calendar (Fri 23 Oct 2026 = OPEN, F&O close
15:40; Sat 24 Oct = WEEKEND; Mon 26 Oct = OPEN; Mon 4 Jan 2027 = UNKNOWN) and counts Kite calls per simulated hour.
Fake credentials only; no network (every Kite call is a counted stub or an httpx.MockTransport)."""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest

from src.services import holdings_sync_service as hs
from src.services import kite_auth_service as auth
from src.services import live_prices_service as lp
from src.services import market_state_service as ms
from src.services import trade_journal as journal

IST = ms._schedule_module().IST


def at(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=IST)


class Clock:
    """One fixed, manually advanced clock for wall time and monotonic time."""

    def __init__(self, start: datetime):
        self.now = start
        self.mono = 1_000.0

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)
        self.mono += seconds

    def monotonic(self) -> float:
        return self.mono


@pytest.fixture
def creds(monkeypatch, tmp_path):
    saved = tmp_path / ".env.local"
    saved.write_text("ZERODHA_API_KEY=fakekey1\nZERODHA_ACCESS_TOKEN=faketoken1\n")
    monkeypatch.setattr(auth, "_ENV_LOCAL", saved)
    monkeypatch.setattr(auth, "_TOKEN_VALIDITY_CACHE", {"valid": None, "at": 0, "fingerprint": ""})
    monkeypatch.setattr(auth, "_VERIFY_STATE", {"unreachable": False})
    monkeypatch.setattr(auth, "_VERIFY_FAILURES", auth.FailureMemory())
    for name in ("ZERODHA_API_KEY", "ZERODHA_ACCESS_TOKEN", "KITE_API_KEY", "KITE_ACCESS_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    return saved


# ── #3 broker fill capture ────────────────────────────────────────────────────────────────────────────────────────

def _simulate_capture_loop(monkeypatch, start, hours, status="AVAILABLE"):
    """Run the fill-capture loop on a fixed clock; returns the capture() call times."""
    clock = Clock(start)
    calls = []
    monkeypatch.setattr(journal, "_now", lambda: clock.now)
    monkeypatch.setattr(journal, "capture", lambda: calls.append(clock.now) or {"status": status})
    end, final_done = start + timedelta(hours=hours), None
    while clock.now < end:
        wait, final_done = journal.run_once(final_done)
        clock.advance(max(wait, 1.0))
    return calls


def test_fill_capture_weekend_reads_kite_once_not_every_minute(monkeypatch):
    # Sat 24 Oct 00:00 -> Mon 26 Oct 09:00 (57 h): the old loop ran capture() 3,420 times (2 Kite calls each)
    calls = _simulate_capture_loop(monkeypatch, at(2026, 10, 24, 0), 57)
    assert len(calls) == 1                                  # the one final read of the quiet spell (restart)


def test_fill_capture_session_every_minute_then_one_final_run(monkeypatch):
    calls = _simulate_capture_loop(monkeypatch, at(2026, 10, 23, 9, 0), 12)   # Fri 09:00 -> 21:00
    in_session = [c for c in calls if c < at(2026, 10, 23, 15, 45)]
    after = [c for c in calls if c >= at(2026, 10, 23, 15, 45)]
    assert 400 <= len(in_session) <= 410                    # 09:00-15:45 every 60 s (pre-open, session, settle)
    assert len(after) == 1 and after[0] < at(2026, 10, 23, 15, 47)   # one final run once the bars are final
    per_hour_evening = len([c for c in calls if c >= at(2026, 10, 23, 17)]) / 4
    assert per_hour_evening == 0                            # was 60 captures = 120 Kite calls an hour


def test_fill_capture_wakes_for_the_next_session(monkeypatch):
    calls = _simulate_capture_loop(monkeypatch, at(2026, 10, 25, 20), 14)   # Sun 20:00 -> Mon 10:00
    assert calls[0] < at(2026, 10, 25, 20, 1)               # restart: the spell's final read
    monday = [c for c in calls[1:]]
    assert monday and monday[0] >= at(2026, 10, 26, 9, 0) and monday[0] <= at(2026, 10, 26, 9, 16)
    assert len(monday) >= 40                                # every minute again in Monday's session


def test_fill_capture_unverified_day_is_slow_not_silent(monkeypatch):
    calls = _simulate_capture_loop(monkeypatch, at(2027, 1, 4, 10), 1)      # UNKNOWN day: no calendar for 2027
    assert len(calls) == 12                                 # every 5 min (fail closed: slow, never skipped)


def test_fill_capture_failed_final_run_is_retried_without_hammering(monkeypatch):
    calls = _simulate_capture_loop(monkeypatch, at(2026, 10, 24, 10), 1, status="UNAVAILABLE")
    assert len(calls) == 12                                 # retried every 5 min; the failure memory spaces Kite


def test_capture_logged_out_asks_kite_once_until_a_new_login(monkeypatch, tmp_path, creds):
    clock = Clock(at(2026, 10, 24, 10))
    monkeypatch.setattr(journal, "_now", lambda: clock.now)
    monkeypatch.setattr(journal, "_FAILURES", auth.FailureMemory(clock=clock.monotonic))
    monkeypatch.setattr(journal, "db_path", lambda: str(tmp_path / "journal.db"))
    monkeypatch.setattr(journal, "_snapshots", {})
    hits = []

    def respond(request):
        hits.append(request.url.path)
        return httpx.Response(403, json={"status": "error", "error_type": "TokenException"})
    monkeypatch.setattr(journal, "_client", lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    for _ in range(720):                                   # an hour of 5 s reads
        assert journal.capture()["status"] == "UNAVAILABLE"
        clock.advance(5)
    assert len(hits) == 1                                  # was 720 (no failure memory)
    creds.write_text("ZERODHA_API_KEY=fakekey1\nZERODHA_ACCESS_TOKEN=faketoken2\n")   # a new login
    journal.capture()
    assert len(hits) == 2


def test_capture_off_market_reuses_the_final_snapshot(monkeypatch, tmp_path, creds):
    clock = Clock(at(2026, 10, 24, 10))
    monkeypatch.setattr(journal, "_now", lambda: clock.now)
    monkeypatch.setenv("TRADE_JOURNAL_CACHE_SECONDS", "0")   # only the off-market rule may reuse the snapshot
    monkeypatch.setattr(journal, "_FAILURES", auth.FailureMemory(clock=clock.monotonic))
    monkeypatch.setattr(journal, "db_path", lambda: str(tmp_path / "journal.db"))
    monkeypatch.setattr(journal, "_snapshots", {})
    hits = []

    def respond(request):
        hits.append(request.url.path)
        data = {"user_id": "FAKE01"} if request.url.path == "/user/profile" else []
        return httpx.Response(200, json={"status": "success", "data": data})
    monkeypatch.setattr(journal, "_client", lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    for _ in range(60):                                    # an hour of minute reads on Saturday
        assert journal.capture()["status"] in ("AVAILABLE", "NO_CAPTURED_HISTORY")
        clock.advance(60)
    assert len(hits) == 2                                  # one read (profile + trades); was 120 an hour


# ── #2 holdings sync + portfolio socket ───────────────────────────────────────────────────────────────────────────

def _holdings_env(monkeypatch, tmp_path, clock, direct):
    monkeypatch.setattr(hs, "_SYNC_CACHE", {"result": None, "at": 0.0})
    monkeypatch.setattr(hs, "_FAILURES", auth.FailureMemory(clock=clock.monotonic))
    monkeypatch.setattr(hs, "_now", lambda: clock.now)
    monkeypatch.setattr(hs, "_SYNC_TTL_SECONDS", 0)       # only the off-market rule may reuse a sync
    monkeypatch.setattr("src.services.offline_data_store.update_isin_map_from_holdings", lambda rows: None)
    monkeypatch.setattr(hs, "_HOLDINGS_SNAPSHOT", tmp_path / "holdings_snapshot.json")
    monkeypatch.setattr(hs, "_CANDLE_DIR", tmp_path)
    monkeypatch.setattr(hs.broker_config_service, "list_accounts", lambda: [])
    monkeypatch.setattr(hs.broker_config_service, "get_active_account",
                        lambda: {"id": "kite-api", "broker": "zerodha", "mcpServer": "", "nickname": "Zerodha"})
    monkeypatch.setattr(hs, "_try_kite_api_direct", direct)
    monkeypatch.setattr(hs, "_call_mcp", lambda *a, **k: pytest.fail("no MCP server is configured"))
    monkeypatch.setattr(auth, "get_status", lambda: {"connected": False})


def _socket_hour(clock, ticks_until):
    pushes = 0
    while clock.now < ticks_until:
        hs.sync_holdings()
        pushes += 1
        clock.advance(hs.push_period(clock.now))
    return pushes


def test_portfolio_socket_logged_out_asks_kite_once_not_every_tick(monkeypatch, tmp_path, creds):
    clock = Clock(at(2026, 10, 23, 11))                    # Friday in session, token rejected
    calls = []
    _holdings_env(monkeypatch, tmp_path, clock, lambda: calls.append(clock.now) or (None, "rejected"))
    pushes = _socket_hour(clock, at(2026, 10, 23, 12))
    assert pushes == 720                                   # the socket still pushes every 5 s in session
    assert len(calls) == 1                                 # was 720 Kite /portfolio/holdings calls an hour
    out = hs.sync_holdings()
    assert out["errorCode"] == "kite_token_expired" and out["cached"] is True and out["retryInSeconds"] is None
    creds.write_text("ZERODHA_API_KEY=fakekey1\nZERODHA_ACCESS_TOKEN=faketoken2\n")   # a new login reads again
    hs.sync_holdings()
    assert len(calls) == 2


def test_holdings_unreachable_backs_off(monkeypatch, tmp_path, creds):
    clock = Clock(at(2026, 10, 23, 11))
    calls = []
    _holdings_env(monkeypatch, tmp_path, clock, lambda: calls.append(clock.now) or (None, "none"))
    _socket_hour(clock, at(2026, 10, 23, 12))
    assert 5 <= len(calls) <= 8                            # 30 s doubling to 15 min (was 720)


def test_holdings_off_market_one_sync_per_quiet_spell(monkeypatch, tmp_path, creds):
    clock = Clock(at(2026, 10, 24, 10))                    # Saturday, logged in
    calls = []
    rows = [{"tradingsymbol": "ABC", "quantity": 1, "average_price": 10, "last_price": 11, "close_price": 10.5}]
    _holdings_env(monkeypatch, tmp_path, clock, lambda: calls.append(clock.now) or (rows, "kite_api"))
    pushes = _socket_hour(clock, at(2026, 10, 24, 14))     # four Saturday hours
    assert pushes == 240                                   # one push a minute (was 2,880 at 5 s)
    assert len(calls) == 1                                 # was 60 holdings reads an hour for unchanged data


def test_push_period_reads_the_schedule():
    assert hs.push_period(at(2026, 10, 23, 11)) == hs.PUSH_SESSION_SECONDS        # Friday session
    assert hs.push_period(at(2026, 10, 23, 15, 42)) == hs.PUSH_SESSION_SECONDS    # settle after the F&O close
    assert hs.push_period(at(2026, 10, 23, 16)) == hs.PUSH_QUIET_SECONDS          # bars final
    assert hs.push_period(at(2026, 10, 24, 10)) == hs.PUSH_QUIET_SECONDS          # Saturday
    assert hs.push_period(at(2027, 1, 4, 10)) == hs.PUSH_SESSION_SECONDS          # UNKNOWN: never assumed shut


# ── #23 holdings prices ───────────────────────────────────────────────────────────────────────────────────────────

def test_candle_close_is_parsed_only_when_the_file_changes(monkeypatch, tmp_path):
    from src.services import offline_data_store as store
    path = tmp_path / "ABC_day.json"
    path.write_text('{"candles": [{"date": "2026-10-22", "close": 100.0}, {"date": "2026-10-23", "close": 101.5}]}')
    monkeypatch.setattr(store, "candle_path", lambda symbol, interval="day": path)
    monkeypatch.setattr(lp, "_CANDLE_CLOSE_MEMO", {})
    parses = []
    real = store.load_candles
    monkeypatch.setattr(store, "load_candles", lambda s, interval="day": parses.append(s) or real(s, interval))
    for _ in range(720):
        assert lp._candle_close("ABC") == (101.5, "2026-10-23")
    assert parses == ["ABC"]                               # was 720 parses of the file an hour per socket
    path.write_text('{"candles": [{"date": "2026-10-26", "close": 99.0}]}')
    assert lp._candle_close("ABC") == (99.0, "2026-10-26")


def _quote_row(instrument, stamp, status="STALE"):
    return {"instrument": instrument, "symbol": instrument.split(":")[1], "status": status, "last_price": 101.5,
            "open": 100, "high": 102, "low": 99, "close": 100.0, "volume": 5, "net_change": 1.5, "change": 1.5,
            "timestamp": stamp}


def test_day_close_read_once_per_quiet_spell_and_labelled(monkeypatch, creds):
    clock = Clock(at(2026, 10, 23, 16, 10))                # Friday after the day bars are final (16:05)
    monkeypatch.setattr(lp, "_now", lambda: clock.now)
    monkeypatch.setattr(lp, "_DAY_CLOSE", {"final": None, "quotes": {}})
    monkeypatch.setattr(lp, "_DAY_CLOSE_FAILURES", auth.FailureMemory(clock=clock.monotonic))
    monkeypatch.setattr(lp, "_CANDLE_CLOSE_MEMO", {})
    monkeypatch.setattr(lp, "_candle_close", lambda sym: (95.0, "2026-10-22"))
    monkeypatch.setattr(lp, "_load_snapshot", lambda: [{"symbol": "ABC", "exchange": "NSE", "ltp": 90.0},
                                                       {"symbol": "OLD", "exchange": "BSE", "ltp": 50.0}])
    monkeypatch.setattr(auth, "verify_token", lambda: True)
    monkeypatch.setattr(ms, "resolve_data_mode", lambda: {"mode": "historical", "isOpen": False, "kiteConfigured": True})
    requests = []

    def fake_get(url, params=None, timeout=None):
        requests.append([v for _, v in params])
        rows = [_quote_row("NSE:ABC", "2026-10-23T15:59:58+05:30"),     # this session's close
                _quote_row("BSE:OLD", "2026-10-20T11:00:00+05:30")]     # no trade this session
        return httpx.Response(200, json={"quotes": rows}, request=httpx.Request("GET", url))
    monkeypatch.setattr(lp, "_client", lambda: SimpleNamespace(get=fake_get))
    for _ in range(240):                                   # four evening hours of 60 s pushes
        out = lp.get_live_prices()
        clock.advance(60)
    assert len(requests) == 1                              # one Kite quote read for the whole evening
    by = {p["symbol"]: p for p in out["prices"]}
    assert by["ABC"]["ltp"] == 101.5 and by["ABC"]["priceBasis"] == "DAY_CLOSE"
    assert by["ABC"]["priceAsOf"] == "2026-10-23T15:59:58+05:30" and by["ABC"]["ohlcFresh"] is False
    assert by["OLD"]["ltp"] == 95.0 and by["OLD"]["priceBasis"] == "CANDLE_CLOSE"   # older quote never a "close"
    assert by["OLD"]["priceAsOf"] == "2026-10-22"
    clock.now = at(2026, 10, 26, 16, 10)                   # Monday's quiet spell: one new read
    lp.get_live_prices()
    assert len(requests) == 2


def test_day_close_read_not_made_before_the_day_bars_are_final_or_when_logged_out(monkeypatch, creds):
    monkeypatch.setattr(lp, "_DAY_CLOSE", {"final": None, "quotes": {}})
    monkeypatch.setattr(lp, "_candle_close", lambda sym: (95.0, "2026-10-22"))
    monkeypatch.setattr(lp, "_load_snapshot", lambda: [{"symbol": "ABC", "exchange": "NSE", "ltp": 90.0}])
    monkeypatch.setattr(ms, "resolve_data_mode", lambda: {"mode": "historical", "isOpen": False, "kiteConfigured": True})
    monkeypatch.setattr(lp, "_client", lambda: SimpleNamespace(get=lambda *a, **k: pytest.fail("no quote read")))
    monkeypatch.setattr(auth, "verify_token", lambda: True)
    monkeypatch.setattr(lp, "_now", lambda: at(2026, 10, 23, 15, 50))   # CM post-close: day bars not final
    assert lp.get_live_prices()["prices"][0]["priceBasis"] == "CANDLE_CLOSE"
    monkeypatch.setattr(lp, "_now", lambda: at(2026, 10, 24, 10))
    monkeypatch.setattr(auth, "verify_token", lambda: False)
    out = lp.get_live_prices()
    assert "day_close_read_needs_kite_login" in out["errors"] and out["prices"][0]["ltp"] == 95.0


def test_owner_7_nov_a_stock_with_no_close_quote_gets_its_recorded_close_with_no_kite_call(monkeypatch, creds):
    clock = Clock(at(2026, 10, 23, 16, 10))
    monkeypatch.setattr(lp, "_now", lambda: clock.now)
    monkeypatch.setattr(lp, "_DAY_CLOSE", {"final": None, "quotes": {}})
    monkeypatch.setattr(lp, "_DAY_CLOSE_FAILURES", auth.FailureMemory(clock=clock.monotonic))
    monkeypatch.setattr(lp, "_candle_close", lambda sym: None)
    monkeypatch.setattr(lp, "_load_snapshot", lambda: [])
    monkeypatch.setattr(auth, "verify_token", lambda: True)
    monkeypatch.setattr(ms, "resolve_data_mode", lambda: {"mode": "historical", "isOpen": False, "kiteConfigured": True})
    invalid = {"instrument": "NSE:HDFCBANK", "symbol": "HDFCBANK", "status": "INVALID", "error": "bid must not exceed ask"}
    monkeypatch.setattr(lp, "_client", lambda: SimpleNamespace(get=lambda url, params=None, timeout=None: httpx.Response(
        200, json={"quotes": [invalid]}, request=httpx.Request("GET", url))))
    asked = []

    def recorded(url, params=None, headers=None, timeout=None):
        asked.append(params["symbol"])
        days = {"HDFCBANK": [["2026-10-22T00:00:00+05:30", 98, 101, 97, 100.0, 5], ["2026-10-23T00:00:00+05:30", 100, 104, 99, 102.0, 7]],
                "NOTHELD": [["2026-10-20T00:00:00+05:30", 98, 101, 97, 100.0, 5], ["2026-10-22T00:00:00+05:30", 100, 104, 99, 102.0, 7]]}
        return httpx.Response(200, json={"provider": "RECORDED", "bars": {"day": days[params["symbol"]]}}, request=httpx.Request("GET", url))
    monkeypatch.setattr(lp.http_clients, "shared", lambda name, timeout: SimpleNamespace(get=recorded))
    for _ in range(5):
        out = lp.get_live_prices(["HDFCBANK", "NOTHELD"])
    assert sorted(asked) == ["HDFCBANK", "NOTHELD"]        # once per quiet spell, however often the page asks
    by = {p["symbol"]: p for p in out["prices"]}
    assert (by["HDFCBANK"]["ltp"], by["HDFCBANK"]["close"], by["HDFCBANK"]["priceBasis"]) == (102.0, 100.0, "DAY_CLOSE")
    assert by["HDFCBANK"]["priceAsOf"].startswith("2026-10-23")
    assert by["NOTHELD"]["priceBasis"] == "NONE" and by["NOTHELD"]["ltp"] == 0   # an older day is never this session's close


def test_t3881_a_stock_with_no_day_bar_gets_its_close_from_the_recorded_minute_bars_and_says_so(monkeypatch, creds):
    """Live 19 Nov 2026 16:2x: RELIANCE, ITC and M&M (no day bar held, no Kite close) read 'move n/a' on News while Home
    showed their move. The session's last minute bar against the session before it is their close, labelled."""
    clock = Clock(at(2026, 10, 23, 16, 10))
    monkeypatch.setattr(lp, "_now", lambda: clock.now)
    monkeypatch.setattr(lp, "_DAY_CLOSE", {"final": None, "quotes": {}})
    monkeypatch.setattr(lp, "_DAY_CLOSE_FAILURES", auth.FailureMemory(clock=clock.monotonic))
    monkeypatch.setattr(lp, "_candle_close", lambda sym: None)
    monkeypatch.setattr(lp, "_load_snapshot", lambda: [])
    monkeypatch.setattr(auth, "verify_token", lambda: True)
    monkeypatch.setattr(ms, "resolve_data_mode", lambda: {"mode": "historical", "isOpen": False, "kiteConfigured": True})
    monkeypatch.setattr(lp, "_client", lambda: SimpleNamespace(get=lambda url, params=None, timeout=None: httpx.Response(
        200, json={"quotes": []}, request=httpx.Request("GET", url))))

    def recorded(url, params=None, headers=None, timeout=None):
        minutes = {"ABC": [["2026-10-22T09:15:00+0530", 99, 100, 98, 99.5, 10], ["2026-10-22T15:29:00+0530", 99.5, 100.5, 99, 100.0, 12],
                           ["2026-10-23T09:15:00+0530", 101, 103, 100.5, 102, 20], ["2026-10-23T15:29:00+0530", 104, 105, 103, 104.5, 30]],
                   "ONEDAY": [["2026-10-23T09:15:00+0530", 101, 103, 100.5, 102, 20]]}   # no earlier session held
        return httpx.Response(200, json={"provider": "RECORDED", "bars": {"day": [], "minute": minutes[params["symbol"]]}},
                              request=httpx.Request("GET", url))
    monkeypatch.setattr(lp.http_clients, "shared", lambda name, timeout: SimpleNamespace(get=recorded))
    by = {p["symbol"]: p for p in lp.get_live_prices(["ABC", "ONEDAY"])["prices"]}
    abc = by["ABC"]
    assert (abc["ltp"], abc["close"], abc["open"], abc["high"], abc["low"], abc["volume"]) == (104.5, 100.0, 101, 105, 100.5, 50)
    assert abc["priceBasis"] == "DAY_CLOSE" and abc["closeFrom"] == "MINUTE_BARS"
    assert by["ONEDAY"]["priceBasis"] == "NONE" and by["ONEDAY"]["closeFrom"] is None   # no earlier close: no move, no guess


# ── kite_auth_service: token check memory ────────────────────────────────────────────────────────────────────────

def test_rejected_token_is_remembered_until_the_credentials_change(monkeypatch, creds):
    hits = []

    class Rejected:
        status_code = 403
        def json(self): return {"status": "error"}
    monkeypatch.setattr(auth.httpx, "get", lambda *a, **k: hits.append(1) or Rejected())
    monkeypatch.setattr(auth, "_TOKEN_VALIDITY_TTL", 0)   # the old rule re-asked on every expired TTL
    for _ in range(12):
        assert auth.verify_token() is False
    assert len(hits) == 1                                  # was 12 an hour (one per 5 min TTL)
    creds.write_text("ZERODHA_API_KEY=fakekey1\nZERODHA_ACCESS_TOKEN=faketoken2\n")
    auth.verify_token()
    assert len(hits) == 2


def test_unreachable_kite_check_backs_off_and_stays_unverified(monkeypatch, creds):
    clock = Clock(at(2026, 10, 24, 10))
    monkeypatch.setattr(auth, "_VERIFY_FAILURES", auth.FailureMemory(clock=clock.monotonic))
    hits = []

    def boom(*a, **k):
        hits.append(1)
        raise OSError("network down")
    monkeypatch.setattr(auth.httpx, "get", boom)
    for _ in range(720):
        st = auth.get_status()
        assert st["tokenUnverified"] is True and st["tokenExpired"] is False
        clock.advance(5)
    assert 5 <= len(hits) <= 8                             # 30 s doubling to 15 min (was every call)


def test_failure_memory_backoff_doubles_to_the_cap():
    clock = Clock(at(2026, 10, 24, 10))
    mem = auth.FailureMemory(first=30, cap=900, clock=clock.monotonic)
    assert [mem.failed("k") for _ in range(7)] == [30, 60, 120, 240, 480, 900, 900]
    mem.succeeded("k")
    assert mem.retry_in("k") == 0
    mem.rejected("k")
    assert mem.retry_in("k") == float("inf") and mem.retry_in("other") == 0


def test_t2821_a_failed_isin_map_update_logs_one_warning_and_the_sync_stands(monkeypatch, tmp_path, creds, caplog):
    """T-2821 / T-2825: holdings_sync_service swallowed a failed ISIN map update with a bare pass (old code: no log)."""
    clock = Clock(at(2026, 10, 24, 10))
    rows = [{"tradingsymbol": "ABC", "quantity": 1, "average_price": 10, "last_price": 11, "close_price": 10.5}]
    _holdings_env(monkeypatch, tmp_path, clock, lambda: (rows, "kite_api"))

    def broken(_rows):
        raise OSError("disk full")
    monkeypatch.setattr("src.services.offline_data_store.update_isin_map_from_holdings", broken)
    with caplog.at_level("WARNING"):
        out = hs.sync_holdings()
    assert out["synced"] == 1 and out["symbols"] == ["ABC"] and out["error"] is None   # the sync result stands
    assert any("isin_map_update_failed error=OSError" in r.getMessage() for r in caplog.records)
