from __future__ import annotations

import csv
import io

NIFTY50_SYMBOLS = frozenset(
    {
        "ADANIENT",
        "ADANIPORTS",
        "APOLLOHOSP",
        "ASIANPAINT",
        "AXISBANK",
        "BAJAJ-AUTO",
        "BAJFINANCE",
        "BAJAJFINSV",
        "BEL",
        "BHARTIARTL",
        "CIPLA",
        "COALINDIA",
        "DRREDDY",
        "EICHERMOT",
        "ETERNAL",
        "GRASIM",
        "HCLTECH",
        "HDFCBANK",
        "HDFCLIFE",
        "HEROMOTOCO",
        "HINDALCO",
        "HINDUNILVR",
        "ICICIBANK",
        "INDUSINDBK",
        "INFY",
        "ITC",
        "JIOFIN",
        "JSWSTEEL",
        "KOTAKBANK",
        "LT",
        "M&M",
        "MARUTI",
        "MAXHEALTH",
        "NESTLEIND",
        "NTPC",
        "ONGC",
        "POWERGRID",
        "RELIANCE",
        "SBILIFE",
        "SBIN",
        "SHRIRAMFIN",
        "SUNPHARMA",
        "TATACONSUM",
        "TATASTEEL",
        "TCS",
        "TECHM",
        "TITAN",
        "TRENT",
        "ULTRACEMCO",
        "WIPRO",
    }
)


def parse_nifty50_constituents(csv_text: str) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(csv_text))
    rows: list[dict[str, str]] = []
    seen: set[str] = set()

    for row in reader:
        normalized = {
            str(key or "").strip().upper().replace("_", " "): str(value or "").strip()
            for key, value in row.items()
            if key
        }
        symbol = (normalized.get("SYMBOL") or "").upper()
        company = normalized.get("COMPANY NAME") or normalized.get("NAME OF COMPANY") or ""
        if not symbol or symbol in seen:
            continue
        seen.add(symbol)
        rows.append(
            {
                "symbol": symbol,
                "companyName": company or symbol,
                "exchange": "NSE",
                "assetType": "STOCK",
            }
        )

    if not 45 <= len(rows) <= 50:
        raise ValueError(f"Expected 45-50 NIFTY 50 constituents, got {len(rows)}")
    return rows
