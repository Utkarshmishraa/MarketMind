"""GET /api/ideas/view/system/{view}: one System tab's first view, from memory (system_view.parts). Read-only."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ideas.http_perf import json_off_loop
from ideas.system_view.prepared import Prepared


def build_router(prepared: Prepared) -> APIRouter:
    router = APIRouter()

    @router.get("/api/ideas/view/system/{view}")
    async def system_view(view: str, rebuild: list[str] = Query(default=[], max_length=4)):
        """The tab's parts as prepared (each with its status, reason, build time and age). ``rebuild`` (after the
        owner's own change) names parts of this view to build again first; any other name is refused."""
        if view not in prepared.views:
            raise HTTPException(404, f"no System view {view!r}; views: {', '.join(prepared.views)}")
        refused = set(rebuild) - (set(prepared.views[view]) & prepared.rebuildable)
        if refused:
            raise HTTPException(422, f"view {view!r} cannot rebuild {sorted(refused)[0]!r} on a read")
        return await json_off_loop(await prepared.view(view, tuple(rebuild)))

    return router
