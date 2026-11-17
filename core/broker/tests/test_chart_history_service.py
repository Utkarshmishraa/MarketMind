"""Live-chart history service (6 Oct 2026 feedback): shared Insight paging within interval limits,
disk cache reuse, Wilder/EMA/Bollinger/VWAP indicators checked against the audit oracle, and key levels.
No Kite call is ever made: every test injects a fake async client."""
from __future__ import annotations

import asyncio
import importlib.util
import math
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import httpx

AI_APP_ROOT = Path(__file__).resolve().parents[1]
for p in (AI_APP_ROOT,):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from src.services import chart_history_service as svc  # noqa: E402

ORACLE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "indicator_oracle.py"   # the T-369 audit oracle
IST = svc.IST


def _oracle():
    spec = importlib.util.spec_from_file_location("audit_oracle_c", ORACLE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(coro):
    return asyncio.run(coro)


class FakeResponse:
    def __init__(self, status, payload):
        self.status_code, self._payload = status, payload

    def json(self):
        return self._payload


class FakeKite:
    """Serves synthetic 5-minute (or day) candles for any window; records every request window."""

    def __init__(self, interval_minutes=5, status=200, earliest=None):
        self.calls: list[dict] = []
        self.step = interval_minutes * 60
        self.status = status
        self.earliest = earliest
        self.closed = False

    async def get(self, url, headers=None, params=None):
        self.calls.append({"url": url, "params": dict(params or {}), "auth": (headers or {}).get("Authorization", "")})
        if self.status != 200:
            return FakeResponse(self.status, {})
        start = datetime.strptime(params["from"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        end = datetime.strptime(params["to"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        if self.earliest:
            start = max(start, self.earliest)
        rows, t, i = [], start, 0
        while t <= end:
            if t.weekday() < 5 and (self.step >= 86400 or 9 * 60 + 15 <= t.hour * 60 + t.minute < 15 * 60 + 30):
                p = 100 + (i % 17) * 0.5
                rows.append([t.strftime("%Y-%m-%dT%H:%M:%S+0530"), p, p + 1, p - 1, p + 0.25, 1000 + i])
            t += timedelta(seconds=self.step)
            i += 1
        return FakeResponse(200, {"provider": "KITE", "candles": rows[-5000:]})

    async def aclose(self):
        self.closed = True


def _deps(fake, tmp_path):
    return {"client_factory": lambda: fake, "cache_base": tmp_path}


# SIMULATED index rows in the shape instrument_catalogue.instruments_for returns, copied from the INDICES segment of Kite's
# NSE / BSE instrument dumps (tokens and tradingsymbols as the 17 Oct 2026 dump lists them; segment INDICES).
INDEX_DUMPS = {
    "NSE": {256265: {"tradingsymbol": "NIFTY 50", "name": "NIFTY 50", "segment": "INDICES", "instrument_type": "EQ"},
            260105: {"tradingsymbol": "NIFTY BANK", "name": "NIFTY BANK", "segment": "INDICES", "instrument_type": "EQ"},
            257801: {"tradingsymbol": "NIFTY FIN SERVICE", "name": "NIFTY FIN SERVICE", "segment": "INDICES",
                     "instrument_type": "EQ"},
            288009: {"tradingsymbol": "NIFTY MID SELECT", "name": "NIFTY MIDCAP SELECT (MIDCPNIFTY)",
                     "segment": "INDICES", "instrument_type": "EQ"},
            2885: {"tradingsymbol": "RELIANCE", "name": "RELIANCE INDUSTRIES", "segment": "NSE", "instrument_type": "EQ"}},
    "BSE": {265: {"tradingsymbol": "SENSEX", "name": "SENSEX", "segment": "INDICES", "instrument_type": "EQ"}},
}


@pytest.fixture(autouse=True)
def _index_dump(monkeypatch):
    """No test reaches Insight: the default instrument loader serves the fixture NSE/BSE index rows."""
    monkeypatch.setattr(svc, "_load_instruments", lambda exchange, key, token: INDEX_DUMPS.get(exchange, {}))


# ----------------------------------------------------------------------------- paging and rate limit

def test_page_windows_respect_kite_limits_per_interval():
    to = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    for interval, cap in svc.KITE_MAX_DAYS.items():
        wins = svc.page_windows(interval, to - timedelta(days=cap * 3 + 1), to)
        assert len(wins) == 4, interval
        assert all((e - s) <= timedelta(days=cap) for s, e in wins)
        assert wins[0][1] == to and wins[-1][0] == to - timedelta(days=cap * 3 + 1)   # newest first, oldest last


def test_the_page_cap_is_the_one_shared_kite_history_cap():
    """T-1548: the pager reads core/config/kite_limits.yaml history_max_days (shared.contracts.kite_history), not a copy."""
    import yaml
    from shared.contracts import kite_history
    config = Path(svc.__file__).resolve().parents[3] / "config" / "kite_limits.yaml"
    assert svc.KITE_MAX_DAYS == yaml.safe_load(config.read_text(encoding="utf-8"))["history_max_days"]
    assert svc.KITE_MAX_DAYS == kite_history.HISTORY_MAX_DAYS


def test_minute_year_is_paged_through_the_shared_gateway(tmp_path):
    fake = FakeKite(1)
    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    out = _run(svc.get_candles("NIFTY", "minute", now - timedelta(days=200), now, **_deps(fake, tmp_path), token=1))
    assert len(fake.calls) == 4                                # market_data owns Kite pacing (T-1176: no local limiter)
    assert not any(hasattr(svc, dead) for dead in ("RateLimiter", "_limiter", "_credentials"))   # T-1176: retired
    assert all(c["auth"] == "" for c in fake.calls)
    assert "/api/market/historical/1/minute" in fake.calls[0]["url"]
    assert out["candles"] and out["source"] == "kite+cache" and fake.closed


def test_paging_stops_at_the_first_empty_page(tmp_path):
    fake = FakeKite(1440, earliest=datetime(2026, 9, 1, tzinfo=IST))
    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    _run(svc.get_candles("NIFTY", "day", now - timedelta(days=7000), now, **_deps(fake, tmp_path)))
    assert len(fake.calls) == 2   # 2000-day page with data, then an empty one -> stop (no 4 blind requests)


def test_session_expiry_and_rate_limit_map_to_statuses(tmp_path):
    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    for status, expected in ((403, 503), (429, 429), (500, 502)):
        with pytest.raises(svc.KiteHistoryError) as exc:
            _run(svc.get_candles("NIFTY", "5minute", now - timedelta(days=1), now, **_deps(FakeKite(status=status), tmp_path)))
        assert exc.value.status == expected


def test_gateway_expired_session_answer_maps_to_the_reconnect_message(tmp_path):
    """T-763: Insight answers an expired token with 503 + status TOKEN_EXPIRED (market_data/api.py _STATUS_HTTP; the
    mapping itself is pinned by ideas/tests/test_kite_session_expiry_contract.py), not with 403."""

    class ExpiredGateway(FakeKite):
        async def get(self, url, headers=None, params=None):
            self.calls.append({"url": url})
            return FakeResponse(503, {"status": "TOKEN_EXPIRED", "provider": "KITE", "detail": "Kite session expired"})

    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    with pytest.raises(svc.KiteHistoryError) as exc:
        _run(svc.get_candles("NIFTY", "5minute", now - timedelta(days=1), now,
                             **_deps(ExpiredGateway(), tmp_path), token=1))
    assert exc.value.status == 503 and "session expired" in str(exc.value)


def test_shared_service_failure_without_cache_is_reported(tmp_path):
    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    with pytest.raises(svc.KiteHistoryError) as exc:
        _run(svc.get_candles("NIFTY", "5minute", now - timedelta(days=1), now,
                             **_deps(FakeKite(status=503), tmp_path), token=1))
    assert exc.value.status == 502


# ----------------------------------------------------------------------------- cache

def test_cache_serves_repeat_requests_and_only_fetches_the_missing_head(tmp_path):
    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    fake = FakeKite(5)
    _run(svc.get_candles("NIFTY", "5minute", now - timedelta(days=5), now, **_deps(fake, tmp_path)))
    assert svc.cache_path("NIFTY", "5minute", tmp_path).exists()
    n1 = len(fake.calls)
    # scroll-back: an older window -> one request for the head only, the overlap comes from disk
    older = _run(svc.get_candles("NIFTY", "5minute", now - timedelta(days=12), now - timedelta(days=5), **_deps(fake, tmp_path)))
    assert len(fake.calls) == n1 + 1 and older["candles"]
    # fully covered window, apart from the trailing candle refresh
    fake2 = FakeKite(5)
    again = _run(svc.get_candles("NIFTY", "5minute", now - timedelta(days=3), now - timedelta(hours=1), **_deps(fake2, tmp_path)))
    assert again["candles"] and fake2.calls == []
    assert again["source"] == "cache"


def test_day_cache_shares_candle_sync_file_shape(tmp_path):
    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    _run(svc.get_candles("INFY", "day", now - timedelta(days=30), now, **_deps(FakeKite(1440), tmp_path), token=99))
    import json
    rows = json.loads(svc.cache_path("INFY", "day", tmp_path).read_text())
    assert svc.cache_path("INFY", "day", tmp_path).name == "candles_INFY_day.json"
    assert set(rows[0]) == {"date", "open", "high", "low", "close", "volume"} and len(rows[0]["date"]) == 10
    assert svc.load_cache("INFY", "day", tmp_path)[0]["time"] == int(datetime.fromisoformat(rows[0]["date"]).replace(tzinfo=IST).timestamp())


def test_kite_failure_with_cache_degrades_to_partial(tmp_path):
    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    _run(svc.get_candles("NIFTY", "5minute", now - timedelta(days=5), now, **_deps(FakeKite(5), tmp_path)))
    out = _run(svc.get_candles("NIFTY", "5minute", now - timedelta(days=20), now, **_deps(FakeKite(status=500), tmp_path)))
    assert out["partial"] and "cached" in out["error"] and out["candles"]


# ----------------------------------------------------------------------------- indicators vs the audit oracle

def _series(n=400, seed=7):
    rnd = random.Random(seed)
    c, h, l, v = [], [], [], []
    p = 100.0
    for _ in range(n):
        p = max(1.0, p + rnd.gauss(0, 1.2))
        c.append(p); h.append(p + abs(rnd.gauss(0, 0.8))); l.append(p - abs(rnd.gauss(0, 0.8))); v.append(rnd.randint(100, 5000))
    return h, l, c, v


def _same(a, b, tol=1e-6):
    assert len(a) == len(b)
    for x, y in zip(a, b):
        xn, yn = x is None or (isinstance(x, float) and math.isnan(x)), y is None or (isinstance(y, float) and math.isnan(y))
        assert xn == yn, (x, y)
        if not xn:
            assert abs(x - y) <= tol, (x, y)


def test_indicators_match_the_audit_oracle():
    o = _oracle()
    h, l, c, v = _series()
    t0 = int(datetime(2026, 9, 1, 9, 15, tzinfo=IST).timestamp())
    candles = [{"time": t0 + i * 300, "open": c[i], "high": h[i], "low": l[i], "close": c[i], "volume": v[i]} for i in range(len(c))]
    ind = svc.compute_indicators(candles, index=False)
    for n in (9, 20, 50, 200):
        _same(ind[f"ema{n}"], o.ema_sma_seed(c, n), 1e-3)
    _same(ind["rsi14"], o.rsi_wilder(c, 14), 1e-3)
    _same(ind["atr14"], o.atr_wilder(h, l, c, 14), 1e-3)
    _same(ind["adx14"], o.adx_wilder(h, l, c, 14)[0], 1e-3)
    mid, up, lo = o.bollinger(c, 20, 2.0)
    _same(ind["bb_mid"], mid, 1e-3); _same(ind["bb_upper"], up, 1e-3); _same(ind["bb_lower"], lo, 1e-3)
    ts = [datetime.fromtimestamp(x["time"], IST) for x in candles]
    _same(ind["vwap"], o.vwap_session(ts, h, l, c, [float(x) for x in v]), 1e-3)
    _same(ind["vol_sma20"], o.sma([float(x) for x in v], 20), 1e-3)
    assert ind["rvol"][25] == pytest.approx(v[25] / (sum(v[6:26]) / 20), rel=1e-4)


def test_vwap_is_withheld_for_indices():
    candles = [{"time": 1_700_000_000 + i * 300, "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 0} for i in range(30)]
    ind = svc.compute_indicators(candles, index=True)
    assert ind["vwap"] is None and ind["vwap_note"] == "VWAP: not available for indices"


# ----------------------------------------------------------------------------- levels

def _intraday(days, minutes=5):
    out, i = [], 0
    for d in range(days):
        day = datetime(2026, 9, 28, 9, 15, tzinfo=IST) + timedelta(days=d)
        if day.weekday() >= 5:
            continue
        t = day
        while t.hour * 60 + t.minute < 15 * 60 + 30:
            base = 100 + d * 2 + ((i * 7) % 11) * 0.3
            out.append({"time": int(t.timestamp()), "date": t.isoformat(), "open": base, "high": base + 1 + (0.5 if t.minute == 20 else 0),
                        "low": base - 1, "close": base + 0.2, "volume": 10})
            t += timedelta(minutes=minutes); i += 1
    return out


def test_levels_previous_day_opening_range_and_swings():
    candles = _intraday(8)
    lv = svc.compute_levels(candles, [], "5minute")
    sessions = sorted({datetime.fromtimestamp(c["time"], IST).date() for c in candles})
    prev = [c for c in candles if datetime.fromtimestamp(c["time"], IST).date() == sessions[-2]]
    assert lv["prev_session"] == sessions[-2].isoformat()
    assert lv["pdh"] == max(c["high"] for c in prev) and lv["pdl"] == min(c["low"] for c in prev) and lv["pdc"] == prev[-1]["close"]
    today = [c for c in candles if datetime.fromtimestamp(c["time"], IST).date() == sessions[-1]]
    assert lv["or_high"] == max(c["high"] for c in today[:3]) and lv["or_low"] == min(c["low"] for c in today[:3])
    assert lv["swings"] and all(s["kind"] in ("swing_high", "swing_low") for s in lv["swings"])
    assert lv["high_20d"] == max(c["high"] for c in candles if datetime.fromtimestamp(c["time"], IST).date() < sessions[-1])


def test_levels_use_day_candles_for_20d_and_52w():
    daily = []
    for i in range(300):
        d = datetime(2025, 7, 1, tzinfo=IST) + timedelta(days=i)
        if d.weekday() < 5:
            daily.append({"time": int(d.timestamp()), "date": d.isoformat(), "open": 100, "high": 100 + i * 0.1, "low": 90 - i * 0.05, "close": 100, "volume": 1})
    intraday = _intraday(3)
    lv = svc.compute_levels(intraday, daily, "5minute")
    done = daily[:-0 or None]
    assert lv["high_52w"] == max(c["high"] for c in daily[-250:]) and lv["low_52w"] == min(c["low"] for c in daily[-250:])
    assert lv["high_20d"] == max(c["high"] for c in daily[-20:]) and lv["sessions_20d"] == 20
    assert lv["or_high"] is not None   # opening range from the intraday candles
    # day interval: no opening range
    assert svc.compute_levels(daily, daily, "day")["or_high"] is None


def test_swing_points_are_fractals():
    base = [{"time": i, "open": 1, "high": 10, "low": 5, "close": 1, "volume": 0} for i in range(12)]
    base[6]["high"] = 20; base[3]["low"] = 1
    sw = svc.swing_points(base, k=2)
    assert [(s["kind"], s["time"], s["price"]) for s in sw] == [("swing_low", 3, 1), ("swing_high", 6, 20)]


# ----------------------------------------------------------------------------- endpoint payload

def test_chart_history_payload_and_scroll_back(tmp_path):
    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)   # a Tuesday
    fake = FakeKite(5)
    out = _run(svc.chart_history("NIFTY", "5minute", "1D", now=now, **_deps(fake, tmp_path)))
    assert out["is_index"] and out["indicators"]["vwap"] is None
    sessions = {datetime.fromtimestamp(c["time"], IST).date() for c in out["candles"]}
    assert len(sessions) == 1                                # 1D = the last session only
    assert out["levels"]["pdh"] is not None                  # from the day candles fetched for levels
    assert set(out["levels"]) >= {"pdh", "pdl", "pdc", "or_high", "or_low", "high_20d", "low_20d", "high_52w", "low_52w", "swings"}
    assert out["limits"]["kite_max_days"]["minute"] == 60 and "5Y" in out["limits"]["ranges"]
    assert len(out["indicators"]["rsi14"]) == len(out["candles"])
    first = out["candles"][0]["time"]
    older = _run(svc.chart_history("NIFTY", "5minute", "5D", before=first, now=now, **_deps(fake, tmp_path)))
    assert older["candles"] and older["candles"][-1]["time"] < first and older["has_more"]


def test_chart_history_rejects_bad_interval_or_range(tmp_path):
    with pytest.raises(svc.KiteHistoryError):
        _run(svc.chart_history("NIFTY", "2minute", "1D", **_deps(FakeKite(), tmp_path)))
    with pytest.raises(svc.KiteHistoryError):
        _run(svc.chart_history("NIFTY", "5minute", "9Y", **_deps(FakeKite(), tmp_path)))


def test_http_endpoint_wires_the_service(monkeypatch, tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.controllers.holdings_controller import router

    fake = FakeKite(5)
    monkeypatch.setattr(svc, "_default_client", lambda: fake)
    monkeypatch.setattr(svc, "CANDLE_DIR", tmp_path)
    app = FastAPI(); app.include_router(router)
    with TestClient(app) as client:
        r = client.get("/zerodha/candles/history", params={"symbol": "NIFTY", "interval": "5minute", "range": "5D"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["candles"] and body["indicators"]["ema20"] and "levels" in body
        assert "test-token" not in r.text
        assert client.get("/zerodha/candles/history", params={"symbol": "NIFTY", "interval": "bad"}).status_code == 422
        fake.status = 403
        monkeypatch.setattr(svc, "CANDLE_DIR", tmp_path / "empty")
        assert client.get("/zerodha/candles/history", params={"symbol": "BANKNIFTY", "interval": "minute"}).status_code == 503


# ----------------------------------------------------------------------------- F&O contracts (Premium view, 8 Oct 2026)
# SIMULATED instrument dump rows (Kite /instruments/{exchange} shape after instrument_catalogue.parse_instruments).

NFO_DUMP = {
    9001: {"tradingsymbol": "NIFTY26O1325200CE", "name": "NIFTY", "expiry": "2026-10-13", "strike": 25200.0,
           "lot_size": 65, "instrument_type": "CE", "segment": "NFO-OPT"},
    9002: {"tradingsymbol": "NIFTY26OCTFUT", "name": "NIFTY", "expiry": "2026-10-27", "strike": 0.0,
           "lot_size": 65, "instrument_type": "FUT", "segment": "NFO-FUT"},
}
BFO_DUMP = {
    8001: {"tradingsymbol": "SENSEX26O1582000PE", "name": "SENSEX", "expiry": "2026-10-15", "strike": 82000.0,
           "lot_size": 20, "instrument_type": "PE", "segment": "BFO-OPT"},
}


class FakeDump:
    def __init__(self, dumps=None, raise_exc=None):
        self.dumps = {"NFO": NFO_DUMP, "BFO": BFO_DUMP} if dumps is None else dumps
        self.calls: list[str] = []
        self.raise_exc = raise_exc

    def __call__(self, exchange, api_key, access_token):
        self.calls.append(exchange)
        assert (api_key, access_token) == ("", "")
        if self.raise_exc:
            raise self.raise_exc
        return self.dumps.get(exchange, {})


def test_nfo_option_resolves_from_the_instrument_dump(tmp_path):
    fake, dump = FakeKite(5), FakeDump()
    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    out = _run(svc.get_candles("nifty26o1325200ce", "5minute", now - timedelta(days=1), now, **_deps(fake, tmp_path),
                               exchange="NFO", instruments_loader=dump))
    assert dump.calls == ["NFO"]
    assert "/api/market/historical/9001/5minute" in fake.calls[0]["url"]
    assert "oi" not in fake.calls[0]["params"] and "continuous" not in fake.calls[0]["params"]
    assert out["candles"] and out["symbol"] == "NIFTY26O1325200CE" and not out["is_index"]
    assert svc.cache_path("NIFTY26O1325200CE", "5minute", tmp_path).exists()   # cached by tradingsymbol, not token


def test_future_and_option_resolve_without_an_exchange_hint(tmp_path):
    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    fake, dump = FakeKite(5), FakeDump()
    _run(svc.get_candles("NIFTY26OCTFUT", "5minute", now - timedelta(days=1), now, **_deps(fake, tmp_path), instruments_loader=dump))
    assert dump.calls == ["NFO"] and "/historical/9002/" in fake.calls[0]["url"]
    fake, dump = FakeKite(5), FakeDump()
    _run(svc.get_candles("SENSEX26O1582000PE", "5minute", now - timedelta(days=1), now, **_deps(fake, tmp_path), instruments_loader=dump))
    assert dump.calls == ["BFO"] and "/historical/8001/" in fake.calls[0]["url"]   # SENSEX contracts look in BFO first


def test_unknown_or_expired_contract_is_an_honest_404_without_a_history_call(tmp_path):
    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    fake, dump = FakeKite(5), FakeDump()
    with pytest.raises(svc.KiteHistoryError) as exc:
        _run(svc.get_candles("NIFTY26SEP25000CE", "5minute", now - timedelta(days=1), now, **_deps(fake, tmp_path),
                             exchange="NFO", instruments_loader=dump))
    assert exc.value.status == 404 and fake.calls == []
    assert str(exc.value).startswith("No Kite instrument token for 'NIFTY26SEP25000CE'")
    assert "expired or unknown contract" in str(exc.value) and "NFO" in str(exc.value)
    with pytest.raises(svc.KiteHistoryError) as exc:   # dump unreadable: say so, never "expired"
        _run(svc.get_candles("NIFTY26O1325200CE", "5minute", now - timedelta(days=1), now, **_deps(FakeKite(5), tmp_path),
                             exchange="NFO", instruments_loader=FakeDump(dumps={})))
    assert exc.value.status == 404 and "could not be read" in str(exc.value) and "expired" not in str(exc.value)


def test_expired_contract_with_cached_candles_degrades_to_partial(tmp_path):
    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    _run(svc.get_candles("NIFTY26O1325200CE", "5minute", now - timedelta(days=2), now - timedelta(days=1),
                         **_deps(FakeKite(5), tmp_path), exchange="NFO", instruments_loader=FakeDump()))
    fake = FakeKite(5)
    out = _run(svc.get_candles("NIFTY26O1325200CE", "5minute", now - timedelta(days=2), now, **_deps(fake, tmp_path),
                               exchange="NFO", instruments_loader=FakeDump(dumps={"NFO": {1: {"tradingsymbol": "OTHER"}}})))
    assert fake.calls == [] and out["candles"] and out["partial"]
    assert out["error"].startswith("No Kite instrument token") and out["error"].endswith("Showing cached candles only.")


def test_kite_session_invalid_on_the_dump_is_503(tmp_path):
    class KiteSessionInvalid(Exception):
        pass
    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    with pytest.raises(svc.KiteHistoryError) as exc:
        _run(svc.get_candles("NIFTY26O1325200CE", "5minute", now - timedelta(days=1), now, **_deps(FakeKite(5), tmp_path),
                             exchange="NFO", instruments_loader=FakeDump(raise_exc=KiteSessionInvalid("x"))))
    assert exc.value.status == 503


def test_equity_and_index_never_load_the_fo_dump(tmp_path, monkeypatch):
    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    dump = FakeDump({**INDEX_DUMPS, "NFO": NFO_DUMP, "BFO": BFO_DUMP})
    monkeypatch.setattr(svc, "resolve_token", lambda s, exchange_hint="": 4242 if s == "RELIANCE" else None)
    fake = FakeKite(5)
    _run(svc.get_candles("RELIANCE", "5minute", now - timedelta(days=1), now, **_deps(fake, tmp_path), instruments_loader=dump))
    assert dump.calls == [] and "/historical/4242/" in fake.calls[0]["url"]
    _run(svc.get_candles("NIFTY", "5minute", now - timedelta(days=1), now, **_deps(fake, tmp_path), instruments_loader=dump))
    assert dump.calls == ["NSE"] and "/historical/256265/" in fake.calls[-1]["url"]   # the index list, never NFO/BFO
    assert not svc.looks_like_derivative("RELIANCE") and not svc.looks_like_derivative("M&M")
    assert svc.looks_like_derivative("NIFTY26O1325200CE") and svc.looks_like_derivative("BANKNIFTY26OCT56500PE")


def test_default_loader_reuses_the_per_day_instrument_cache(monkeypatch):
    """The shared instrument catalogue is fetched once per exchange and IST day."""
    from src.services import instrument_catalogue as ic
    gets: list[str] = []
    def respond(request):
        gets.append(request.url.path)
        return httpx.Response(200, json={"provider": "KITE", "exchange": "NFO", "instruments": [
            {"instrument_token": "9001", "tradingsymbol": "NIFTY26O1325200CE", "segment": "NFO-OPT"}]})
    ic._instrument_cache.clear()
    try:
        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            for _ in range(3):
                assert ic.instruments_for(client, "NFO", {})[9001]["tradingsymbol"] == "NIFTY26O1325200CE"
        assert gets == ["/api/market/instruments/NFO"]
    finally:
        ic._instrument_cache.clear()


def test_http_endpoint_accepts_an_fo_exchange(monkeypatch, tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.controllers.holdings_controller import router

    fake, dump = FakeKite(5), FakeDump()
    monkeypatch.setattr(svc, "_default_client", lambda: fake)
    monkeypatch.setattr(svc, "_load_instruments", dump)
    monkeypatch.setattr(svc, "CANDLE_DIR", tmp_path)
    app = FastAPI(); app.include_router(router)
    with TestClient(app) as client:
        r = client.get("/zerodha/candles/history", params={"symbol": "NIFTY26O1325200CE", "interval": "5minute", "range": "5D", "exchange": "NFO"})
        assert r.status_code == 200, r.text
        assert r.json()["candles"] and "/historical/9001/" in fake.calls[0]["url"]
        r = client.get("/zerodha/candles/history", params={"symbol": "NIFTY26SEP25000CE", "interval": "5minute", "exchange": "NFO"})
        assert r.status_code == 404 and "expired or unknown contract" in r.json()["detail"]
        assert client.get("/zerodha/candles/history", params={"symbol": "X", "exchange": "MCX"}).status_code == 422


def test_t542_equity_missing_from_the_local_cache_resolves_from_the_kite_nse_dump(tmp_path, monkeypatch):
    """User 9 Oct: 'Chart unavailable: No Kite instrument token for ANANDRATHI' although Kite lists it."""
    monkeypatch.setattr(svc, "resolve_token", lambda s, exchange_hint="": None)   # local cache misses
    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    nse = {7001: {"tradingsymbol": "ANANDRATHI", "segment": "NSE", "instrument_type": "EQ"}}
    fake, dump = FakeKite(5), FakeDump({"NSE": nse})
    _run(svc.get_candles("ANANDRATHI", "5minute", now - timedelta(days=1), now, **_deps(fake, tmp_path), instruments_loader=dump))
    assert dump.calls == ["NSE"] and "/historical/7001/" in fake.calls[0]["url"]


def test_t542_unknown_equity_is_an_honest_404_naming_the_lists_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(svc, "resolve_token", lambda s, exchange_hint="": None)
    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    fake, dump = FakeKite(5), FakeDump({"NSE": {1: {"tradingsymbol": "OTHER"}}, "BSE": {2: {"tradingsymbol": "OTHER"}}})
    with pytest.raises(svc.KiteHistoryError) as exc:
        _run(svc.get_candles("NOSUCHCO", "5minute", now - timedelta(days=1), now, **_deps(fake, tmp_path), instruments_loader=dump))
    assert exc.value.status == 404 and fake.calls == [] and "NSE/BSE instrument list" in str(exc.value)


def test_session_expiry_rule_matches_the_shared_copy():
    """T-763: The server's copy of shared/contracts/kite_session.py must agree with the shared rule."""
    spec = importlib.util.spec_from_file_location(
        "shared_kite_session", Path(__file__).resolve().parents[2] / "shared" / "contracts" / "kite_session.py")
    shared = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = shared   # a dataclass in the module (T-3311 accounts) resolves its own module by name
    try:
        spec.loader.exec_module(shared)
    except BaseException:
        sys.modules.pop(spec.name, None)
        raise

    class Body(FakeResponse):
        pass

    class NoJson:
        def __init__(self, status):
            self.status_code = status

        def json(self):
            raise ValueError("not json")

    cases = [Body(403, {}), Body(401, None), Body(503, {"status": "TOKEN_EXPIRED"}), Body(503, {"status": "DISCONNECTED"}),
             Body(429, {"status": "error"}), Body(200, {"status": "TOKEN_EXPIRED"}), Body(500, []), NoJson(503), NoJson(403)]
    for response in cases:
        assert svc.response_session_expired(response) == shared.response_session_expired(response), response.status_code


def test_t794_a_repeat_chart_read_does_not_refetch_the_levels_day_tail(tmp_path):
    """T-794 (live 15 Oct: 1D charts took 8-11 s): every read refetched today's day-candle tail for the levels on top of
    the chart's own tail, two rate-limited Kite calls per read. The levels' day tail is refetched at most every
    LEVELS_DAY_TAIL_SECONDS; the chart's own candles are still refreshed on every read."""
    now = datetime(2026, 10, 6, 10, tzinfo=timezone.utc)
    fake = FakeKite(1440)                                          # one candle a day: the day series has no head gap
    first = _run(svc.chart_history("NIFTY", "5minute", "1D", now=now, **_deps(fake, tmp_path)))
    assert any("/day" in c["url"] for c in fake.calls)
    calls = [c["url"] for c in fake.calls]
    again = _run(svc.chart_history("NIFTY", "5minute", "1D", now=now + timedelta(seconds=30), **_deps(fake, tmp_path)))
    new = [c["url"] for c in fake.calls[len(calls):]]
    assert new and all("/day" not in u for u in new), new          # the intraday tail is refreshed, the day tail is not
    assert again["levels"] == first["levels"]


class DayKite(FakeKite):
    """Daily candles whose price depends only on the date (so overlaps compare), scaled by `factor` (a split)."""

    def __init__(self, factor=1.0):
        super().__init__(interval_minutes=1440)
        self.factor = factor

    async def get(self, url, headers=None, params=None):
        self.calls.append({"url": url, "params": dict(params or {})})
        start = datetime.strptime(params["from"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        end = datetime.strptime(params["to"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        rows, d = [], start.replace(hour=0, minute=0, second=0)
        while d <= end:
            if d.weekday() < 5:
                p = round((1000 + d.toordinal() % 13) * self.factor, 2)
                rows.append([d.strftime("%Y-%m-%dT%H:%M:%S+0530"), p, p + 1, p - 1, p, 1000])
            d += timedelta(days=1)
        return FakeResponse(200, {"provider": "KITE", "candles": rows})


def test_t820_a_split_replaces_the_equity_cache_instead_of_mixing(tmp_path):
    svc._READJUST_CHECKED.clear()
    now = datetime(2026, 10, 15, 10, tzinfo=timezone.utc)
    before = DayKite(1.0)
    _run(svc.get_candles("SPLITCO", "day", now - timedelta(days=90), now - timedelta(days=30), token=5, **_deps(before, tmp_path)))
    svc._READJUST_CHECKED.clear()                 # a new IST day: Kite has re-adjusted the history (1:2 split)
    after = DayKite(0.5)
    out = _run(svc.get_candles("SPLITCO", "day", now - timedelta(days=90), now, token=5, **_deps(after, tmp_path)))
    closes = [c["close"] for c in out["candles"]]
    assert closes and all(c < 600 for c in closes), "no unadjusted 1000-level candle survives next to adjusted ones"
    again = len(after.calls)
    _run(svc.get_candles("SPLITCO", "day", now - timedelta(days=90), now, token=5, **_deps(after, tmp_path)))
    assert len(after.calls) - again <= 1, "the overlap check runs once per symbol, interval and day"


def test_t820_indices_are_never_rechecked(tmp_path):
    svc._READJUST_CHECKED.clear()
    now = datetime(2026, 10, 15, 10, tzinfo=timezone.utc)
    _run(svc.get_candles("NIFTY", "day", now - timedelta(days=60), now - timedelta(days=30), token=256265, **_deps(DayKite(1.0), tmp_path)))
    _run(svc.get_candles("NIFTY", "day", now - timedelta(days=60), now, token=256265, **_deps(DayKite(0.5), tmp_path)))
    assert svc._READJUST_CHECKED == {}            # indices are not corporate-action adjusted: no overlap read


# ----------------------------------------------------------------------------- T-916 index names (owner 17 Oct 2026)
# "Chart unavailable: No Kite instrument token for 'MIDCPNIFTY': not in today's Kite NSE/BSE instrument list". The chart
# had its own three-index token map; MIDCPNIFTY (and SENSEX) fell through to the equity lookup under the F&O root, which
# Kite's dump does not list. Every index now resolves by its spot tradingsymbol from the one map (kite_names.py).

@pytest.mark.parametrize("symbol, token, exchange", [
    ("NIFTY", 256265, "NSE"), ("BANKNIFTY", 260105, "NSE"), ("FINNIFTY", 257801, "NSE"),
    ("MIDCPNIFTY", 288009, "NSE"), ("SENSEX", 265, "BSE"),
    ("NIFTY 50", 256265, "NSE"), ("NSE:NIFTY MID SELECT", 288009, "NSE"),
])
def test_t911_every_index_resolves_through_the_one_name_map(tmp_path, symbol, token, exchange):
    now = datetime(2026, 10, 16, 10, tzinfo=timezone.utc)
    fake, dump = FakeKite(5), FakeDump(INDEX_DUMPS)
    out = _run(svc.get_candles(symbol, "5minute", now - timedelta(days=1), now, **_deps(fake, tmp_path), instruments_loader=dump))
    assert out["candles"] and out["is_index"] and not out.get("error")
    assert dump.calls == [exchange] and f"/historical/{token}/" in fake.calls[0]["url"]


def test_t911_chart_picker_indices_are_all_known_to_the_one_map():
    """Every index the chart picker offers resolves to the spot name and exchange the one list gives it.

    T-3660 moved the picker's list (chart/quick-contract.js INDEX_SYMBOLS = INDEX_ROOTS) to lib/indices.js, which reads
    the generated lib/index-list.js (from kite_names.py); the test reads that generated file, so every one of the 9
    indices (NIFTYNXT50, BANKEX, NIFTYFPI, SENSEX50 included) must resolve through the broker's chart map.
    """
    import json
    import re
    text = (Path(__file__).resolve().parents[2] / "web" / "lib" / "index-list.js").read_text(encoding="utf-8")
    offered = json.loads(re.search(r"deepFreeze\((\{.*\})\);", text, re.S).group(1))["indices"]
    roots = [i["symbol"] for i in offered]
    assert {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX", "SENSEX50"} <= set(roots)
    assert len(roots) == len(set(roots)) == len(svc._kite_names.INDEX_SPOT_NAMES)
    for index in offered:
        assert svc.index_instrument(index["symbol"]) == (index["spot"], index["exchange"]), index["symbol"]
        assert svc.index_instrument(f'{index["exchange"]}:{index["spot"]}') == (index["spot"], index["exchange"])
    for exchange, rows in INDEX_DUMPS.items():   # the fixture dump's index rows use the one list's spot names
        for row in rows.values():
            if row["segment"] == "INDICES":
                assert svc.index_instrument(row["tradingsymbol"]) == (row["tradingsymbol"], exchange)


def test_t911_index_missing_from_the_dump_is_an_honest_404(tmp_path):
    now = datetime(2026, 10, 16, 10, tzinfo=timezone.utc)
    with pytest.raises(svc.KiteHistoryError) as exc:
        _run(svc.get_candles("MIDCPNIFTY", "5minute", now - timedelta(days=1), now, **_deps(FakeKite(5), tmp_path),
                             instruments_loader=FakeDump({"NSE": {1: {"tradingsymbol": "OTHER"}}})))
    assert exc.value.status == 404 and "'NIFTY MID SELECT'" in str(exc.value) and "NSE" in str(exc.value)
