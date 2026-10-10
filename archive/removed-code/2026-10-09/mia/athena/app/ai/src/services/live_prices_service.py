# T-370 (D-007), 9 Oct 2026: code REMOVED from mia/athena/app/ai/src/services/live_prices_service.py because nothing calls it (call-graph check:
# no reference in mia/, aiad/, scripts/, deploy/, tests/). Kept here per the user rule; restore by pasting the
# block back at the original line. See archive/removed-code/2026-10-09/README.md.
# This file is an archive fragment, not an importable module.


# --- _build_instrument_keys (was mia/athena/app/ai/src/services/live_prices_service.py:110) ---
def _build_instrument_keys(holdings: list[dict]) -> dict[str, str]:
    """
    Build exchange:symbol keys for each holding.
    Returns {instrument_key: symbol} mapping.
    """
    keys: dict[str, str] = {}
    for h in holdings:
        sym = h.get("symbol", "").upper()
        if not sym:
            continue
        exchange = h.get("exchange", "NSE").upper()
        if exchange not in ("NSE", "BSE"):
            exchange = "NSE"
        keys[f"{exchange}:{sym}"] = sym
    return keys
