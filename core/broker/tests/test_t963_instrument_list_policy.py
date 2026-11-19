"""T-963 (T-912 #10): the Kite instrument list has one reader and one cache policy in the server.

instrument_catalogue.instrument_catalogue fetches the Insight dump once per exchange and IST day, refetches on an
explicit refresh, carries as_of / ist_day, and never serves an earlier day's list as today's. The offline copy is
labelled with its date. No other server module fetches the dump. All rows below are SIMULATED test data.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
import pytest

from src.services import instrument_catalogue as ic
from src.services import candle_sync, data_fetcher, offline_data_store
from src.services.market_data import dashboard_market

SRC = Path(__file__).resolve().parents[1] / "src"

ROWS = {  # SIMULATED rows in the Insight /api/market/instruments shape
    "NSE": [{"instrument_token": "256265", "tradingsymbol": "NIFTY 50", "name": "", "segment": "INDICES",
             "instrument_type": "EQ", "lot_size": "0", "tick_size": "0"},
            {"instrument_token": "738561", "tradingsymbol": "RELIANCE", "name": "RELIANCE INDUSTRIES",
             "segment": "NSE", "instrument_type": "EQ", "lot_size": "1", "tick_size": "0.05"}],
    "BSE": [{"instrument_token": "128083204", "tradingsymbol": "RELIANCE", "name": "RELIANCE INDUSTRIES",
             "segment": "BSE", "instrument_type": "EQ", "lot_size": "1", "tick_size": "0.05"}],
}


@pytest.fixture()
def dump(monkeypatch):
    calls: list[str] = []
    state = {"fail": False, "day": "2026-10-19"}

    def fetch(exchange, client=None):
        calls.append(exchange)
        if state["fail"]:
            raise ic.InstrumentsUnavailable("Insight data instrument list unreadable (ConnectError)")
        return list(ROWS[exchange])

    monkeypatch.setattr(ic, "_fetch_catalogue", fetch)
    monkeypatch.setattr(ic, "_ist_day", lambda: state["day"])
    return calls, state


def test_every_reader_shares_one_fetch_per_exchange_and_day(dump):
    calls, _ = dump
    first = ic.instrument_catalogue("NSE")
    assert first["ist_day"] == "2026-10-19" and first["as_of"] and first["source"] == ic.INSTRUMENT_SOURCE
    assert ic.instrument_rows("NSE") is first["rows"]
    assert ic.instruments_for(None, "NSE", {})[738561]["tradingsymbol"] == "RELIANCE"
    assert ic.symbol_index("NSE", "EQ")["RELIANCE"] == 738561
    assert data_fetcher._equity_tokens("NSE")["RELIANCE"] == 738561
    catalogue = dashboard_market.catalogue()
    assert [r["symbol"] for r in catalogue["indices"] if r.get("exchange") != "BSE"] == ["NIFTY 50"]   # T-4008: plus the BSE rows
    assert catalogue["as_of"] == first["as_of"]          # the list's own fetch time, not this call's
    assert calls == ["NSE"]


def test_explicit_refresh_refetches_and_reports_its_label(dump):
    calls, _ = dump
    ic.instrument_rows("NSE")
    label = ic.refresh_instruments("NSE")
    assert calls == ["NSE", "NSE"]
    assert label["exchange"] == "NSE" and label["ist_day"] == "2026-10-19" and label["count"] == 2
    assert ic.instrument_cache_status()[0]["is_today"] is True


def test_next_day_refetches_and_an_older_list_is_never_served_as_today(dump):
    calls, state = dump
    ic.instrument_rows("NSE")
    state["day"], state["fail"] = "2026-10-21", True   # the next session (20 Oct is a holiday: Monday's list holds)
    with pytest.raises(ic.InstrumentsUnavailable):
        ic.instrument_rows("NSE")
    assert ic.instruments_for(None, "NSE", {}) == {}     # fields stay null; yesterday's dump is not used
    assert "NSE" not in ic._instrument_cache
    assert calls == ["NSE", "NSE"]                         # the repeat failure is short-circuited, not refetched
    state["fail"] = False
    assert ic.instrument_catalogue("NSE", refresh=True)["ist_day"] == "2026-10-21"


def test_a_failure_is_not_cached_as_a_list(dump):
    calls, state = dump
    state["fail"] = True
    with pytest.raises(ic.InstrumentsUnavailable):
        ic.instrument_rows("BSE")
    state["fail"] = False
    assert ic.instrument_rows("BSE", refresh=True)[0]["tradingsymbol"] == "RELIANCE"
    assert calls == ["BSE", "BSE"]


def test_offline_copy_is_dated_and_not_today_after_the_day_changes(dump, tmp_path, monkeypatch):
    _, state = dump
    monkeypatch.setattr(offline_data_store, "_DATA_DIR", tmp_path)
    monkeypatch.setattr(offline_data_store, "_INST_NSE", tmp_path / "instruments_nse.json")
    monkeypatch.setattr(offline_data_store, "_INST_BSE", tmp_path / "instruments_bse.json")
    assert offline_data_store.download_instruments("NSE") is True
    saved = json.loads((tmp_path / "instruments_nse.json").read_text(encoding="utf-8"))
    assert saved["savedAt"] == "2026-10-19" and saved["asOf"] == ic.instrument_catalogue("NSE")["as_of"]
    assert offline_data_store.instrument_cache_label("NSE")["isToday"] is True
    assert offline_data_store._inst_fresh("NSE") is True
    state["day"] = "2026-10-20"
    label = offline_data_store.instrument_cache_label("NSE")
    assert label["isToday"] is False and label["savedAt"] == "2026-10-19"
    assert "not today's list" in label["label"]
    assert offline_data_store._inst_fresh("NSE") is False and offline_data_store.instruments_are_fresh("NSE") is False


def test_candle_token_uses_todays_list_and_the_offline_copy_only_when_unreadable(dump, tmp_path, monkeypatch):
    _, state = dump
    monkeypatch.setattr(candle_sync, "_HOLDINGS_SNAPSHOT", tmp_path / "missing.json")
    offline_hits: list[tuple[str, str]] = []
    monkeypatch.setattr(offline_data_store, "get_instrument_token",
                        lambda symbol, exchange="NSE": offline_hits.append((symbol, exchange)) or 111)
    assert candle_sync._instrument_token_for("RELIANCE") == 738561
    assert offline_hits == []
    ic._instrument_cache.clear()
    state["fail"] = True
    assert candle_sync._instrument_token_for("RELIANCE") == 111
    assert offline_hits == [("RELIANCE", "NSE")]


def test_no_other_server_module_fetches_the_instrument_dump():
    """Guard: only instrument_catalogue.py names the Insight instrument endpoint, and nothing calls a second client."""
    offenders = []
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if path.name != "instrument_catalogue.py" and "/api/market/instruments" in text:
            offenders.append(f"{path.relative_to(SRC)}: names /api/market/instruments")
        if re.search(r"insight_data_client\.instruments\b", text):
            offenders.append(f"{path.relative_to(SRC)}: calls insight_data_client.instruments")
    assert offenders == []
    from src.services import insight_data_client
    assert not hasattr(insight_data_client, "instruments")


def test_the_real_reader_validates_the_insight_contract(monkeypatch):
    def respond(request):
        return httpx.Response(200, json={"provider": "OTHER", "exchange": "NSE", "instruments": []})
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(ic.InstrumentsUnavailable):
            ic._fetch_catalogue("NSE", client)
