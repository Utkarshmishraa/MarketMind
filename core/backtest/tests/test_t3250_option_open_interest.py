"""T-3250 (8 Nov review, Kite data not used yet): open interest per bar on the backtest's option minute fetch.

Old code: the night fetch asked market-data for an option contract's 1-minute candles without ``oi``, so Kite answered
six values per record and the store held no open interest for any option bar. Now the options kind asks ``oi=true``
(Kite: "Pass 1 to get OI data", https://kite.trade/docs/connect/v3/historical/, retrieved 2026-11-14), through the
backtest caller (kite_limits.yaml: the bulk lane), and the stored rows keep the 7th value, the open interest, as Kite
sent it; equity / index kinds still ask without it.

Fixture data only (SIMULATED candles in a temporary data root, a fake market-data, a fixed clock); no Kite, no network,
no orders."""
from __future__ import annotations

import asyncio
import copy
import gzip
import json
from datetime import date, datetime

from shared.contracts.option_contract import Contract
from shared.session import IST
from shared.contracts.bar import bars_from_kite
from backtest.core import load_config
from backtest.core import data as bt_data

NOW = datetime(2026, 11, 13, 1, 30, tzinfo=IST)
TOKEN = 5                                                  # SIMULATED
CONTRACT = Contract("NIFTY26NOV24000CE", TOKEN, "NIFTY", date(2026, 11, 17), 24000.0, "CE", 75)
ROWS = [["2026-11-12T09:15:00+0530", 120.0, 124.0, 119.0, 123.0, 9000, 1500000],
        ["2026-11-12T09:16:00+0530", 123.0, 125.0, 122.0, 124.5, 7000, 1512000]]


class Answer:
    def __init__(self, body):
        self.status_code, self._body, self.headers = 200, body, {}

    def json(self):
        return self._body

    def raise_for_status(self):
        return None


class Market:
    """market-data in small: empty instrument lists and SIMULATED option minute candles (7 values when oi is asked)."""

    def __init__(self):
        self.asked: list[tuple[str, dict, dict]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, headers=None, params=None):
        if "/api/market/instruments/" in url:
            return Answer({"provider": "KITE", "exchange": url.rsplit("/", 1)[-1], "instruments": []})
        params = dict(params or {})
        self.asked.append((url, params, headers))
        rows = ROWS if params.get("oi") == "true" else [r[:6] for r in ROWS]
        return Answer({"provider": "KITE", "candles": rows})


def config() -> dict:
    out = copy.deepcopy(load_config())
    out["fetch"].update({"rate_limit_per_second": 1000, "retries": 0})
    out["fetch"]["options"] = {**(out["fetch"].get("options") or {}), "enabled": True, "days": 2, "chunk_days": 55,
                               "interval": "minute"}
    return out


def stored_rows(path) -> list:
    raw = path.read_bytes()
    body = json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
    return body["candles"]


def test_option_minute_fetch_asks_open_interest_and_stores_it_per_bar(tmp_path, monkeypatch):
    monkeypatch.setattr(bt_data, "option_jobs", lambda *a, **k: [CONTRACT])
    market = Market()
    result = asyncio.run(bt_data.fetch(config(), tmp_path, symbols=["NIFTY"], only=["options"],
                                       now=lambda: NOW, client_factory=lambda: market))
    assert result["written"].get("options") == 1, result
    url, params, headers = market.asked[0]
    assert url.endswith(f"/api/market/historical/{TOKEN}/minute")
    assert params.get("oi") == "true"                                         # old code: no oi asked
    assert headers == {"X-MarketMind-Caller": "backtest"}                     # kite_limits.yaml lanes: bulk
    rows = stored_rows(bt_data.Cache(tmp_path, config()).own / "options_minute" / "NIFTY26NOV24000CE.json")
    assert [r[6] for r in rows] == [1500000, 1512000]                          # open interest kept per bar
    assert [b.close for b in bars_from_kite(rows)] == [123.0, 124.5]          # readers still take the first six


def test_cash_and_index_kinds_still_ask_without_open_interest():
    # the pacer reads the fixed off-market clock (17 Nov: on the real clock this failed inside every session)
    market = Market()
    rows = asyncio.run(bt_data._historical(market, "", {}, bt_data.Pacer(config(), now=lambda: NOW), 256265, "day",
                                           datetime(2026, 11, 1, tzinfo=IST), NOW, 1900, config()))
    assert "oi" not in market.asked[0][1] and all(len(r) == 6 for r in rows)


def test_inside_the_session_the_pacer_stops_the_fetch_before_any_request():
    market = Market()
    in_session = datetime(2026, 11, 13, 11, 0, tzinfo=IST)                   # Friday 13 Nov 2026, a trading day
    try:
        asyncio.run(bt_data._historical(market, "", {}, bt_data.Pacer(config(), now=lambda: in_session), 256265, "day",
                                        datetime(2026, 11, 1, tzinfo=IST), NOW, 1900, config()))
    except bt_data.BlackoutReached:
        pass
    else:
        raise AssertionError("an in-session fetch was not stopped")
    assert market.asked == []
