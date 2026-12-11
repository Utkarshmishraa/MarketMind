"""Which stocks are yours, told to the news service (T-3109 / T-4079): symbols only; mood and company research follow
those stories. `push_watch_soon` sends them at most once per WATCH_SECONDS, in the background, from the stored holdings
snapshots (no Kite call), the open positions' underlyings of every registered Kite account and today's ideas; a part
whose read fails keeps its last good list, labelled with its read time.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

import httpx

import shared.session
from src.core.logging_config import get_logger
from src.services import ai_gateway, broker_positions

_log = get_logger("broker.news_watch", component="NEWS")   # shared.observability transport
IST = shared.session.IST
PUSH_TIMEOUT_SECONDS = 2.5
WATCH_SECONDS = 15 * 60       # the news service's run; the list changes slower than that
WATCH_RETRY_SECONDS = 60      # T-3870: a part still unread after a start-up is asked again after this
IDEAS_TIMEOUT_SECONDS = 2.0
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="news-watch")

_watch_lock = threading.Lock()
_watch_at = {"last": None}
_kept_parts: dict[str, tuple[list[str], datetime]] = {}   # part -> (its last good symbols, when they were read)
WATCH_PARTS = ("holdings", "positions", "ideas")
_READ_ERRORS = (httpx.HTTPError, OSError, ValueError, KeyError, AttributeError, TypeError,
                broker_positions.KiteUnconfigured, broker_positions.KiteSessionInvalid, broker_positions.KiteUnavailable)


def _idea_symbols() -> list[str]:
    from src.services.market_regime import _base_url

    today = datetime.now(IST).date().isoformat()
    response = httpx.get(f"{_base_url()}/api/ideas/list", params={"mode": "live", "limit": 100, "session": today},
                         timeout=IDEAS_TIMEOUT_SECONDS)
    response.raise_for_status()   # T-4079: a refused read is a failed read, never "no ideas today"
    items = response.json().get("items")
    out = []
    for item in items or []:
        if isinstance(item, dict):
            payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
            contract = payload.get("contract") if isinstance(payload.get("contract"), dict) else {}
            name = contract.get("underlying") or payload.get("underlying") or payload.get("symbol") or item.get("symbol")
            if isinstance(name, str) and name.strip():
                out.append(name.strip().upper())
    return out


def _accounts() -> tuple[str | None, ...]:
    """Every registered Kite account, the primary (None) first. T-4079 reopened (live 19 Nov 2026: 'Your names' empty
    while Account B held 13 stocks and had legs open on VBL and TECHM): holdings and positions were read for the
    primary account only, so on a machine with a second account its names never reached the list."""
    from src.services import kite_auth_service

    return (None, *kite_auth_service.other_accounts())


def _holding_symbols(account: str | None = None) -> list[str]:
    """One account's stored holdings (its own snapshot, no Kite call); None = the primary account."""
    from src.services.zerodha_service import _load_snapshot_holdings, _snapshot_path

    path = _snapshot_path() if account is None else _snapshot_path(account)
    if not path.exists():   # T-4079: no snapshot is a failed read, never "no holdings"
        raise FileNotFoundError("holdings snapshot")
    rows = _load_snapshot_holdings() if account is None else _load_snapshot_holdings(account)
    return [str(h.get("symbol")).strip().upper() for h in rows if h.get("symbol")]


def _position_symbols(account: str | None = None) -> list[str]:
    """T-4079: the underlyings of one account's open positions (an option's or future's stock or index, an equity's own
    symbol); None = the primary account."""
    body = broker_positions.positions() if account is None else broker_positions.positions(account=account)
    return [str(row["underlying"]).strip().upper() for row in body.get("open") or []
            if isinstance(row, dict) and isinstance(row.get("underlying"), str) and row["underlying"].strip()]


def _part_reads(part: str, given: Any) -> list[tuple[str, Any]]:
    """(kept-key, read) of one part: holdings and positions are one read per registered Kite account, each kept on its
    own, so one account's failed read never drops the other account's names; ideas is one read."""
    if given is not None:
        return [(part, given)]
    if part == "ideas":
        return [(part, _idea_symbols)]
    own = _holding_symbols if part == "holdings" else _position_symbols
    return [(part if account is None else f"{part}:{account}", (lambda a=account: own() if a is None else own(a)))
            for account in _accounts()]


def watch_list(*, holdings: Any = None, positions: Any = None, ideas: Any = None, now: datetime | None = None) -> dict:
    """Your stocks, your open positions' underlyings (every registered Kite account's) and today's ideas' stocks,
    symbols only. Returns {"symbols", "kept": [{"part", "as_of"}], "missing": [part]}: a failed read keeps its last good
    list (a part's `as_of` is its oldest kept read); a part is missing only when none of its reads ever answered."""
    wall = now or datetime.now(timezone.utc)
    symbols: set[str] = set()
    kept: list[dict] = []
    missing: list[str] = []
    given = {"holdings": holdings, "positions": positions, "ideas": ideas}
    for part in WATCH_PARTS:
        answered, kept_at = 0, []
        for key, read in _part_reads(part, given[part]):
            try:
                got = sorted(set(read()))
            except _READ_ERRORS as exc:
                _log.info("news_watch_read_failed part=%s reason=%s", key, type(exc).__name__)
                with _watch_lock:
                    last = _kept_parts.get(key)
                if last is not None:
                    symbols.update(last[0])
                    kept_at.append(last[1])
                continue
            with _watch_lock:
                _kept_parts[key] = (got, wall)
            symbols.update(got)
            answered += 1
        if kept_at:
            kept.append({"part": part, "as_of": min(kept_at).astimezone(timezone.utc).isoformat()})
        elif not answered:
            missing.append(part)
    return {"symbols": sorted(symbols), "kept": kept, "missing": missing}


def _push_watch() -> None:
    watch = watch_list()
    if watch["missing"]:
        # T-3870 (17 Nov: 'News watch read failed: ConnectError' at 03:37, 06:50, 08:02 and 11:02, each while ideas was
        # restarting): a part with no read yet leaves its names out of this list; the next push is WATCH_RETRY_SECONDS
        # away, not a whole WATCH_SECONDS
        with _watch_lock:
            _watch_at["last"] = time.monotonic() - (WATCH_SECONDS - WATCH_RETRY_SECONDS)
    if len(watch["missing"]) == len(WATCH_PARTS):
        _log.info("news_watch_not_sent reason=no_part_read")   # the news service keeps its last list
        return
    try:
        response = ai_gateway.request("POST", "/v1/news/briefings/watch",
                                      json={"symbols": watch["symbols"], "kept": watch["kept"]}, timeout=PUSH_TIMEOUT_SECONDS)
        if response.status_code != 200:
            _log.info("news_watch_refused status=%s", response.status_code)
    except Exception as exc:  # noqa: BLE001 - news service off: it keeps its last list, nothing else changes
        _log.info("news_watch_not_sent reason=%s", type(exc).__name__)


def push_watch_soon(clock=time.monotonic) -> bool:
    """A news read asks for this; one background push at most every WATCH_SECONDS. The read never waits for it."""
    if not ai_gateway.configured():
        return False
    with _watch_lock:
        if _watch_at["last"] is not None and clock() - _watch_at["last"] < WATCH_SECONDS:
            return False
        _watch_at["last"] = clock()
    _pool.submit(_push_watch)
    return True
