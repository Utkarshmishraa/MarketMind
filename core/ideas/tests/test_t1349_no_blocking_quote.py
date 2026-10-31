"""T-1349 (live 22 Oct 14:51: /monitor 500, the stall watchdog restarted decisions at 14:52:50; its dump showed the loop
thread in liquidity.fetch_chain's Insight GET, 'Garbage-collecting', after ConnectTimeout / WriteTimeout chain reads).

The quote reads were already async; what this pins:
* a hanging or dribbling Insight / engine never holds a quote reader past its TOTAL deadline (httpx's timeout is per
  phase, a fake that ignores it hung the reader forever on the old code), the loop keeps ticking meanwhile, and the
  failure is the same as before: chain None cached for the TTL, batch backoff with its reason, WebSocket {} with
  LAST_FAILURE, feed state UNKNOWN;
* the default client no longer builds a TLS context per request (~40 ms of loop-thread CPU and ~150 certificate
  objects for the garbage collector each time, measured on the runtime venv): one shared context per process.
Fixture data only (SIMULATED contracts), no network."""
import asyncio
import ssl
import time

import httpx
import pytest

from ideas import loopback_url
from ideas.ideas import liquidity, ws_quotes

# conftest stubs prefetch_contract_quotes for every module but the liquidity suites; this one needs the real read
REAL_PREFETCH = liquidity.prefetch_contract_quotes
SYMBOL = "SIMX26OCT100CE"
BOUND = 0.3      # the configured per-phase timeout in these tests
SLACK = 1.5      # the reader must give up within BOUND + DEADLINE_GRACE_S + this scheduling slack
MAX_LAG = 0.25   # the heartbeat may never be late by more than this


class Hanging:
    """An Insight / engine that accepts the request and never answers, ignoring the client timeout (a dribbling peer
    resets httpx's per-read timer the same way)."""

    def __init__(self, calls):
        self.calls = calls

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, **_kw):
        self.calls.append(url)
        await asyncio.Event().wait()

    post = get                                                          # T-2528: the engine read is a POST


async def _with_heartbeat(coro, bound: float = BOUND):
    """Run ``coro`` while a heartbeat ticks every 20 ms; returns (result, elapsed s, worst heartbeat lateness s)."""
    worst, stop = [0.0], asyncio.Event()

    async def beat():
        while not stop.is_set():
            started = time.monotonic()
            await asyncio.sleep(0.02)
            worst[0] = max(worst[0], time.monotonic() - started - 0.02)
    ticker = asyncio.ensure_future(beat())
    started = time.monotonic()
    try:
        result = await asyncio.wait_for(coro, bound + loopback_url.DEADLINE_GRACE_S + SLACK)
    finally:
        stop.set()
        await ticker
    return result, time.monotonic() - started, worst[0]


@pytest.fixture(autouse=True)
def short_timeouts(monkeypatch):
    monkeypatch.setenv("IDEAS_QUOTE_TIMEOUT_SECONDS", str(BOUND))
    monkeypatch.setenv("IDEAS_QUOTE_BACKOFF_SECONDS", "30")


def test_a_hanging_insight_chain_read_ends_at_its_deadline_and_the_loop_keeps_ticking():
    calls = []
    chain, elapsed, lag = asyncio.run(_with_heartbeat(liquidity.fetch_chain("SIMX", "2026-10-27", lambda t: Hanging(calls))))
    assert chain is None and len(calls) == 1
    assert elapsed < BOUND + loopback_url.DEADLINE_GRACE_S + 0.5 and lag < MAX_LAG
    # unchanged failure rule: the None is cached for the TTL, so the next read costs no second request
    assert asyncio.run(liquidity.fetch_chain("SIMX", "2026-10-27", lambda t: Hanging(calls))) is None and len(calls) == 1


def test_a_hanging_option_quotes_batch_backs_off_with_the_same_reason_shape():
    calls = []
    contract = {"tradingsymbol": SYMBOL}   # no instrument token: straight to the Insight batch
    snapshot, elapsed, lag = asyncio.run(_with_heartbeat(REAL_PREFETCH([contract], lambda t: Hanging(calls))))
    assert snapshot == {} and len(calls) == 1 and lag < MAX_LAG
    assert elapsed < BOUND + loopback_url.DEADLINE_GRACE_S + 0.5
    assert liquidity._QSTATE["backoff_until"] > time.monotonic() + 25
    assert liquidity._QSTATE["backoff_reason"] == "Insight not reachable (TimeoutError)"
    quote, reason = asyncio.run(liquidity.fetch_contract_quote(SYMBOL))
    assert quote is None and "paused for 30s" in reason and "TimeoutError" in reason
    asyncio.run(REAL_PREFETCH([contract], lambda t: Hanging(calls)))
    assert len(calls) == 1   # no request during the backoff


def test_a_hanging_engine_websocket_read_falls_back_within_its_deadline():
    calls = []
    contracts = {SYMBOL: {"tradingsymbol": SYMBOL, "instrument_token": 12345}}

    async def read():
        got = await ws_quotes.fetch(contracts, lambda t: Hanging(calls), timeout=BOUND)
        return got, ws_quotes.LAST_FAILURE.get()
    (got, failure), elapsed, lag = asyncio.run(_with_heartbeat(read()))
    assert got == {} and failure == "TimeoutError" and len(calls) == 1 and lag < MAX_LAG
    assert elapsed < BOUND + loopback_url.DEADLINE_GRACE_S + 0.5


def test_a_hanging_health_read_is_unknown():
    calls = []
    state, elapsed, lag = asyncio.run(_with_heartbeat(liquidity.quote_feed_state(lambda t: Hanging(calls)), bound=2.0))
    assert state["state"] == "UNKNOWN" and len(calls) == 1 and lag < MAX_LAG
    assert elapsed < 2.0 + loopback_url.DEADLINE_GRACE_S + 0.5


def test_the_default_clients_share_one_tls_context(monkeypatch):
    """The old default (httpx.AsyncClient(timeout=t)) loaded the CA bundle on the loop for EVERY chain / batch / health /
    WebSocket read; now one context is built for the process and every read reuses it. Same verification rule."""
    built = []
    real = ssl.create_default_context

    def counting(*args, **kwargs):
        built.append(1)
        return real(*args, **kwargs)
    monkeypatch.setattr(ssl, "create_default_context", counting)
    monkeypatch.setattr(loopback_url, "_TLS", None)
    urls = []

    async def answer(self, request):   # the default transport, answered in memory (no network)
        urls.append(str(request.url))
        if request.url.path == "/health":
            return httpx.Response(200, json={"kite_token_state": "VALID"})
        if request.url.path == "/ticks/latest":
            return httpx.Response(200, json={"ticks": {}})
        if request.url.path == "/api/market/option-quotes":
            return httpx.Response(200, json={"quotes": {}, "invalid": [], "pending": []})
        return httpx.Response(200, json={"symbol": request.url.path.rsplit("/", 1)[-1], "strikes": []})
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", answer)

    async def reads():
        for symbol in ("SIMA", "SIMB", "SIMC"):
            await liquidity.fetch_chain(symbol, None)
        await liquidity.quote_feed_state()
        await REAL_PREFETCH([{"tradingsymbol": SYMBOL, "instrument_token": 12345}])
    asyncio.run(reads())
    assert len(urls) == 6   # 3 chains, health, the WebSocket read and the batch for what it did not answer
    assert len(built) == 1, f"{len(built)} TLS contexts built for {len(urls)} local reads"
    assert isinstance(loopback_url._TLS, ssl.SSLContext) and loopback_url._TLS.verify_mode == ssl.CERT_REQUIRED
