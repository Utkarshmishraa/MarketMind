"""Fail-closed F&O ban lookups for the paths that create or list NEW stock-derivative setups (signal gateway, idea
engine slow / staged passes, today's picks board). Same semantics and wording as the approval path
(`ideas/router.py` ban_status + `risk_gate._fo_ban`): a list not loaded for the day is UNKNOWN, never "not banned".

Market rule (primary source, checked 8 Oct 2026): SEBI Master Circular for Stock Exchanges and Clearing Corporations,
Chapter 5 "Exchange Traded Derivatives",
https://www.sebi.gov.in/sebi_data/commondocs/dec-2024/RE_Chapter%205%20-%20Exchange%20Traded%20Derivatives%20FINAL_1_p.pdf
- 3.3.2.1: the market wide position limit (MWPL) applies to single stock futures and stock options; when market wide
  open interest in a scrip exceeds 95% of its MWPL, from the next day members/clients "trade only to decrease their
  positions through offsetting positions", until open interest is back at 80% or below.
- 1.3.2.1 / 2.3.2.1: "There are no market wide position limits specified for index futures / index option contracts".
So the ban (and an unknown ban status) concerns stock derivatives only; callers exempt index underlyings.
Market rules come from primary sources, not from this comment (D-004): re-check the circular when it is revised.
"""
from __future__ import annotations

from datetime import date

# Index underlyings (no MWPL, never banned). risk.yaml idea_gate.ban_exempt_underlyings is the configured list; these
# defaults (the same names, plus the spot labels the engine uses) keep indices exempt when risk.yaml is unreadable, so
# an unreadable config can never turn an index idea into "ban status unknown".
DEFAULT_INDEX_UNDERLYINGS = frozenset({"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX",
                                       "BANKEX", "NIFTY 50", "NIFTY BANK", "NIFTY_50", "NIFTY_BANK"})


def index_underlyings() -> frozenset[str]:
    """risk.yaml ban_exempt_underlyings plus the defaults above (upper case)."""
    from orchestrator.ideas import risk_gate
    try:
        config, _ = risk_gate.load_config()
        listed = (config.get("idea_gate") or {}).get("ban_exempt_underlyings") or []
        return DEFAULT_INDEX_UNDERLYINGS | {str(s).upper().strip() for s in listed}
    except Exception:  # noqa: BLE001 - the defaults still exempt the indices
        return DEFAULT_INDEX_UNDERLYINGS


def trading_day(day: date) -> tuple[bool | None, str]:
    """Trading day from config/market_calendar.json (batch_scheduler's ExchangeCalendar). Returns (answer, note); an
    unreadable or unverified calendar answers None, which every caller treats as a (possibly) trading day: fail
    closed. Shared by the ban-list state check (ban_list_router) and today's picks."""
    try:
        from batch_scheduler.jobs import ExchangeCalendar, load_settings
        calendar = ExchangeCalendar(load_settings().calendar_file)
        if not calendar.verified(day):
            return None, f"not verified for {day.year}"
        return bool(calendar.is_trading_day(day)), ""
    except Exception as exc:  # noqa: BLE001
        return None, f"unreadable ({type(exc).__name__})"


def unknown_reason(day: date | str | None) -> str:
    """The approval gate's wording for an unloaded list (risk_gate._fo_ban), so every surface says the same thing."""
    return f"F&O ban list for {day if day else 'this day'} not loaded — ban status unknown"


def status(store, day: date | None) -> dict | None:
    """{"date", "loaded", "symbols"} for *day*; None when no ban store is configured (the gate is disabled, as
    before). Like the approval path, an unreadable store (or one without ``loaded()``) means unknown, never "not
    banned"."""
    if store is None or day is None:
        return None
    try:
        return {"date": day.isoformat(), "loaded": bool(store.loaded(day)),
                "symbols": frozenset(store.banned_symbols(day))}
    except Exception:  # noqa: BLE001 - fail closed
        return {"date": day.isoformat(), "loaded": False, "symbols": frozenset()}


def new_entry_block(ban: dict | None, symbol: str, indices: frozenset[str] | None = None) -> str | None:
    """Why no NEW stock-derivative setup may be created on *symbol* today, or None. Banned -> the ban; list not
    loaded -> unknown_reason (fail closed). Index underlyings are never blocked; no store configured -> None."""
    sym = str(symbol or "").upper().strip()
    if ban is None or sym in (indices if indices is not None else index_underlyings()):
        return None
    if sym in ban["symbols"]:
        return f"{sym} is in the F&O ban period (no new positions)"
    if not ban["loaded"]:
        return unknown_reason(ban["date"])
    return None
