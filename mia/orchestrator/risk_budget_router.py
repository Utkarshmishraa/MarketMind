"""GET /api/orchestrator/risk-budget and POST /api/orchestrator/risk-budget/size (T-323). Read-only, information only:
no enforcement, no order, no write. Equity comes from config (manual) or an optional read-only funds URL; unknown = null."""
from __future__ import annotations

from fastapi import APIRouter, Body

from orchestrator import risk_budget as rb


async def _fetch(cfg: dict):
    url = ((cfg.get("equity") or {}).get("source_url"))
    if not isinstance(url, str) or not url.startswith(("http://127.0.0.1", "http://localhost")):
        return None   # loopback services only; anything else is ignored rather than called
    try:
        import httpx
        timeout = rb._num((cfg.get("equity") or {}).get("timeout_seconds")) or 3.0
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.get(url)
            return r.json() if r.status_code < 400 else None
    except Exception:  # noqa: BLE001 - unknown equity is a valid answer
        return None


async def _budget() -> tuple[dict, dict]:
    from orchestrator.ideas import risk_gate
    cfg = rb.load_config()
    risk, _ = risk_gate.load_config()
    equity, source, note = rb.resolve_equity(cfg)
    if equity is None:
        equity, source, note = rb.resolve_equity(cfg, await _fetch(cfg))
    return cfg, rb.build_budget(cfg, risk, equity, source, note)


def build_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/orchestrator/risk-budget")
    async def risk_budget():
        return (await _budget())[1]

    @router.post("/api/orchestrator/risk-budget/size")
    async def size(body: dict = Body(...)):
        cfg, budget = await _budget()
        g = lambda k: body.get(k)  # noqa: E731
        return rb.idea_sizing(budget, cfg, entry=rb._num(g("entry")), stop=rb._num(g("stop")),
                              lot_size=int(g("lot_size")) if rb._num(g("lot_size")) else None,
                              lots=rb._num(g("lots")), target1=rb._num(g("target1")),
                              kind=str(g("kind") or "OPTION").upper(), t1_rate=rb._num(g("t1_rate")),
                              n=int(g("n")) if rb._num(g("n")) else None, hit_rate_lb=rb._num(g("hit_rate_lb")))

    return router
