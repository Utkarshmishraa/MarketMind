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


@router.get("/ai/status")
def ai_status() -> dict:
    """MIA owns no AI runtime: report AIAD (capabilities, local models, GPU) and MIA's call counts."""
    from src.services import ai_gateway

    return {**ai_gateway.status(), "usage": ai_gateway.usage_snapshot(), "last": ai_gateway.last_telemetry()}


def _ai_model_call(method: str, path: str, body: dict | None = None):
    """T-1221: the board's Start AI button and model state, relayed to AIAD with the server's AIAD client token
    (the browser never holds it). AIAD off or unreachable answers state 'unavailable', never an error page."""
    from datetime import datetime, timezone

    import httpx
    from fastapi.responses import JSONResponse

    from src.services import ai_gateway

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if not ai_gateway.configured():
        return {"state": "unavailable", "detail": "The AI service is not configured on this server", "checked_at": now}
    try:
        r = ai_gateway.request(method, path, timeout=10.0, **({"json": body} if body is not None else {}))
    except httpx.HTTPError as exc:
        import ai_state   # T-1812: the one off wording ("AI is off: start it on System") or the failure
        return {"state": "unavailable", "detail": ai_state.unreachable_reason(exc), "checked_at": now}
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code >= 400:
        detail = body.get("detail") if isinstance(body, dict) else None
        return JSONResponse(status_code=r.status_code if r.status_code in (403, 429) else 502,
                            content={"detail": str(detail or f"AI service HTTP {r.status_code}")[:300]})
    return body if isinstance(body, dict) else {"state": "unavailable", "detail": "AI service answered no JSON",
                                                "checked_at": now}


@router.get("/ai/model")
def ai_model():
    return _ai_model_call("GET", "/v1/model")


@router.get("/ai/model/rounds")
def ai_model_rounds():
    """T-3650: the AI page's training rounds (each round's data, settings, scorecard per setup, hallucinations, trend),
    read by AIAD from the host's round results folder; this server only relays them."""
    return _ai_model_call("GET", "/v1/model/rounds")


def _session_today(now=None) -> dict:
    """T-1271: MIA owns the market calendar (core/shared/session.py via market_state_service), so the Start AI relay
    tells AIAD whether today is a session; only then does the session end bound AIAD's keep-alive (T-2206: the idle
    keep-alive, never beyond that end). trading_day None = the calendar does not cover today (AIAD fails closed)."""
    from datetime import datetime, timezone
    from shared.session import IST   # T-2838: the one IST constant

    from src.services import market_state_service

    day = (now or datetime.now(timezone.utc)).astimezone(IST).date()
    try:
        trading = market_state_service.is_trading_day(day)
    except Exception:   # noqa: BLE001 - an unreadable calendar is "unknown" (fail closed in AIAD), never a failed start
        trading = None
    return {"session_day": day.isoformat(), "trading_day": trading}


@router.post("/ai/model/warm", status_code=202)
def ai_model_warm():
    return _ai_model_call("POST", "/v1/model/warm", _session_today())


# Every part of MarketMind with a link and a live check (board T-135). Checked from the server, so the page
# works without cross-origin access to each service. 401/403 means "running, needs a token" (AIAD API).
SYSTEM_LINKS = [
    ("MarketMind", "Home", "http://127.0.0.1:3000/home", "http://127.0.0.1:3000/home", "Market overview, heatmap, movers"),
    ("MarketMind", "ideas service", "http://127.0.0.1:8001/", "http://127.0.0.1:8001/health", "Decisions, ideas, approval inbox, charts, replay"),
    ("MarketMind", "Live chart", "http://127.0.0.1:3000/charts", "http://127.0.0.1:3000/charts", "NIFTY / Bank NIFTY / FINNIFTY candles"),
    ("Service APIs", "Insight data API (Kite)", "http://127.0.0.1:8004/docs", "http://127.0.0.1:8004/health", "Option chain, OI analytics, indices built from Kite"),
    ("MarketMind", "Development board", "http://127.0.0.1:3000/development", "http://127.0.0.1:3000/development", "docs/BOARD.md: tickets and owners"),
    ("Service APIs", "MarketMind server API", "http://127.0.0.1:8000/docs", "http://127.0.0.1:8000/health", "Kite session, quotes, news, portfolio (API docs)"),
    ("Service APIs", "ideas service API", "http://127.0.0.1:8001/docs", "http://127.0.0.1:8001/health", "Decisions, ideas, AI validations (API docs)"),
    ("Service APIs", "Trade Tracker API", "http://127.0.0.1:8002/docs", "http://127.0.0.1:8002/api/trades/status", "Trade lifecycle (API docs)"),
    # T-1277: the AIAD web app (:3100) is retired (T-1225); its screens live in this site under /ai.
    ("AI", "AI", "http://127.0.0.1:3000/ai", "http://127.0.0.1:3000/ai", "The AI page: model state, local model, answer times (T-1403; its own page since T-3409)"),
    ("AI", "News & knowledge", "http://127.0.0.1:3000/news?tab=knowledge", "http://127.0.0.1:3000/news?tab=knowledge", "News › Knowledge: market news and evidence search (T-1403)"),
    ("AI", "AI service API", "http://127.0.0.1:8766/docs", "http://127.0.0.1:8766/v1/health", "AI gateway (needs a token)"),
    ("Local AI", "Ollama", "http://127.0.0.1:11434/api/tags", "http://127.0.0.1:11434/api/version", "Installed local models"),
]


# Docker mode (15 Oct): the loopback ports above are WSL-era; inside the server container 127.0.0.1 is the server itself, so
# 19 of 20 rows read DOWN. Probes go to the compose service names (Ollama runs on the Windows host), links to
# this site's own paths, and only deployed services are listed (T-1144: Project Insight removed).
DOCKER_PROBE_HOSTS = {
    "127.0.0.1:3000": "web:3000", "127.0.0.1:8001": "ideas:8001", "127.0.0.1:8002": "trades:8002",
    "127.0.0.1:8004": "market-data:8004",
    "127.0.0.1:8766": "ai:8766",   # T-1128: AIAD runs in the stack (compose service ai); its port is not published to the host
    "127.0.0.1:11434": "host.docker.internal:11434",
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
