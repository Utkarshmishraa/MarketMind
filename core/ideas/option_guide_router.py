"""GET /api/ideas/option-guide: the information-only option selection guide (R-092 / T-316).

Reads the option chain from the Kite-built Insight data service over loopback (INSIGHT_DATA_BASE_URL, default
:8004); never calls Kite or any broker. Never raises on upstream trouble: the answer is {"available": false, "reason"}.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query

from ideas import option_guide
from shared.contracts import market_data_client, option_facts

_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9&_-]{0,29}$")
CALLER = "orchestrator-option-guide"   # T-1620: the X-MarketMind-Caller tag of this route's market-data reads


async def _daily_block() -> dict | None:
    """The daily budget block (risk_budget_router): 1R available; None when it cannot be computed at all."""
    try:
        from ideas import risk_budget_router as rbr
        _, budget, legs, reason = await rbr.budget_and_legs(rbr._state.get("tracker_url"))   # T-1684: both at once
        return rbr.day_block(budget, legs, reason)
    except Exception:  # noqa: BLE001 - unknown budget: no row can claim FITS
        return None


def build_router(insight_base_url: str | None = None, client_factory=None, cfg: dict | None = None, clock=None,
                 day_source=_daily_block) -> APIRouter:
    api = APIRouter()
    config = cfg if cfg is not None else option_facts.load_config()
    now_fn = clock or (lambda: datetime.now(timezone.utc))

    def base() -> str:
        # loopback services only (committee 6 Oct, SSRF guard); a tests' fake host such as http://insight.invalid is allowed
        # only when a client_factory is injected
        if client_factory is None:
            from ideas.loopback_url import market_data_url   # parsed host, not a string prefix (audit)
            return market_data_url(insight_base_url)
        return (insight_base_url or market_data_client.base_url() or market_data_client.DEFAULT_URL).rstrip("/")

    async def _iv_history(factory, root: str, symbol: str, before_day: str) -> list[float]:
        """T-2982: market-data's recorded ATM IV per session (GET /api/snapshots/atm-iv-history). The guide used to open
        market-data's snapshot database itself, which the ideas container does not mount, so the percentile was always
        empty in Docker. Upstream trouble gives an empty history (the percentile then says why), never an error."""
        from ideas.loopback_url import within

        async def call():
            async with factory(5.0) as client:
                return await market_data_client.atm_iv_history(client, symbol, before_day, root=root)
        try:
            values = await within(call(), 5.0)
        except Exception:   # noqa: BLE001 - no history is an answer (NEEDS_n_SESSIONS_HAVE_0), not an error
            return []
        return option_guide.plausible_iv_history(values, config)

    @api.get("/api/ideas/option-guide")
    async def option_guide_endpoint(symbol: str = Query("NIFTY", max_length=30), side: str = Query(..., pattern="^(BUY|SELL)$"),
                                    stop: float = Query(..., gt=0), entry: float | None = Query(None, gt=0),
                                    expiry: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                                    exit_minutes: int | None = Query(None, ge=1, le=1440),
                                    hold_trading_days: int = Query(0, ge=0, le=30)):
        symbol = symbol.strip().upper()
        if not _SYMBOL.match(symbol):
            raise HTTPException(422, "Invalid symbol")
        root = base()
        url = f"{root}/api/market/option-chain/{symbol}" + (f"?expiry={expiry}" if expiry else "")
        chain = None
        from ideas import chain_symbols
        from ideas.loopback_url import caller_headers, service_client, within
        # T-1620: the default client names this route as its market-data caller (served list + option chain)
        factory = client_factory or (lambda timeout: service_client(timeout, headers=caller_headers(CALLER)))
        if not chain_symbols.may_ask(symbol, root, factory):
            # T-1566: market-data builds no chain for this underlying (a stock): said so, and nothing is requested
            return {"information_only": True, "disclaimer": option_guide.DISCLAIMER, "available": False,
                    "underlying": symbol, "reason": chain_symbols.NOT_SERVED,
                    "detail": chain_symbols.NOT_SERVED_TEXT.format(symbol=symbol)}

        async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
            async with factory(5.0) as client:
                response = await client.get(url)
                if response.status_code == 400:
                    chain_symbols.note_answer(symbol, root, 400, chain_symbols.detail_of(response))
                return response.json() if response.status_code == 200 else None
        try:
            chain = await within(call(), 5.0)
        except Exception:   # noqa: BLE001 - upstream trouble is an answer, not an error
            chain = None
        if not isinstance(chain, dict) or chain.get("symbol") not in (None, symbol):
            return {"information_only": True, "disclaimer": option_guide.DISCLAIMER, "available": False,
                    "underlying": symbol, "reason": "INSIGHT_UNREACHABLE_OR_NO_CHAIN"}
        now = now_fn()
        history = await _iv_history(factory, root, symbol, now.astimezone(option_guide.IST).date().isoformat())
        # T-400: the budget is 1R AVAILABLE from the daily budget (Kite start-of-day cash, your tracked trades), computed
        # here on the server; the old realised_loss / open_risk query values (a clean day by default) are gone.
        day = await day_source() if day_source is not None else None
        return option_guide.build_guide(chain, symbol=symbol, direction=side, entry=entry, stop=stop, now=now, cfg=config,
                                        expiry_requested=expiry, exit_minutes=exit_minutes,
                                        hold_trading_days=hold_trading_days, iv_history=history, day=day)

    return api
