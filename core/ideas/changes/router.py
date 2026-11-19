"""GET /api/ideas/changes?since&limit&tier (T-3755 slice 2): what changed for your positions, then the names you watch, then
the market. Read only (no write in a GET, T-442), information only: it never sounds, gates, sizes or approves. Owner only
at the front door (the position lines name the owner's own trades)."""
from __future__ import annotations

import asyncio
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query

from ideas import clock as clk
from ideas.changes.service import ChangesFeed


def build_router(feed: ChangesFeed) -> APIRouter:
    router = APIRouter()

    @router.get("/api/ideas/changes")
    async def changes(since: str | None = Query(default=None, max_length=40), limit: int | None = Query(default=None, ge=1, le=200),
                      tier: str | None = Query(default=None, max_length=12)):
        if since is not None:
            try:
                datetime.fromisoformat(since)
            except ValueError as exc:
                raise HTTPException(422, "since must be an ISO time") from exc
        try:
            return await asyncio.to_thread(feed.view, clk.now(), since=since, limit=limit, tier=tier)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    return router
