"""
Macro Data Collector — Phase 4.

Collects key macro data points (Crude Oil, DXY, USD/INR, Gold, Nifty 50)
using yfinance and persists them to the macro_events table.

Runs as a scheduled worker (hourly).  No API keys required.
All data from public yfinance feeds — consistent with existing codebase usage.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from src.services.wealth_db import connect_db, ensure_wealth_schema

# Yahoo Finance tickers for macro indicators
_MACRO_TICKERS: list[dict] = [
    {"subtype": "CRUDE_OIL",    "ticker": "CL=F",      "label": "Crude Oil (WTI)"},
    {"subtype": "DXY",          "ticker": "DX-Y.NYB",  "label": "US Dollar Index"},
    {"subtype": "USDINR",       "ticker": "USDINR=X",  "label": "USD/INR"},
    {"subtype": "GOLD",         "ticker": "GC=F",       "label": "Gold (Comex)"},
    {"subtype": "NIFTY50",      "ticker": "^NSEI",      "label": "Nifty 50"},
    {"subtype": "SENSEX",       "ticker": "^BSESN",     "label": "BSE Sensex"},
    {"subtype": "VIX_INDIA",    "ticker": "^NSEBANK",   "label": "Bank Nifty"},
]


def collect_macro() -> list[dict]:
    """
    Fetch latest values for all macro indicators and persist to DB.
    Returns a list of event dicts that were persisted.
    """
    ensure_wealth_schema()
    results: list[dict] = []
    now_iso = datetime.now(timezone.utc).isoformat()

    try:
        from src.services.market_data import suppress_yf_output
        import yfinance as yf
    except ImportError:
        return results

    events: list[dict] = []
    for item in _MACRO_TICKERS:
        try:
            with suppress_yf_output():
                df = yf.Ticker(item["ticker"]).history(period="5d", auto_adjust=True)
            if df is None or df.empty:
                continue
            current  = float(df["Close"].iloc[-1])
            prev     = float(df["Close"].iloc[-2]) if len(df) >= 2 else current
            chg_pct  = ((current - prev) / prev * 100) if prev != 0 else 0.0
            events.append({
                "event_type":  "MACRO",
                "subtype":     item["subtype"],
                "value":       round(current, 4),
                "value_text":  f"{item['label']}: {round(current, 2)}",
                "change_pct":  round(chg_pct, 4),
                "note":        f"Δ {round(chg_pct, 2)}%",
                "captured_at": now_iso,
            })
        except Exception:
            continue

    if events:
        with connect_db() as conn:
            conn.executemany(
                """
                INSERT INTO macro_events
                    (captured_at, event_type, subtype, value, value_text, change_pct, note)
                VALUES (:captured_at, :event_type, :subtype, :value, :value_text, :change_pct, :note)
                """,
                events,
            )
            conn.commit()
        results = events

    return results


def get_latest_macro() -> list[dict]:
    """Return the most recent value for each macro subtype."""
    ensure_wealth_schema()
    with connect_db() as conn:
        rows = conn.execute(
            """
            SELECT m.subtype, m.value, m.value_text, m.change_pct, m.note, m.captured_at
            FROM macro_events m
            JOIN (
                SELECT subtype, MAX(captured_at) AS max_at
                FROM macro_events WHERE event_type = 'MACRO'
                GROUP BY subtype
            ) latest ON latest.subtype = m.subtype AND latest.max_at = m.captured_at
            ORDER BY m.subtype
            """
        ).fetchall()
    return [
        {"subtype": r[0], "value": r[1], "label": r[2],
         "changePct": r[3], "note": r[4], "capturedAt": r[5]}
        for r in rows
    ]
