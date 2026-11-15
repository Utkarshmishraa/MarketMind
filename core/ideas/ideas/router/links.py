"""Ideas router: the user's own link bookkeeping (attribution, adopt after a fill, enter, skip, unlink) (T-2146: moved
out of ideas/router.py build_router unchanged). No order, no approval of a broker action."""
from __future__ import annotations

import asyncio
import hashlib
from datetime import timezone
from types import SimpleNamespace
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from shared.session import IST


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


class LinkAdopt(BaseModel):
    idea_id: str = Field(min_length=1, max_length=128)
    position_id: str = Field(min_length=1, max_length=64)
    override_reason: str = Field(default="", max_length=500)


def register(router: APIRouter, ctx: SimpleNamespace) -> None:
    config, live, catalogue_snapshot, annotate_gate = ctx.config, ctx.live, ctx.catalogue_snapshot, ctx.annotate_gate
    approval_decision, decision_snapshot = ctx.approval_decision, ctx.decision_snapshot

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

    @router.post("/api/ideas/links/adopt")
    async def link_adopt(body: LinkAdopt, mode: str = "live"):
        """Approve a matching idea after the user's fill and start its audited lifecycle at ENTERED."""
        from ideas.ideas import backtest_gate, monitor
        from shared.contracts import risk_rules
        if mode != "live":
            raise HTTPException(409, "Personal trade adoption is live-only")

        timeout = monitor.load_monitoring()["tracker_timeout_seconds"]
        positions, reason = await monitor.tracker_positions(getattr(config, "trade_tracker_url", None), timeout)
        if positions is None:
            raise HTTPException(503, reason)
        position = next((p for p in positions.get("items", []) if p.get("id") == body.position_id), None)
        if position is None or position.get("status") != "OPEN":
            raise HTTPException(409, "That position is not open in the Trade Tracker")

        ideas = await asyncio.to_thread(live.ideas, limit=5000)
        idea = next((i for i in ideas if i.get("idea_id") == body.idea_id), None)
        if idea is None:
            raise HTTPException(404, "Idea not found")
        contract = idea.get("contract") or {}
        if (position.get("source") != "PERSONAL" or not contract.get("tradingsymbol")
                or position.get("tradingsymbol") != contract.get("tradingsymbol")
                or (position.get("exchange") or "NFO") != (contract.get("exchange") or "NFO")):
            raise HTTPException(409, "That open position does not match the idea's exact contract")

        # Adoption is available only for an idea that has not already been approved or linked.
        existing_links = await asyncio.to_thread(live.links)
        if any(link.get("position_id") == body.position_id for link in existing_links):
            raise HTTPException(409, "That position is already linked to an idea")
        if any(link.get("idea_id") == body.idea_id and link.get("state") in ("WAITING_ENTRY", "ENTERED")
               for link in existing_links):
            raise HTTPException(409, "That idea is already being tracked")

        current_session = monitor.clock().astimezone(IST).date().isoformat()
        try:
            categories = monitor.load_monitoring()["queue_categories"]
        except monitor.MonitoringConfigError as exc:
            raise HTTPException(503, f"Monitoring config invalid: {exc}") from exc
        pending = await asyncio.to_thread(live.inbox.select, statuses=[monitor.PENDING], categories=categories,
                                          limit=5000, include_quarantined=False)
        pending_by_id = {(item.get("payload") or {}).get("idea_id"): item for item in pending}
        today_ideas = await asyncio.to_thread(live.ideas, limit=5000, session=current_session)
        matching_ids = {candidate.get("idea_id") for candidate in today_ideas
                        if (candidate.get("contract") or {}).get("tradingsymbol") == position.get("tradingsymbol")
                        and ((candidate.get("contract") or {}).get("exchange") or "NFO") == (position.get("exchange") or "NFO")
                        and candidate.get("idea_id") in pending_by_id}
        if len(matching_ids) != 1 or body.idea_id not in matching_ids:
            raise HTTPException(409, "No unique pending entry idea matches this personal position")
        item = pending_by_id[body.idea_id]
        risk, risk_version = await asyncio.to_thread(risk_rules.load_config)
        gate = risk.get("idea_gate") if isinstance(risk.get("idea_gate"), dict) else {}
        if (item.get("payload") or {}).get("event_type") not in set(gate.get("entry_events") or []):
            raise HTTPException(409, "This idea is not an actionable entry")
        if not position.get("id"):
            raise HTTPException(409, "Trade Tracker did not provide a stable position id")

        try:
            lapsed = await asyncio.to_thread(monitor.check_before_approval, live, item["event_id"], None,
                                             catalogue_snapshot()[0])
        except monitor.MonitoringConfigError as exc:
            raise HTTPException(409, "Monitoring config invalid; adoption is refused until it is fixed: "
                                     f"{exc}") from exc
        if lapsed:
            raise HTTPException(409, f"Lapsed: {lapsed}. This idea is no longer actionable.")

        annotated = [dict(item)]
        await annotate_gate(live, annotated, mode, full=lambda _item: True, use_cache=False)
        # T-3004: the gate version the card's verdicts were judged with, from the jobs-written verdict manifest
        # (shared.contracts.backtest_verdict); no manifest = None recorded, never a version this process computes
        manifest, fault, detail = await asyncio.to_thread(backtest_gate.read_manifest, backtest_gate.verdict_root())
        if fault:
            import logging
            logging.getLogger(__name__).warning("approval_gate_version_failed code=%s detail=%s", fault, detail)
        live_gate_version = (manifest or {}).get("config_version")
        verdict = approval_decision(annotated[0], gate, mode, risk_version is not None)
        if verdict["never"]:
            raise HTTPException(409, "Not approvable: " + "; ".join(verdict["never"]) + ".")
        if verdict["override"]:
            minimum = verdict["min_override_chars"]
            override = body.override_reason.strip()
            if len(override) < minimum:
                raise HTTPException(409, "; ".join(verdict["override"]) + f". Adoption needs an override reason "
                                         f"(at least {minimum} characters).")
        else:
            override = ""

        at = monitor.clock().astimezone(timezone.utc).isoformat()
        session = current_session
        note = "adopted after entry" + (f" · override: {override}" if override else "")
        snapshot = decision_snapshot(annotated[0], gate_mode=gate.get("mode"), risk_version=risk_version,
                                     gate_version=live_gate_version)
        snapshot["adopted_after_entry"] = True
        snapshot["approved_alert_quality_eligible"] = False
        def write_adoption(conn):
            live.insert_adopted_link(conn, item, idea, at=at, session=session, position_id=body.position_id,
                                     reason=note)

        try:
            result = await asyncio.to_thread(live.inbox.decide, item["event_id"], True, note, snapshot,
                                             write_adoption)
        except KeyError as exc:
            raise HTTPException(404, "Inbox item not found") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        link_id = hashlib.sha256(item["event_id"].encode()).hexdigest()[:16]
        link = await asyncio.to_thread(live.link, link_id)
        if link is None:
            raise HTTPException(500, "Adoption was recorded without a readable tracking link")
        return {**result, "link": link, "adopted_after_entry": True}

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
