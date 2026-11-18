"""Ideas router: GET /api/ideas/paper-today (T-3068), the session's paper trades for Backtest > Paper. A light read: the
rows are the Desk's kept session list (no store read of its own), the prices the display quote read that never waits,
the costs the paper ledger's one cost call (ideas/ideas/paper_today.py). Read only, PAPER only: no personal data."""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from datetime import timedelta
from types import SimpleNamespace

from fastapi import APIRouter, HTTPException, Request

from ideas import clock as clk
from ideas.http_perf import off_loop_json
from ideas.ideas import liquidity, paper_today
from ideas.ideas.store_schema import LATEST_SESSION
from shared.contracts.ideas_params import QuoteAgeNotConfigured, quote_max_age_seconds
from ideas.paper_ledger import cost_base, equity_notional, load_costs_config

_log = logging.getLogger(__name__)


def _costs(session: str | None) -> tuple[dict | None, dict | None]:
    """(costs.yaml, the session's paper cost basis). An unreadable file: (None, None), the rows then say so."""
    try:
        return load_costs_config(), cost_base(session)
    except Exception as exc:  # noqa: BLE001 - a broken cost file never fakes a rupee figure
        _log.warning("paper_today_costs_unavailable error=%s", type(exc).__name__)
        return None, None


def _closed_fills(store, items: list[dict], session: str | None, costs_cfg: dict | None) -> dict:
    """T-3132 (finding 5): {idea_id: {entry_fill, exit_fill}} of the session's closed ideas, from the session outcomes read
    model, the same fills the evening's ledger stores. Closed fills do not change, so each is resolved once a session; an
    unreadable tape or store leaves the row on card prices, labelled by price_result, never a blocked read.

    T-3222 (paper-today p95 1.76 s in session): every read after an idea closed (a new closed id, then for two tape
    windows while its exit fill was young) waited for a whole-session outcomes build (up to 2,000 ideas with their events,
    the stop tape). Only the session's first resolution waits now; later ones run behind the read, one at a time, and the
    read answers the fills resolved so far (a row not resolved yet is priced at the card and says so)."""
    ids = frozenset(i.get("idea_id") for i in items if paper_today.state_of(i) == paper_today.CLOSED)
    if not ids or not session:
        return {}
    with _FILLS_LOCK:
        if _FILLS_HELD.get("session") != session:
            _FILLS_HELD.clear()
            _FILLS_HELD.update(session=session, fills={}, young={}, tried=None, running=False)
        due = ids != _FILLS_HELD["tried"] or bool(_FILLS_HELD["young"])
        first = _FILLS_HELD["tried"] is None
        behind = due and not first and not _FILLS_HELD["running"]
        if behind:
            _FILLS_HELD["running"] = True
    if due and first:
        _resolve_fills(store, session, ids, costs_cfg)
    elif behind:
        _start_behind(store, session, ids, costs_cfg)
    with _FILLS_LOCK:
        return {**_FILLS_HELD.get("fills", {}), **_FILLS_HELD.get("young", {})}


def _resolve_fills(store, session: str, ids: frozenset, costs_cfg: dict | None, behind: bool = False) -> None:
    """One whole-session outcomes build: closed fills settled past two tape windows are kept for the session, younger
    ones are asked again on a later read."""
    from datetime import date

    from ideas import session_outcomes
    try:
        report = session_outcomes.build(store, date.fromisoformat(session), costs_cfg, limit=2000)
    except Exception as exc:  # noqa: BLE001 - the card still shows, at the card's prices and saying so
        _log.warning("paper_today_fills_unavailable error=%s", type(exc).__name__)
        report = None
    with _FILLS_LOCK:
        if behind and _FILLS_HELD.get("session") == session:
            _FILLS_HELD["running"] = False
        if report is None or _FILLS_HELD.get("session") != session:
            return
        held, young = _FILLS_HELD["fills"], _FILLS_HELD["young"]
        young.clear()
        settled_before = clk.now() - timedelta(seconds=2 * session_outcomes.STOP_TAPE_WINDOW_S)
        for row in report["items"]:
            if row.get("idea_id") in ids and (row.get("exit_fill") or {}).get("price") is not None:
                fills = {"entry_fill": row.get("entry_fill"), "exit_fill": row.get("exit_fill")}
                # the first quote after a just-closed exit may not be on the tape yet: asked again on a later read
                closed_at = session_outcomes.parse_aware(row.get("exit_at"))
                (held if closed_at is not None and closed_at < settled_before else young)[row["idea_id"]] = fills
        _FILLS_HELD["tried"] = ids


_FILLS_HELD: dict = {}
_FILLS_LOCK = threading.Lock()

# T-3390 (live 12 Nov: 56 open stock rows "no price"): the open cash stock rows are valued from the shared NSE quote
# batch (market-data /api/market/quotes: the engine stream's book, else one background Kite REST refresh), at most 50
# names a request. Kept per symbol: in session for the option quote TTL; off-market a price cannot change, so a kept
# price stands for the session and is never asked again. A name with no answer yet says why and is asked on a later read.
_STOCKS_HELD: dict = {"session": None, "quotes": {}}


async def _fetch_stock_quotes(names: list[str]) -> dict:
    """{SYMBOL: (Kite quote | None, reason | None)} of one market-data quote batch; never raises."""
    from ideas.loopback_url import caller_headers, market_data_url, service_client
    out: dict = {}
    for start in range(0, len(names), 50):     # the route's own limit: at most 50 NSE names a request
        chunk = names[start:start + 50]
        try:
            async with service_client(liquidity.EQUITY_QUOTE_TIMEOUT_S, headers=caller_headers("orchestrator-paper-today")) as client:
                r = await client.get(f"{market_data_url()}/api/market/quotes",
                                     params=[("symbols", f"NSE:{s}") for s in chunk])
            r.raise_for_status()
            body = r.json()
        except Exception as exc:  # noqa: BLE001 - the row says the price could not be read, never a made-up one
            out.update({s: (None, f"the stock price could not be read ({type(exc).__name__})") for s in chunk})
            continue
        quotes, pending = body.get("quotes") or {}, set(body.get("pending") or [])
        for s in chunk:
            quote = quotes.get(f"NSE:{s}")
            out[s] = ((quote, None) if isinstance(quote, dict) else
                      (None, "the stock price is still being fetched" if f"NSE:{s}" in pending
                       else "no stock price was returned for it"))
    return out


async def _stock_quotes(symbols: list[str], session: str | None, quiet: bool) -> dict:
    """The kept NSE quotes of the open stock rows, asked again only when missing or (in session) older than the TTL."""
    if not symbols:
        return {}
    held = _STOCKS_HELD
    if held["session"] != session:
        held.update(session=session, quotes={})
    tick = clk.monotonic()
    due = [s for s in symbols if s not in held["quotes"] or held["quotes"][s][0][0] is None
           or (not quiet and tick - held["quotes"][s][1] > liquidity._ttl())]
    if due:
        for s, answer in (await _fetch_stock_quotes(due)).items():
            held["quotes"][s] = (answer, tick)
    return {s: held["quotes"][s][0] for s in symbols if s in held["quotes"]}


def _equity_notional() -> float | None:
    try:
        return equity_notional()
    except Exception as exc:  # noqa: BLE001 - the stock rows then say their size is not configured
        _log.warning("paper_today_equity_size_unavailable error=%s", type(exc).__name__)
        return None


def _max_age() -> float:
    try:
        return quote_max_age_seconds()
    except QuoteAgeNotConfigured:
        return 0.0   # fails closed: every in-session stock price reads old


def _setup_names() -> dict[str, str]:
    """T-3406 / owner 16 Nov 2026: {family: name} from the stored definitions: the My strategy setups
    (config/my_strategies.yaml), the options lane's scenarios (ideas.yaml option_lane.scenarios, as SCENARIO_<id>) and
    the family register's labels (config/family_basis.yaml). An unreadable file gives none of its names; every other
    family is named by paper_today.family_names from the stored idea or its id."""
    from ideas import family_evidence, runtime_switches
    from ideas.ideas import my_strategies
    from shared.contracts.ideas_params import load_params
    names: dict[str, str] = {}
    readers = (lambda: {f: str(fam["label"]) for f, fam in family_evidence.load_basis()["families"].items()
                        if isinstance(fam, dict) and fam.get("label")},
               lambda: {f"SCENARIO_{sid}": str(e["name"]) for sid, e in runtime_switches._entries(load_params()).items()
                        if e.get("name")},
               lambda: {s.family: s.name for s in my_strategies.parse_file().strategies if s.name})
    for read in readers:
        try:
            names.update(read())
        except Exception as exc:  # noqa: BLE001 - one unreadable file: its families take the derived name
            _log.warning("paper_today_names_unreadable error=%s", type(exc).__name__)
    return names


def _start_behind(store, session: str, ids: frozenset, costs_cfg: dict | None) -> None:
    threading.Thread(target=_resolve_fills, args=(store, session, ids, costs_cfg, True), daemon=True,
                     name="paper-today-fills").start()


def register(router: APIRouter, ctx: SimpleNamespace) -> None:
    kept: dict = {"body": None, "items": []}   # the kept list body and its parse: parsed once per body

    @router.get("/api/ideas/paper-today")
    @off_loop_json
    async def paper_today_read(request: Request):
        try:
            body = await ctx.desk_session_list(request)
            if body is not kept["body"]:
                items = (await asyncio.to_thread(json.loads, body)).get("items") or []
                kept.update(body=body, items=items)
            items = kept["items"]
            session = await asyncio.to_thread(ctx.live.resolve_session, LATEST_SESSION)
            costs_cfg, base = await asyncio.to_thread(_costs, session)
            quotes = await liquidity.prefetch_contract_quotes(paper_today.open_contracts(items), wait=False)
            fills = await asyncio.to_thread(_closed_fills, ctx.live, items, session, costs_cfg)
            quiet = liquidity.quiet_since(clk.now()) is not None
            stocks = await _stock_quotes(paper_today.open_stocks(items), session, quiet)
            notional, max_age, names = await asyncio.to_thread(lambda: (_equity_notional(), _max_age(), _setup_names()))
        except Exception as exc:  # noqa: BLE001 - the card says the read failed; nothing else depends on it
            _log.warning("paper_today_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Paper trades unavailable; check Operations.") from exc
        now = clk.now()
        return paper_today.build_body(items, quotes, session, costs_cfg, base, now, liquidity.quiet_since(now) is not None,
                                      clk.today().isoformat(), fills, stocks, notional, max_age, names)
