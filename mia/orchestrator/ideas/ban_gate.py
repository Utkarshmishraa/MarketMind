"""Fail-closed F&O ban lookups for the paths that create or list NEW stock-derivative setups (signal gateway, idea
engine slow / staged passes, today's picks board). Same semantics and wording as the approval path
(`ideas/router.py` ban_status + `risk_gate._fo_ban`): a list not loaded for the day is UNKNOWN, never "not banned".

Market rule (primary sources, re-read 17 Oct 2026, T-877; review: docs/reviews/2026-10/t877-citations-2026-10-17.md):
- SEBI circular SEBI/HO/MRD/TPD-1/P/CIR/2025/79, 29 May 2025, "Measures for Enhancing Trading Convenience and
  Strengthening Risk Monitoring in Equity Derivatives",
  https://www.sebi.gov.in/legal/circulars/may-2025/measures-for-enhancing-trading-convenience-and-strengthening-risk-monitoring-in-equity-derivatives_94293.html
  (PDF https://www.sebi.gov.in/sebi_data/attachdocs/may-2025/1748521484014.pdf), effective 1 Oct 2025 (para 6):
  5.2.3 MWPL for a single stock = lower of 15% of free float and 65x Average Daily Delivery Value, floor 10% of free
  float (recalculated every three months, 5.2.4; it replaces the old 20% of free float). 5.2.6: the end-of-day test is
  whether market wide Future Equivalent (delta-adjusted, FutEq) OI exceeds 95% of that MWPL. 5.3.2: during the ban
  period any trading must REDUCE the entity's FutEq OI on an end-of-day basis (a sign flip is not a reduction; a
  passive increase from price movement is not a breach). 5.4 (from 3 Nov 2025): exchanges also monitor MWPL
  utilisation at four random intraday snapshots (surveillance actions; the ban itself stays an end-of-day test).
- NSE circular NSE/SURV/71090 (Circular Ref. 849/2025), 31 Oct 2025, intraday MWPL monitoring SOP from 3 Nov 2025,
  https://nsearchives.nseindia.com/content/circulars/SURV71090.pdf (4 random snapshots a day, FutEq OI at security
  level, a terminal broadcast above 60% of MWPL).
- Unchanged by the 2025 circular, SEBI Master Circular for Stock Exchanges and Clearing Corporations, 30 Dec 2024,
  Chapter 5 "Exchange Traded Derivatives",
  https://www.sebi.gov.in/sebi_data/commondocs/dec-2024/RE_Chapter%205%20-%20Exchange%20Traded%20Derivatives%20FINAL_1_p.pdf
  3.3.2.1.2.3: "normal trading in the scrip shall be resumed after the open outstanding position comes down to 80% or
  below of the market wide position limit"; 1.3.2.1 / 2.3.2.1: "There are no market wide position limits specified
  for index futures / index option contracts".
- T-1548 (24 Oct 2026): no SEBI master circular newer than 30 Dec 2024 was found; NSE/CMTR/76170 (3 Sep 2026,
  https://nsearchives.nseindia.com/content/circulars/CMTR76170.pdf) still applies the 30 Dec 2024 master circular, and
  CIR/2025/79 restates only the 95 % entry test on a FutEq basis (5.2.6), not the 80 % exit. Nothing here depends on
  either: the ban comes from NSE's published list.
MarketMind never computes MWPL or OI: it reads NSE's published list (fo_secban.csv) for the trade date, so the 2025
method change needs no code change here. Blocking every NEW stock-derivative setup on a listed name matches 5.3.2
for a flat trader (any new position adds FutEq OI); offsetting trades on a position already held are not modelled.
So the ban (and an unknown ban status) concerns stock derivatives only; callers exempt index underlyings.
Market rules come from primary sources, not from this comment (D-004): re-check the circulars when they are revised.
"""
from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

# D-35 (user 9 Oct 2026 ~09:20, supersedes the ~01:05 "use the previous day's list" choice; re-review C-02): NSE
# publishes the list for trade date T on the evening of T-1, so the previous day's list cannot contain a stock that
# ENTERS the ban today. When today's list is not loaded, the most recent PREVIOUS trading day's loaded list (within
# FALLBACK_TRADING_DAYS) is shown for INFORMATION only, labelled "previous day's ban list (DD Mon) — today's not loaded
# yet" (basis PREVIOUS_DAY). It is never evidence that a stock is not banned: status() reports loaded False, so every
# gate fails closed for STOCK F&O ideas with PREVIOUS_DAY_BLOCK_REASON; index underlyings are unaffected. The automatic
# fetch keeps retrying; every call re-reads the store, so today's list applies as soon as it loads (no restart).
FALLBACK_TRADING_DAYS = 3
BASIS_TODAY, BASIS_PREVIOUS_DAY, BASIS_NONE = "TODAY", "PREVIOUS_DAY", "NONE"
PREVIOUS_DAY_BLOCK_REASON = "today's F&O ban list not loaded yet; yesterday's list shown for information"

# Index underlyings (no MWPL, never banned). risk.yaml idea_gate.ban_exempt_underlyings is the configured list; these
# defaults (the same names, plus the spot labels the engine uses) keep indices exempt when risk.yaml is unreadable, so
# an unreadable config can never turn an index idea into "ban status unknown".
# T-905 / SSOT-02: every alias form from the one index-name home (the old copy missed "NIFTY FIN SERVICE", T-896).
from market_contracts.kite_names import INDEX_ALIASES as DEFAULT_INDEX_UNDERLYINGS  # noqa: E402


def index_underlyings() -> frozenset[str]:
    """risk.yaml ban_exempt_underlyings plus the defaults above (upper case)."""
    from orchestrator.ideas import risk_gate
    try:
        config, _ = risk_gate.load_config()
        listed = (config.get("idea_gate") or {}).get("ban_exempt_underlyings") or []
        return DEFAULT_INDEX_UNDERLYINGS | {str(s).upper().strip() for s in listed}
    except Exception:  # noqa: BLE001 - the defaults still exempt the indices
        return DEFAULT_INDEX_UNDERLYINGS


_CALENDAR_CACHE: dict = {}


def _file_key(path: Path) -> tuple:
    try:
        st = path.stat()
        return str(path), st.st_mtime_ns, st.st_size
    except OSError:
        return str(path), None, None


def _calendar_file() -> Path:
    """The calendar path from config/batches.yaml, parsed again only when that file changes (path + mtime + size).
    T-1515 / T-1509: the walk below asks for up to 31 days per pass, and a full batches.yaml parse per day was 76 ms,
    ~75 % of a fast ideas pass when the day's ban list was not loaded. An unreadable config raises (not cached), so
    the caller still answers None (fail closed)."""
    from batch_scheduler.jobs import CONFIG_PATH, load_settings
    key = _file_key(Path(os.getenv("BATCH_SCHEDULER_CONFIG") or CONFIG_PATH))
    if _CALENDAR_CACHE.get("config_key") != key:
        calendar_file = load_settings().calendar_file
        _CALENDAR_CACHE.update(config_key=key, calendar_file=calendar_file)
    return _CALENDAR_CACHE["calendar_file"]


def _exchange_calendar():
    """batch_scheduler's ExchangeCalendar, re-read when config/market_calendar.json changes (path + mtime), so the
    previous-trading-day walk does not reload the file for every day it looks at."""
    from batch_scheduler.jobs import ExchangeCalendar
    path = _calendar_file()
    try:
        key = (str(path), path.stat().st_mtime_ns)
    except OSError:
        key = (str(path), None)
    if _CALENDAR_CACHE.get("key") != key:
        _CALENDAR_CACHE.update(key=key, calendar=ExchangeCalendar(path))
    return _CALENDAR_CACHE["calendar"]


def trading_day(day: date) -> tuple[bool | None, str]:
    """Trading day from config/market_calendar.json (batch_scheduler's ExchangeCalendar). Returns (answer, note); an
    unreadable or unverified calendar answers None, which every caller treats as a (possibly) trading day: fail
    closed. Shared by the ban-list state check (ban_list_router) and today's picks."""
    try:
        answer = _exchange_calendar().is_trading_day(day)   # T-956: market_schedule's tri-state (pending special: False)
        if answer is None:
            return None, f"not verified for {day.year}"
        return answer, ""
    except Exception as exc:  # noqa: BLE001
        return None, f"unreadable ({type(exc).__name__})"


def previous_trading_days(day: date, count: int = FALLBACK_TRADING_DAYS,
                          calendar: Callable[[date], tuple[bool | None, str]] | None = None) -> list[date]:
    """The *count* trading days before *day* (newest first), from the market calendar (weekends and exchange holidays
    skipped). A day the calendar cannot answer for (None) is counted as a trading day: that only shortens the window,
    so the fallback never reaches further back than FALLBACK_TRADING_DAYS real trading days (fail closed)."""
    read = calendar or trading_day
    out: list[date] = []
    cursor = day
    for _ in range(31):
        if len(out) >= count:
            break
        cursor -= timedelta(days=1)
        answer, _note = read(cursor)
        if answer is not False:
            out.append(cursor)
    return out


def previous_day_label(basis_date: date | str) -> str:
    """The one wording every surface shows for the information-only previous-day list (user 9 Oct 2026, D-35)."""
    d = basis_date if isinstance(basis_date, date) else date.fromisoformat(str(basis_date))
    return f"previous day's ban list ({d.day:02d} {d:%b}) — today's not loaded yet"


def fallback_day(store, day: date, calendar: Callable[[date], tuple[bool | None, str]] | None = None) -> date | None:
    """The most recent previous trading day (within FALLBACK_TRADING_DAYS) with a loaded list, or None (shown for
    information only, D-35)."""
    for prev in previous_trading_days(day, calendar=calendar):
        if store.loaded(prev):
            return prev
    return None


def unknown_reason(day: date | str | None) -> str:
    """The approval gate's wording for an unloaded list (risk_gate._fo_ban), so every surface says the same thing."""
    return f"F&O ban list for {day if day else 'this day'} not loaded — ban status unknown"


def status(store, day: date | None, calendar: Callable[[date], tuple[bool | None, str]] | None = None) -> dict | None:
    """{"date", "loaded", "symbols", "basis", "basis_date", "label", "information_only"} for *day*; None when no ban
    store is configured (the gate is disabled, as before). basis TODAY: today's list, loaded True. basis PREVIOUS_DAY
    (D-35, user 9 Oct 2026): today's is not loaded; the most recent previous trading day's list (within
    FALLBACK_TRADING_DAYS) is returned in symbols with its label for INFORMATION only, and loaded is False, so every
    gate fails closed for stock F&O. basis NONE: nothing usable, loaded False -> unknown, fail closed. Like the
    approval path, an unreadable store (or one without ``loaded()``) means unknown, never "not banned"."""
    if store is None or day is None:
        return None
    try:
        if store.loaded(day):
            return {"date": day.isoformat(), "loaded": True, "symbols": frozenset(store.banned_symbols(day)),
                    "basis": BASIS_TODAY, "basis_date": day.isoformat(), "label": None, "information_only": False}
        prev = fallback_day(store, day, calendar)
        if prev is not None:   # D-35: information only, never evidence -> loaded False (fail closed)
            return {"date": day.isoformat(), "loaded": False, "symbols": frozenset(store.banned_symbols(prev)),
                    "basis": BASIS_PREVIOUS_DAY, "basis_date": prev.isoformat(), "label": previous_day_label(prev),
                    "information_only": True}
        return {"date": day.isoformat(), "loaded": False, "symbols": frozenset(store.banned_symbols(day)),
                "basis": BASIS_NONE, "basis_date": None, "label": None, "information_only": False}
    except Exception:  # noqa: BLE001 - fail closed
        return {"date": day.isoformat(), "loaded": False, "symbols": frozenset(), "basis": BASIS_NONE,
                "basis_date": None, "label": None, "information_only": False}


def new_entry_block(ban: dict | None, symbol: str, indices: frozenset[str] | None = None) -> str | None:
    """Why no NEW stock-derivative setup may be created on *symbol* today, or None. Today's list: banned -> the ban.
    Only the previous day's list (D-35) -> PREVIOUS_DAY_BLOCK_REASON, whether or not the name is on it. Nothing
    loaded -> unknown_reason (fail closed). Index underlyings are never blocked; no store configured -> None."""
    sym = str(symbol or "").upper().strip()
    if ban is None or sym in (indices if indices is not None else index_underlyings()):
        return None
    if ban.get("basis") == BASIS_PREVIOUS_DAY:
        return PREVIOUS_DAY_BLOCK_REASON + (f" ({sym} is on the {ban['basis_date']} list)" if sym in ban["symbols"] else "")
    if sym in ban["symbols"]:
        return f"{sym} is in the F&O ban period (no new positions)" + (f" — {ban['label']}" if ban.get("label") else "")
    if not ban["loaded"]:
        return unknown_reason(ban["date"])
    return None
