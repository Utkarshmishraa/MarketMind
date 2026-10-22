"""T-1381 (follow-up of T-1349): every local-service read in the decisions service builds its client through
``orchestrator.loopback_url.service_client`` (one TLS context per process, no CA-bundle load on the event loop: ~40 ms
of loop-thread CPU per client before, httpx 0.28.1) and is bounded by a TOTAL deadline (``within``).

What this pins:
* a guard: no new ``httpx.AsyncClient(...)`` default appears outside loopback_url, except the listed files that other
  work is changing now (each with its reason; the entry must still be needed, so the list only shrinks);
* the moved defaults share one TLS context, and a hanging peer ends at the deadline with the same failure answer as
  before (None / ENGINE_UNREACHABLE / the 'unreachable' reason).
Fixture data only, no network: the default transport is answered in memory."""
import ast
import asyncio
import pathlib
import ssl
import time

import httpx
import pytest

from orchestrator import loopback_url

ROOT = pathlib.Path(__file__).resolve().parents[1]   # mia/orchestrator
FOLLOW_UP = "T-1381 follow-up after T-1351/1352/1356/1380"
# relative path -> (number of AsyncClient(...) calls still allowed, reason)
ALLOWED = {
    "loopback_url.py": (1, "the one shared-context factory itself"),
    "ideas/monitor.py": (1, FOLLOW_UP),
    "ideas/router.py": (2, FOLLOW_UP),
}


def _async_client_calls(path: pathlib.Path) -> int:
    tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else fn.id if isinstance(fn, ast.Name) else None
            count += name == "AsyncClient"
    return count


def test_no_new_default_async_client_outside_loopback_url():
    found = {}
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith("tests/") or "/tests/" in rel:
            continue
        if n := _async_client_calls(path):
            found[rel] = n
    extra = {rel: n for rel, n in found.items() if n > ALLOWED.get(rel, (0, ""))[0]}
    assert not extra, (f"httpx.AsyncClient(...) built directly in {extra}: use orchestrator.loopback_url.service_client "
                       "(shared TLS context) and within (a total deadline)")
    stale = {rel for rel, (n, _) in ALLOWED.items() if found.get(rel, 0) < n}
    assert not stale, f"allowlist entries no longer needed, shrink them: {sorted(stale)}"


@pytest.fixture
def counted_tls(monkeypatch):
    built = []
    real = ssl.create_default_context

    def counting(*args, **kwargs):
        built.append(1)
        return real(*args, **kwargs)
    monkeypatch.setattr(ssl, "create_default_context", counting)
    monkeypatch.setattr(loopback_url, "_TLS", None)
    return built


def _answer(monkeypatch, handler):
    urls = []

    async def handle(self, request):
        urls.append(request.url.path)
        return await handler(request)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    return urls


def test_the_moved_defaults_share_one_tls_context(monkeypatch, counted_tls):
    from orchestrator import ops_board, pipeline, risk_budget_router as rbr
    from orchestrator.ideas import card_risk
    from orchestrator.observed_signals import ObservedSignals
    from orchestrator.personal_closed_router import fetch_tracker

    async def ok(request):
        if request.url.path.startswith("/indicators/"):
            return httpx.Response(200, json={"tf": {}, "price": {"ltp": 101.5}})
        return httpx.Response(200, json={"items": []})
    urls = _answer(monkeypatch, ok)
    monkeypatch.setenv("SIGNAL_ENGINE_URL", "http://127.0.0.1:8005")
    rbr._positions_memo.clear()

    async def reads():
        assert (await card_risk.indicators("NIFTY", 1.0))["ltp"] == 101.5
        assert await pipeline._tracker_day_state("http://127.0.0.1:8002") == {"items": []}
        assert (await fetch_tracker("http://127.0.0.1:8002"))[1] is None
        assert (await rbr.fetch_positions("http://127.0.0.1:8002"))[1] is None
        assert (await ops_board._http_get("http://127.0.0.1:8766/x", {}, 1.0))[0] == 200
        ltp = await ObservedSignals(None, engine_url="http://127.0.0.1:8005", timeout=1.0)._engine_ltp("NIFTY")
        assert ltp[0] == 101.5
    asyncio.run(reads())
    assert len(urls) == 6
    assert len(counted_tls) == 1, f"{len(counted_tls)} TLS contexts built for {len(urls)} local reads"
    assert loopback_url._TLS.verify_mode == ssl.CERT_REQUIRED   # same verification rule as httpx's default


BOUND = 0.2


def test_a_hanging_peer_ends_at_the_deadline_with_the_old_failure_answer(monkeypatch):
    from orchestrator import ops_board
    from orchestrator.ideas import card_risk
    from orchestrator.ideas.picks import PicksService
    from orchestrator.observed_signals import ObservedSignals

    async def hang(request):   # accepts and never answers, ignoring httpx's per-phase timeout
        await asyncio.Event().wait()
    urls = _answer(monkeypatch, hang)
    monkeypatch.setenv("SIGNAL_ENGINE_URL", "http://127.0.0.1:8005")
    picks = PicksService.__new__(PicksService)
    picks.engine_url, picks._timeout = "http://127.0.0.1:8005", BOUND

    async def timed(coro):
        started = time.monotonic()
        result = await asyncio.wait_for(coro, 5)
        assert time.monotonic() - started < BOUND + loopback_url.DEADLINE_GRACE_S + 0.5
        return result

    async def reads():
        assert await timed(card_risk.indicators("NIFTY", BOUND)) is None
        assert await timed(picks._http_fetch("/scanner")) is None
        got = await timed(ObservedSignals(None, engine_url="http://127.0.0.1:8005", timeout=BOUND)._engine_ltp("NIFTY"))
        assert got == (None, "ENGINE_UNREACHABLE")
        with pytest.raises(asyncio.TimeoutError):   # its caller already maps this to 'did not answer' (T-1216)
            await timed(ops_board._http_get("http://127.0.0.1:8766/x", {}, BOUND))
    asyncio.run(reads())
    assert len(urls) == 4
