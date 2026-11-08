"""Ideas router: the user's own link bookkeeping (attribution, enter, skip, unlink; owner 9 Nov 2026: "Track with this plan" (adopt after a fill) had no caller left and is deleted) (T-2146: moved
out of ideas/router.py build_router unchanged). No order, no approval of a broker action."""
from __future__ import annotations

import asyncio
from datetime import timezone
from types import SimpleNamespace
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field


class LinkEnter(BaseModel):
    # T-437 (02 FT-52): optional in the model so the live-only mode check answers first (409 for replay); a live
    # request without a position is refused with 422 inside the handler.
    position_id: str | None = Field(default=None, min_length=1, max_length=64)
    note: str = Field(default="", max_length=300)


class LinkNote(BaseModel):
    note: str = Field(default="", max_length=300)


class LinkAttribution(BaseModel):
    state: Literal["UNCONFIRMED", "CONFIRMED_IDEA", "INDEPENDENT"]
    position_id: str = Field(min_length=1, max_length=64)
    note: str = Field(default="", max_length=300)


def register(router: APIRouter, ctx: SimpleNamespace) -> None:
    config, live = ctx.config, ctx.live

    def link_or_404(link_id: str) -> dict:
        link = live.link(link_id)
        if link is None:
            raise HTTPException(404, "Link not found")
        return link

    @router.post("/api/ideas/links/{link_id}/attribution")
    async def classify_attribution(link_id: str, body: LinkAttribution, mode: str = "live"):
        if mode != "live":
            raise HTTPException(409, "Personal trade attribution is live-only")
        from ideas.ideas import monitor
        try:
            return await asyncio.to_thread(live.set_link_attribution, link_id, body.state,
                                           expected_position_id=body.position_id,
                                           at=monitor.clock().astimezone(timezone.utc).isoformat(), note=body.note)
        except KeyError as exc:
            raise HTTPException(404, "Link not found") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    def link_transition(link_id: str, to: str, only_from: tuple[str, ...], reason: str, **extra) -> dict:
        import logging
        from ideas.ideas import monitor
        link_or_404(link_id)
        try:
            link = live.transition_link(link_id, to, only_from=only_from, reason=reason,
                                        at=monitor.clock().isoformat(), by="person", **extra)
        except KeyError as exc:
            raise HTTPException(404, "Link not found") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        logging.getLogger(__name__).info("link_%s link_id=%s position_id=%s", to.lower(), link_id,
                                         link.get("position_id"))
        return link

    @router.post("/api/ideas/links/{link_id}/enter")
    async def link_enter(link_id: str, body: LinkEnter, mode: str = "live"):
        """The user's "I took this": link an OPEN Tracker position to an approved idea that waits for entry."""
        from ideas.ideas import monitor
        if mode != "live":
            raise HTTPException(409, "Links are live-only; replay positions are never linked")
        if not body.position_id:
            raise HTTPException(422, "position_id is required: pick the open Tracker position you took")
        link = await asyncio.to_thread(link_or_404, link_id)   # T-564: SQLite off the loop
        if link["state"] != "WAITING_ENTRY":
            raise HTTPException(409, f"Link is {link['state']}")
        try:
            timeout = monitor.load_monitoring()["tracker_timeout_seconds"]
        except monitor.MonitoringConfigError as exc:
            raise HTTPException(503, f"Monitoring config invalid: {exc}") from exc
        positions, reason = await monitor.tracker_positions(getattr(config, "trade_tracker_url", None), timeout)
        if positions is None:   # fail closed: never link a position we cannot see
            raise HTTPException(503, reason)
        position = next((p for p in positions["items"] if p.get("id") == body.position_id), None)
        if position is None or position.get("status") != "OPEN":
            raise HTTPException(409, "That position is not open in the Trade Tracker")
        note = f"I took this ({position.get('tradingsymbol')})" + (f": {body.note}" if body.note else "")
        return await asyncio.to_thread(lambda: link_transition(link_id, "ENTERED", ("WAITING_ENTRY",), note,
                                                               basis="MANUAL", position_id=body.position_id))

    @router.post("/api/ideas/links/{link_id}/skip")
    async def link_skip(link_id: str, mode: str = "live", body: LinkNote | None = None):
        if mode != "live":
            raise HTTPException(409, "Links are live-only")
        note = (body or LinkNote()).note
        return await asyncio.to_thread(link_transition, link_id, "SKIPPED", ("WAITING_ENTRY",),
                                       "skipped by user" + (f": {note}" if note else ""))   # T-564: off the loop

    @router.post("/api/ideas/links/{link_id}/unlink")
    async def link_unlink(link_id: str, mode: str = "live", body: LinkNote | None = None):
        """Undo a wrong link: ENTERED -> WAITING_ENTRY. That position is never auto-linked to this idea again."""
        if mode != "live":
            raise HTTPException(409, "Links are live-only")
        note = (body or LinkNote()).note
        link = await asyncio.to_thread(link_or_404, link_id)
        # T-1338: an automatic alert link was never approved, so undoing it never leaves an "approved, waiting" idea:
        # it ends SKIPPED (the idea is then never auto-linked again)
        to = "SKIPPED" if link.get("link_basis") == "AUTO_ALERT" else "WAITING_ENTRY"
        return await asyncio.to_thread(lambda: link_transition(   # T-564: SQLite write off the loop
            link_id, to, ("ENTERED",), "unlinked by user" + (f": {note}" if note else ""),
            clear_position=True))
