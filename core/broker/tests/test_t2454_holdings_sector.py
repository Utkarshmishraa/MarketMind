"""T-2454 item 3: a holding's sector is the official NSE industry of the NIFTY 50 constituent list (the 'Industry' column
of NSE's ind_nifty50list.csv, through core/index_constituents.py, the shared dated copy) with its source named, and
"Sector not known" for any other stock. Old code: Kite holdings carry no sector, so every row said "Unknown" with no
source. Fixture list only; no Kite, no network."""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.services import holdings_sync_service as hs  # noqa: E402
from src.services import market_config  # noqa: E402
from src.services.market_data import dashboard_market  # noqa: E402

ROW = {"quantity": 10, "average_price": 100, "last_price": 110, "pnl": 100}


class _List:
    rows = ({"symbol": "INFY", "company": "Infosys Ltd.", "industry": "Information Technology", "isin": "X"},)
    industries = {"INFY": "Information Technology"}
    fetched_on = date(2026, 10, 1)
    source_url = "https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv"
    status = "FRESH"


class _Module:
    @staticmethod
    def load_nifty50():
        return _List()


def test_a_nifty50_holding_carries_its_official_industry_and_source(monkeypatch):
    monkeypatch.setattr(market_config, "get_industries", lambda: ({}, None))
    monkeypatch.setattr(dashboard_market, "_constituents", lambda: _Module())
    infy, other = hs._normalize_holdings([{**ROW, "tradingsymbol": "INFY"}, {**ROW, "tradingsymbol": "SHIPWAVES"}],
                                         "zerodha")
    assert infy["sector"] == "Information Technology"
    assert "ind_nifty50list.csv" in infy["sectorSource"] and "2026-10-01" in infy["sectorSource"]
    assert other["sector"] == "Sector not known" and other["sectorSource"] is None      # never a guess


def test_no_readable_list_means_every_sector_is_not_known(monkeypatch):
    def broken():
        raise OSError("no list")
    monkeypatch.setattr(dashboard_market, "_constituents", broken)
    monkeypatch.setattr(market_config, "get_industries", broken)
    row = hs._normalize_holdings([{**ROW, "tradingsymbol": "INFY"}], "zerodha")[0]
    assert row["sector"] == "Sector not known" and row["sectorSource"] is None and row["ltp"] == 110


def test_the_checked_in_list_names_an_industry_for_a_constituent():
    listing = dashboard_market._constituents().load_nifty50()
    assert listing.industries and all(listing.industries.values())


NIFTY500 = "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"


def test_a_holding_outside_the_nifty50_takes_its_nifty500_industry(monkeypatch):
    """Owner 16 Nov 2026: 10 of 13 holdings read "Sector not known" because only the NIFTY 50 list was read. The NIFTY
    500 list market_config already reads (NSE's same 'Industry' column) now fills the rest; the NIFTY 50 list wins
    where both name one; a stock in neither stays not known. Old code: FEDERALBNK read "Sector not known"."""
    wide = {"FEDERALBNK": "Financial Services", "INFY": "IT (other label)"}
    monkeypatch.setattr(market_config, "get_industries",
                        lambda: (wide, f"NSE NIFTY 500 constituent list, Industry ({NIFTY500}, 2026-11-16)"))
    monkeypatch.setattr(dashboard_market, "_constituents", lambda: _Module())
    fed, infy, other = hs._normalize_holdings([{**ROW, "tradingsymbol": s} for s in ("FEDERALBNK", "INFY", "SHIPWAVES")],
                                              "zerodha")
    assert fed["sector"] == "Financial Services" and "ind_nifty500list.csv" in fed["sectorSource"]
    assert infy["sector"] == "Information Technology" and "ind_nifty50list.csv" in infy["sectorSource"]
    assert other["sector"] == "Sector not known" and other["sectorSource"] is None


def test_the_nifty500_list_keeps_every_stocks_published_industry():
    rows = [{"symbol": "FEDERALBNK", "name": "The Federal Bank Ltd.", "industry": "FINANCIAL SERVICES",
             "industry_name": "Financial Services"},
            {"symbol": "NOIND", "name": "No Industry Ltd.", "industry": ""}]
    cfg = market_config._build_from_nifty500(rows)
    assert cfg.industries == {"FEDERALBNK": "Financial Services"}
