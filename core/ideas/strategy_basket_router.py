"""T-4070: the owner's basket of Strategy ideas (ideas/ideas/strategy_ideas/basket.py). A saved plan: GET lists the waiting
entries re-priced on the live book, POST adds an idea by its alert id, POST .../remove takes one out. No broker contact, no
order endpoint: the basket never places, modifies or cancels an order. Reads market-data (option quotes, the Kite basket
margin CALCULATION) like the Strategy ideas proposer does; owner-only (the front door lists the path as private)."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Callable

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ideas.ideas.strategy_ideas import basket, live
from shared.contracts import market_data_client
from shared.contracts import strategy_math as sm
from shared.session import IST

_log = logging.getLogger(__name__)
PATH = "/api/ideas/strategy-basket"
QUOTES_PATH = "/api/market/option-quotes"
MAX_SYMBOLS = 100   # market-data's option-quotes limit per call


class AddBody(BaseModel):
    alert_id: str = Field(min_length=1, max_length=200)


def market_books(symbols: list[str], transport: httpx.BaseTransport | None = None) -> dict:
    """{TRADINGSYMBOL: propose.Book} for ``symbols`` from market-data's option quotes (read-only, one call)."""
    try:
        with httpx.Client(transport=transport, timeout=httpx.Timeout(4.0, connect=1.0),
                          headers={"X-MarketMind-Caller": "ideas-strategy-basket"}) as client:
            response = client.get(f"{market_data_client.base_url()}{QUOTES_PATH}", params={"ts": ",".join(symbols[:MAX_SYMBOLS])})
        body = response.json() if response.status_code == 200 else {}
    except (httpx.HTTPError, ValueError) as exc:
        _log.warning("strategy_basket_quotes_failed error=%s", type(exc).__name__)
        return {}
    return live.books_of({name: quote for name, quote in (body.get("quotes") or {}).items()}) if isinstance(body, dict) else {}


def market_margin(legs: list, transport: httpx.BaseTransport | None = None) -> dict:
    """The Kite basket margin CALCULATION of the legs (strategy_math.read_margin through market-data; never an order)."""
    with httpx.Client(transport=transport, timeout=httpx.Timeout(8.0, connect=1.0)) as client:
        return sm.read_margin(client, legs)


def build_router(idea_store, *, now: Callable[[], datetime] | None = None, read_books=market_books,
                 margin=market_margin) -> APIRouter:
    router = APIRouter()
    clock = now or (lambda: datetime.now(IST))

    @router.get(PATH)
    async def read() -> dict:
        def build() -> dict:
            model = sm.load_config()
            with idea_store.connect() as conn:
                return basket.listing(conn, clock(), read_books, stale_after=model["quote_stale_seconds"], margin=margin)
        body = await asyncio.to_thread(build)
        return {**body, "words": {str(i["basket_id"]): basket.words(i) for i in body["items"]}}

    @router.post(PATH)
    async def add(body: AddBody) -> dict:
        def write() -> dict:
            with idea_store.connect() as conn:
                return basket.add(conn, body.alert_id, clock())
        try:
            return {"ok": True, **await asyncio.to_thread(write)}
        except basket.BasketError as exc:
            raise HTTPException(400, str(exc)) from exc

    @router.post(PATH + "/{basket_id}/remove")
    async def remove(basket_id: int) -> dict:
        def write() -> dict:
            with idea_store.connect() as conn:
                return basket.remove(conn, basket_id, clock())
        try:
            return {"ok": True, **await asyncio.to_thread(write)}
        except basket.BasketError as exc:
            raise HTTPException(404, str(exc)) from exc

    return router
