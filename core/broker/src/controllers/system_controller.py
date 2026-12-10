from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

router = APIRouter()


def _facade():
    from src.controllers import news_controller

    return news_controller


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _warm(request: Request):
    return getattr(request.app.state, "startup_warm", None)


@router.get("/health/live")
def liveness(request: Request):
    """T-3020: 503 "warming" while the start-up warm runs inside its bound (shared/startup_warm.py), so the compose
    healthcheck says healthy only after the pages' first reads were built once."""
    warm = _warm(request)
    if warm is not None and warm.warming():
        return JSONResponse(status_code=503, content={"status": "warming", "service": "server"})
    return _facade().get_liveness_status()


@router.get("/health/ready")
def readiness(request: Request):
    body = _facade().get_readiness_status()
    warm = _warm(request)
    if warm is None:
        return body
    body = {**body, "startup_warm": warm.snapshot()}
    if not warm.ready():   # T-3508: not ready while warming, nor when a required warm read failed or never answered
        return JSONResponse(status_code=503, content={**body, "status": "warming" if warm.warming() else "not_warm"})
    return body


@router.get("/sources")
def sources(refresh: bool = Query(default=False)) -> dict:
    from src.services import market_feed

    state = market_feed.refresh_cache(force=refresh)
    return {
        "sources": state["source_stats"],
        "errors": state["fetch_errors"],
        "fetchedAt": state["fetched_at"],
        "dedupeMode": state["dedupe_mode"],
    }


# Every part of MarketMind with a link and a live check (board T-135). Checked from the server, so the page
# works without cross-origin access to each service. 401/403 means "running, needs a token" (ai API).
SYSTEM_LINKS = [
    ("MarketMind", "Home", "http://127.0.0.1:3000/home", "http://127.0.0.1:3000/home", "Market overview, heatmap, movers"),
    ("MarketMind", "ideas service", "http://127.0.0.1:8001/", "http://127.0.0.1:8001/health", "Decisions, ideas, approval inbox, charts, replay"),
    ("MarketMind", "Live chart", "http://127.0.0.1:3000/charts", "http://127.0.0.1:3000/charts", "NIFTY / Bank NIFTY / FINNIFTY candles"),
    ("Service APIs", "Insight data API (Kite)", "http://127.0.0.1:8004/docs", "http://127.0.0.1:8004/health", "Option chain, OI analytics, indices built from Kite"),
    ("MarketMind", "Development board", "http://127.0.0.1:3000/development", "http://127.0.0.1:3000/development", "docs/BOARD.md: tickets and owners"),
    ("Service APIs", "MarketMind server API", "http://127.0.0.1:8000/docs", "http://127.0.0.1:8000/health", "Kite session, quotes, news, portfolio (API docs)"),
    ("Service APIs", "ideas service API", "http://127.0.0.1:8001/docs", "http://127.0.0.1:8001/health", "Decisions, ideas, AI validations (API docs)"),
    ("Service APIs", "Trade Tracker API", "http://127.0.0.1:8002/docs", "http://127.0.0.1:8002/api/trades/status", "Trade lifecycle (API docs)"),
    ("Service APIs", "News service API", "http://127.0.0.1:8766/docs", "http://127.0.0.1:8766/v1/health", "News writer and store (needs a token)"),
]


# Docker mode (15 Oct): the loopback ports above are WSL-era; inside the server container 127.0.0.1 is the server itself, so
# 19 of 20 rows read DOWN. Probes go to the compose service names links to
# this site's own paths, and only deployed services are listed (T-1144: Project Insight removed).
DOCKER_PROBE_HOSTS = {
    "127.0.0.1:3000": "web:3000", "127.0.0.1:8001": "ideas:8001", "127.0.0.1:8002": "trades:8002",
    "127.0.0.1:8004": "market-data:8004",
    "127.0.0.1:8766": "ai:8766",   # T-1128: ai runs in the stack (compose service ai); its port is not published to the host
}
DOCKER_LINK_PREFIXES = (
    ("http://127.0.0.1:3000/", "/"), ("http://127.0.0.1:8001/docs", "/api/ideas/docs"),
    ("http://127.0.0.1:8001/", "/orchestrator-ui/"), ("http://127.0.0.1:8000/docs", "/api/broker/docs"),
    ("http://127.0.0.1:8002/docs", "/api/trades/docs"),
)


def _docker_mode() -> bool:
    import os
    return os.getenv("MARKETMIND_DOCKER_NETWORK", "").strip() == "1"


def _docker_probe(url: str) -> str:
    for loopback, service in DOCKER_PROBE_HOSTS.items():
        url = url.replace(f"http://{loopback}", f"http://{service}")
    return url


def _docker_link(url: str) -> str:
    for prefix, local in DOCKER_LINK_PREFIXES:
        if url.startswith(prefix):
            return local + url[len(prefix):]
    return url


@router.get("/system/links")
def system_links() -> dict:
    import time
    from concurrent.futures import ThreadPoolExecutor

    import httpx

    def check(probe: str) -> dict:
        started = time.monotonic()
        try:
            code = httpx.get(probe, timeout=3.0, follow_redirects=True).status_code
        except httpx.HTTPError:
            return {"status": "DOWN", "http": None, "ms": None}
        state = "UP" if code < 400 or code in (401, 403) else "DEGRADED"
        return {"status": state, "http": code, "ms": int((time.monotonic() - started) * 1000)}

    docker = _docker_mode()
    rows = [(g, n, _docker_link(u) if docker else u, _docker_probe(p) if docker else p, d) for g, n, u, p, d in SYSTEM_LINKS]
    probes = sorted({p for _, _, _, p, _ in rows})
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = dict(zip(probes, pool.map(check, probes)))
    return {"items": [{"group": g, "name": n, "url": u, "description": d,
                       **results[p]} for g, n, u, p, d in rows]}
