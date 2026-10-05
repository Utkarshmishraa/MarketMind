"""T-191: /api/instruments/{symbol} answers for F&O stocks from the cached Kite NFO instrument dump.

SIMULATED fixture dump (Kite's CSV column layout) read through the real KiteClient cache path; any network
call fails the test. No Kite login, no live data.
"""
import asyncio
from datetime import datetime

import pytest

from insight_data import chain as chain_mod
from insight_data import kite as kite_mod
from insight_data.chain import InsightData
from insight_data.kite import IST, KiteClient, KiteError

NOW = datetime(2026, 10, 5, 11, 0, tzinfo=IST)
HEADER = "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange"


def _row(token, symbol, name, expiry, strike, kind, lot, tick="0.05", segment="NFO-OPT"):
    return f"{token},{token // 256},{symbol},\"{name}\",0,{expiry},{strike},{tick},{lot},{kind},{segment},NFO"


def _fixture_dump() -> str:
    rows, token = [HEADER], 1000
    for expiry, code in (("2026-10-27", "26OCT"), ("2026-11-24", "26NOV"), ("2026-09-29", "26SEP")):
        for strike in (1360, 1370, 1380, 1390, 1400, 1410, 1420, 1440):   # 10-point grid, one wider far strike
            for kind in ("CE", "PE"):
                token += 1
                rows.append(_row(token, f"RELIANCE{code}{strike}{kind}", "RELIANCE", expiry, strike, kind, 500))
    rows.append(_row(token + 1, "RELIANCE26OCTFUT", "RELIANCE", "2026-10-27", 0, "FUT", 500, segment="NFO-FUT"))
    for strike in (3200, 3250, 3300):
        for kind in ("CE", "PE"):
            token += 2
            rows.append(_row(token, f"M&M26OCT{strike}{kind}", "M&M", "2026-10-27", strike, kind, 200))
    rows.append(_row(token + 3, "ONLYFUT26OCTFUT", "ONLYFUT", "2026-10-27", 0, "FUT", 100, segment="NFO-FUT"))
    for strike in (24950, 25000, 25050):
        for kind in ("CE", "PE"):
            token += 2
            rows.append(_row(token, f"NIFTY26O06{strike}{kind}", "NIFTY", "2026-10-06", strike, kind, 65))
    return "\n".join(rows) + "\n"


@pytest.fixture
def data(monkeypatch, tmp_path):
    clock = type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)})
    monkeypatch.setattr(chain_mod, "datetime", clock)
    monkeypatch.setattr(kite_mod, "datetime", clock)
    (tmp_path / "instruments-NFO-2026-10-05.csv").write_text(_fixture_dump(), encoding="utf-8")
    kite = KiteClient(tmp_path)

    async def no_network(*_args, **_kwargs):
        raise AssertionError("tests must not call Kite")
    kite._get = no_network
    return InsightData(kite, ttl=0)


def test_stock_facts_from_cached_kite_dump(data):
    facts = asyncio.run(data.instrument_facts("reliance"))
    assert facts["symbol"] == "RELIANCE" and facts["source"] == "KITE" and facts["configured"] is False
    assert facts["lot_size"] == 500 and facts["strike_step"] == 10.0 and facts["tick_size"] == 0.05
    assert facts["expiries"] == ["2026-10-27", "2026-11-24"]            # expired series and futures excluded
    assert facts["nearest_expiry"] == "2026-10-27" and facts["expiry_weekdays"] == ["Tuesday"]
    assert facts["config_mismatch"] == {} and facts["fetched_at"]


def test_index_facts_unchanged(data):
    facts = asyncio.run(data.instrument_facts("NIFTY"))
    assert facts["configured"] is True and facts["lot_size"] == 65 and facts["strike_step"] == 50.0
    assert facts["nearest_expiry"] == "2026-10-06"


@pytest.mark.parametrize("symbol", ["NOPE", "ONLYFUT"])
def test_unknown_or_option_less_symbol_is_missing(data, symbol):
    with pytest.raises(KiteError) as err:
        asyncio.run(data.instrument_facts(symbol))
    assert err.value.status == "MISSING" and "Kite NFO instrument list" in str(err.value)


def test_route_serves_stock_facts_and_404s_unknown(data, tmp_path):
    from fastapi.testclient import TestClient

    from insight_data.api import create_app
    from insight_data.snapshots import SnapshotStore
    client = TestClient(create_app(data=data, store=SnapshotStore(tmp_path / "s.db"), record=False))
    body = client.get("/api/instruments/M%26M").json()
    assert body["symbol"] == "M&M" and body["lot_size"] == 200 and body["strike_step"] == 50.0
    missing = client.get("/api/instruments/NOPE")
    assert missing.status_code == 404 and "NOPE" in missing.json()["detail"]


def test_orchestrator_parser_accepts_stock_facts(data):
    from orchestrator.instruments import parse_contract_facts
    payload = asyncio.run(data.instrument_facts("RELIANCE"))
    facts = parse_contract_facts("RELIANCE", payload, loaded_at=NOW, config=None)
    assert facts.lot_size == 500 and facts.strike_step == 10.0 and facts.nearest_expiry == "2026-10-27"
