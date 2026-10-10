# T-370 (D-007), 9 Oct 2026: code REMOVED from mia/athena/app/ai/src/services/ticker_intelligence_service.py because nothing calls it (call-graph check:
# no reference in mia/, aiad/, scripts/, deploy/, tests/). Kept here per the user rule; restore by pasting the
# block back at the original line. See archive/removed-code/2026-10-09/README.md.
# This file is an archive fragment, not an importable module.


# --- _fetch_kite_equities (was mia/athena/app/ai/src/services/ticker_intelligence_service.py:561) ---
def _fetch_kite_equities() -> list[dict]:
    """
    Build the ticker universe from Zerodha's instrument list, but include
    only normal equity stocks. ETFs, mutual funds, bonds, REITs, InvITs,
    indices and other non-stock instruments are excluded.
    """
    from src.services import offline_data_store as _ods

    rows: list[dict] = []

    # Process BSE first, NSE second: for cross-listed alpha symbols (same tradingsymbol
    # in both files), NSE wins the last-write and ticker_universe.exchange = 'NSE'.
    for exch in ("BSE", "NSE"):
        if not _ods.instruments_are_fresh(exch):
            _ods.download_instruments(exch)

        instruments = _ods.load_instruments(exch)

        for inst in instruments:
            symbol = str(inst.get("symbol", "")).strip().upper()
            company = str(inst.get("companyName", "")).strip().upper()

            if not symbol:
                continue

            if _is_excluded_non_equity_instrument(symbol, company):
                continue

            rows.append(inst)

    return rows


# --- _build_live_alert_message (was mia/athena/app/ai/src/services/ticker_intelligence_service.py:2782) ---
def _build_live_alert_message(symbol: str, signal: str, confidence: float, snapshot: dict, gate_status: str) -> str:
    if isinstance(snapshot, dict) and snapshot and not snapshot.get("error"):
        try:
            message = f"{symbol}: {_build_evidence_snippet(snapshot, signal, confidence)}"
        except Exception:
            message = f"{symbol}: {signal} ({confidence * 100:.0f}%)."
    else:
        message = f"{symbol}: {signal} ({confidence * 100:.0f}%)."
    if gate_status == "downgraded":
        message = f"{message} Partial gate: downgraded to watch for confirmation."
    return message[:400]
