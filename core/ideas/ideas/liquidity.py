"""Live liquidity quote for an option idea at approval time (T-278 / T-318, R-092).

An option idea is approvable only with a live quote: spread %, day volume and open interest, judged against the
limits already in ``config/risk.yaml`` (``option_quality``). The quote comes from the Kite-built Insight chain on
loopback (:8004, INSIGHT_DATA_BASE_URL), which is already cached there: this module NEVER calls Kite, holds no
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

Verdict: OK | THIN (a limit fails) | NO_QUOTE (no usable quote: fail closed). NO_QUOTE is never approvable; THIN is
approvable only with a written override reason (owner, 22 Oct 2026, docs/DECISIONS.md), like any other overridable
gate BLOCK. The card still shows everything. Thresholds are the existing, still UNVALIDATED ones.

T-976 (from T-973, IEX 107 PE on 16 Oct): every quote block also carries its exit facts (best bid, best ask, spread %
of premium, day volume, OI, minutes since the last trade), each with its as-of or UNAVAILABLE with a reason; a THIN
entry card carries a plain 'hard to exit' line (hard_to_exit; owner 22 Oct: an entry alert again, no longer
watch-only); an open option position's exit is valued at the fresh best bid (exit_value), the last traded price only
as a labelled fallback.
"""
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import logging
import os
import re
from urllib.parse import quote as _url_quote
from datetime import date, datetime

from ideas.ideas import ports
from ideas.ideas.params import QuoteAgeNotConfigured, quote_max_age_seconds
from shared.contracts.numeric import finite_number as _num
from quote_tape import DESK_TAPE_FILE, TAPE_FILES, QuoteTape, TapeReplay
from single_flight import Flight, SingleFlight
from ideas import chain_symbols, clock as clk, memory_policy
from shared.observability.incidents import IncidentLog
from ideas.inbox import HELD_BACKTEST
from shared.observability.supervisor import report_process
from ideas.loopback_url import caller_headers

_TAPE = QuoteTape.from_env(DESK_TAPE_FILE)   # T-827: off unless MIA_QUOTE_TAPE_DIR is set

_log = logging.getLogger(__name__)
CACHE: dict[str, tuple[float, dict | None]] = memory_policy.BoundedDict(memory_policy.LIQUIDITY_CACHE_MAX)   # T-3062
_INFLIGHT: dict[str, asyncio.Future] = {}
_QSTATE: dict = {"backoff_until": 0.0, "backoff_reason": None, "pending": {}}   # T-526 batch state
MAX_BATCH = 100                  # contracts per Insight option-quotes request (one request per read cycle)
# T-526 / T-1967: the Insight option-quotes batches in flight, under the one single-flight rule (core/single_flight.py):
# a reader joins the batches covering its contracts and starts ONE for the rest (a batch takes later readers'
# contracts until it is sent, up to MAX_BATCH). Before, the waiting read joined a running batch and only THEN sent its
# own for what that batch did not cover (two waits in a row behind Insight's 2 s cap).
_FLIGHTS = SingleFlight(MAX_BATCH)
# T-2919 (live 5 Nov: option-quotes p95 1.8-2.0 s; this caller made 30 of 64 Kite quote calls in a 2.5-minute sample):
# market-data answers a contract at once from its last body, and folds its refresh into the one Kite fetch of every
# contract asked recently, only while that contract was asked within its OPTION_QUOTE_SERVE_STALE (60 s,
# core/market_data/chain.py); a contract asked again later counts as never asked: the request waits on a fresh Kite fetch
# of its own (up to OPTION_QUOTE_WAIT, 2 s). The strike probe revisits a symbol's candidate strikes about every 75 s, so
# every revisit was such a cold ask. Now (1) a contract this process asked within HELD_ASK_S is "held" at market-data and
# goes in a batch of its own (_HELD_FLIGHTS), never mixed with cold ones: a held batch is answered at once, and a cold
# batch still waits for its fetch, so a first sight keeps its quote for the lane's second look (T-2402); (2) a contract
# the strike probe asked within WARM_HOLD_S is re-asked in the background once its last ask is REASK_S old (keep_warm /
# warm_tick, its own loop: the probe asks in bursts, one fast pass a minute or so apart), so it stays held between visits
# and its refresh rides the shared fetch instead of a fetch of its own. The gate is unchanged: every answer is still
# judged by its own exchange timestamp against approval_quote.max_quote_age_seconds (config/ideas.yaml, read by
# params.quote_max_age_seconds, applied in _judge: older fails closed), and a copy past that limit is still pending
# (strike_answer).
# Technical bounds, no trading value: HELD_ASK_S keeps 15 s of margin below market-data's 60 s window; REASK_S (+ one
# WARM_TICK_S) is how old an ask gets before it is repeated, so what market-data holds for a revisit was fetched at most
# about REASK_S + WARM_TICK_S + its 10 s TTL ago; WARM_HOLD_S covers two of the probe's ~75 s revisits, after which a
# contract no longer probed is let go.
MARKET_DATA_SERVE_WINDOW_S = 60.0   # mirror of market_data.chain.OPTION_QUOTE_SERVE_STALE (a test pins them equal)
HELD_ASK_S = MARKET_DATA_SERVE_WINDOW_S - 15.0
REASK_S = 20.0
WARM_HOLD_S = 150.0
_HELD_FLIGHTS = SingleFlight(MAX_BATCH)
# T-2893 (live 6 Nov 09:35-10:10: option-quotes p95 1.3-2.0 s, p50 20 ms, budget 500 ms). Not the batching: one request
# carries 59-66 contracts in ONE Kite /quote call of 60-90 ms. The slow requests are the first-sight batches, which waited
# for their Kite fetch while it queued in the normal lane for the 0.8/s quote budget (one slot = 1.25 s): 3-5 calls fall in
# the same seconds after each minute (recorder 2, indices 1, this probe at bar close + 5 s), so queue_wait_ms read
# 1.15-1.19 s. A reader nothing waits on (the strike probe, a Desk build, the keep-warm) now asks with NO_WAIT_MS: answered
# inside it, `pending` while the one fetch runs, and the lane's second look collects the landed quote (second_look_wait).
# Waiting reads (approval, card annotation) keep OPTION_QUOTE_WAIT in their own flights. Technical bound under the route's
# 500 ms budget (core/config/ui/perf-budget.json); it covers market-data's engine read too. The gate is unchanged.
NO_WAIT_MS = 350
_NO_WAIT_FLIGHTS = SingleFlight(MAX_BATCH)
_MAX_WAIT_MS: contextvars.ContextVar[int | None] = contextvars.ContextVar("ideas_quote_max_wait_ms", default=None)
SECOND_LOOK_ASKS = 4   # T-2893: at most this many re-asks in one second look, each answered inside NO_WAIT_MS (technical)
_ASKED: dict[str, float] = {}     # tradingsymbol -> when this process last sent it to market-data (engine monotonic)
_PROBED: dict[str, float] = {}    # tradingsymbol -> when the strike probe last asked for it (engine monotonic)
# T-2396: the reason of a contract whose quote was asked in the background and has not arrived yet (not a refusal of
# the contract: the strike probe records it as QUOTE_PENDING and judges it on a later pass)
QUOTE_COMING = "the live quote is being fetched in the background (shown on the next refresh)"
# T-526: the answers of THIS read's prefetch, so a card annotated after the TTL expired (a slow read) still sees them
_READ: contextvars.ContextVar[dict | None] = contextvars.ContextVar("idea_quote_read", default=None)
# T-1501 / T-1148: True inside a /monitor (Desk) build (monitor.build_monitor, never the worker pass or an approval):
# its card quote read takes the engine stream and the cache only and never waits for Insight's REST batch
_BUILD_READ: contextvars.ContextVar[bool] = contextvars.ContextVar("idea_quote_build_read", default=False)
_LIVE = {"KITE_LIVE", "NSE_LIVE", "FYERS_LIVE", "KITE_WS_LIVE"}   # KITE_WS_LIVE: the engine's WebSocket (T-808)
_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9&_-]{0,29}$")
# T-1289 (live 22 Oct: WIPRO26NOV192.5CE, listed by Kite, was dropped from every read and never quoted): a Kite
# tradingsymbol carries a fractional strike with a '.', so the validator must accept it (market_data.chain agrees).
_TRADINGSYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9&_.-]{1,39}$")
OK, THIN, NO_QUOTE = "OK", "THIN", "NO_QUOTE"


def _env_float(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.getenv(name, str(default))))
    except ValueError:
        return default


def _ttl() -> float:
    return _env_float("IDEAS_QUOTE_TTL_SECONDS", 10.0)


# T-1290 / T-1467: one WARN per incident (shared.observability.incidents, shared with the Tracker and Insight data);
# the engine clock decides its age, so a sandbox replay reads its own time
_CHAIN_INCIDENTS = IncidentLog(_log, "idea_quote_chain_failed", monotonic=lambda: clk.monotonic())


def _base() -> str:
    from ideas.loopback_url import market_data_url
    return market_data_url()


# T-1557 (23 Oct: ~3,560 of this module's Kite quote reads reached market-data untagged, caller "unknown"): every
# market-data request of this module (option-quotes batch, option chain, /health) names its caller, so the System
# "Kite API use" table counts them exactly. Header and tag rule: market_data.kite CALLER_HEADER / caller_tag (T-1313).
CALLER_HEADERS = caller_headers("orchestrator-liquidity")


def _client(timeout: float):
    """T-1349: the default Insight client, with the process's shared TLS context (no CA-bundle load on the loop).
    T-1557: tagged with this module's caller (CALLER_HEADERS)."""
    from ideas.loopback_url import service_client
    return service_client(timeout, headers=CALLER_HEADERS)


async def _get_json(factory, timeout: float, url: str, lenient: bool = False,
                    error_detail: bool = False) -> tuple[int, object]:
    """T-1349: one GET with a TOTAL deadline (loopback_url.within), returning (status, body). Default: the body is read
    only on a 200 and an unreadable 200 body raises (the caller's failure path, as before); ``lenient``: the body of
    any status is read and a non-JSON body is None (the batch's rule, as before). ``error_detail`` (T-1566): the body
    of a non-200 answer is its ``detail`` text (None when unreadable), so the chain read can tell an "Unknown symbol"."""
    from ideas.loopback_url import within

    async def call() -> tuple[int, object]:
        async with factory(timeout) as client:
            response = await client.get(url)
            if not lenient:
                if error_detail and response.status_code != 200:
                    return response.status_code, chain_symbols.detail_of(response)
                return response.status_code, response.json() if response.status_code == 200 else None
            try:
                return response.status_code, response.json()
            except Exception:   # noqa: BLE001 - a non-JSON body is just an unusable answer
                return response.status_code, None
    return await within(call(), timeout)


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
    if hit and clk.monotonic() - hit[0] < _ttl():
        return hit[1]
    task = _INFLIGHT.get(key)
    if task is not None and task.get_loop() is not asyncio.get_running_loop():
        return await load()   # T-1247: a flight of another event loop (the save-time judgement) cannot be awaited here
    if task is None:
        task = _INFLIGHT[key] = asyncio.ensure_future(load())
        task.add_done_callback(lambda _t, k=key: _INFLIGHT.pop(k, None))
    return await asyncio.shield(task)


async def fetch_chain(symbol: str, expiry: str | None, client_factory=None) -> dict | None:
    """The Insight chain (loopback), cached for the TTL, one in-flight request per (symbol, expiry). None on any
    trouble (also cached for the TTL, so a recovered Insight is seen within one TTL). T-1389: with a quotes port
    installed (a sandbox run) there is no chain (none is recorded): None, and option_quote reads the contract's own
    recorded quote instead. T-1566: an underlying market-data builds no chain for (a stock) is never asked: that
    request was always a 400 "Unknown symbol", so the answer (None) is the same without it (ideas.chain_symbols)."""
    if ports.quotes() is not None:
        return None
    base, factory = _base(), client_factory or _client
    if not chain_symbols.may_ask(symbol, base, factory):
        return None
    key = f"{base}|{symbol}|{expiry or ''}"

    async def load() -> dict | None:
        url = f"{base}/api/market/option-chain/{symbol}" + (f"?expiry={expiry}" if expiry else "")
        try:
            status, body = await _get_json(factory, _env_float("IDEAS_QUOTE_TIMEOUT_SECONDS", 3.0), url,
                                           error_detail=True)
            chain_symbols.note_answer(symbol, base, status, body)
            chain = body if status == 200 else None
        except Exception as exc:   # noqa: BLE001 - upstream trouble is NO_QUOTE, never an error
            _CHAIN_INCIDENTS.failed(symbol, type(exc).__name__)   # T-1290: one WARN per incident, not one per TTL
            CACHE[key] = (clk.monotonic(), None)
            return None
        _CHAIN_INCIDENTS.recovered(symbol)
        chain = chain if isinstance(chain, dict) and chain.get("symbol") in (None, symbol) else None
        CACHE[key] = (clk.monotonic(), chain)   # a failure is cached too: Insight down costs one timeout per TTL
        return chain
    if _BUILD_READ.get():
        # T-1974 / T-2026 (live 28 Oct in session: GET /desk/watch 4.2 s; the NIFTY chain read waits up to 3 s once its
        # 10 s TTL has run out): a Desk read (build_read) never waits for a chain it already holds. A chain past the TTL
        # but younger than _ttl_stale() is answered as it is, while ONE background read (the shared flight) refreshes
        # it; build_quote still judges it by the chain's own timestamp (IDEAS_QUOTE_MAX_AGE_SECONDS), so an old chain
        # is NO_QUOTE, never fresh. No chain held, a failed read held, or an approval / worker read: as before (waits).
        hit = CACHE.get(key)
        age = clk.monotonic() - hit[0] if hit else None
        if hit and hit[1] is not None and _ttl() <= age < _ttl_stale():
            if key not in _INFLIGHT:
                task = _INFLIGHT[key] = asyncio.ensure_future(load())
                task.add_done_callback(lambda _t, k=key: _INFLIGHT.pop(k, None))
            return hit[1]
    return await _shared(key, load)


EQUITY_QUOTE_TIMEOUT_S = 3.0   # T-501: the approval's one equity quote read (the option batch's client cap)


async def equity_quote(symbol: str | None, client_factory=None) -> tuple[dict | None, str | None]:
    """T-501 (audit K4: "equity cards approvable with no live price"): the live NSE price of a stock idea at approval,
    from Insight's shared quote route (/api/market/quotes: the Kite WebSocket book, else Kite REST), as
    ({"ltp", "as_of", "source"}, None), or (None, a plain reason). ``as_of`` is Kite's own quote time (IST), so the gate's
    quote age limit applies to the price, not to our read. Never raises; nothing is fetched while the market is quiet."""
    sym = str(symbol or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9&._-]{1,60}", sym):
        return None, "the card names no NSE stock"
    if quiet_since(clk.now()) is not None:
        return None, "the market is closed, so there is no live price"
    try:
        status, body = await _get_json(client_factory or _client, EQUITY_QUOTE_TIMEOUT_S,
                                       f"{_base()}/api/market/quotes?symbols={_url_quote('NSE:' + sym, safe='')}")
    except Exception as exc:   # noqa: BLE001 - fail closed: no quote, with the reason
        return None, f"the live price could not be read ({type(exc).__name__})"
    row = ((body or {}).get("quotes") or {}).get(f"NSE:{sym}") if status == 200 and isinstance(body, dict) else None
    if not isinstance(row, dict):
        return None, "the live price is still being fetched" if sym in str((body or {}).get("pending") or "") \
            else "no live price was returned for it"
    ltp, stamp = _num(row.get("last_price")), str(row.get("timestamp") or row.get("last_trade_time") or "")
    try:
        at = datetime.fromisoformat(stamp.replace(" ", "T"))
    except ValueError:
        return None, "the live price has no time"
    if ltp is None or ltp <= 0:
        return None, "the live price is missing or zero"
    at = at if at.tzinfo else at.replace(tzinfo=clk.IST)   # Kite's quote time is exchange (IST) time
    return {"ltp": ltp, "as_of": at.isoformat(), "source": row.get("feed") or "KITE"}, None


def reset_quote_state() -> None:
    """Forget the in-flight batch, backoff and pending notes (tests; the TTL CACHE is cleared separately)."""
    _QSTATE.clear()
    _QSTATE.update({"backoff_until": 0.0, "backoff_reason": None, "pending": {}})
    _FLIGHTS.clear()
    _HELD_FLIGHTS.clear()
    _NO_WAIT_FLIGHTS.clear()
    _ASKED.clear()
    _PROBED.clear()
    _WARM_LOOP["task"] = None


def _running_flights() -> list[Flight]:
    """Every option-quotes batch in flight: the cold ones and the held ones (T-2919)."""
    return _FLIGHTS.running() + _HELD_FLIGHTS.running() + _NO_WAIT_FLIGHTS.running()


def quote_coming(answer) -> bool:
    """T-2396: True for a no-wait read's answer whose quote was asked in the background and has not arrived yet."""
    return isinstance(answer, tuple) and len(answer) == 2 and answer[0] is None and answer[1] == QUOTE_COMING


def stale_copy(answer) -> bool:
    """T-2402 (live 2 Nov: first sights 25-178 min after their bar, contracts flipping strike between passes): True for
    a no-wait read's expired copy of an earlier read (cache_read STALE_CACHE / LAST_LIVE / STREAM_*: NOT_FRESH_READS)
    while a fresh read is fetched in the background. Such a copy says nothing about the strike's liquidity NOW: judged
    on it, a screen symbol revisited a minute after its quote landed read 'option chain is stale (61s old)', so the walk
    refused the rule strike and chose a farther one, or no strike at all, pass after pass."""
    if not (isinstance(answer, tuple) and len(answer) == 2 and isinstance(answer[0], dict)):
        return False
    read = answer[0].get("cache_read")
    return isinstance(read, dict) and read.get("read") in NOT_FRESH_READS


def strike_answer(tradingsymbol: str, answer) -> tuple | None:
    """Alert review 6 Nov (finding 1): the answer the strike probe judges a contract on, None while there is nothing to
    judge. One age rule with approval: a no-wait read that has no fresh answer (quote still coming, or an expired copy)
    is judged on the contract's newest live quote while its OWN exchange time is within the gate's limit
    (_last_live, approval_quote.max_quote_age_seconds, 60 s). The probe used to demand a read within the 10 s cache
    window (_ttl), stricter than approving the trade, so a visit 11 s after the quote landed was pending again. Beyond
    the limit it stays pending, never a verdict on the strike (T-2402: 'option chain is stale (61s old)' refused liquid
    strikes and flipped the contract). A read that failed (no quote, backoff) is not pending: it fails closed."""
    if answer is None:
        return None, "no quote read"
    if not (quote_coming(answer) or stale_copy(answer)):
        return answer
    last = _last_live(tradingsymbol)
    return None if last is None else (last, None)


async def await_background(tradingsymbols, timeout: float) -> int:
    """T-2402: wait at most ``timeout`` seconds for the background option-quote batches ALREADY in flight that cover
    ``tradingsymbols`` (the strike probe's no-wait read sent them); never starts a batch, never raises. Returns how many
    batches were awaited. The fast pass's second look calls it once per lane, after every other symbol of the lane was
    worked, so no symbol waits behind it.
    """
    wanted = {str(s).upper() for s in tradingsymbols or [] if isinstance(s, str)}
    if not wanted or timeout <= 0:
        return 0
    tasks = [f.task for f in _running_flights() if f.task is not None and wanted & set(f.names)]
    if not tasks:
        return 0
    # asyncio.wait never raises for a batch that failed (_load_batch never raises; its backoff is the next read's answer)
    await asyncio.wait(set(tasks), timeout=timeout)
    return len(tasks)


async def second_look_wait(tradingsymbols, timeout: float) -> int:
    """T-2893: the lane's second look. Waits for the batches in flight (await_background), then re-asks the contracts
    market-data answered ``pending``: those batches now end inside NO_WAIT_MS while the Kite fetch still runs, and a re-ask
    is answered as soon as the fetch landed. At most SECOND_LOOK_ASKS re-asks and never past ``timeout``, so the pass stays
    bounded; a contract still pending goes to the next pass (keep_warm holds it). Returns how many batches it awaited."""
    wanted = sorted({str(s).upper() for s in tradingsymbols or [] if isinstance(s, str)})
    deadline = clk.monotonic() + timeout
    awaited = await await_background(wanted, timeout)
    for _ in range(SECOND_LOOK_ASKS):
        pending = _QSTATE.get("pending") or {}
        still = [s for s in wanted if s in pending and _fresh_quote(s) is None]
        left = deadline - clk.monotonic()
        if not still or left <= 0:
            break
        flights = _batches(still, None, background=True)
        if not flights:   # the backoff holds: nothing was sent
            break
        await asyncio.wait(set(flights), timeout=left)
        awaited += len(flights)
    return awaited


def _quote_key(tradingsymbol: str) -> str:
    return f"{_base()}|quote|{tradingsymbol}"


def _cached(tradingsymbol: str) -> tuple[tuple | None, float | None]:
    """T-1501: THE cache read of one contract's last answer, for every reader: ((quote, reason), age in seconds since this
    process stored it), or (None, None). Freshness is the caller's window (_ttl, _ttl_stale)."""
    hit = CACHE.get(_quote_key(tradingsymbol))
    if not hit or not isinstance(hit[1], tuple) or len(hit[1]) != 2:
        return None, None
    return hit[1], clk.monotonic() - hit[0]


def fresh_answer(tradingsymbol: str):
    """T-3132: the newest answer this process already holds for a contract, read from memory: never a fetch."""
    return _cached(tradingsymbol)[0]


def answer_spread_pct(answer) -> float | None:
    """T-3132: the two-sided spread of a quote answer, % of mid (the same figure ``build_quote`` judges); None without one."""
    quote = answer[0] if isinstance(answer, tuple) and len(answer) == 2 else None
    leg = quote.get("leg") if isinstance(quote, dict) and isinstance(quote.get("leg"), dict) else {}
    bid, ask = _num(leg.get("bidprice")), _num(leg.get("askPrice"))
    if not bid or not ask or bid <= 0 or ask <= bid:
        return None
    return round((ask - bid) / ((ask + bid) / 2) * 100, 2)


def _fresh_quote(tradingsymbol: str):
    answer, age = _cached(tradingsymbol)
    return answer if answer is not None and age < _ttl() else None


def stream_quiet(quote) -> bool:
    """T-1148: a display answer of a contract the stream holds with no update since (stream_quote QUIET)."""
    return isinstance(quote, dict) and isinstance(quote.get("stream"), dict) and quote["stream"].get("state") == "QUIET"


def stream_display(quote) -> bool:
    """T-1972: a display-only stream answer (ws_quotes.quiet_quote, it carries a ``stream`` block): QUIET, or a fresh
    packet whose book is not complete. Never stored in the gate cache and never a fresh read (NOT_FRESH_READS)."""
    return isinstance(quote, dict) and isinstance(quote.get("stream"), dict)


async def _stream_answers(symbols: list[str], contracts: dict[str, dict], ws_factory=None,
                          timeout: float | None = None, quiet: bool = False) -> tuple[dict[str, dict], str | None]:
    """T-1501: THE engine-stream read of every quote path (waiting and no-wait): the contracts the signal engine's
    WebSocket answers with a fresh complete book (ws_quotes, tier C lease), each stored in the cache as a live answer.
    T-1148 ``quiet`` (display reads only): also the contracts the stream holds with no update since (QUIET, labelled
    "last trade HH:MM"); those are NEVER stored in the cache, so no gate, card verdict or approval reads them.
    Returns ({tradingsymbol: quote}, why the engine read failed or None). Never raises."""
    if not symbols or not contracts:
        return {}, None
    from ideas.ideas import ws_quotes
    ws_quotes.LAST_FAILURE.set(None)
    wanted = {s: contracts[s] for s in symbols if s in contracts}
    # the waiting read keeps ws_quotes' own deadline; the no-wait read passes its shorter one
    extra = {"quiet": True} if quiet else {}   # the waiting read's call is exactly as before
    streamed = await (ws_quotes.fetch(wanted, ws_factory, **extra) if timeout is None
                      else ws_quotes.fetch(wanted, ws_factory, timeout=timeout, **extra))
    failed = ws_quotes.LAST_FAILURE.get()
    now = clk.monotonic()
    for s, quote in streamed.items():
        if not stream_display(quote):   # T-1972: a display-only answer (QUIET, or an incomplete book) is never cached
            _store(s, now, (quote, None))
    return streamed, failed


def _store(tradingsymbol: str, now: float, answer: tuple[dict | None, str | None]) -> None:
    """Cache one answer for the TTL and, for a live quote, remember it as the contract's last live quote (T-1293)."""
    CACHE[_quote_key(tradingsymbol)] = (now, answer)
    quote = answer[0]
    at = _stamp(quote.get("timestamp")) if isinstance(quote, dict) and quote.get("source") in _LIVE else None
    if at is None:
        return
    old = CACHE.get(_live_key(tradingsymbol))
    old_at = _stamp(old[1].get("timestamp")) if old and isinstance(old[1], dict) else None
    if old_at is None or at >= old_at:   # never replaced by an older copy (Insight's served-stale body)
        CACHE[_live_key(tradingsymbol)] = (now, quote)


def _live_key(tradingsymbol: str) -> str:
    return f"{_base()}|live|{tradingsymbol}"


def chains_held() -> int:
    """T-3062: how many of the CACHE entries are whole option chains (the heavy ones); for the pass line's heap gauge."""
    return sum(1 for key in list(CACHE) if "|quote|" not in key and "|live|" not in key and not key.endswith("|health"))


def _last_live(tradingsymbol: str) -> dict | None:
    """T-1293: the contract's newest live quote (WebSocket or Insight) while its OWN exchange timestamp is within the
    gate's quote age limit (ideas.yaml approval_quote, the limit _judge applies), marked LAST_LIVE with how long ago this process got
    it; None beyond the limit (fail closed: the card stays NO_QUOTE)."""
    entry = CACHE.get(_live_key(tradingsymbol))
    quote = entry[1] if entry and isinstance(entry[1], dict) else None
    at = _stamp(quote.get("timestamp")) if quote else None
    try:
        limit = quote_max_age_seconds()
    except QuoteAgeNotConfigured:   # T-2500: no limit configured = no quote is fresh enough (fails closed)
        return None
    if at is None or (clk.now() - at).total_seconds() > limit:
        return None
    return _with_read(quote, "LAST_LIVE", clk.monotonic() - entry[0])


def _older(quote: dict, than: dict) -> bool:
    mine, other = _stamp(quote.get("timestamp")), _stamp(than.get("timestamp"))
    return other is not None and (mine is None or mine < other)


async def fetch_contract_quote(tradingsymbol: str, client_factory=None) -> tuple[dict | None, str | None]:
    """T-526: the single-contract quote for one card, read ONLY from what prefetch_contract_quotes stored for this read
    cycle. Never a network call (the per-card path of the first deploy queued ~50 requests on Insight). A miss is
    (None, reason): NO_QUOTE, fail closed. ``client_factory`` is accepted for call compatibility and ignored.

    T-1293 (live 22 Oct 10:16-10:21: ~52 pending cards flapped OK <-> LIQUIDITY_NO_QUOTE between /monitor builds while
    Insight's Kite fetches queued on the shared quote budget): when this read has no answer for the contract (Insight
    answered it `pending`, or the backoff holds) or only an OLDER copy than one already seen (Insight's served-stale
    body after the WebSocket book went quiet), the newest live quote is used while its own exchange timestamp is within
    the gate's limit, labelled LAST_LIVE with its cache age. Beyond the limit nothing changes: NO_QUOTE. A contract
    Kite has no quote for, or that is not listed, is never covered by an older quote."""
    hit = (_READ.get() or {}).get(tradingsymbol) or _fresh_quote(tradingsymbol)
    last = _last_live(tradingsymbol)
    if hit is not None:
        return (last, None) if last is not None and isinstance(hit[0], dict) and _older(hit[0], last) else hit
    if last is not None:
        return last, None
    note = (_QSTATE.get("pending") or {}).get(tradingsymbol)
    if note and clk.monotonic() - note[0] < _ttl():
        return None, note[1]
    left = (_QSTATE.get("backoff_until") or 0.0) - clk.monotonic()
    if left > 0:
        return None, f"Insight option-quotes paused for {left:.0f}s after a failed read ({_QSTATE.get('backoff_reason')})"
    return None, "no live quote was fetched for this contract in this read"


def _ttl_stale() -> float:
    """T-1267: how long an expired cached quote is still shown (with its cache age) by a no-wait read. Technical cache
    window, no trading value: the quote's own exchange timestamp still decides fresh vs stale (exit_value's limit)."""
    return max(_ttl(), _env_float("IDEAS_QUOTE_SERVE_STALE_SECONDS", 60.0))


WS_NOWAIT_TIMEOUT = 0.5   # T-1267: the no-wait read's engine WebSocket read (loopback, in-memory ticks) gives up after this


async def prefetch_contract_quotes(tradingsymbols, client_factory=None, ws_factory=None, wait: bool = True,
                                   background: bool = False) -> dict:
    """ONE ``/api/market/option-quotes?ts=A,B,...`` request for every contract of this read cycle not already in the
    TTL cache (at most MAX_BATCH; Insight serves it with one Kite /quote call). Load rules (T-526 re-land):
    concurrent readers share one in-flight request (single flight); a failed or timed-out request starts a backoff
    (IDEAS_QUOTE_BACKOFF_SECONDS, default 30 s) during which no request is sent; the client timeout is at most 3 s.
    Never raises. Returns this read's answers and keeps them for the calling task (context variable), so the cards
    read them with fetch_contract_quote even if the TTL runs out while the queue is annotated.

    DF-4 / T-808 phase 2: an item may be the contract dict instead of its tradingsymbol. A contract with an
    instrument token is first read from the signal engine's WebSocket (tier C lease, ws_quotes); only contracts
    without a fresh, complete WebSocket book go to Insight, so the REST batch shrinks as the stream warms up.

    T-1267 ``wait=False`` (the /monitor GET's exit values only): see read_without_waiting. It never awaits the Insight
    request and never sets this read's card snapshot or the tape (the approval-queue annotation still makes its own
    waiting read, so no card verdict or gate changes).

    T-2396 ``background`` (the strike probe, IdeasService._strike_quotes): a gate read that never waits, answered like
    a Desk build's read (the stream's fresh complete books, the cache, an expired copy labelled STALE_CACHE that the
    gate still judges by its own exchange timestamp); every other contract is asked as ONE background batch and is
    answered (None, QUOTE_COMING), which the probe records as QUOTE_PENDING and judges on a later pass."""
    contracts: dict[str, dict] = {}
    for item in tradingsymbols or []:
        if isinstance(item, dict) and isinstance(item.get("tradingsymbol"), str):
            contracts.setdefault(item["tradingsymbol"].upper(), item)
    symbols = list(dict.fromkeys(s.upper() for s in (i.get("tradingsymbol") if isinstance(i, dict) else i
                                                     for i in tradingsymbols or [])
                                 if isinstance(s, str) and _TRADINGSYMBOL.match(s.upper())))
    port = ports.quotes()
    if port is not None:
        return await _from_port(port, symbols, contracts)
    if quiet_since(clk.now()) is not None:   # G6 #8: no price can move, so nothing is fetched (no Kite, no Insight)
        return await _closed_answers(symbols, wait)
    if not wait:   # display reads (exit values, display quotes): a QUIET stream contract is answered, no REST (T-1148)
        return await read_without_waiting(symbols, contracts, client_factory, ws_factory, display=True)
    if background:   # T-2396 strike probe; T-2919: its candidates are kept held at market-data between visits
        got = await read_without_waiting(symbols, contracts, client_factory, ws_factory, tape=True)
        keep_warm(symbols, client_factory)
        return got
    if _BUILD_READ.get():   # T-1501 / T-1148: a Desk build, see build_read
        return await read_without_waiting(symbols, contracts, client_factory, ws_factory, tape=True)
    streamed, ws_failed = await _stream_answers(symbols, contracts, ws_factory)
    got = {s: (quote, None) for s, quote in streamed.items()}
    rest = [s for s in symbols if s not in got]
    snapshot = {**got, **(await _prefetch(rest, client_factory) if rest else {})}
    if ws_failed:
        snapshot.update(await _after_ws_failure(rest, contracts, snapshot, client_factory))
    _READ.set(snapshot)
    for quote, _reason in snapshot.values():   # T-827: tape what the gate used (WebSocket or REST) for the REPLAY
        if quote:
            _TAPE.record(quote)
    return snapshot


async def watch_quotes(contracts: list[dict], client_factory=None, ws_factory=None) -> dict:
    """T-1990: the idea stop watch's read. Every contract the engine stream holds is answered from the stream: a fresh
    complete book, or its last packet with its own exchange time (a QUIET or partial book; ws_quotes quiet). Only the
    contracts the stream does not hold go through the waiting read (prefetch_contract_quotes: REST, taped, cached).
    Why: an ACTIVE idea's contract is leased on the stream every pass (tier D), but a thin stock option rarely has a
    complete book fresh within 10 s, so the waiting read sent it to Insight's REST batch and, while that batch was
    pending or backing off, the idea read UNAVAILABLE although the stream held its price (live 30 Oct: 1-6 ACTIVE ideas
    a pass). A stream answer is never stored in the gate cache here; the stop watch judges it by its own exchange time
    (stop_watch.stop_quote_state, 60 s), so an old packet is STALE, never CLEAR. Never raises."""
    wanted: dict[str, dict] = {}
    for item in contracts or []:
        if isinstance(item, dict) and isinstance(item.get("tradingsymbol"), str) \
                and _TRADINGSYMBOL.match(item["tradingsymbol"].upper()):
            wanted.setdefault(item["tradingsymbol"].upper(), item)
    if not wanted or ports.quotes() is not None or quiet_since(clk.now()) is not None:
        return await prefetch_contract_quotes(contracts, client_factory, ws_factory)
    try:
        streamed, _failed = await _stream_answers(list(wanted), wanted, ws_factory, quiet=True)
    except Exception:  # noqa: BLE001 - the waiting read answers every contract instead
        streamed = {}
    got = {s: (_with_read(q, ("STREAM_QUIET" if stream_quiet(q) else "STREAM_PARTIAL") if stream_display(q)
                          else "WEBSOCKET", 0.0), None) for s, q in streamed.items()}
    rest = [c for s, c in wanted.items() if s not in got]
    if rest:
        got.update(await prefetch_contract_quotes(rest, client_factory, ws_factory))
    return got


def quiet_since(now: datetime) -> datetime | None:
    """THE quiet-market answer (shared.session.quiet_since): the F&O close that began the current quiet spell, or None
    while prices can move or the calendar cannot say (fail closed: the in-session rules apply)."""
    import shared.session
    return shared.session.quiet_since(now)


CLOSED_NO_QUOTE = "market closed: no stored quote for this contract (nothing is fetched while closed)"


async def _closed_answers(symbols: list[str], wait: bool) -> dict:
    """G6 #8 (time-awareness audit, owner 24 Oct 2026; 22 Oct 06:12-06:45 night ideas_quote_batch incidents): while the
    market is quiet every quote read is answered from the last stored quote of each contract (the live quote this
    process kept, else the recorded tape) with no network call; quote_freshness labels one that was fresh at the close
    as the closing value (never "N s old") and read_state still refuses it as a fresh read, so no gate uses it. A
    contract with nothing stored is (None, CLOSED_NO_QUOTE). The waiting read keeps them for the cards (_READ)."""
    stored = await last_stored_quotes(symbols, clk.now()) if symbols else {}
    snapshot = {s: (stored[s], None) if s in stored else (None, CLOSED_NO_QUOTE) for s in symbols}
    if wait:
        _READ.set(snapshot)
    return snapshot


async def _from_port(port, symbols: list[str], contracts: dict[str, dict]) -> dict:
    """T-1389: this read's answers from the installed quotes port (a sandbox run: the recorded tape at the clock),
    cached and kept for the read exactly like live answers; a contract with nothing recorded is (None, "DATA_GAP: ..."),
    which the gate judges NO_QUOTE (fail closed). Nothing is taped (the tape is the live record)."""
    snapshot = await port.option_quotes(symbols, contracts) if symbols else {}
    now = clk.monotonic()
    for s, answer in snapshot.items():
        _store(s, now, answer)
    _READ.set(snapshot)
    return snapshot


async def _after_ws_failure(rest: list[str], contracts: dict[str, dict], snapshot: dict, client_factory) -> dict:
    """T-1290 (live 22 Oct 09:58: NESTLEIND / DELHIVERY / ASIANPAINT NOV PE cards flipped to LIQUIDITY_NO_QUOTE while
    market-data quoted them KITE_LIVE). Contracts the engine WebSocket normally answers are never asked of Insight, so its
    per-contract cache is cold for them; when the WebSocket read fails (timeout, refused) they all go to Insight at once,
    Insight's Kite fetch outlasts its OPTION_QUOTE_WAIT (2 s) and it answers them `pending`, which the card read as
    NO_QUOTE until the next read. This asks Insight ONCE more, within the same read, for exactly those still-pending
    contracts: Insight's second request waits on the Kite fetch it already started (no extra Kite call), and the shared
    single flight and backoff still apply. Nothing answers -> they stay NO_QUOTE (fail closed). Bound: one more request
    of at most the 3 s client timeout, only in a read whose WebSocket read failed."""
    pending = _QSTATE.get("pending") or {}
    retry = [s for s in rest if s in contracts and snapshot.get(s) is None and s in pending]
    if not retry:
        return {}
    return await _prefetch(retry, client_factory)


def _with_read(quote: dict, read: str, age: float) -> dict:
    """A copy of a quote with how this read got it (T-1267): WEBSOCKET | CACHE | STALE_CACHE and the cache age."""
    return {**quote, "cache_read": {"read": read, "cache_age_s": round(max(0.0, age), 1)}}


@contextlib.contextmanager
def build_read():
    """T-1501 + T-1148 (23 Oct session: 755 slow Desk builds, median 1.46 s; in 522 of them the card quote stage sat
    at exactly the router's GET_QUOTE_WAIT_S cap of 0.8 s, waiting for Insight's REST batch while the quote class
    queued at 0.62/s and /option-quotes took 1.5 s on average). Inside this block (one /monitor build's card
    annotation, monitor.build_monitor) the waiting read answers like read_without_waiting: the engine WebSocket's
    fresh complete books first, then this process's cache; only the contracts the stream did not answer go to Insight,
    as ONE background batch (the shared single flight, TTL and backoff) that fills the cache for the next build and is
    taped like the waiting read. The build never awaits it.

    Labels are unchanged because the cards still read through fetch_contract_quote: a fresh cached answer, else the
    contract's last live quote within IDEAS_QUOTE_MAX_AGE_SECONDS marked LAST_LIVE (not fresh: NOT_FRESH_READS), else
    NO_QUOTE with its reason (fail closed). That is exactly what a card got before once the 0.8 s cap ran out. The
    approval path (use_cache=False) and the worker pass never enter this block, so they still wait for a fresh quote."""
    token = _BUILD_READ.set(True)
    try:
        yield
    finally:
        _BUILD_READ.reset(token)


async def read_without_waiting(symbols: list[str], contracts: dict[str, dict], client_factory=None,
                               ws_factory=None, tape: bool = False, display: bool = False) -> dict:
    """T-1267 (21 Oct session: the /monitor GET waited up to Insight's 2 s OPTION_QUOTE_WAIT on every rebuild with an
    open option leg, build p50 2.56 s). Answers at once: (1) the engine WebSocket's fresh complete books (a loopback
    in-memory read, WS_NOWAIT_TIMEOUT), (2) the TTL cache, (3) an expired cached quote up to _ttl_stale() s old, marked
    STALE_CACHE with its cache age. Every symbol not fresh in the cache starts ONE background Insight batch (the shared
    single flight, backoff respected) that fills the cache for the next read and the worker pass; nothing waits for it.
    A symbol with nothing cached is (None, reason). Each quote carries ``cache_read`` (how and how old); its own
    exchange ``timestamp`` is unchanged, so exit_value still judges fresh vs stale from it. Never raises.

    T-1148 ``display`` (prefetch wait=False: exit values and display quotes, never a card verdict): a contract the
    stream holds with no update since (QUIET) is answered from the stream, read STREAM_QUIET, and is NOT sent to
    Insight's REST batch (owner 24 Oct: quotes come from the stream first). A fresh cached REST answer still wins."""
    streamed, _failed = await _stream_answers(symbols, contracts, ws_factory, WS_NOWAIT_TIMEOUT, quiet=display)
    got: dict[str, tuple[dict | None, str | None]] = {}
    quiet: dict[str, dict] = {}
    for s, quote in streamed.items():
        if stream_display(quote):   # T-1972: QUIET, or a fresh packet with an incomplete book (display only)
            quiet[s] = quote
            continue
        got[s] = (_with_read(quote, "WEBSOCKET", 0.0), None)
        if tape:   # T-1501: a Desk build tapes what its cards use, as the waiting read did (T-827)
            _TAPE.record(quote)
    misses = []
    for s in symbols:
        if s in got:
            continue
        answer, age = _cached(s)
        if answer is not None and age < _ttl():
            got[s] = (_with_read(answer[0], "CACHE", age), None) if isinstance(answer[0], dict) else answer
            continue
        if s in quiet:
            got[s] = (_with_read(quiet[s], "STREAM_QUIET" if stream_quiet(quiet[s]) else "STREAM_PARTIAL", 0.0), None)
            continue
        misses.append(s)
        if answer is not None and isinstance(answer[0], dict) and age < _ttl_stale():
            got[s] = (_with_read(answer[0], "STALE_CACHE", age), None)
    if misses:
        _refresh_in_background(misses, client_factory, tape=tape)
        left = (_QSTATE.get("backoff_until") or 0.0) - clk.monotonic()
        why = (f"Insight option-quotes paused for {left:.0f}s after a failed read ({_QSTATE.get('backoff_reason')})"
               if left > 0 else QUOTE_COMING)
        for s in misses:
            got.setdefault(s, (None, why))
    return got


def _refresh_in_background(symbols: list[str], client_factory, tape: bool = False) -> None:
    """T-1267: ask Insight for these symbols without waiting: they join the batches in flight that cover them and ONE
    batch is sent for the rest, unless the backoff holds (_batches, the shared single flight).
    ``tape`` (T-1501, a Desk build's card read): the batch's quotes are taped when it lands, as the waiting read did."""
    _batches(symbols, client_factory, tape, background=True)


def keep_warm(probed: list[str], client_factory=None) -> None:
    """T-2919: note the strike probe's ``probed`` contracts (asked just now) and make sure the keep-warm loop runs, so
    they stay held at market-data until the probe's next visit (warm_tick). Never raises, never waits."""
    now = clk.monotonic()
    for s in probed:
        _PROBED[s] = now
    if _PROBED:
        _start_warm_loop(client_factory)


def warm_tick(client_factory=None) -> list[str]:
    """T-2919: ONE background batch of every contract the strike probe asked within WARM_HOLD_S whose last ask is REASK_S
    old but still held at market-data (asked within HELD_ASK_S), so the probe's next visit is answered at once and its
    refresh rides the shared fetch. A contract that fell out of the window is not revived (its next visit asks it cold,
    as before); a fresh cached one is skipped; nothing is sent while the backoff holds (_batches). Returns what it
    re-asked; never raises, never waits."""
    now = clk.monotonic()
    for s in [s for s, at in _PROBED.items() if now - at >= WARM_HOLD_S]:
        del _PROBED[s]
    held = [s for s in _PROBED if now - _ASKED.get(s, float("-inf")) < HELD_ASK_S and _fresh_quote(s) is None]
    if not any(now - _ASKED[s] >= REASK_S for s in held):
        return []
    # every held contract not asked within one TTL rides along: market-data refreshes them all in the one fetch this
    # ask starts anyway, and their asks stay in step (one re-ask round per REASK_S, not one per contract group)
    due = [s for s in held if now - _ASKED[s] >= _ttl()][:MAX_BATCH]
    _batches(due, client_factory, background=True)
    return due


WARM_TICK_S = 5.0   # T-2919: how often the keep-warm loop looks for due contracts (technical, no trading value)
_WARM_LOOP: dict = {"task": None}


def _start_warm_loop(client_factory=None) -> None:
    """The one keep-warm loop of this event loop: a warm_tick every WARM_TICK_S (engine clock) while any probed contract
    is within its hold; it ends by itself when none is, or when the market goes quiet (nothing can move: G6 #8)."""
    task = _WARM_LOOP.get("task")
    loop = asyncio.get_running_loop()
    if task is not None and not task.done() and task.get_loop() is loop:
        return

    async def run() -> None:
        while _PROBED:
            # the engine clock's sleep (a sandbox run never gets here: it answers from its quotes port first)
            await clk.sleep(WARM_TICK_S)
            if quiet_since(clk.now()) is not None:
                _PROBED.clear()
                break
            try:
                warm_tick(client_factory)
            except Exception as exc:   # noqa: BLE001 - a keep-warm hiccup only means the next visit asks cold
                _log.warning("idea_quote_keep_warm_failed error=%s", type(exc).__name__)
    _WARM_LOOP["task"] = loop.create_task(run())


def _batches(symbols: list[str], client_factory, tape: bool = False, background: bool = False) -> list[asyncio.Future]:
    """T-1967: THE single flight of the Insight option-quotes batches (core/single_flight.py): the batches this read may
    wait for, i.e. those in flight covering its symbols plus ONE new batch for the rest (none while the backoff holds).
    A new batch is sent with every symbol readers joined it with before it ran, at most MAX_BATCH.
    T-2919: contracts held at market-data (asked within HELD_ASK_S) and cold ones never share a batch (_HELD_FLIGHTS):
    market-data answers a whole request at once when any of its contracts is held, which would answer a cold first
    sight 'pending' instead of waiting for its fetch. A held contract already in a cold batch in flight joins that one.
    T-2893 ``background`` (a reader nothing waits on): contracts a waiting batch already covers join it; all others, held
    or cold, go in ONE batch that asks with NO_WAIT_MS (_NO_WAIT_FLIGHTS), so a re-ask of a contract whose fetch has not
    landed never waits either. A waiting reader never joins that batch."""
    now = clk.monotonic()
    names = list(dict.fromkeys(symbols))
    hold_off = now < (_QSTATE.get("backoff_until") or 0.0)

    async def load(flight: Flight, max_wait_ms: int | None = None) -> dict:
        _MAX_WAIT_MS.set(max_wait_ms)   # this batch's own task: read by _load_batch
        answers = await _load_batch(flight.close(), client_factory)
        if tape:
            for quote, _reason in answers.values():
                if quote:
                    _TAPE.record(quote)
        return answers

    async def load_no_wait(flight: Flight) -> dict:
        return await load(flight, NO_WAIT_MS)
    if background:
        waiting = _FLIGHTS.covered() | _HELD_FLIGHTS.covered()
        covered = [s for s in names if s in waiting]
        rest = [s for s in names if s not in waiting]
        tasks = (_FLIGHTS.join(covered, None)[0] + _HELD_FLIGHTS.join(covered, None)[0]) if covered else []
        return tasks + (_NO_WAIT_FLIGHTS.join(rest, None if hold_off else load_no_wait)[0] if rest else [])
    in_cold = _FLIGHTS.covered()
    held = [s for s in names if now - _ASKED.get(s, float("-inf")) < HELD_ASK_S and s not in in_cold]
    cold = [s for s in names if s not in set(held)]
    if hold_off:
        return _FLIGHTS.join(cold, None)[0] + _HELD_FLIGHTS.join(held, None)[0]
    return (_FLIGHTS.join(cold, load)[0] if cold else []) + (_HELD_FLIGHTS.join(held, load)[0] if held else [])


async def _prefetch(symbols: list[str], client_factory) -> dict:
    """The waiting read's Insight answers: fresh cached ones at once; for the rest it waits only for the batches that
    cover them (T-1967: joined and sent at once, never one batch after another). _load_batch never raises."""
    got: dict[str, tuple[dict | None, str | None]] = {}
    for s in symbols:
        if (hit := _fresh_quote(s)) is not None:
            got[s] = hit
    misses = [s for s in symbols if s not in got]
    flights = _batches(misses, client_factory) if misses else []
    for flight in flights:
        try:
            answers = await asyncio.shield(flight)
        except Exception:   # noqa: BLE001 - _load_batch never raises; a cancelled reader just stops waiting
            break
        got.update((s, answers[s]) for s in misses if s in answers and s not in got)
    return got


# T-1002 (live check failed 22 Oct 06:12-06:45 IST: 'idea_quote_batch_failed ... error HTTP' 32 times in a row while
# Kite was logged out, and no worker_failing incident): the option-quotes batch is a loop of its own (every waiting
# read, Desk build and background refresh sends it, at most one per backoff), so each batch outcome is reported to the
# Orchestrator's supervisor under this name. WORKER_INCIDENT_AFTER failures in a row (or WORKER_INCIDENT_AFTER_SECONDS
# of failing) record one worker_failing incident (System / Operations), the first 200 answer records worker_recovered.
QUOTE_LOOP = "ideas_quote_batch"


PENDING_REASON = "Insight is still fetching this quote from Kite (next read)"


def pending_reason(stale: dict | None) -> str:
    """T-2967: why a contract market-data answered ``pending`` has no quote this read. A revisit 60-300 s after the last
    fetch also carries that last body in ``stale_quotes`` (T-2893, labelled KITE_STALE with its cache age): the reason
    then says how old it is. The stale body is never an answer: no card verdict, approval, strike check or gate reads
    it (build_quote accepts live sources only, so it would fail closed anyway); the contract stays NO_QUOTE until the
    fresh quote lands on the next read."""
    age = _num((stale or {}).get("cache_age_seconds")) if isinstance(stale, dict) else None
    if age is None or (stale or {}).get("source") != "KITE_STALE":
        return PENDING_REASON
    return f"{PENDING_REASON}; its last quote is {age:.0f} s old (stale, not used)"


class QuoteBatchFailed(RuntimeError):
    """An option-quotes answer that is not a readable 200 (its HTTP status and detail are the message)."""


async def _load_batch(symbols: list[str], client_factory) -> dict:
    """The one HTTP request; stores every answer in the TTL cache (quotes, invalid and Kite-missing contracts alike)
    and returns them ({} after a failure; pending contracts are not answers)."""
    timeout = min(_env_float("IDEAS_QUOTE_TIMEOUT_SECONDS", 3.0), 3.0)
    sent = clk.monotonic()   # T-2919: when market-data was last asked for each contract (held while < HELD_ASK_S)
    for s in [s for s, at in _ASKED.items() if sent - at >= HELD_ASK_S]:
        del _ASKED[s]
    _ASKED.update((s, sent) for s in symbols)

    def fail(reason: str, error: BaseException) -> None:
        backoff = _env_float("IDEAS_QUOTE_BACKOFF_SECONDS", 30.0)
        _QSTATE["backoff_until"], _QSTATE["backoff_reason"] = clk.monotonic() + backoff, reason
        _log.warning("idea_quote_batch_failed symbols=%d error=%s backoff_s=%.0f", len(symbols), reason, backoff,
                     extra={"error_class": type(error).__name__})
        report_process(QUOTE_LOOP, error)   # T-1002: a failure streak raises ONE supervisor incident
    try:
        # T-789: encode each symbol; a raw '&' (GVT&D, M&M) split the query and every later contract read as
        # "Kite returned no quote", blocking the whole Desk.
        ts = ",".join(_url_quote(s, safe="") for s in symbols)
        wait_ms = _MAX_WAIT_MS.get()
        limit = "" if wait_ms is None else f"&max_wait_ms={wait_ms}"
        status, body = await _get_json(client_factory or _client, timeout,
                                       f"{_base()}/api/market/option-quotes?ts={ts}{limit}", lenient=True)
    except Exception as exc:   # noqa: BLE001 - upstream trouble is NO_QUOTE, never an error
        fail(f"Insight not reachable ({type(exc).__name__})", exc)
        return {}
    if status != 200 or not isinstance(body, dict):
        detail = body.get("detail") if isinstance(body, dict) else None
        reason = f"HTTP {status}" + (f" ({detail})" if detail else "")
        fail(reason, QuoteBatchFailed(reason))
        return {}
    _QSTATE["backoff_until"], _QSTATE["backoff_reason"] = 0.0, None
    report_process(QUOTE_LOOP)   # T-1002: the first good batch clears the incident (worker_recovered)
    quotes = body.get("quotes") if isinstance(body.get("quotes"), dict) else {}
    invalid = {i.get("tradingsymbol"): i.get("reason") for i in body.get("invalid") or [] if isinstance(i, dict)}
    pending = {s for s in body.get("pending") or [] if isinstance(s, str)}
    stale = body.get("stale_quotes") if isinstance(body.get("stale_quotes"), dict) else {}
    now, answers = clk.monotonic(), {}
    for s in symbols:
        quote = quotes.get(s)
        if isinstance(quote, dict) and quote.get("tradingsymbol") == s and isinstance(quote.get("leg"), dict):
            answers[s] = (quote, None)
        elif s in invalid:
            answers[s] = (None, str(invalid[s] or "not an option contract Kite lists"))
        elif s in pending:   # Insight is still fetching it from Kite: not cached, asked again on the next read
            _QSTATE.setdefault("pending", {})[s] = (now, pending_reason(stale.get(s)))
        else:
            answers[s] = (None, "Kite returned no quote for this contract")
    for s, answer in answers.items():
        _store(s, now, answer)
        _QSTATE.setdefault("pending", {}).pop(s, None)
    return answers


STRIKE_LIQUIDITY_DEFAULTS = {"enabled": True, "max_strikes": 3, "min_oi_lots": 500, "max_spread_pct": 1.5,
                             "min_premium_ticks": 100}


def strike_liquidity_settings(params: dict | None) -> dict:
    """T-2013: config/ideas.yaml ``strike_liquidity`` (UNCALIBRATED). Unreadable values keep the defaults: a check that
    cuts risk stays on when its config cannot be read."""
    block = (params or {}).get("strike_liquidity") or {}
    out = dict(STRIKE_LIQUIDITY_DEFAULTS)
    out["enabled"] = block.get("enabled", True) is not False
    for key in ("max_strikes", "min_oi_lots", "max_spread_pct", "min_premium_ticks"):
        value = _num(block.get(key))
        if value is not None and value > 0:
            out[key] = value
    out["max_strikes"] = int(out["max_strikes"])
    return out


def strike_liquidity_reason(answer, contract: dict, limits: dict, cfg: dict, now: datetime | None = None) -> str | None:
    """T-2013: None when the contract may be chosen, else why not. ``answer`` = (quote, reason) from
    prefetch_contract_quotes; ``limits`` = risk.yaml option_quality, tightened by ``cfg`` (strike_liquidity_settings):
    open interest >= min_oi_lots, spread <= max_spread_pct, and a premium of at least min_premium_ticks ticks (100 =
    one tick is at most 1 % of the premium). Every build_quote check applies; no quote fails closed."""
    quote, why = answer if isinstance(answer, tuple) and len(answer) == 2 else (None, "no quote read")
    if not isinstance(quote, dict):
        return f"no live quote ({why or 'unknown'})"
    strict = {**limits, "min_option_oi": max(_num(limits.get("min_option_oi")) or 0, cfg["min_oi_lots"]),
              "max_bid_ask_spread_percent": min(_num(limits.get("max_bid_ask_spread_percent")) or cfg["max_spread_pct"],
                                                cfg["max_spread_pct"])}
    judged = build_quote(chain_from_contract_quote(quote, str(contract.get("underlying") or "")), contract, strict, now)
    if judged["verdict"] != OK:
        return "; ".join(judged["reasons"]) or judged["verdict"]
    premium = judged["ltp"] if judged["ltp"] and judged["ltp"] > 0 else (judged["bid"] + judged["ask"]) / 2
    tick = _num(contract.get("tick_size")) or 0.05
    floor = round(cfg["min_premium_ticks"] * tick, 2)
    if premium < floor:
        return f"premium {premium:g} below floor {floor:g} ({cfg['min_premium_ticks']:g} ticks of {tick:g})"
    return None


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


def _stamp(value) -> datetime | None:
    """An exchange stamp with its offset, else None (a naive or unreadable stamp is never guessed into a zone)."""
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except (TypeError, ValueError):
        return None
    return at if at is not None and at.tzinfo is not None else None


# T-976: the exit facts every option card shows, in order (key, label, unit). Values and as-of come from the quote block.
FACTS = (("bid", "Best bid", "rupees"), ("ask", "Best ask", "rupees"), ("spread_pct", "Spread", "percent of premium"),
         ("volume_lots", "Day volume", "lots"), ("oi_lots", "Open interest", "lots"),
         ("minutes_since_last_trade", "Since the last trade", "minutes"))


def quote_facts(out: dict) -> list[dict]:
    """T-976 (pure): each exit fact of a quote block with its value and as-of, or UNAVAILABLE with the reason. A fact the
    verdict could not read (stale, not live, no lot size...) is UNAVAILABLE with that reason, never a stale number."""
    usable = out.get("verdict") in (OK, THIN) or out.get("bid") is not None or out.get("ask") is not None
    why = "; ".join(out.get("reasons") or []) or "no live quote"
    special = {"bid": "no best bid in the live quote", "ask": "no best ask in the live quote",
               "spread_pct": "no two-sided bid/ask in the live quote",
               "volume_lots": "volume missing from the live quote or the lot size is unknown",
               "oi_lots": "open interest missing from the live quote or the lot size is unknown",
               "minutes_since_last_trade": out.get("last_trade_reason") or "the quote carries no last-trade time"}
    facts = []
    for key, _label, _unit in FACTS:
        value = out.get(key)
        # compact (60 cards ride every /monitor poll): label and unit are FACTS' (the desk words its own), a reason only
        # when the fact is UNAVAILABLE
        fact = {"key": key, "value": value, "as_of": out.get("as_of"), "state": "OK" if value is not None else "UNAVAILABLE"}
        if key == "minutes_since_last_trade":
            fact["last_trade_at"] = out.get("last_trade_at")
        if value is None:
            fact["reason"] = special[key] if usable else why
        facts.append(fact)
    return facts


def build_quote(chain: dict | None, contract: dict | None, limits: dict, now: datetime | None = None) -> dict:
    """Pure: the quote block + verdict for one contract. ``limits`` is risk.yaml ``option_quality``.
    T-976: plus the exit facts (``facts``, each with its as-of or UNAVAILABLE with a reason) and the minutes since the
    contract's last trade, measured at the quote's own time (an input shown on the card; no rule gates on it until
    T-496 calibrates one by replay)."""
    out = _judge(chain, contract, limits, now)
    out["facts"] = quote_facts(out)
    return out


def _judge(chain: dict | None, contract: dict | None, limits: dict, now: datetime | None = None) -> dict:
    contract = contract or {}
    out = {"verdict": NO_QUOTE, "reasons": [], "source": None, "as_of": None, "spread_pct": None, "bid": None,
           "ask": None, "ltp": None, "volume_units": None, "oi_units": None, "volume_lots": None, "oi_lots": None,
           "last_trade_at": None, "minutes_since_last_trade": None, "last_trade_reason": None,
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
    now = now or clk.now()
    try:
        age = (now - datetime.fromisoformat(str(chain.get("timestamp")).replace("Z", "+00:00"))).total_seconds()
    except (ValueError, TypeError):
        return no("option chain has no valid timestamp")
    try:
        limit = quote_max_age_seconds()
    except QuoteAgeNotConfigured as exc:   # T-2500: fails closed, never a silent 60 s
        return no(f"live option quote unavailable ({exc})")
    if age > limit:
        return no(f"option chain is stale ({age:.0f}s old)")
    leg = _row_for(chain, contract)
    if leg is None:
        return no("contract not found in the live option chain")
    bid, ask, ltp = _num(leg.get("bidprice")), _num(leg.get("askPrice")), _num(leg.get("lastPrice"))
    units_v, units_oi = _num(leg.get("totalTradedVolume")), _num(leg.get("openInterest"))
    lot = _num(contract.get("lot_size")) or _num(chain.get("lot_size"))
    out.update(bid=bid, ask=ask, ltp=ltp, volume_units=units_v, oi_units=units_oi, lot_size=int(lot) if lot else None)
    traded, quoted = _stamp(leg.get("lastTradeTime")), _stamp(chain.get("timestamp"))
    if traded is not None and quoted is not None:   # T-976: measured at the quote's own time (its as-of)
        out["last_trade_at"] = traded.isoformat()
        out["minutes_since_last_trade"] = round(max(0.0, (quoted - traded).total_seconds()) / 60, 1)
    else:
        out["last_trade_reason"] = (f"the quote (source {chain.get('source')}) carries no last-trade time"
                                    if leg.get("lastTradeTime") in (None, "") else "the last-trade time is not readable")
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
        tradingsymbol = str(contract.get("tradingsymbol") or "").upper()
        if tradingsymbol and not _TRADINGSYMBOL.match(tradingsymbol):
            # T-1289: say what is wrong with the contract, never a transient-looking "chain not reachable"
            out = build_quote(None, contract, limits)
            out["reasons"] = [f"{tradingsymbol} is not a Kite option tradingsymbol, so it cannot be quoted"]
            return out
        chain = await fetch_chain(symbol, _expiry_iso(contract), client_factory)
        if tradingsymbol and (not isinstance(chain, dict) or _row_for(chain, contract) is None):
            # T-526: no chain for this underlying (Insight builds index chains only) or the contract is outside it:
            # quote the one contract instead. Every build_quote check still applies to the real numbers.
            quote, reason = await fetch_contract_quote(tradingsymbol)   # cache only: prefetched by the read
            if quote is None:
                out = build_quote(None, contract, limits)
                out["reasons"] = [f"Insight has no quote for {tradingsymbol}: {reason}"]
                return out
            chain = chain_from_contract_quote(quote, symbol)
            if isinstance(quote.get("cache_read"), dict):   # T-1293: the card says how old the copy it was judged on is
                out = build_quote(chain, contract, limits)
                out["quote_read"] = quote["cache_read"]
                return out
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
    if hit and clk.monotonic() - hit[0] < QUOTE_FEED_TTL_SECONDS:
        body = hit[1]
    else:
        try:
            status, body = await _get_json(client_factory or _client, 2.0, f"{_base()}/health")
            body = body if status == 200 else None
        except Exception:   # noqa: BLE001 - unknown is an answer
            body = None
        CACHE[key] = (clk.monotonic(), body)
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


def hard_to_exit(quote: dict | None) -> dict | None:
    """T-976 warning line, kept by the owner decision of 22 Oct 2026 (docs/DECISIONS.md): an option entry whose live
    quote is THIN by the existing option_quality limits shows a plain 'hard to exit: <reasons>' line. The card stays an
    entry (it alerts and is approvable with a written override reason); this line only says why exits may not fill at
    the last price.
    NO_QUOTE gets no line: it stays never approvable (block_reason). No new number: the limits are risk.yaml
    option_quality (UNVALIDATED, calibration T-496)."""
    if not isinstance(quote, dict) or quote.get("verdict") != THIN:
        return None
    reasons = [r for r in quote.get("reasons") or [] if r]
    return {"code": "LIQUIDITY_THIN", "verdict": THIN, "reasons": reasons, "as_of": quote.get("as_of"),
            "line": "hard to exit: " + ("; ".join(reasons) or "the live quote is thin")}


# T-1334 (owner 22 Oct 13:45: "hard to exit card should now flow into the main alerts"): the gate checks a THIN quote
# fails. A card blocked ONLY by these is an entry alert labelled hard to exit; any other failed check keeps it blocked.
THIN_CHECKS = frozenset({"bid_ask_spread", "option_volume", "option_oi"})


def thin_only(item: dict | None) -> bool:
    """T-1334: True only when an entry card's sole problem is thin liquidity: its live quote is THIN, the risk gate
    BLOCKs on nothing but the spread / volume / OI checks (no other FAIL, no UNAVAILABLE check, no hard failure), no
    blocked_by code, and the Desk's one take-or-watch rule (desk_action.verdict, T-2138: never the retired approval
    OVERRIDE state) holds it for that thin quote and for nothing it checks first (test data, paper only, already
    approved, backtest, status, window). NO_QUOTE, INVALID_LEVELS, quote_vs_levels, premium_chase, fo_ban... all
    return False."""
    if not isinstance(item, dict) or not isinstance(item.get("hard_to_exit"), dict):
        return False
    quote, gate = item.get("liquidity"), item.get("risk_gate")
    if not (isinstance(quote, dict) and quote.get("verdict") == THIN and isinstance(gate, dict)
            and gate.get("verdict") == "BLOCK"):
        return False
    if item.get("blocked_by") or gate.get("hard_failures") or gate.get("unavailable"):
        return False
    checks = [c for c in gate.get("checks") or [] if isinstance(c, dict) and not c.get("non_blocking")]
    failed = {c.get("name") for c in checks if c.get("status") == "FAIL"}
    if not failed or not failed <= THIN_CHECKS or any(c.get("status") == "UNAVAILABLE" for c in checks):
        return False
    from ideas.ideas import desk_action
    out = desk_action.verdict(item, "items")
    return out.get("desk_action") == desk_action.WATCH and out.get("watch_reason") == desk_action.liquidity_check(item)[1]


# T-1335: a copy of an older answer, never a fresh read. T-1148: STREAM_QUIET (the stream's last book of a contract with
# no update since) is a display answer only: never a fresh read for the liquidity watch, a card verdict or approval.
NOT_FRESH_READS = frozenset({"STALE_CACHE", "LAST_LIVE", "STREAM_QUIET", "STREAM_PARTIAL"})   # T-1972: partial book


def quote_freshness(quote: dict, now: datetime, max_age_s: float | None = None) -> tuple[str | None, float | None,
                                                                                         datetime | None]:
    """T-1501 (owner 24 Oct: one price rule, no copies): THE live-quote freshness rule of every reader of a batched
    option quote (read_state for the liquidity watch, exit_value for an open leg, display_quote for a watch row): a live
    feed, a valid exchange timestamp and an age (seconds from that timestamp, never below 0) within
    IDEAS_QUOTE_MAX_AGE_SECONDS. Returns (why it is not fresh or None, age, exchange time). Pure. How the quote was
    read (cache_read: a STALE_CACHE / LAST_LIVE copy) is each reader's own label on top of this answer.
    T-1148 (display rule, owner 24 Oct): a QUIET stream answer (connected, held, no update since: stream_quote) is NOT
    stale whatever its age: nothing traded and the book did not change, so its last price stands, labelled "last trade
    HH:MM". read_state still refuses it (STREAM_QUIET is a NOT_FRESH_READS read), so no gate or approval uses it."""
    stamp = _stamp(quote.get("timestamp"))
    age = round(max(0.0, (now - stamp).total_seconds()), 1) if stamp is not None else None
    try:
        limit = _age_limit(max_age_s)
    except QuoteAgeNotConfigured as exc:   # T-2500: fails closed
        return f"quote age limit not configured ({exc})", age, stamp
    if quote.get("source") not in _LIVE:
        return f"not a live feed (source {quote.get('source')})", age, stamp
    if age is None:
        return "the quote has no valid timestamp", None, None
    if age > limit and not stream_quiet(quote) and closed_at(quote, now, max_age_s) is None:
        return f"the quote is {age:.0f}s old (limit {limit:.0f}s)", age, stamp
    return None, age, stamp


def _age_limit(max_age_s: float | None = None) -> float:
    """The live-quote age limit (params.quote_max_age_seconds, the one reader; raises QuoteAgeNotConfigured when
    ideas.yaml has none) unless the caller passes its own."""
    return quote_max_age_seconds() if max_age_s is None else max_age_s


def closed_at(quote: dict, now: datetime, max_age_s: float | None = None) -> datetime | None:
    """G6 #8: the close that began the quiet spell when ``quote`` is the contract's closing value: the market is quiet
    at ``now`` (quiet_since) and the quote was within IDEAS_QUOTE_MAX_AGE_SECONDS of fresh at that close, so no later
    price exists. None otherwise (in session, or a quote already old at the close: that one is stale)."""
    stamp = _stamp(quote.get("timestamp")) if isinstance(quote, dict) else None
    if stamp is None:
        return None
    since = quiet_since(now)
    try:
        limit = _age_limit(max_age_s)
    except QuoteAgeNotConfigured:   # T-2500: no limit, no closing-quote exception (fails closed)
        return None
    return since if since is not None and (since - stamp).total_seconds() <= limit else None


def read_state(answer, now: datetime, max_age_s: float | None = None) -> tuple[bool, str | None, float | None]:
    """T-1335 (pure): whether one (quote, reason) answer of the batched read is a FRESH live read: a live feed, its
    exchange timestamp at most IDEAS_QUOTE_MAX_AGE_SECONDS old, and not a stale cache copy (STALE_CACHE / LAST_LIVE).
    Returns (fresh, why not, age in seconds). A missing answer (pending, backoff, not quoted) is never fresh."""
    quote, why = answer if isinstance(answer, tuple) and len(answer) == 2 else (None, "no live quote was read for it")
    if not isinstance(quote, dict):
        return False, why or "no live quote", None
    stale, age, _at = quote_freshness(quote, now, max_age_s)
    if stale:
        return False, stale, age
    if closed_at(quote, now, max_age_s) is not None and age > _age_limit(max_age_s):
        return False, "market closed: the closing quote is not a fresh read", age
    read = (quote.get("cache_read") or {}).get("read") if isinstance(quote.get("cache_read"), dict) else None
    if read in NOT_FRESH_READS:
        return False, f"{read} copy of an earlier read (a fresh read is being fetched)", age
    return True, None, age


def exit_value(position: dict, answer, now: datetime, max_age_s: float | None = None) -> dict | None:
    """T-976 (pure): what an open OPTION position would get on exit now. A long leg sells into the best bid, a short leg
    buys at the best ask (exchange price-time priority: a limit fills at once only at or through the other side of the
    book). That side is used only when the live quote is fresh (a live feed, at most IDEAS_QUOTE_MAX_AGE_SECONDS old);
    otherwise the value falls back to the last traded price with the reason, labelled LTP. ``answer`` is the
    (quote, reason) pair of prefetch_contract_quotes, or None. Display only: nothing is decided, sized or ordered."""
    symbol = str(position.get("tradingsymbol") or "").upper()
    if not (symbol.endswith("CE") or symbol.endswith("PE")) or position.get("closing"):
        return None
    qty = _num(position.get("quantity"))
    short = str(position.get("side") or "").upper() == "SELL" or (qty is not None and qty < 0)
    side_key, basis = ("askPrice", "BEST_ASK") if short else ("bidprice", "BEST_BID")
    ltp = _num(position.get("ltp"))
    out = {"basis": "LTP", "price": ltp, "ltp": ltp, "side": "ask" if short else "bid", "as_of": None, "age_s": None,
           "source": None, "quote_ltp": None, "reason": None, "value": None, "vs_ltp": None}
    quote, why = answer if isinstance(answer, tuple) and len(answer) == 2 else (None, "no live quote was read for it")
    leg = quote.get("leg") if isinstance(quote, dict) and isinstance(quote.get("leg"), dict) else None
    best = _num(leg.get(side_key)) if leg else None
    stale = quote_freshness(quote, now, max_age_s)[0] if leg is not None else None
    stamp = _stamp(quote.get("timestamp")) if isinstance(quote, dict) else None
    if leg is None:
        out["reason"] = f"best {out['side']} unavailable: {why or 'no live quote'}"
    elif stale:
        out["reason"] = f"best {out['side']} unavailable: {stale}"
    elif best is None or best <= 0:
        out["reason"] = f"no best {out['side']} in the live quote (nobody is {'selling' if short else 'buying'} now)"
    else:
        out.update(basis=basis, price=best, quote_ltp=_num(leg.get("lastPrice")))
    if stamp is not None:
        out.update(as_of=stamp.isoformat(), age_s=round((now - stamp).total_seconds(), 1), source=quote.get("source"))
    if stream_quiet(quote):   # T-1148: the stream's last book, no update since: its time is the last update's
        out["label"] = quote["stream"].get("label")
    elif leg is not None and not stale and closed_at(quote, now, max_age_s) is not None:
        out["label"] = "market closed: last close"   # G6 #8: the closing book, never "N s old"
    if out["price"] is not None and qty is not None:
        out["value"] = round(out["price"] * abs(qty), 2)
    if out["price"] is not None and ltp:
        out["vs_ltp"] = round(out["price"] - ltp, 2)
    if out["price"] is None and out["reason"] is None:
        out["reason"] = "no price for this position"
    return out


# T-1288 (owner live 22 Oct 09:33, JUBLFOOD26NOV400PE APPROACHING: the card said NOW UNKNOWN while Insight answered LTP
# 16 / bid 15.5 KITE_LIVE). Rows the desk shows but the gate never judges (an APPROACHING notice: risk.yaml
# not_approvable_events; a WATCHLIST row: a watch on /monitor) get the premium for DISPLAY only.
DISPLAY_QUOTE_EVENTS = frozenset({"APPROACHING", "WATCHLIST"})
# T-1437: a card the backtest gate held (status HELD_BACKTEST, event NEW_IDEA / ACTIVATED / IDEA) is shown on the desk
# but never reaches the gate's quote read either, so it said "no live quote". It gets the same display-only premium.
DISPLAY_QUOTE_STATUSES = frozenset({HELD_BACKTEST})


def display_quote(answer, now: datetime, max_age_s: float | None = None) -> dict:
    """T-1288 (pure): the display-only premium block of a watch / notice option row from one (quote, reason) pair of the
    no-wait read. state LIVE (a live feed, its exchange timestamp at most IDEAS_QUOTE_MAX_AGE_SECONDS old, not a stale
    cache copy) | STALE (shown with its age and why) | UNAVAILABLE (no quote, with the reason). Never a verdict: no
    gate, approval, alert or journal reads it (they read item["liquidity"])."""
    quote, why = answer if isinstance(answer, tuple) and len(answer) == 2 else (None, "no live quote was read for it")
    leg = quote.get("leg") if isinstance(quote, dict) and isinstance(quote.get("leg"), dict) else None
    out = {"display_only": True, "state": "UNAVAILABLE", "bid": None, "ask": None, "ltp": None, "as_of": None,
           "age_s": None, "source": None, "read": None, "cache_age_s": None, "reason": None}
    if leg is None:
        out["reason"] = why or "no live quote"
        return out
    read = quote.get("cache_read") if isinstance(quote.get("cache_read"), dict) else {}
    bid, ask, ltp = (_num(leg.get(k)) for k in ("bidprice", "askPrice", "lastPrice"))
    out.update(bid=bid if bid and bid > 0 else None, ask=ask if ask and ask > 0 else None,
               ltp=ltp if ltp and ltp > 0 else None, source=quote.get("source"), read=read.get("read"),
               cache_age_s=read.get("cache_age_s"))
    stale, age, stamp = quote_freshness(quote, now, max_age_s)
    if stamp is not None:
        out.update(as_of=stamp.isoformat(), age_s=age)
    if out["bid"] is None and out["ask"] is None and out["ltp"] is None:
        out["reason"] = "the quote has no bid, ask or last price"
    elif stale:
        out.update(state="STALE", reason=stale)
    elif (not stream_quiet(quote) and not read_state(answer, now, max_age_s)[0]
          and closed_at(quote, now, max_age_s) is not None):
        out.update(state=MARKET_CLOSED, reason="market closed: last close")   # G6 #8: the closing book
    elif stream_quiet(quote):
        # T-1148 (owner 24 Oct; T-1327 rule): connected, held, no trade or book update since: the last price stands,
        # labelled "last trade HH:MM", never STALE. as_of = when the stream vouched for it (this read), so a reader's age
        # rule does not call it stale; the last update / trade times are carried as they are.
        block = quote["stream"]
        checked = _stamp(block.get("checked_at")) or now
        out.update(state="LAST_TRADE", as_of=checked.isoformat(), age_s=round(max(0.0, (now - checked).total_seconds()), 1),
                   last_trade_at=block.get("last_trade_at"), last_update_at=block.get("last_update_at"),
                   label=block.get("label"), reason=block.get("label"))
    elif out["read"] == "STALE_CACHE":
        out.update(state="STALE", reason=f"cached copy {out['cache_age_s']}s old (a fresh read is being fetched)")
    else:
        out["state"] = "LIVE"
    return out


def _display_contract(item: dict, closed: bool = False) -> dict | None:
    """The contract of an option row that gets a display quote. In session: APPROACHING / WATCHLIST / HELD_BACKTEST rows
    without a gate quote. Closed-market fix, 23 Oct night (``closed``): while the market is closed, EVERY option idea row of the build."""
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    option = item.get("category") == "OPTION_IDEA" or pay.get("kind") == "OPTION"
    contract = pay.get("contract")
    shown = closed or ((pay.get("event_type") in DISPLAY_QUOTE_EVENTS or item.get("status") in DISPLAY_QUOTE_STATUSES)
                       and not isinstance(item.get("liquidity"), dict))
    if not option or not shown or not isinstance(contract, dict) or not isinstance(contract.get("tradingsymbol"), str):
        return None
    return contract


# Closed-market fix, 23 Oct night (live 23 Oct night: after the close every idea card said "NOW UNKNOWN · distance to entry unknown (no live
# price)" and HELD Evidence "Premium now: no live quote", although each contract had traded that day). Root cause: the
# display quote had no closed-market state: the no-wait read answers only inside the gate's 60 s quote budget, so after
# the close every card fell to UNAVAILABLE (and a card with a gate quote got no display quote at all). Outside the F&O
# continuous session (shared.session, the answer the monitor and the Tracker use) every option idea card now gets state
# MARKET_CLOSED with the contract's LAST stored premium and its own time: the newest live quote this process kept (in
# memory), else the newest line of the recorded quote tape (MIA_QUOTE_TAPE_DIR: desk_quotes.ndjson and Insight's
# option_quotes.ndjson in the latest session folders). Nothing is fetched (no Kite, no Insight) while closed. Display
# only, never a gate input.
MARKET_CLOSED = "MARKET_CLOSED"
TAPE_LOOKBACK_SESSIONS = 3          # session folders searched for a contract's last premium (newest first)
_TAPE_READERS: dict[str, tuple[tuple[str, ...], TapeReplay]] = {}   # session folder -> (its tape files, index reader)
_SESSION_DIR = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def market_closed(now: datetime) -> bool:
    """True only when the F&O continuous session is KNOWN not to be running at ``now``: a weekend / holiday, or a
    trading day before its open or after its close (shared.session). An unverified day is not closed (unknown)."""
    try:
        import shared.session
        sched = shared.session.load()
        state = sched.status(now.astimezone(shared.session.IST).date()).state
        if state in ("HOLIDAY", "WEEKEND"):
            return True
        return state == "OPEN" and not sched.in_continuous(now, "FO")
    except Exception:  # noqa: BLE001 - unknown is never read as closed: the in-session rules then apply
        return False


def _tape_reader(folder) -> TapeReplay | None:
    files = tuple(str(folder / name) for name in TAPE_FILES if (folder / name).is_file())
    if not files:
        return None
    hit = _TAPE_READERS.get(str(folder))
    try:
        if hit is not None and hit[0] == files:
            return hit[1].refresh()   # only the bytes appended since the last read
        reader = TapeReplay(list(files))
    except OSError:
        _TAPE_READERS.pop(str(folder), None)
        return None
    _TAPE_READERS[str(folder)] = (files, reader)
    return reader


def _tape_quotes(symbols: list[str], now: datetime) -> dict[str, dict]:
    """The newest taped body per symbol at or before ``now`` in the latest TAPE_LOOKBACK_SESSIONS session folders
    (blocking file reads: run in a thread). One index reader per folder (T-1194: index only), dropped once older."""
    root = _TAPE.root
    if root is None or not symbols:
        return {}
    try:
        today = now.astimezone(clk.IST).date().isoformat()
        folders = sorted((p for p in root.iterdir() if p.is_dir() and _SESSION_DIR.match(p.name) and p.name <= today),
                         key=lambda p: p.name, reverse=True)[:TAPE_LOOKBACK_SESSIONS]
    except OSError:
        return {}
    for key in set(_TAPE_READERS) - {str(f) for f in folders}:
        _TAPE_READERS.pop(key, None)
    out: dict[str, dict] = {}
    for folder in folders:
        left = [s for s in symbols if s not in out]
        reader = _tape_reader(folder) if left else None
        for s in left if reader is not None else []:
            body = reader.quote_at(s, now, relabel=False)
            if isinstance(body, dict):
                out[s] = body
    return out


def _newer(a: dict | None, b: dict | None) -> dict | None:
    if not isinstance(a, dict) or not isinstance(b, dict):
        return a if isinstance(a, dict) else b if isinstance(b, dict) else None
    sa, sb = _stamp(a.get("timestamp")), _stamp(b.get("timestamp"))
    return b if sa is None or (sb is not None and sb > sa) else a


async def last_stored_quotes(symbols: list[str], now: datetime) -> dict[str, dict]:
    """Closed-market fix: the last stored quote body per contract with no network call: the newest of the live quote this process
    kept and the taped one. Never raises."""
    try:
        taped = await asyncio.to_thread(_tape_quotes, symbols, now)
    except Exception:  # noqa: BLE001 - display only: the card then says no last premium is stored
        _log.warning("idea_closed_quote_tape_read_failed", exc_info=True)
        taped = {}
    out = {}
    for s in symbols:
        entry = CACHE.get(_live_key(s))
        best = _newer(entry[1] if entry and isinstance(entry[1], dict) else None, taped.get(s))
        if best is not None:
            out[s] = best
    return out


def _entry_of(item: dict) -> float | None:
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    if str(pay.get("event_type") or "").upper() == "APPROACHING":   # no premium entry yet (staged.py stores 0.0)
        return None
    entry = _num(pay.get("price"))
    return entry if entry is not None and entry > 0 else None


def closed_display_quote(quote: dict | None, now: datetime, entry: float | None = None) -> dict:
    """Closed-market fix, 23 Oct night (pure): the display block of an option card while the market is closed: state MARKET_CLOSED, the last
    premium (the stored quote's last traded price) with its own time, and the distance to the entry from it. No stored
    quote: MARKET_CLOSED with no price and the reason. Never a verdict."""
    out = {"display_only": True, "state": MARKET_CLOSED, "bid": None, "ask": None, "ltp": None, "as_of": None,
           "age_s": None, "source": None, "read": None, "cache_age_s": None, "last_premium": None,
           "last_premium_at": None, "vs_entry_pct": None,
           "reason": "market closed: no stored quote for this contract (nothing is fetched while closed)"}
    leg = quote.get("leg") if isinstance(quote, dict) and isinstance(quote.get("leg"), dict) else None
    if leg is None:
        return out
    bid, ask, ltp = (_num(leg.get(k)) for k in ("bidprice", "askPrice", "lastPrice"))
    taped = isinstance(quote.get("replay"), dict)
    stamp = _stamp(quote.get("timestamp")) or (_stamp(quote["replay"].get("recorded_at")) if taped else None)
    out.update(bid=bid if bid and bid > 0 else None, ask=ask if ask and ask > 0 else None,
               ltp=ltp if ltp and ltp > 0 else None, source=quote.get("source"), read="TAPE" if taped else "LAST_LIVE")
    if stamp is not None:
        out.update(as_of=stamp.isoformat(), age_s=round(max(0.0, (now - stamp).total_seconds()), 1))
    if out["ltp"] is None:
        out["reason"] = "market closed: the last stored quote has no last traded price"
        return out
    when = stamp.astimezone(clk.IST).strftime("%d %b %H:%M IST") if stamp else "an unknown time"
    out.update(last_premium=out["ltp"], last_premium_at=out["as_of"], reason=f"market closed: last premium of {when}")
    if entry is not None:
        out["vs_entry_pct"] = round((out["ltp"] - entry) / entry * 100, 2)
    return out


async def attach_display_quotes(items: list[dict], statuses, now: datetime | None = None) -> int:
    """T-1288: item["quote_display"] (display_quote) on every APPROACHING / WATCHLIST (T-1437: or HELD_BACKTEST) option
    row in ``statuses`` that has no gate quote, from ONE no-wait read for all of them (prefetch_contract_quotes
    wait=False: WebSocket, the TTL cache, a labelled stale cache copy; misses start the one shared background batch).
    Closed-market fix: while the market is closed (market_closed) EVERY option idea row in ``statuses`` gets closed_display_quote
    from the last stored quote instead, and nothing is fetched. Never waits for Kite and never touches
    item["liquidity"], blocked_by, hard_to_exit or any field a gate, approval, alert or journal reads. Returns the number
    of rows annotated. Never raises."""
    at = now or clk.now()
    closed = market_closed(at)
    wanted = [(item, c) for item in items or [] if item.get("status") in statuses
              for c in [_display_contract(item, closed)] if c is not None]
    if not wanted:
        return 0
    if closed:
        stored = await last_stored_quotes(list(dict.fromkeys(c["tradingsymbol"].upper() for _, c in wanted)), at)
        for item, contract in wanted:
            item["quote_display"] = closed_display_quote(stored.get(contract["tradingsymbol"].upper()), at,
                                                         _entry_of(item))
        return len(wanted)
    try:
        answers = await prefetch_contract_quotes([c for _, c in wanted], wait=False)
    except Exception:   # noqa: BLE001 - display only: the card then says no quote, with this reason
        _log.warning("idea_display_quote_read_failed", exc_info=True)
        answers = None
    answers = answers if isinstance(answers, dict) else {}
    for item, contract in wanted:
        answer = answers.get(contract["tradingsymbol"].upper())
        item["quote_display"] = display_quote(answer if answer is not None else
                                              (None, "no quote was read for this contract in this build"), at)
    return len(wanted)
