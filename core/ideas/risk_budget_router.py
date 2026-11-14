"""GET /api/ideas/risk-budget, GET /api/ideas/risk-day and POST /api/ideas/risk-budget/size
(T-323, T-400). Read-only, information only: no enforcement, no order, no broker write.

The capital base comes from the server's read-only Kite margins route over loopback (T-400.1; the route refuses LAN and
phone requests and returns only opening_balance, live_balance, collateral, fetched_at, source). The day's first read
is frozen (ideas/capital_snapshot.py). The daily budget reads the user's own legs from the Trade Tracker. Every
unknown is UNAVAILABLE with a reason; nothing is invented.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from ideas import capital_snapshot, clock as clk, risk_budget as rb, room_today
from shared.contracts import risk_config
from shared.contracts import daily_budget, kite_session
from ideas.loopback_url import is_internal_service_url as _loopback, service_client, within
from ideas.read_flights import KeptAnswers
from shared.observability.service_token import service_headers

log = logging.getLogger(__name__)
_SERVER_REASONS = {"SESSION_INVALID": "Kite session not valid on this machine today",
                   "KITE_NOT_CONFIGURED": "Kite is not configured on this machine",
                   "KITE_MARGINS_UNAVAILABLE": "Kite did not return margins"}
_state: dict[str, Any] = {"tracker_url": None, "repository": None, "market_data_url": None}


async def fetch_margins(cfg: dict) -> tuple[dict | None, str | None]:
    """(normalised margins, None) or (None, reason). Loopback services only; anything else is ignored, not called."""
    url = (cfg.get("equity") or {}).get("source_url")
    if not _loopback(url):
        return None, "Kite margins unavailable: risk_budget.equity.source_url is not a loopback URL"
    # In the isolated Compose network, 127.0.0.1 refers to this container.
    # Validate the configured value above, then use the server's private service DNS.
    if os.getenv("MARKETMIND_DOCKER_NETWORK") == "1":
        url = "http://broker:8000/kite/margins"
    async def call(timeout: float):   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
        async with service_client(timeout) as client:
            return await client.get(url)
    try:
        timeout = rb._num((cfg.get("equity") or {}).get("timeout_seconds")) or 3.0
        response = await within(call(timeout), timeout)
        if response.status_code != 200:
            try:
                code = str(response.json().get("detail") or "")
            except ValueError:
                code = ""
            return None, f"Kite margins unavailable: {_SERVER_REASONS.get(code, f'MarketMind server HTTP {response.status_code}')}"
        return capital_snapshot.margins_from_body(response.json())
    except Exception as exc:  # noqa: BLE001 - unknown capital is a valid answer, never a number
        log.warning("risk_budget_margins_unavailable error=%s", type(exc).__name__)
        return None, f"Kite margins unavailable: MarketMind server unreachable ({type(exc).__name__})"


_ORDER_MARGIN_REASONS = {"SESSION_INVALID": "Kite session not valid on this machine today",
                         "KITE_NOT_CONFIGURED": "Kite is not configured on this machine (a development PC never logs in)",
                         "KITE_ORDER_MARGIN_UNAVAILABLE": "Kite did not return the margin (busy, rate-limited or an error)"}
ORDER_MARGIN_PATH = "/api/kite/order-margin"   # T-2518: market-data, the one Kite caller (was the server's route)
DERIVATIVE_EXCHANGES = frozenset({"NFO", "BFO", "MCX", "CDS", "BCD"})


def order_product(exchange: str, kind: str, side: str) -> str:
    """The Kite product a margin is calculated for (segment-generic): derivatives NRML (carry margin, the larger of the
    two, so the figure is never understated); cash equity CNC to buy, MIS to sell (a cash short is intraday only)."""
    if exchange in DERIVATIVE_EXCHANGES or kind in ("OPTION", "FUTURE"):
        return "NRML"
    return "CNC" if side == "BUY" else "MIS"


async def fetch_order_margin(cfg: dict, *, exchange: str | None, tradingsymbol: str | None, side: str, quantity: int,
                             kind: str, price: float | None) -> dict:
    """T-2509: {per_lot, as_of, source} from Kite's margin calculation for ``quantity`` (one lot), or
    {per_lot: None, reason}. T-2518: asked of market-data (``_state["market_data_url"]``, the decisions service's
    validated INSIGHT_DATA_BASE_URL), which makes every Kite call; nothing is invented when Kite cannot answer (logged
    out, a development PC, rate limit)."""
    if not exchange or not tradingsymbol:
        return {"per_lot": None, "reason": "the contract's exchange and trading symbol are not given, so Kite's margin "
                                           "calculation cannot be asked"}
    base = _state.get("market_data_url")
    if not base:
        return {"per_lot": None, "reason": "the market-data URL is not configured, so Kite's margin calculation cannot "
                                           "be asked"}
    params = {"exchange": exchange.upper(), "tradingsymbol": tradingsymbol, "side": side, "quantity": quantity,
              "product": order_product(exchange.upper(), kind, side)}
    if price is not None:
        params["price"] = price

    async def call(timeout: float):
        async with service_client(timeout) as client:
            return await client.get(f"{base}{ORDER_MARGIN_PATH}", params=params,
                                    headers={**service_headers(),   # T-3511: market-data asks the token
                                             "X-MarketMind-Caller": "orchestrator"})   # T-1313: who used the Kite budget
    try:
        timeout = rb._num((cfg.get("equity") or {}).get("timeout_seconds")) or 3.0
        response = await within(call(timeout), timeout)
        if response.status_code != 200:
            try:
                code = str(response.json().get("detail") or "")
            except ValueError:
                code = ""
            return {"per_lot": None, "reason": _ORDER_MARGIN_REASONS.get(code, f"market-data HTTP {response.status_code}")}
        body = response.json()
    except Exception as exc:  # noqa: BLE001 - an unknown margin is a valid answer, never a number
        log.warning("risk_budget_order_margin_unavailable error=%s", type(exc).__name__)
        return {"per_lot": None, "reason": f"market-data unreachable ({type(exc).__name__})"}
    total = rb._num(body.get("total")) if isinstance(body, dict) else None
    if total is None or total <= 0:
        return {"per_lot": None, "reason": "Kite's margin calculation returned no total"}
    return {"per_lot": round(total, 2), "as_of": body.get("fetched_at"), "source": body.get("source"),
            "product": params["product"]}


# Perf sweep 30 Oct (T-2213 risk-budget, T-2316 / T-2022 risk-day: 0.5-1.1 s in the session, 30-40 ms alone; the same
# budget is read by the Desk watch, the card sizing, the premarket plan and the personal summary): every read asked the
# server for the Kite margins and the Tracker for the personal positions on the request path, so each read waited for
# both round trips (and, whenever the server's 10 s margins cache had expired, for Kite itself). The answers are now kept
# (read_flights.KeptAnswers, one per source): inside the keep window a read uses the kept answer; inside the serve-stale
# window it is used at once while ONE background read replaces it; older or missing, the read waits as before. A failed
# read is never kept (the unknown stays unknown, with its reason); a failed background read keeps the last good answer.
# The margins answer carries its own fetched_at (shown as live_cash_as_of), so its age is always on screen. Technical
# windows (no trading value): keep = the server's own margins cache (10 s) / the old positions memo (2 s); serve stale =
# one minute for the live cash (the frozen day base never comes from here, see snapshot_once) / the 30 s the Inbox's
# guardrail read already keeps the same positions for. ADVISORY only (D-006): no gate reads these.
MARGINS_KEEP_S = 10.0
MARGINS_SERVE_STALE_S = 60.0
POSITIONS_KEEP_S = 2.0
POSITIONS_SERVE_STALE_S = 30.0
KEPT_MARGINS = KeptAnswers(lambda: clk.monotonic(), lambda: MARGINS_KEEP_S, lambda: MARGINS_SERVE_STALE_S, 4,
                           on_error=lambda exc: log.warning("risk_budget_margins_refresh_failed error=%s",
                                                            type(exc).__name__))
KEPT_POSITIONS = KeptAnswers(lambda: clk.monotonic(), lambda: POSITIONS_KEEP_S, lambda: POSITIONS_SERVE_STALE_S, 4,
                             on_error=lambda exc: log.warning("risk_budget_positions_refresh_failed error=%s",
                                                              type(exc).__name__))


class _Unavailable(Exception):
    """An upstream read with no usable answer: its reason is returned, nothing is kept."""


async def kept_margins(cfg: dict) -> tuple[dict | None, str | None]:
    """fetch_margins through KEPT_MARGINS (see above); (margins copy, None) or (None, reason)."""
    async def build() -> dict:
        margins, reason = await fetch_margins(cfg)
        if margins is None:
            raise _Unavailable(reason)
        return margins
    try:
        _how, margins = await KEPT_MARGINS.read((cfg.get("equity") or {}).get("source_url"), None, None, build)
    except _Unavailable as exc:
        return None, str(exc)
    return dict(margins), None


async def current_budget(now: datetime | None = None) -> tuple[dict, dict]:
    """(risk_budget config, budget body) from today's frozen Kite base and this read's live cash. Read only (T-948): the
    day's first read is stored by snapshot_worker; before it has, the base shown is the read the worker will store."""
    cfg = risk_config.load_config()
    now = now or clk.now()
    margins, reason = await kept_margins(cfg)
    # T-530 (9 Oct stalls): the snapshot SQLite read runs in a worker thread, never on the event loop.
    cap = await asyncio.to_thread(capital_snapshot.capital, cfg, margins, reason, now)
    return cfg, rb.build_budget(cfg, cap, reason)


SNAPSHOT_RETRY_S = 60.0    # until today's first read is stored
SNAPSHOT_IDLE_S = 300.0    # once it is, and between checks while no read is due (the next IST day needs a new one)


async def snapshot_once(now: datetime | None = None) -> bool:
    """T-948: the WRITER of the day's capital snapshot (the first usable Kite margins read at or after the pre-open),
    moved off GET /risk-budget. Returns True when today's row is stored. A stored day costs no margins read, and so
    does every moment no read is due (G6 #7: before the pre-open, a weekend, a holiday, an UNKNOWN day)."""
    now = now or clk.now()
    if capital_snapshot.stored_today(now):
        return True
    if not capital_snapshot.read_due(now):
        return False
    margins, _reason = await fetch_margins(risk_config.load_config())
    if margins is None:
        return False
    await asyncio.to_thread(capital_snapshot.record, margins, now)
    return capital_snapshot.stored_today(now)


def snapshot_wait(now: datetime, done: bool) -> float:
    """Seconds to the next snapshot pass: a minute while a read is due and not stored; to today's pre-open (at most
    SNAPSHOT_IDLE_S) before it; SNAPSHOT_IDLE_S once stored or while the market is shut (those checks call nothing)."""
    if done:
        return SNAPSHOT_IDLE_S
    if capital_snapshot.read_due(now):
        return SNAPSHOT_RETRY_S
    to_preopen = capital_snapshot.seconds_to_preopen(now)
    return SNAPSHOT_IDLE_S if to_preopen is None else max(1.0, min(SNAPSHOT_IDLE_S, to_preopen))


async def snapshot_worker(sleep=None) -> None:
    """Supervised loop (api.py lifespan): snapshot_once every minute from the pre-open until stored, then every five
    minutes; off a trading day and before the pre-open it checks the clock only (snapshot_wait)."""
    sleep = sleep or clk.sleep
    while True:
        try:
            done = await snapshot_once()
            wait = snapshot_wait(clk.now(), done)
        except Exception:  # noqa: BLE001 - one failed pass never stops the loop; unknown stays unknown
            log.warning("capital_snapshot_pass_failed", exc_info=True)
            wait = SNAPSHOT_RETRY_S
        await sleep(wait)


def legs_from_tracker(body: Any) -> tuple[list[dict] | None, str | None]:
    """The Tracker's per-leg risk inputs (status=all body). None + reason when unusable (never an empty, clean day)."""
    if not isinstance(body, dict) or not isinstance(body.get("items"), list):
        return None, "unexpected Trade Tracker response"
    legs = []
    book = kite_session.book_account().id
    # committee review 13 Nov 2026 (action 8): the Tracker's protective-hedge groups (trades.hedges.group_of, the figures
    # Trades shows) ride on their legs, so day_facts counts a pair once at its own loss at the stop
    groups = {g["id"]: g for g in body.get("hedges") or [] if isinstance(g, dict) and g.get("id")}
    for item in body["items"]:
        # T-3432: Room today and the risk day are the main book's (its Kite margins); a tracked account's legs never
        # add to its used loss
        if not isinstance(item, dict) or kite_session.item_account(item) != book:
            continue
        inputs = item.get("risk_inputs")
        if not isinstance(inputs, dict):
            return None, f"the Tracker sent no risk inputs for {item.get('name') or item.get('tradingsymbol')}"
        group = groups.get((item.get("hedge") or {}).get("group")) if isinstance(item.get("hedge"), dict) else None
        if group is not None and inputs.get("status") == "OPEN":
            inputs = {**inputs, "hedge": {"group": group["id"], "at_stop": group.get("at_stop"), "label": group.get("label")}}
        legs.append(inputs)
    return legs, None


def day_scope() -> dict:
    """Committee review 13 Nov 2026 (action 6): whose legs the risk day covers, named on the header's "at stops" total
    and Room today: ``scope`` = the main book's account (kite_session.account_meta: id, letter, label, role; never a key),
    served only when more than one account is registered (one account needs no name)."""
    if len(kite_session.ACCOUNTS) < 2:
        return {}
    return {"scope": kite_session.account_meta(kite_session.book_account().id)}


POSITIONS_TIMEOUT_S = 5.0


async def fetch_positions(tracker_url: str | None) -> tuple[Any, str | None]:
    """The Tracker personal positions body (status=all), or (None, reason), through KEPT_POSITIONS (one risk-day read's
    legs and T-1320 loss pattern use the same body). The read is the monitor's one Tracker positions read (T-1381 shared
    TLS client, the ~170 KB parse off the event loop, T-2263: an identical read in flight is joined)."""
    if not tracker_url:
        return None, "Trade Tracker not configured"
    from ideas.ideas import monitor

    async def build() -> Any:
        try:
            with monitor.shared_tracker_read():
                body, reason = await within(monitor.tracker_positions(tracker_url, POSITIONS_TIMEOUT_S),
                                            POSITIONS_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001 - unknown is shown as unknown
            raise _Unavailable(f"Trade Tracker unreachable ({type(exc).__name__})") from exc
        if body is None:
            raise _Unavailable(reason)
        return body
    try:
        _how, body = await KEPT_POSITIONS.read(tracker_url, None, None, build)
    except _Unavailable as exc:
        return None, str(exc)
    return body, None


async def fetch_legs(tracker_url: str | None) -> tuple[list[dict] | None, str | None]:
    body, reason = await fetch_positions(tracker_url)
    return (None, reason) if reason else legs_from_tracker(body)


async def fetch_closed_trade_nets(tracker_url: str | None, day: str) -> tuple[list[dict] | None, str | None]:
    """Read the Tracker's exact closed-trade net for one session; never estimate a carried leg's old charges."""
    if not tracker_url:
        return None, "Trade Tracker not configured"
    if not _loopback(tracker_url):
        return None, "Trade Tracker URL is not a loopback address"
    async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
        async with service_client(5) as client:
            return await client.get(f"{tracker_url.rstrip('/')}/api/trades/personal/closed",
                                    params={"from": day, "to": day})
    try:
        response = await within(call(), 5)
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict) or not isinstance(body.get("items"), list):
            return None, "unexpected Trade Tracker closed-trades response"
        return [{key: item.get(key) for key in ("id", "net_pnl", "net_pnl_reason")}
                for item in body["items"] if isinstance(item, dict)], None
    except Exception as exc:  # noqa: BLE001 - unknown net is never replaced with today's charges
        return None, f"Trade Tracker closed-trades read failed ({type(exc).__name__})"


def account_view(budget: dict) -> dict:
    """T-837 (owner 16 Oct: no balance on Trades): the Kite cash already read for the risk budget (read-only
    GET /user/margins/equity via the server), with its read time; UNAVAILABLE with the reason, never a guess."""
    cap = budget.get("capital") or {}
    cash = rb._num(budget.get("live_cash"))
    return {"live_cash": cash, "live_cash_as_of": cap.get("live_cash_as_of"),
            "opening_balance": rb._num(cap.get("opening_balance")),
            "source": "Kite margins (equity segment), read-only",
            "unavailable": None if cash is not None else ((budget.get("unavailable") or {}).get("live_cash")
                                                          or "Kite live cash unknown")}


def day_block(budget: dict, legs: list[dict] | None, reason: str | None, costs: dict | None = None) -> dict:
    out = daily_budget.compute(budget.get("one_r"), budget.get("daily_limit_r"), legs,
                               costs if costs is not None else rb.load_costs(), reason, budget.get("equity"))
    used_reason = out.get("unavailable", {}).get("used")
    if used_reason and legs:
        for leg in legs:
            if not isinstance(leg, dict) or rb._num(leg.get("realised_gross")) is not None:
                continue
            detail = leg.get("realised_reason")
            if not isinstance(detail, str) or not detail.strip():
                continue
            label = leg.get("name") or ("a closed leg" if leg.get("status") == "CLOSED" else "an open leg")
            generic = f"realised P&L unknown on {label} (no fills)"
            if generic in used_reason:
                used_reason = used_reason.replace(generic, f"realised P&L unknown on {label} ({detail.strip()})")
        out["unavailable"]["used"] = used_reason
    out["as_of"] = clk.now().isoformat()
    out["sources"] = {"one_r": "removed (T-882): no personal risk percent",
                      "legs": "Trade Tracker personal positions (fills basis, today IST)",
                      "charges": "fills (actual) and config/costs.yaml (modelled exit at the stop)"}
    return out


async def budget_and_legs(tracker_url: str | None) -> tuple[dict, dict, list[dict] | None, str | None]:
    """(cfg, budget, legs, legs reason): the server's Kite margins read and the Tracker positions read run AT THE SAME
    TIME. T-1684 (perf probe 24 Oct: risk-day 647-876 ms on the System page): they ran one after the other, so a read
    after the margins cache (10 s) and the positions memo (2 s) expired waited for both round trips in turn."""
    (cfg, budget), (legs, reason) = await asyncio.gather(current_budget(), fetch_legs(tracker_url))
    return cfg, budget, legs, reason


async def risk_day_body() -> dict:
    """The GET /api/ideas/risk-day body: today's day block, the Kite cash, the loss pattern and the Room against your
    own daily-loss limit. One read for the route and (T-3612) the Desk's Strategy ideas' fits-budget LABEL; advisory
    only (D-006): nothing reading it blocks, sizes or suppresses anything."""
    # T-3563 / T-3564 (perf probe 14 Nov 05:55-07:56 IST: risk-day 0.6-2.4 s, 7.9 s on 13 Nov, while the other reads
    # of the same pages took under 200 ms): the legs and the loss pattern each read the Tracker positions, and a
    # failed read is never kept, so while the Tracker did not answer one risk-day read waited for it twice in turn.
    # One positions read now feeds both (the margins read still runs beside it, T-1684).
    (_, budget), (body, why) = await asyncio.gather(current_budget(), fetch_positions(_state.get("tracker_url")))
    legs, reason = (None, why) if why else legs_from_tracker(body)
    from ideas import guardrails   # T-1320 / T-1321: today's ADVISORY loss pattern (never blocks, D-006)
    pattern = guardrails.day_pattern(guardrails.load(), body, clk.now(), why)
    day = day_block(budget, legs, reason)
    # T-2509: today's loss against your own daily-loss limit; advisory only (D-006), it never blocks anything
    limit = await asyncio.to_thread(room_today.read_limit, _state.get("repository"))
    return {**day, "account": account_view(budget), "pattern": pattern, **day_scope(),
            "room_today": room_today.room(limit, day, pattern)}


async def budget_fit_inputs() -> dict:
    """T-3612: what the Desk's Strategy ideas compare a setup with for their ADVISORY fits-budget word (D-006: a label
    on the card, never a gate, size or suppression): today's Room ({state, left, reason}) and the Kite free cash."""
    body = await risk_day_body()
    room = body.get("room_today") or {}
    return {"room": {k: room.get(k) for k in ("state", "left", "limit", "reason")},
            "free_cash": (body.get("account") or {}).get("live_cash")}


def build_router(repository=None, tracker_url: str | None = None, market_data_url: str | None = None) -> APIRouter:
    if repository is not None:
        capital_snapshot.bind(repository)
    _state["tracker_url"] = tracker_url
    _state["repository"] = repository
    _state["market_data_url"] = market_data_url   # T-2518: the Kite margin calculation (validated by ideas.config)
    router = APIRouter()

    @router.get("/api/ideas/risk-budget")
    async def risk_budget():
        return (await current_budget())[1]

    @router.get("/api/ideas/risk-day")
    async def risk_day():
        return await risk_day_body()

    @router.get("/api/ideas/ui-prefs/day-loss")
    async def day_loss_limit():
        """T-2509: your own daily-loss limit (rupees; null = no limit), warning only (D-006)."""
        return await asyncio.to_thread(room_today.read_limit, _state["repository"])

    @router.post("/api/ideas/ui-prefs/day-loss")
    async def set_day_loss_limit(body: dict = Body(...)):
        """T-2509: set (or clear with null) your own daily-loss limit. Changes the Desk's Room today colour only."""
        if _state["repository"] is None:
            raise HTTPException(503, "the settings store is not available")
        try:
            return await asyncio.to_thread(room_today.set_limit, _state["repository"], body.get("value"),
                                           str(body.get("source") or "System"))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.get("/api/ideas/personal/closed-trades")
    async def closed_trade_nets(date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$")):
        items, reason = await fetch_closed_trade_nets(_state["tracker_url"], date)
        if items is None:
            log.warning("risk_day_closed_trades_unavailable reason=%s", reason)
        safe_items = [{key: item.get(key) for key in ("id", "net_pnl", "net_pnl_reason")}
                      for item in (items or []) if isinstance(item, dict)]
        return {"available": items is not None, "date": date, "items": safe_items, "reason": reason,
                "source": "Trade Tracker date-filtered closed trades (fills basis); read-only"}

    @router.post("/api/ideas/risk-budget/size")
    async def size(body: dict = Body(...)):
        cfg, budget = await current_budget()   # idea_sizing reads no day figure (T-882), so no Tracker read here
        g = lambda k: body.get(k)  # noqa: E731
        targets = g("targets") if isinstance(g("targets"), list) else ([g("target1")] if rb._num(g("target1")) else [])
        kind, side = str(g("kind") or "OPTION").upper(), str(g("side") or "BUY").upper()
        lot_size = int(g("lot_size")) if rb._num(g("lot_size")) else None
        margin = None
        if not (kind == "OPTION" and side == "BUY") and lot_size and lot_size > 0:
            # T-2509: option selling, futures and shorts: the margin one lot needs (Kite's calculation, one idea)
            exchange, symbol = g("exchange"), g("tradingsymbol")
            margin = await fetch_order_margin(cfg, exchange=exchange if isinstance(exchange, str) else None,
                                              tradingsymbol=symbol if isinstance(symbol, str) else None, side=side,
                                              quantity=lot_size, kind=kind, price=rb._num(g("entry")))
        return rb.idea_sizing(budget, cfg, entry=rb._num(g("entry")), stop=rb._num(g("stop")), lot_size=lot_size,
                              lots=rb._num(g("lots")), targets=[t for t in targets if rb._num(t) is not None],
                              kind=kind, side=side,
                              t1_rate=rb._num(g("t1_rate")), n=int(g("n")) if rb._num(g("n")) else None,
                              hit_rate_lb=rb._num(g("hit_rate_lb")),
                              spread=rb._num(g("spread")), rr_basis=str(g("rr_basis") or "t1").lower(), margin=margin,
                              symbol=g("tradingsymbol") if isinstance(g("tradingsymbol"), str) else None)

    return router
