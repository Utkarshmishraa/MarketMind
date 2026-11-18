"""The live reads of the experimental producers (ideas/hedge_ideas.py, ideas/option_sells.py), behind one object so a
test drives the producers with fixtures instead (``FakeReads`` in their tests has the same methods).

Every read goes through its owner: the holdings and whether each is already hedged from the trades service's API
(trades.holdings_hedges, GET /api/trades/personal/holdings/hedge-read; ideas never reads the broker or the trades
database), contracts from the service's Kite catalogue, quotes through the one option quote read
(liquidity.prefetch_contract_quotes), the liquidity verdict through the lane's own check (liquidity.build_quote with
risk.yaml option_quality), the spot from market-data (an index's chain spot, a stock's quote) or, off-market, the last
stored day close (labelled), Kite's basket margin CALCULATION (strategy_math.read_margin), the event files
(event_check.for_card) and the ban store (ban_gate.status). Nothing here places, modifies or cancels an order.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime
from typing import Any, Callable

from ideas.experimental_ideas import books_of
from shared.contracts.kite_names import INDEX_DAILY_KEYS, index_root
from shared.contracts.numeric import finite_number as _num

_log = logging.getLogger(__name__)   # routed through shared.observability by the service setup


class LiveReads:
    def __init__(self, service, now: datetime, schedule, trades_url: Callable[[], str] | None = None) -> None:
        self.service, self.now, self.schedule = service, now, schedule
        self.trades_url = trades_url
        self.answers: dict = {}
        self._contracts: dict | None = None

    async def holdings(self) -> dict:
        """The trades service's holdings with their hedged flag, or {state: NOT_READ, reason}."""
        import httpx
        from ideas.loopback_url import service_client, within
        from shared.contracts import trades_client
        from shared.observability.service_token import service_headers
        base = self.trades_url() if self.trades_url else trades_client.base_url()
        if not base:
            return {"state": "NOT_READ", "holdings": [], "reason": "the trades service is not configured"}
        try:
            async with service_client(8.0) as client:
                response = await within(client.get(f"{base}/api/trades/personal/holdings/hedge-read",
                                                   headers={**service_headers(), "X-MarketMind-Caller": "ideas-hedges"}),
                                        8.0)
            body = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError, asyncio.TimeoutError) as exc:
            return {"state": "NOT_READ", "holdings": [], "reason": f"trades did not answer ({type(exc).__name__})"}
        if not isinstance(body, dict):
            return {"state": "NOT_READ", "holdings": [], "reason": f"trades answered HTTP {response.status_code}"}
        return body

    async def contracts(self) -> dict:
        if self._contracts is None:
            self._contracts = (await self.service.catalogue())[1]
        return self._contracts

    async def books(self, payloads: list[dict]) -> dict:
        """{TRADINGSYMBOL: Book} for the contract payloads (one quote read); the raw answers are kept for liquidity."""
        if not payloads:
            return {}
        from ideas.ideas import liquidity
        answers = await liquidity.prefetch_contract_quotes(payloads)
        self.answers.update({str(k).upper(): v for k, v in (answers or {}).items()})
        return books_of(answers)

    def liquidity(self, payload: dict, limits: dict) -> dict:
        """The lane's liquidity verdict (OK | THIN | NO_QUOTE) of one quoted contract (liquidity.build_quote)."""
        from ideas.ideas import liquidity
        from ideas.ideas import quote_rules
        pair = self.answers.get(str(payload.get("tradingsymbol") or "").upper())
        quote = pair[0] if isinstance(pair, (tuple, list)) else None
        if not isinstance(quote, dict) or not isinstance(quote.get("leg"), dict):
            return {"verdict": quote_rules.NO_QUOTE, "reasons": ["no quote read for it"]}
        chain = liquidity.chain_from_contract_quote({**quote, "option_type": payload.get("option_type"),
                                                     "strike": payload.get("strike"),
                                                     "lot_size": payload.get("lot_size")}, payload.get("underlying"))
        return liquidity.build_quote(chain, payload, limits, self.now)

    def daily(self, underlying: str) -> list:
        root = index_root(underlying)
        return self.service.store.daily_bars(INDEX_DAILY_KEYS[root] if root else underlying)

    async def spot(self, underlying: str) -> tuple[float | None, str]:
        """(price, basis): in session market-data's live value (an index's chain spot, a stock's quote); otherwise, or
        when that read fails, the last stored day close, said so."""
        from ideas.ideas import liquidity
        live = None
        if liquidity.quiet_since(self.now) is None:
            if index_root(underlying):
                chain = await liquidity.fetch_chain(index_root(underlying), None)
                live = _num((chain or {}).get("spot_price")) if isinstance(chain, dict) else None
                if live:
                    return live, "live index value (market-data)"
            else:
                quote, _why = await liquidity.equity_quote(underlying)
                if quote and _num(quote.get("ltp")):
                    return float(quote["ltp"]), "live price (market-data)"
        bars = await asyncio.to_thread(self.daily, underlying)
        if bars:
            return float(bars[-1].close), f"last close {bars[-1].session.isoformat()} (stored day bar)"
        return None, "no live price and no stored day bar"

    async def margin(self, legs: list) -> dict:
        import httpx
        from shared.contracts import strategy_math as sm

        def read() -> dict:
            with httpx.Client(timeout=httpx.Timeout(8.0, connect=1.0)) as client:
                return sm.read_margin(client, legs)
        return await asyncio.to_thread(read)

    async def events(self, underlying: str, expiry: date) -> dict:
        from ideas.ideas.event_check import for_card
        return await asyncio.to_thread(for_card, underlying=underlying, kind="OPTION", expiry=expiry, horizon=None,
                                       now=self.now)

    def ban(self, day: date) -> dict | None:
        from ideas.ideas import ban_gate
        return ban_gate.status(getattr(self.service, "ban_list", None), day)

    def params(self) -> dict:
        from shared.contracts.ideas_params import load_params
        return load_params()

    def model(self) -> dict:
        from shared.contracts import strategy_math as sm
        return sm.load_config()

    def limits(self) -> dict:
        from ideas.ideas import monitor_build
        return monitor_build.option_quality()

    def watchlist(self, day: date) -> list[str]:
        """Today's evening watch list names (the lane's own list read), or [] when there is none."""
        from ideas import tomorrow_watchlist_read
        from ideas.paper_ledger import PaperLedger, ledger_path
        try:
            row = tomorrow_watchlist_read.read(PaperLedger(ledger_path(self.service.store.database_path)),
                                               day.isoformat())
        except Exception as exc:  # noqa: BLE001 - no list: no stock sells this run (said in the state)
            _log.warning("experimental_watchlist_unreadable error=%s", type(exc).__name__)
            return []
        picks: Any = ((row or {}).get("body") or {}).get("picks") or []
        names = list(picks) if isinstance(picks, dict) else [p.get("symbol") for p in picks if isinstance(p, dict)]
        return [str(n).upper() for n in names if n]
