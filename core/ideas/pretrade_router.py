"""T-3757: GET /api/ideas/pretrade?contract=<trading code>&lots=<n>&stop=<price>: the check before you trade
(ideas/pretrade.py) for one option contract, from reads the service already makes: the Kite instrument list in memory
(watch catalogue), the contract's quote through the one quote reader (ideas/ideas/liquidity.py), today's Room
(risk_budget_router.budget_fit_inputs), the stored F&O ban list and the event check. Read-only and information only:
no advice, no approval, no block, no order. Owner only at the front door (it carries today's Room).
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Awaitable, Callable

from fastapi import APIRouter, Body, HTTPException, Query

from ideas import clock as clk, pretrade, pretrade_record

log = logging.getLogger(__name__)
_EXCHANGE_PREFIX = re.compile(r"^[A-Z]{2,4}:")


def normalise_code(text: str) -> str:
    """'nfo:nifty26n2425000ce ' -> 'NIFTY26N2425000CE' (the form contract_search's exact-code rule accepts)."""
    code = str(text or "").upper().strip()
    if _EXCHANGE_PREFIX.match(code):
        code = code.split(":", 1)[1]
    return re.sub(r"\s+", "", code)


def find_row(rows: list[dict] | None, code: str) -> dict | None:
    """The unexpired option row of the instrument list with this trading code (the catalogue holds unexpired options)."""
    return next((r for r in rows or [] if str(r.get("symbol") or "").upper() == code
                 and r.get("option_type") in ("CE", "PE") and r.get("expiry")), None)


def quote_block(answer: dict | None) -> dict | None:
    """The raw two-sided book of one quote answer ({bid, ask, as_of}), whatever its age: the check labels an old one."""
    leg = (answer or {}).get("leg") if isinstance(answer, dict) else None
    if not isinstance(leg, dict):
        return None
    from shared.contracts.numeric import finite_number as num
    block = {"bid": num(leg.get("bidprice")), "ask": num(leg.get("askPrice")),
             "as_of": leg.get("timestamp") or answer.get("timestamp")}
    if isinstance(answer.get("depth"), dict):   # T-4087: Kite's five levels (REST quotes only; a streamed quote has none)
        block["depth"] = answer["depth"]
    return block


async def _default_quote(row: dict) -> tuple[dict | None, str | None]:
    """The contract's quote through the one quote reader: the stream or cache at once, else one waiting read."""
    from ideas.ideas import liquidity
    contract = {"tradingsymbol": row["symbol"], "instrument_token": row.get("instrument_token"),
                "underlying": row.get("underlying"), "strike": row.get("strike"), "option_type": row.get("option_type"),
                "expiry": row.get("expiry"), "lot_size": row.get("lot_size"), "exchange": row.get("exchange")}
    symbol = row["symbol"]
    shown = (await liquidity.prefetch_contract_quotes([contract], wait=False)).get(symbol) or (None, None)
    if shown[0] is not None:
        return shown
    return (await liquidity.prefetch_contract_quotes([contract])).get(symbol) or (None, "no quote was returned")


def _default_judge(row: dict, answer: dict) -> dict:
    """The app's liquidity judgement of the quote (build_quote on a one-row chain; risk.yaml option_quality limits)."""
    from ideas.ideas import liquidity
    from shared.contracts import risk_rules
    limits = (risk_rules.load_config()[0] or {}).get("option_quality") or {}
    contract = {"tradingsymbol": row["symbol"], "strike": row.get("strike"), "option_type": row.get("option_type"),
                "lot_size": row.get("lot_size")}
    return liquidity.build_quote(liquidity.chain_from_contract_quote(answer, str(row.get("underlying") or "")),
                                 contract, limits)


async def _default_room() -> dict:
    from ideas.risk_budget_router import budget_fit_inputs
    return (await budget_fit_inputs()).get("room") or {}


def _default_max_age() -> float | None:
    from shared.contracts.ideas_params import QuoteAgeNotConfigured, quote_max_age_seconds
    try:
        return quote_max_age_seconds()
    except QuoteAgeNotConfigured:
        return None


def _default_vol(row: dict, now) -> tuple[dict | None, str | None]:
    """T-4087: the expiry's option chain from market-data (index underlyings only): its spot, parity value, at-the-money IV
    (CE and PE averaged) and the recorded session ATM IVs for the percentile. (None, why) when not read."""
    import httpx

    from ideas.loopback_url import market_data_url
    from shared.contracts import market_data_client as mdc
    from shared.contracts.kite_names import index_root
    from shared.contracts.numeric import finite_number as num
    from shared.contracts.option_facts import load_config
    name = str(row.get("underlying") or "").upper()
    if not index_root(name):
        return None, "market-data builds option chains for index underlyings only"
    base = market_data_url()
    try:
        with httpx.Client(timeout=httpx.Timeout(4.0, connect=1.0), headers={"X-MarketMind-Caller": "ideas-pretrade"}) as client:
            chain = client.get(f"{base}/api/market/option-chain/{name}", params={"expiry": str(row["expiry"])[:10]})
            chain.raise_for_status()
            hist = client.get(mdc.atm_iv_history_url(base), params={"symbol": name, "before": now.date().isoformat()})
            days = (hist.json() or {}).get("days") or [] if hist.status_code == 200 else []
        body = chain.json()
    except (httpx.HTTPError, ValueError) as exc:
        return None, f"the option chain could not be read ({type(exc).__name__})"
    history = [float(x["atm_iv"]) for x in days if isinstance(x, dict) and num(x.get("atm_iv")) is not None]
    atm_row = next((r for r in body.get("strikes") or [] if num(r.get("strikePrice")) == num(body.get("atm_strike"))), {})
    ivs = [v for v in (num((atm_row.get(side) or {}).get("impliedVolatility")) for side in ("CE", "PE")) if v]
    cfg = load_config()
    spot = num(body.get("spot_price"))
    smile = []   # each strike's implied volatility on its out-of-the-money side (the call above the spot, the put below)
    for r in body.get("strikes") or []:
        k = num(r.get("strikePrice"))
        v = num((r.get("CE" if spot and k and k >= spot else "PE") or {}).get("impliedVolatility"))
        if k and v:
            smile.append([k, v])
    return {"spot": spot, "iv_spot": num(body.get("iv_spot")), "smile": smile,
            "atm_iv_pct": sum(ivs) / len(ivs) if ivs else None, "history": history,
            "min_days": int(cfg["iv_history"]["min_days"]), "rate": cfg["model"]["risk_free_rate"],
            "as_of": body.get("timestamp")}, None


async def _default_rules(row: dict, now) -> tuple[dict | None, str | None]:
    """T-4087: your own advisory rules for opening this contract: ideas.guardrails.evaluate over the trades service's
    positions (read over HTTP: ideas never imports trades)."""
    from ideas import guardrails
    from ideas.risk_budget_router import fetch_positions
    from shared.contracts import trades_client
    cfg = await asyncio.to_thread(guardrails.load)
    if cfg.get("enabled") is not True:
        return None, "your advisory rules are switched off (core/config/guardrails.yaml)"
    positions, why = await fetch_positions(trades_client.base_url() or None)
    block = guardrails.evaluate(cfg, positions, now, why, card={"underlying": row.get("underlying"),
                                                                "option_type": row.get("option_type")})
    return block, why


def _default_events(row: dict, now) -> dict:
    from datetime import date
    from ideas.ideas.event_check import for_card
    return for_card(underlying=row.get("underlying"), kind="OPTION", expiry=date.fromisoformat(str(row["expiry"])[:10]),
                    horizon=None, now=now)


def build_router(catalogue: Callable[[], Awaitable[list[dict]]], ban_store: Any, *,
                 quote_fn: Callable[[dict], Awaitable[tuple[dict | None, str | None]]] | None = None,
                 judge_fn: Callable[[dict, dict], dict] | None = None,
                 room_fn: Callable[[], Awaitable[dict]] | None = None,
                 events_fn: Callable[[dict, Any], dict] | None = None,
                 max_age_fn: Callable[[], float | None] | None = None,
                 now_fn: Callable[[], Any] | None = None,
                 vol_fn: Callable[[dict, Any], tuple[dict | None, str | None]] | None = None,
                 rules_fn: Callable[[dict, Any], Awaitable[tuple[dict | None, str | None]]] | None = None,
                 record_store: Any = None) -> APIRouter:
    """``catalogue``: the watch catalogue reader (WatchMarket.catalogue); ``ban_store``: the BanListStore. The other
    readers default to the service's own and are replaced by fakes in tests."""
    router = APIRouter()
    quote_fn, judge_fn = quote_fn or _default_quote, judge_fn or _default_judge
    room_fn, events_fn = room_fn or _default_room, events_fn or _default_events
    max_age_fn, now_fn = max_age_fn or _default_max_age, now_fn or clk.now
    vol_fn, rules_fn = vol_fn or _default_vol, rules_fn or _default_rules

    async def room_read() -> tuple[dict | None, str | None]:
        try:
            return await room_fn(), now_fn().isoformat()
        except Exception as exc:   # noqa: BLE001 - an unread Room is a line that says so, never a number
            log.warning("pretrade_room_unread error=%s", type(exc).__name__)
            return {"reason": f"today's Room could not be read ({type(exc).__name__})"}, None

    async def quote_read(row: dict) -> tuple[dict | None, str | None, dict | None]:
        try:
            answer, reason = await quote_fn(row)
        except Exception as exc:   # noqa: BLE001 - an unread quote is a line that says so
            log.warning("pretrade_quote_unread error=%s", type(exc).__name__)
            return None, f"the quote could not be read ({type(exc).__name__})", None
        if not isinstance(answer, dict):
            return None, reason or "no quote was returned", None
        try:
            judged = judge_fn(row, answer)
        except Exception as exc:   # noqa: BLE001
            log.warning("pretrade_judge_failed error=%s", type(exc).__name__)
            judged = {"verdict": "NO_QUOTE", "reasons": [f"the liquidity read failed ({type(exc).__name__})"]}
        return quote_block(answer), reason, judged

    def ban_read(today) -> tuple[dict | None, str | None]:
        try:
            return ban_store.load_for(today), None
        except Exception as exc:   # noqa: BLE001
            log.warning("pretrade_ban_unread error=%s", type(exc).__name__)
            return None, f"the stored ban list could not be read ({type(exc).__name__})"

    def events_read(row: dict, now) -> dict | None:
        try:
            return events_fn(row, now)
        except Exception as exc:   # noqa: BLE001
            log.warning("pretrade_events_unread error=%s", type(exc).__name__)
            return {"state": "UNAVAILABLE", "detail": f"the event check could not be read ({type(exc).__name__})"}

    async def vol_read(row: dict, now) -> tuple[dict | None, str | None]:
        try:
            return await asyncio.to_thread(vol_fn, row, now)
        except Exception as exc:   # noqa: BLE001 - an unread chain is a line that says so
            log.warning("pretrade_vol_unread error=%s", type(exc).__name__)
            return None, f"the option chain could not be read ({type(exc).__name__})"

    async def rules_read(row: dict, now) -> tuple[dict | None, str | None]:
        try:
            return await rules_fn(row, now)
        except Exception as exc:   # noqa: BLE001 - unread rules are a line that says so, never "no warning"
            log.warning("pretrade_rules_unread error=%s", type(exc).__name__)
            return None, f"your own rules could not be read ({type(exc).__name__})"

    @router.get("/api/ideas/pretrade")
    async def pretrade_check(contract: str = Query(..., min_length=1, max_length=60),
                             lots: int = Query(1, ge=1, le=10_000),
                             stop: float | None = Query(None, gt=0), target: float | None = Query(None, gt=0),
                             hold_days: float = Query(1.0, gt=0, le=60)):
        """The check before you trade for one option contract (information only; see ideas/pretrade.py)."""
        now = now_fn()
        code = normalise_code(contract)
        common = dict(code=code, lots=lots, stop=stop, now=now, max_age_s=None)
        try:
            rows = await catalogue()
        except Exception as exc:   # noqa: BLE001 - the list not loaded yet: every line says so
            log.warning("pretrade_catalogue_unread error=%s", type(exc).__name__)
            return pretrade.build_check(**common, row=None, quote=None, quote_reason=None, judged=None, room=None,
                                        room_as_of=None, ban=None, ban_reason=None, events=None,
                                        not_found="the Kite instrument list is not loaded yet; try again shortly")
        row = find_row(rows, code)
        if row is None:
            return pretrade.build_check(**common, row=None, quote=None, quote_reason=None, judged=None, room=None,
                                        room_as_of=None, ban=None, ban_reason=None, events=None,
                                        not_found=f"{code} is not an unexpired option contract in the Kite instrument "
                                                  "list (futures are not covered by this check yet)")
        (quote, reason, judged), (room, room_as_of), (vol, vol_reason), (rules, rules_reason) = await asyncio.gather(
            quote_read(row), room_read(), vol_read(row, now), rules_read(row, now))
        ban, ban_reason = await asyncio.to_thread(ban_read, now.date())
        events = await asyncio.to_thread(events_read, row, now)
        return pretrade.build_check(**{**common, "max_age_s": max_age_fn()}, row=row, quote=quote, quote_reason=reason,
                                    judged=judged, room=room, room_as_of=room_as_of, ban=ban, ban_reason=ban_reason,
                                    events=events, depth=(quote or {}).get("depth"), vol=vol, vol_reason=vol_reason,
                                    target=target, hold_days=hold_days, rules=rules, rules_reason=rules_reason)

    @router.post("/api/ideas/pretrade/record")
    async def record_check(body: dict = Body(...)):
        """T-4087: keep what a check showed (the page posts the check it drew), so a fill after the close can be set
        against the ask it showed. Bookkeeping only: it changes no alert, approval or position."""
        check = body.get("check") if isinstance(body, dict) else None
        row = pretrade.record_row(check, now_fn()) if isinstance(check, dict) else None
        if row is None or record_store is None:
            raise HTTPException(400, "only the check of a contract that was found can be kept")
        await asyncio.to_thread(pretrade_record.save, record_store, row)
        return {"ok": True, "contract": row["contract"], "checked_at": row["checked_at"]}

    return router
