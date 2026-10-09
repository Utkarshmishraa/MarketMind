"""Live liquidity quote for an option idea at approval time (T-278 / T-318, R-092).

An option idea is approvable only with a live quote: spread %, day volume and open interest, judged against the
limits already in ``config/risk.yaml`` (``option_quality``). The quote comes from the Kite-built Insight chain on
loopback (:8004, INSIGHT_OPTION_BASE_URL), which is already cached there: this module NEVER calls Kite, holds no
credentials and uses no order endpoint. To keep inbox reads cheap, one chain read is cached for
``IDEAS_QUOTE_TTL_SECONDS`` and concurrent callers share a single in-flight request per chain (every contract of an
underlying/expiry is one chain).

T-526: Insight builds chains for the configured indices only, so a stock underlying (or a contract outside the index
chain window) is quoted per contract and fed to build_quote as a one-row chain: the same live-source, age, spread,
volume and OI checks apply. Those reads are coalesced into batched ``/api/market/option-quotes?ts=...`` requests (one
Kite /quote call each on Insight's side), and the inbox prefetches all pending cards' contracts in one batch.

Units: Insight volume and open interest are UNITS (shares); the risk.yaml thresholds are in LOTS (contracts). The
quote block therefore carries volume_lots / oi_lots = units / lot size, and the raw units alongside.

Verdict: OK | THIN (a limit fails) | NO_QUOTE (no usable quote: fail closed). THIN and NO_QUOTE block APPROVE in the
router with a stated reason; the card still shows everything. Thresholds are the existing, still UNVALIDATED ones.
"""
from __future__ import annotations

import asyncio
import logging
import math
import os
import re
import time
from datetime import date, datetime, timezone

import httpx

_log = logging.getLogger(__name__)
CACHE: dict[str, tuple[float, dict | None]] = {}
_INFLIGHT: dict[str, asyncio.Future] = {}
_BATCH: dict[str, dict] = {}     # T-526: the open single-contract quote batch (one per event loop)
MAX_BATCH = 100                  # contracts per Insight option-quotes request
_LIVE = {"KITE_LIVE", "NSE_LIVE", "FYERS_LIVE"}
_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9&_-]{0,29}$")
_TRADINGSYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9&_-]{1,39}$")
OK, THIN, NO_QUOTE = "OK", "THIN", "NO_QUOTE"


def _env_float(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.getenv(name, str(default))))
    except ValueError:
        return default


def _ttl() -> float:
    return _env_float("IDEAS_QUOTE_TTL_SECONDS", 10.0)


def _base() -> str:
    from orchestrator.loopback_url import require_loopback
    return require_loopback(os.getenv("INSIGHT_OPTION_BASE_URL"), "http://127.0.0.1:8004", "INSIGHT_OPTION_BASE_URL")


def _num(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _expiry_iso(contract: dict) -> str | None:
    for text, fmt in ((contract.get("expiry"), None), (contract.get("expiry_display"), "%d %b %Y")):
        try:
            if text:
                day = date.fromisoformat(str(text)[:10]) if fmt is None else datetime.strptime(str(text), fmt).date()
                return day.isoformat()
        except ValueError:
            continue
    return None


async def _shared(key: str, load) -> object:
    """TTL cache + one in-flight request per key (the chain and the single-contract quote share this pattern)."""
    hit = CACHE.get(key)
    if hit and time.monotonic() - hit[0] < _ttl():
        return hit[1]
    task = _INFLIGHT.get(key)
    if task is None:
        task = _INFLIGHT[key] = asyncio.ensure_future(load())
        task.add_done_callback(lambda _t, k=key: _INFLIGHT.pop(k, None))
    return await asyncio.shield(task)


async def fetch_chain(symbol: str, expiry: str | None, client_factory=None) -> dict | None:
    """The Insight chain (loopback), cached for the TTL, one in-flight request per (symbol, expiry). None on any
    trouble (also cached for the TTL, so a recovered Insight is seen within one TTL)."""
    key = f"{_base()}|{symbol}|{expiry or ''}"

    async def load() -> dict | None:
        url = f"{_base()}/api/market/option-chain/{symbol}" + (f"?expiry={expiry}" if expiry else "")
        try:
            factory = client_factory or (lambda timeout: httpx.AsyncClient(timeout=timeout))
            async with factory(_env_float("IDEAS_QUOTE_TIMEOUT_SECONDS", 3.0)) as client:
                response = await client.get(url)
                chain = response.json() if response.status_code == 200 else None
        except Exception as exc:   # noqa: BLE001 - upstream trouble is NO_QUOTE, never an error
            _log.warning("idea_quote_chain_failed symbol=%s error=%s", symbol, type(exc).__name__)
            CACHE[key] = (time.monotonic(), None)
            return None
        chain = chain if isinstance(chain, dict) and chain.get("symbol") in (None, symbol) else None
        CACHE[key] = (time.monotonic(), chain)   # a failure is cached too: Insight down costs one timeout per TTL
        return chain
    return await _shared(key, load)


async def fetch_contract_quote(tradingsymbol: str, client_factory=None) -> tuple[dict | None, str | None]:
    """T-526: one contract quoted by Insight (Kite /quote behind it), for underlyings Insight has no chain for (F&O
    stocks). Calls arriving within IDEAS_QUOTE_BATCH_WINDOW_SECONDS are coalesced into ONE
    ``/api/market/option-quotes?ts=A,B,...`` request (at most MAX_BATCH symbols), which Insight serves with one Kite
    /quote call: the shared Kite quote budget is 1/s. TTL cache and in-flight sharing are per symbol, as for the chain.
    Returns (quote, None) or (None, reason); a failure is cached for the TTL too."""
    key = f"{_base()}|quote|{tradingsymbol}"
    hit = CACHE.get(key)
    if hit and time.monotonic() - hit[0] < _ttl():
        return hit[1]
    future = _INFLIGHT.get(key)
    if future is None:
        loop = asyncio.get_running_loop()
        batch = _BATCH.get("open")
        if not batch or batch["loop"] is not loop or len(batch["futures"]) >= MAX_BATCH:
            batch = _BATCH["open"] = {"loop": loop, "futures": {}, "factory": client_factory}
            batch["task"] = loop.create_task(_flush_batch(batch))
        future = _INFLIGHT[key] = loop.create_future()
        future.add_done_callback(lambda _f, k=key: _INFLIGHT.pop(k, None))
        batch["futures"][tradingsymbol] = (key, future)
    return await asyncio.shield(future)


async def prefetch_contract_quotes(tradingsymbols, client_factory=None) -> None:
    """Warm the per-symbol cache for many contracts with one batched read (the inbox annotates cards one by one, so
    without this every card would be its own batch). Never raises."""
    symbols = list(dict.fromkeys(s.upper() for s in tradingsymbols if isinstance(s, str) and _TRADINGSYMBOL.match(s.upper())))
    if symbols:
        await asyncio.gather(*(fetch_contract_quote(s, client_factory) for s in symbols), return_exceptions=True)


async def _flush_batch(batch: dict) -> None:
    results: dict[str, tuple[dict | None, str | None]] = {}
    try:
        await asyncio.sleep(_env_float("IDEAS_QUOTE_BATCH_WINDOW_SECONDS", 0.05))
        if _BATCH.get("open") is batch:
            _BATCH.pop("open")
        symbols = list(batch["futures"])
        results = await _load_batch(symbols, batch["factory"])
    finally:
        if _BATCH.get("open") is batch:
            _BATCH.pop("open")
        for symbol, (key, future) in batch["futures"].items():
            result = results.get(symbol) or (None, "Insight batch read did not complete")
            CACHE[key] = (time.monotonic(), result)
            if not future.done():
                future.set_result(result)


async def _load_batch(symbols: list[str], client_factory) -> dict[str, tuple[dict | None, str | None]]:
    try:
        factory = client_factory or (lambda timeout: httpx.AsyncClient(timeout=timeout))
        async with factory(_env_float("IDEAS_QUOTE_TIMEOUT_SECONDS", 3.0)) as client:
            response = await client.get(f"{_base()}/api/market/option-quotes?ts={','.join(symbols)}")
            try:
                body = response.json()
            except Exception:   # noqa: BLE001 - a non-JSON body is just an unusable answer
                body = None
    except Exception as exc:   # noqa: BLE001 - upstream trouble is NO_QUOTE, never an error
        _log.warning("idea_quote_batch_failed symbols=%d error=%s", len(symbols), type(exc).__name__)
        return {s: (None, f"Insight not reachable ({type(exc).__name__})") for s in symbols}
    if response.status_code != 200 or not isinstance(body, dict):
        detail = body.get("detail") if isinstance(body, dict) else None
        reason = f"HTTP {response.status_code}" + (f" ({detail})" if detail else "")
        return {s: (None, reason) for s in symbols}
    quotes = body.get("quotes") if isinstance(body.get("quotes"), dict) else {}
    invalid = {i.get("tradingsymbol"): i.get("reason") for i in body.get("invalid") or [] if isinstance(i, dict)}
    out = {}
    for s in symbols:
        quote = quotes.get(s)
        if isinstance(quote, dict) and quote.get("tradingsymbol") == s and isinstance(quote.get("leg"), dict):
            out[s] = (quote, None)
        elif s in invalid:
            out[s] = (None, str(invalid[s] or "not an option contract Kite lists"))
        else:
            out[s] = (None, "Kite returned no quote for this contract")
    return out


def chain_from_contract_quote(quote: dict, underlying: str) -> dict:
    """A one-row chain from a single-contract quote, so build_quote runs every check unchanged on real numbers."""
    side = str(quote.get("option_type") or "").upper()
    return {"source": quote.get("source"), "timestamp": quote.get("timestamp"), "symbol": underlying,
            "lot_size": quote.get("lot_size"), "strikes": [{"strikePrice": quote.get("strike"), side: quote["leg"]}]}


def _row_for(chain: dict, contract: dict) -> dict | None:
    """The CE/PE leg of the chain for this contract: by tradingsymbol, else by strike + option type."""
    symbol = contract.get("tradingsymbol")
    strike, side = _num(contract.get("strike")), str(contract.get("option_type") or "").upper()
    for row in chain.get("strikes") or chain.get("chain") or []:
        if not isinstance(row, dict):
            continue
        for s in ("CE", "PE"):
            leg = row.get(s)
            if isinstance(leg, dict) and symbol and leg.get("tradingsymbol") == symbol:
                return leg
        if strike is not None and side in ("CE", "PE") and _num(row.get("strikePrice")) == strike \
                and isinstance(row.get(side), dict) and row[side].get("tradingsymbol") in (None, symbol):
            return row[side]
    return None


def build_quote(chain: dict | None, contract: dict | None, limits: dict, now: datetime | None = None) -> dict:
    """Pure: the quote block + verdict for one contract. ``limits`` is risk.yaml ``option_quality``."""
    contract = contract or {}
    out = {"verdict": NO_QUOTE, "reasons": [], "source": None, "as_of": None, "spread_pct": None, "bid": None,
           "ask": None, "ltp": None, "volume_units": None, "oi_units": None, "volume_lots": None, "oi_lots": None,
           "lot_size": None, "limits": {"max_spread_pct": _num(limits.get("max_bid_ask_spread_percent")),
                                        "min_volume_lots": _num(limits.get("min_option_volume")),
                                        "min_oi_lots": _num(limits.get("min_option_oi"))}}

    def no(reason: str) -> dict:
        out["reasons"].append(reason)
        return out
    if not contract.get("tradingsymbol"):
        return no("the idea has no contract to quote")
    if not isinstance(chain, dict):
        return no("live option quote unavailable (Insight chain not reachable)")
    out["source"], out["as_of"] = chain.get("source"), chain.get("timestamp")
    if chain.get("source") not in _LIVE:
        return no(f"option chain is not a live feed (source {chain.get('source')})")
    now = now or datetime.now(timezone.utc)
    try:
        age = (now - datetime.fromisoformat(str(chain.get("timestamp")).replace("Z", "+00:00"))).total_seconds()
    except (ValueError, TypeError):
        return no("option chain has no valid timestamp")
    if age > _env_float("IDEAS_QUOTE_MAX_AGE_SECONDS", 60.0):
        return no(f"option chain is stale ({age:.0f}s old)")
    leg = _row_for(chain, contract)
    if leg is None:
        return no("contract not found in the live option chain")
    bid, ask, ltp = _num(leg.get("bidprice")), _num(leg.get("askPrice")), _num(leg.get("lastPrice"))
    units_v, units_oi = _num(leg.get("totalTradedVolume")), _num(leg.get("openInterest"))
    lot = _num(contract.get("lot_size")) or _num(chain.get("lot_size"))
    out.update(bid=bid, ask=ask, ltp=ltp, volume_units=units_v, oi_units=units_oi, lot_size=int(lot) if lot else None)
    if not lot or lot <= 0:
        return no("lot size unknown, so volume and open interest cannot be converted to lots")
    out["volume_lots"] = None if units_v is None else round(units_v / lot, 2)
    out["oi_lots"] = None if units_oi is None else round(units_oi / lot, 2)
    if bid is None or ask is None or bid <= 0 or ask < bid:
        return no("no two-sided bid/ask in the live quote")
    out["spread_pct"] = round((ask - bid) / ((ask + bid) / 2) * 100, 2)
    if units_v is None or units_oi is None:
        return no("volume or open interest missing from the live quote")
    lim, thin = out["limits"], []
    # T375-F5: a missing or unreadable limit (None, NaN, inf, string...) must not silently switch its check off.
    # The quote cannot be judged, so it fails closed (NO_QUOTE), matching the gate's UNAVAILABLE for the same config.
    unreadable = [key for key, name in (("max_bid_ask_spread_percent", "max_spread_pct"),
                                        ("min_option_volume", "min_volume_lots"), ("min_option_oi", "min_oi_lots"))
                  if lim[name] is None]
    if unreadable:
        return no("risk.yaml option_quality limit missing or not a number: " + ", ".join(unreadable))
    if lim["max_spread_pct"] is not None and out["spread_pct"] > lim["max_spread_pct"]:
        thin.append(f"spread {out['spread_pct']:g}% above maximum {lim['max_spread_pct']:g}%")
    if lim["min_volume_lots"] is not None and out["volume_lots"] < lim["min_volume_lots"]:
        thin.append(f"volume {out['volume_lots']:,.0f} lots below minimum {lim['min_volume_lots']:,.0f}")
    if lim["min_oi_lots"] is not None and out["oi_lots"] < lim["min_oi_lots"]:
        thin.append(f"open interest {out['oi_lots']:,.0f} lots below minimum {lim['min_oi_lots']:,.0f}")
    out["verdict"], out["reasons"] = (THIN, thin) if thin else (OK, [])
    return out


async def option_quote(symbol: str | None, contract: dict | None, limits: dict, client_factory=None) -> dict:
    """The quote block for one option idea. Never raises."""
    try:
        symbol = (symbol or (contract or {}).get("underlying") or "").upper()
        if not _SYMBOL.match(symbol):
            return build_quote(None, contract, limits)
        contract = contract or {}
        chain = await fetch_chain(symbol, _expiry_iso(contract), client_factory)
        tradingsymbol = str(contract.get("tradingsymbol") or "").upper()
        if tradingsymbol and _TRADINGSYMBOL.match(tradingsymbol) and \
                (not isinstance(chain, dict) or _row_for(chain, contract) is None):
            # T-526: no chain for this underlying (Insight builds index chains only) or the contract is outside it:
            # quote the one contract instead. Every build_quote check still applies to the real numbers.
            quote, reason = await fetch_contract_quote(tradingsymbol, client_factory)
            if quote is None:
                out = build_quote(None, contract, limits)
                out["reasons"] = [f"Insight has no quote for {tradingsymbol}: {reason}"]
                return out
            chain = chain_from_contract_quote(quote, symbol)
        return build_quote(chain, contract, limits)
    except Exception as exc:   # noqa: BLE001
        _log.warning("idea_quote_failed error=%s", type(exc).__name__)
        return build_quote(None, contract, limits)


def block_reason(quote: dict | None) -> str | None:
    """Why APPROVE is blocked (None when OK). Shown to the user; never silent."""
    if not quote or quote.get("verdict") == OK:
        return None
    return f"Liquidity {quote.get('verdict')}: " + "; ".join(quote.get("reasons") or ["no live quote"])
