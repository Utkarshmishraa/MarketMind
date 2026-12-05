"""T-3418 (owner 12 Nov 2026): the owner's on / off switches of the read-only Kite readers, as market-data obeys them,
and the Kite API list's one-call Test (market_data/kite_switches.py, market_data/kite_api_probe.py).

Fails on the old code: a reader was always called (no switch) and there was no /api/kite/test route (404). Now a
switched-off reader answers 503 KITE_READ_SWITCHED_OFF without a Kite call; an unreadable switch store keeps the last
values; the test answers status, time taken and a short summary with counts only. SIMULATED Kite and switches."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import httpx
import pytest

from market_data import kite_switches
from market_data.tests.test_t1554_account_reads import app_with  # noqa: F401  (the shared SIMULATED-Kite fixture)

UUID = "550e8400-e29b-41d4-a716-446655440000"
ALERTS = [{"uuid": UUID, "name": "SIM", "status": "enabled"}, {"uuid": UUID, "name": "SIM 2", "status": "disabled"}]


class FixedDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        fixed = cls(2026, 11, 12, 12, tzinfo=UTC)
        return fixed.astimezone(tz) if tz is not None else fixed.replace(tzinfo=None)


def _switches(off: set[str]):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == kite_switches.PATH
        return httpx.Response(200, json={"switches": {
            f"kite.{rid}": {"value": rid not in off} for rid in ("charges", "basket_margin", "auctions", "alerts",
                                                                 "continuous")} | {"ai_hidden": {"value": False}}})
    return httpx.MockTransport(handler)


@pytest.fixture
def switched(monkeypatch):
    """Lay the owner's switches: off = the ids switched off."""
    kite_switches.reset()
    real = kite_switches._read

    def lay(off: set[str]):
        kite_switches.reset()
        monkeypatch.setattr(kite_switches, "_read", lambda transport=None: real(_switches(off)))
    yield lay
    kite_switches.reset()


def test_a_switched_off_reader_is_not_called(app_with, switched):  # noqa: F811
    switched({"alerts", "auctions", "continuous", "charges", "basket_margin"})
    http, kite, _ = app_with({"/alerts": (200, {"status": "success", "data": ALERTS})})
    for url in ("/api/account/alerts", "/api/account/auctions", f"/api/account/alerts/{UUID}/history",
                "/api/kite/charges/today",
                "/api/kite/basket-margin?leg=NFO:NIFTY26NOVFUT:BUY:75:NRML&leg=NFO:NIFTY26DECFUT:SELL:75:NRML",
                "/api/market/historical/123/day?from=2026-10-01%2000:00:00&to=2026-11-01%2000:00:00&continuous=true"):
        r = http.get(url)
        assert r.status_code == 503 and r.json()["detail"] == "KITE_READ_SWITCHED_OFF", url
        assert r.json()["switched_off"] is True
    assert kite.paths == []                                            # old code: every one reached Kite
    assert http.get("/api/account/holdings").status_code == 200        # a read with no switch is unchanged
    assert kite.paths == ["/portfolio/holdings"]


def test_a_switched_on_reader_is_called(app_with, switched):  # noqa: F811
    switched(set())
    http, kite, _ = app_with({"/alerts": (200, {"status": "success", "data": ALERTS})})
    assert http.get("/api/account/alerts").json()["data"] == ALERTS
    assert kite.paths == ["/alerts"]


def test_unreadable_switches_keep_the_last_values(monkeypatch, switched):
    switched({"alerts"})
    ticks = iter(range(0, 10_000, 100))
    clock = lambda: float(next(ticks))   # noqa: E731 - each read is REFRESH_SECONDS or more after the last
    assert asyncio.run(kite_switches.off("alerts", now=clock)) is True

    async def down(transport=None):
        raise httpx.ConnectError("ideas restarting")
    monkeypatch.setattr(kite_switches, "_read", down)
    assert asyncio.run(kite_switches.off("alerts", now=clock)) is True   # kept, not flipped back on
    kite_switches.reset()
    assert asyncio.run(kite_switches.off("alerts", now=clock)) is False  # never read: the default (on)


def test_the_test_call_is_one_read_with_status_time_and_a_count(app_with, switched):  # noqa: F811
    switched(set())
    http, kite, _ = app_with({"/alerts": (200, {"status": "success", "data": ALERTS})})
    body = http.get("/api/kite/test/alerts").json()
    assert set(body) == {"row_id", "status", "ms", "summary", "tested_at"}
    assert body["status"] == "ok" and body["summary"] == "2 alerts" and isinstance(body["ms"], int)
    assert "SIM" not in str(body) and kite.paths == ["/alerts"]        # counts only, never the account body
    assert http.get("/api/kite/test/order_place").status_code == 404   # a change has no test
    assert http.get("/api/kite/test/holdings").status_code == 404      # nor a read without a switch


def test_a_switched_off_test_makes_no_call_and_a_kite_error_is_a_fixed_status(app_with, switched):  # noqa: F811
    switched({"auctions"})
    http, kite, _ = app_with({"/alerts": (403, {"status": "error", "error_type": "TokenException",
                                                "message": "SIMULATED secret text"})})
    off = http.get("/api/kite/test/auctions").json()
    assert off["status"] == "switched_off" and off["ms"] == 0 and kite.paths == []
    failed = http.get("/api/kite/test/alerts").json()
    assert failed["status"] == "TOKEN_EXPIRED" and failed["summary"] == "Kite did not answer"
    assert "SIMULATED" not in str(failed)


def test_the_basket_test_prices_a_nifty_calendar_spread(monkeypatch, switched):
    from datetime import date
    from market_data import kite_api_probe
    switched(set())
    monkeypatch.setattr(kite_api_probe, "datetime", FixedDateTime)
    rows = [{"segment": "NFO-FUT", "name": "NIFTY", "expiry": "2026-12-29", "tradingsymbol": "NIFTY26DECFUT",
             "lot_size": 75, "instrument_token": 2},
            {"segment": "NFO-FUT", "name": "NIFTY", "expiry": "2026-11-24", "tradingsymbol": "NIFTY26NOVFUT",
             "lot_size": 75, "instrument_token": 1},
            {"segment": "NFO-OPT", "name": "NIFTY", "expiry": "2026-11-24", "tradingsymbol": "NIFTY26NOV24000CE"}]
    assert [r["tradingsymbol"] for r in kite_api_probe.nifty_futures(rows, date(2026, 11, 12))] == \
        ["NIFTY26NOVFUT", "NIFTY26DECFUT"]
    asked = {}

    async def priced(kite, legs, consider_positions=True):
        asked.update(legs=legs, consider_positions=consider_positions)
        return {"initial": 300000.0, "final": 40000.0, "benefit": 260000.0}

    class Data:
        class kite:
            @staticmethod
            async def instruments(exchange):
                return rows
    monkeypatch.setattr(kite_api_probe.basket_margin, "basket_margin", priced)
    body = asyncio.run(kite_api_probe.run(Data, "basket_margin"))
    assert body["status"] == "ok" and "calendar spread" in body["summary"] and "40,000" in body["summary"]
    assert [(leg["tradingsymbol"], leg["transaction_type"]) for leg in asked["legs"]] == \
        [("NIFTY26NOVFUT", "BUY"), ("NIFTY26DECFUT", "SELL")] and asked["consider_positions"] is False
