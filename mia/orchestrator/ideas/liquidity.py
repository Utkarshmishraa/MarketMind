"""Live liquidity quote for an option idea at approval time (T-278 / T-318, R-092).

An option idea is approvable only with a live quote: spread %, day volume and open interest, judged against the
limits already in ``config/risk.yaml`` (``option_quality``). The quote comes from the Kite-built Insight chain on
loopback (:8004, INSIGHT_OPTION_BASE_URL), which is already cached there: this module NEVER calls Kite, holds no
credentials and uses no order endpoint. To keep inbox reads cheap, one chain read is cached for
``IDEAS_QUOTE_TTL_SECONDS`` and concurrent callers share a single in-flight request per chain (every contract of an
underlying/expiry is one chain).

T-526: Insight builds chains for the configured indices only, so a stock underlying (or a contract outside the index
chain window) is quoted per contract and fed to build_quote as a one-row chain: the same live-source, age, spread,
volume and OI checks apply. Load rules (re-land after the first deploy overloaded Insight): each inbox/monitor read
sends exactly ONE ``/api/market/option-quotes?ts=...`` request for all its pending cards (prefetch_contract_quotes,
one Kite /quote call on Insight's side), shared by concurrent readers, timeout <= 3 s, 30 s backoff after a failure,
answers cached for the TTL. The per-card path (fetch_contract_quote) only reads that cache: a miss is NO_QUOTE.

Units: Insight volume and open interest are UNITS (shares); the risk.yaml thresholds are in LOTS (contracts). The
quote block therefore carries volume_lots / oi_lots = units / lot size, and the raw units alongside.

Verdict: OK | THIN (a limit fails) | NO_QUOTE (no usable quote: fail closed). THIN and NO_QUOTE block APPROVE in the
router with a stated reason; the card still shows everything. Thresholds are the existing, still UNVALIDATED ones.
"""
from __future__ import annotations

import asyncio
import contextvars
import logging
import os
import re
import time
from urllib.parse import quote as _url_quote
from datetime import date, datetime, timezone

import httpx

from orchestrator.numeric import finite_number as _num
from quote_tape import DESK_TAPE_FILE, QuoteTape

_TAPE = QuoteTape.from_env("ORCH_QUOTE_TAPE_DIR", DESK_TAPE_FILE)   # T-827: off unless the variable is set

_log = logging.getLogger(__name__)
CACHE: dict[str, tuple[float, dict | None]] = {}
_INFLIGHT: dict[str, asyncio.Future] = {}
_QSTATE: dict = {"flight": None, "backoff_until": 0.0, "backoff_reason": None, "pending": {}}   # T-526 batch state
MAX_BATCH = 100                  # contracts per Insight option-quotes request (one request per read cycle)
# T-526: the answers of THIS read's prefetch, so a card annotated after the TTL expired (a slow read) still sees them
_READ: contextvars.ContextVar[dict | None] = contextvars.ContextVar("idea_quote_read", default=None)
_LIVE = {"KITE_LIVE", "NSE_LIVE", "FYERS_LIVE", "KITE_WS_LIVE"}   # KITE_WS_LIVE: the engine's WebSocket (T-808)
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


def reset_quote_state() -> None:
    """Forget the in-flight batch, backoff and pending notes (tests; the TTL CACHE is cleared separately)."""
    _QSTATE.clear()
    _QSTATE.update({"flight": None, "backoff_until": 0.0, "backoff_reason": None, "pending": {}})


def _quote_key(tradingsymbol: str) -> str:
    return f"{_base()}|quote|{tradingsymbol}"


def _fresh_quote(tradingsymbol: str):
    hit = CACHE.get(_quote_key(tradingsymbol))
    return hit[1] if hit and time.monotonic() - hit[0] < _ttl() else None


async def fetch_contract_quote(tradingsymbol: str, client_factory=None) -> tuple[dict | None, str | None]:
    """T-526: the single-contract quote for one card, read ONLY from what prefetch_contract_quotes stored for this read
    cycle. Never a network call (the per-card path of the first deploy queued ~50 requests on Insight). A miss is
    (None, reason): NO_QUOTE, fail closed. ``client_factory`` is accepted for call compatibility and ignored."""
    hit = (_READ.get() or {}).get(tradingsymbol) or _fresh_quote(tradingsymbol)
    if hit is not None:
        return hit
    note = (_QSTATE.get("pending") or {}).get(tradingsymbol)
    if note and time.monotonic() - note[0] < _ttl():
        return None, note[1]
    left = (_QSTATE.get("backoff_until") or 0.0) - time.monotonic()
    if left > 0:
        return None, f"Insight option-quotes paused for {left:.0f}s after a failed read ({_QSTATE.get('backoff_reason')})"
    return None, "no live quote was fetched for this contract in this read"


async def prefetch_contract_quotes(tradingsymbols, client_factory=None, ws_factory=None) -> dict:
    """ONE ``/api/market/option-quotes?ts=A,B,...`` request for every contract of this read cycle not already in the
    TTL cache (at most MAX_BATCH; Insight serves it with one Kite /quote call). Load rules (T-526 re-land):
    concurrent readers share one in-flight request (single flight); a failed or timed-out request starts a backoff
    (IDEAS_QUOTE_BACKOFF_SECONDS, default 30 s) during which no request is sent; the client timeout is at most 3 s.
    Never raises. Returns this read's answers and keeps them for the calling task (context variable), so the cards
    read them with fetch_contract_quote even if the TTL runs out while the queue is annotated.

    DF-4 / T-808 phase 2: an item may be the contract dict instead of its tradingsymbol. A contract with an
    instrument token is first read from the signal engine's WebSocket (tier C lease, ws_quotes); only contracts
    without a fresh, complete WebSocket book go to Insight, so the REST batch shrinks as the stream warms up."""
    contracts: dict[str, dict] = {}
    for item in tradingsymbols or []:
        if isinstance(item, dict) and isinstance(item.get("tradingsymbol"), str):
            contracts.setdefault(item["tradingsymbol"].upper(), item)
    symbols = list(dict.fromkeys(s.upper() for s in (i.get("tradingsymbol") if isinstance(i, dict) else i
                                                     for i in tradingsymbols or [])
                                 if isinstance(s, str) and _TRADINGSYMBOL.match(s.upper())))
    got: dict = {}
    if symbols and contracts:
        from orchestrator.ideas import ws_quotes
        streamed = await ws_quotes.fetch({s: contracts[s] for s in symbols if s in contracts}, ws_factory)
        now = time.monotonic()
        for s, quote in streamed.items():
            got[s] = (quote, None)
            CACHE[_quote_key(s)] = (now, got[s])
    rest = [s for s in symbols if s not in got]
    snapshot = {**got, **(await _prefetch(rest, client_factory) if rest else {})}
    _READ.set(snapshot)
    for quote, _reason in snapshot.values():   # T-827: tape what the gate used (WebSocket or REST) for the REPLAY
        if quote:
            _TAPE.record(quote)
    return snapshot


async def _prefetch(symbols: list[str], client_factory) -> dict:
    loop = asyncio.get_running_loop()
    got: dict[str, tuple[dict | None, str | None]] = {}
    for _ in range(2):   # at most: share a running flight, then one flight of our own for what it did not cover
        for s in symbols:
            if s not in got and (hit := _fresh_quote(s)) is not None:
                got[s] = hit
        misses = [s for s in symbols if s not in got]
        if not misses or time.monotonic() < (_QSTATE.get("backoff_until") or 0.0):
            break
        flight, mine = _QSTATE.get("flight"), False
        if flight is None or flight.done() or flight.get_loop() is not loop:
            flight = _QSTATE["flight"] = loop.create_task(_load_batch(misses[:MAX_BATCH], client_factory))
            mine = True
        try:
            answers = await asyncio.shield(flight)
        except Exception:   # noqa: BLE001 - _load_batch never raises; a cancelled reader just stops waiting
            break
        got.update((s, answers[s]) for s in misses if s in answers)
        if mine:
            break
    return got


async def _load_batch(symbols: list[str], client_factory) -> dict:
    """The one HTTP request; stores every answer in the TTL cache (quotes, invalid and Kite-missing contracts alike)
    and returns them ({} after a failure; pending contracts are not answers)."""
    timeout = min(_env_float("IDEAS_QUOTE_TIMEOUT_SECONDS", 3.0), 3.0)

    def fail(reason: str) -> None:
        backoff = _env_float("IDEAS_QUOTE_BACKOFF_SECONDS", 30.0)
        _QSTATE["backoff_until"], _QSTATE["backoff_reason"] = time.monotonic() + backoff, reason
        _log.warning("idea_quote_batch_failed symbols=%d error=%s backoff_s=%.0f", len(symbols), reason, backoff)
    try:
        factory = client_factory or (lambda t: httpx.AsyncClient(timeout=t))
        async with factory(timeout) as client:
            # T-789: encode each symbol; a raw '&' (GVT&D, M&M) split the query and every later contract read as
            # "Kite returned no quote", blocking the whole Desk.
            ts = ",".join(_url_quote(s, safe="") for s in symbols)
            response = await client.get(f"{_base()}/api/market/option-quotes?ts={ts}")
            try:
                body = response.json()
            except Exception:   # noqa: BLE001 - a non-JSON body is just an unusable answer
                body = None
    except Exception as exc:   # noqa: BLE001 - upstream trouble is NO_QUOTE, never an error
        fail(f"Insight not reachable ({type(exc).__name__})")
        return {}
    if response.status_code != 200 or not isinstance(body, dict):
        detail = body.get("detail") if isinstance(body, dict) else None
        fail(f"HTTP {response.status_code}" + (f" ({detail})" if detail else ""))
        return {}
    _QSTATE["backoff_until"], _QSTATE["backoff_reason"] = 0.0, None
    quotes = body.get("quotes") if isinstance(body.get("quotes"), dict) else {}
    invalid = {i.get("tradingsymbol"): i.get("reason") for i in body.get("invalid") or [] if isinstance(i, dict)}
    pending = {s for s in body.get("pending") or [] if isinstance(s, str)}
    now, answers = time.monotonic(), {}
    for s in symbols:
        quote = quotes.get(s)
        if isinstance(quote, dict) and quote.get("tradingsymbol") == s and isinstance(quote.get("leg"), dict):
            answers[s] = (quote, None)
        elif s in invalid:
            answers[s] = (None, str(invalid[s] or "not an option contract Kite lists"))
        elif s in pending:   # Insight is still fetching it from Kite: not cached, asked again on the next read
            _QSTATE.setdefault("pending", {})[s] = (now, "Insight is still fetching this quote from Kite (next read)")
        else:
            answers[s] = (None, "Kite returned no quote for this contract")
    for s, answer in answers.items():
        CACHE[_quote_key(s)] = (now, answer)
        _QSTATE.setdefault("pending", {}).pop(s, None)
    return answers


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
            quote, reason = await fetch_contract_quote(tradingsymbol)   # cache only: prefetched by the read
            if quote is None:
                out = build_quote(None, contract, limits)
                out["reasons"] = [f"Insight has no quote for {tradingsymbol}: {reason}"]
                return out
            chain = chain_from_contract_quote(quote, symbol)
        return build_quote(chain, contract, limits)
    except Exception as exc:   # noqa: BLE001
        _log.warning("idea_quote_failed error=%s", type(exc).__name__)
        return build_quote(None, contract, limits)


QUOTE_FEED_TTL_SECONDS = 30.0


async def quote_feed_state(client_factory=None) -> dict:
    """T-826: whether Insight can quote options at all right now, from its /health Kite token state (cached 30 s).
    16 Oct: a Kite login inside the morning token flush (before ~07:30 IST) was invalidated, every option quote was a
    503 and every option idea showed BLOCKED with no shared cause. OK | UNAVAILABLE (token expired / not logged in:
    the reason and the login time are given) | UNKNOWN (Insight not answering or the token not yet checked). Never raises."""
    key = f"{_base()}|health"
    hit = CACHE.get(key)
    if hit and time.monotonic() - hit[0] < QUOTE_FEED_TTL_SECONDS:
        body = hit[1]
    else:
        try:
            factory = client_factory or (lambda t: httpx.AsyncClient(timeout=t))
            async with factory(2.0) as client:
                response = await client.get(f"{_base()}/health")
                body = response.json() if response.status_code == 200 else None
        except Exception:   # noqa: BLE001 - unknown is an answer
            body = None
        CACHE[key] = (time.monotonic(), body)
    if not isinstance(body, dict):
        return {"state": "UNKNOWN", "token_state": None, "detail": "Insight data service not answering", "login": None}
    token = str(body.get("kite_token_state") or "").upper()
    login = body.get("kite_login_timing") if isinstance(body.get("kite_login_timing"), dict) else None
    if token == "VALID":
        return {"state": "OK", "token_state": token, "detail": "option quotes available", "login": login}
    if token in ("EXPIRED", "NOT_LOGGED_IN"):
        hint = "log in to Kite again after 07:35 IST" if (login or {}).get("in_flush_window") else "log in to Kite again from Settings"
        return {"state": "UNAVAILABLE", "token_state": token, "login": login,
                "detail": f"Kite session {'expired' if token == 'EXPIRED' else 'not logged in'}: {hint}"
                          + (f" ({login['detail']})" if (login or {}).get("in_flush_window") else "")}
    return {"state": "UNKNOWN", "token_state": token or None, "detail": body.get("kite_token_detail") or "token not checked yet",
            "login": login}


def block_reason(quote: dict | None) -> str | None:
    """Why APPROVE is blocked (None when OK). Shown to the user; never silent."""
    if not quote or quote.get("verdict") == OK:
        return None
    return f"Liquidity {quote.get('verdict')}: " + "; ".join(quote.get("reasons") or ["no live quote"])
