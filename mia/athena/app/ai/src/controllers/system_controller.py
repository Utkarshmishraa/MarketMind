from __future__ import annotations

from fastapi import APIRouter, Query

router = APIRouter()


def _facade():
    from src.controllers import news_controller

    return news_controller


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/live")
def liveness() -> dict:
    return _facade().get_liveness_status()


@router.get("/health/ready")
def readiness() -> dict:
    return _facade().get_readiness_status()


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


# Every part of MarketMind with a link and a live check (board T-135). Checked from the server, so the page
# works without cross-origin access to each service. 401/403 means "running, needs a token" (AIAD API).
SYSTEM_LINKS = [
    ("MIA", "Dashboard", "http://127.0.0.1:3000/dashboard", "http://127.0.0.1:3000/dashboard", "Market overview, heatmap, movers"),
    ("MIA", "Session control", "http://127.0.0.1:3000/session", "http://127.0.0.1:3000/session", "Daily checklist, notes, Liquide screenshots"),
    ("MIA", "Orchestrator", "http://127.0.0.1:8001/", "http://127.0.0.1:8001/health", "Decisions, ideas, approval inbox, charts, replay"),
    ("MIA", "Live chart", "http://127.0.0.1:3000/chart", "http://127.0.0.1:3000/chart", "NIFTY / Bank NIFTY / FINNIFTY candles"),
    ("MIA", "Project Insight", "http://127.0.0.1:4173/", "http://127.0.0.1:4173/", "Insight dashboard — market data from Kite (T-143)"),
    ("MIA APIs", "Insight data API (Kite)", "http://127.0.0.1:8004/docs", "http://127.0.0.1:8004/health", "Option chain, OI analytics, indices built from Kite"),
    ("MIA", "Batch jobs", "http://127.0.0.1:3000/batches", "http://127.0.0.1:3000/batches", "MIA and AIAD scheduled jobs"),
    ("MIA", "Development board", "http://127.0.0.1:3000/development", "http://127.0.0.1:3000/development", "docs/BOARD.md: tickets and owners"),
    ("MIA APIs", "MarketMind server API", "http://127.0.0.1:8000/docs", "http://127.0.0.1:8000/health", "Kite session, quotes, news, portfolio (API docs)"),
    ("MIA APIs", "Orchestrator API", "http://127.0.0.1:8001/docs", "http://127.0.0.1:8001/health", "Decisions, ideas, AI validations (API docs)"),
    ("MIA APIs", "Trade Tracker API", "http://127.0.0.1:8002/docs", "http://127.0.0.1:8002/api/tracker/status", "Trade lifecycle (API docs)"),
    ("AIAD", "Chat", "http://127.0.0.1:3100/?tab=chat", "http://127.0.0.1:3100/", "Talk to the local models"),
    ("AIAD", "Requests", "http://127.0.0.1:3100/?tab=requests", "http://127.0.0.1:3100/", "Every AI analysis: model, timing, evidence, answer"),
    ("AIAD", "Knowledge", "http://127.0.0.1:3100/?tab=knowledge", "http://127.0.0.1:3100/", "Evidence search (news, events, research)"),
    ("AIAD", "Market", "http://127.0.0.1:3100/?tab=market", "http://127.0.0.1:3100/", "MIA decisions through AIAD"),
    ("AIAD", "Repository", "http://127.0.0.1:3100/?tab=repo", "http://127.0.0.1:3100/", "Code context (attach: marketmind attach)"),
    ("AIAD", "History", "http://127.0.0.1:3100/?tab=history", "http://127.0.0.1:3100/", "Model runs and validation outcomes"),
    ("AIAD", "Overview", "http://127.0.0.1:3100/?tab=overview", "http://127.0.0.1:3100/", "GPU, models, trust"),
    ("AIAD", "AIAD API", "http://127.0.0.1:8766/docs", "http://127.0.0.1:8766/v1/health", "AI gateway (needs a token)"),
    ("Local AI", "Ollama", "http://127.0.0.1:11434/api/tags", "http://127.0.0.1:11434/api/version", "Installed local models"),
]


# Docker mode (15 Oct): the loopback ports above are WSL-era; inside the Athena container 127.0.0.1 is Athena itself, so
# 19 of 20 rows read DOWN. Probes go to the compose service names (AIAD and Ollama run on the Windows host), links to
# this site's own paths, and services the Docker stack does not run are NOT_DEPLOYED rather than DOWN.
DOCKER_PROBE_HOSTS = {
    "127.0.0.1:3000": "client:3000", "127.0.0.1:8001": "orchestrator:8001", "127.0.0.1:8002": "tracker:8002",
    "127.0.0.1:8004": "insight-data:8004", "127.0.0.1:3100": "host.docker.internal:3100",
    "127.0.0.1:8766": "aiad:8766",   # T-1128: AIAD runs in the stack (compose service aiad); its port is not published to the host
    "127.0.0.1:11434": "host.docker.internal:11434",
}
DOCKER_LINK_PREFIXES = (
    ("http://127.0.0.1:3000/", "/"), ("http://127.0.0.1:8001/docs", "/mia-backend/orchestrator/docs"),
    ("http://127.0.0.1:8001/", "/orchestrator-ui/"), ("http://127.0.0.1:8000/docs", "/mia-backend/athena/docs"),
    ("http://127.0.0.1:8002/docs", "/mia-backend/tracker/docs"),
)
DOCKER_NOT_DEPLOYED = {"Project Insight"}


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
    skipped = DOCKER_NOT_DEPLOYED if docker else set()
    probes = sorted({p for _, n, _, p, _ in rows if n not in skipped})
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = dict(zip(probes, pool.map(check, probes)))
    not_deployed = {"status": "NOT_DEPLOYED", "http": None, "ms": None}
    return {"items": [{"group": g, "name": n, "url": u, "description": d,
                       **(not_deployed if n in skipped else results[p])} for g, n, u, p, d in rows]}
