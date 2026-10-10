# T-370 (D-007), 9 Oct 2026: code REMOVED from mia/athena/app/ai/src/services/recommendation_service.py because nothing calls it (call-graph check:
# no reference in mia/, aiad/, scripts/, deploy/, tests/). Kept here per the user rule; restore by pasting the
# block back at the original line. See archive/removed-code/2026-10-09/README.md.
# This file is an archive fragment, not an importable module.


# --- _current_price_and_atr (was mia/athena/app/ai/src/services/recommendation_service.py:50) ---
def _current_price_and_atr(symbol: str) -> tuple[float, float]:
    """Pull current price + ATR from the ticker_universe cache (no network call)."""
    ensure_wealth_schema()
    try:
        with connect_db() as conn:
            row = conn.execute(
                "SELECT last_confidence FROM ticker_universe WHERE symbol = ?",
                (symbol.upper(),),
            ).fetchone()
    except Exception:
        row = None
    # We don't store ATR in ticker_universe yet; fall back to live yfinance call
    return _fetch_live_price_atr(symbol)
