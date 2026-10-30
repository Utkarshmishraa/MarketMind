"""Ideas router: an idea's process notes, read and write (T-2146: moved out of ideas/router.py build_router
unchanged)."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field


class ProcessNote(BaseModel):
    """T-494: the user's process note for one idea (journal.add_process_entry checks the vocabulary and limits)."""
    followed_plan: bool | None = None
    rule_broken: str | None = Field(default=None, max_length=128)
    failure_code: str | None = Field(default=None, max_length=32)
    note: str | None = Field(default=None, max_length=500)
    mood: str | None = Field(default=None, max_length=32)


def register(router: APIRouter, ctx: SimpleNamespace) -> None:
    store_for, find_idea = ctx.store_for, ctx.find_idea

    @router.get("/api/orchestrator/ideas/{idea_id}/process")
    async def idea_process_notes(idea_id: str, mode: str = "live"):
        """T-1657: the idea's saved process notes (journal.load, oldest first) and the vocabulary a new note may use
        (journal.process_vocabulary), for the Desk's process-note form. Read only. 404 = no such idea."""
        from orchestrator.ideas import journal
        store = store_for(mode)
        await asyncio.to_thread(find_idea, store, idea_id)
        notes = await asyncio.to_thread(lambda: journal.load(store, [idea_id])[idea_id]["process"])
        return {"idea_id": idea_id, "mode": str(store.mode).upper(), "notes": notes, **journal.process_vocabulary()}

    @router.post("/api/orchestrator/ideas/{idea_id}/process")
    async def idea_process_note(idea_id: str, body: ProcessNote, mode: str = "live"):
        """T-494: append the user's process note to idea_process_journal (followed the plan, rule broken, failure code
        from the fixed 05 §11.4 vocabulary, note, mood). Recording only: no decision path reads it. Before this route
        journal.add_process_entry had no caller outside the tests, so the live table stayed empty (live 24 Oct: 0 rows).
        422 = the note does not fit the vocabulary or limits; 404 = no such idea. T-1039 (AT-5): a lesson is written on
        LIVE ideas only; a replay / simulated idea is 409 (the lesson record is the owner's real trading evidence)."""
        from orchestrator.ideas import journal
        if str(mode).lower() != "live":
            raise HTTPException(409, "Lessons are written on live ideas only; this is a replay or simulated idea.")
        store = store_for(mode)
        await asyncio.to_thread(find_idea, store, idea_id)
        try:
            return await asyncio.to_thread(lambda: journal.add_process_entry(
                store, idea_id, followed_plan=body.followed_plan, rule_broken=body.rule_broken,
                failure_code=body.failure_code, note=body.note, mood=body.mood))
        except journal.JournalError as exc:
            raise HTTPException(422, str(exc)) from exc
