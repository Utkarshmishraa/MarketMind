"""The channel watch's routes (aiad.channel_watch), for the ideas service (bearer client token, capabilities channel/read and
channel/ingest): the extension's posts come in, the day's ideas with their evidence, the day's report row, the window and the
watch's status go out. Nothing here sends, subscribes, approves or orders anything."""
from __future__ import annotations

from collections.abc import Callable
from datetime import date

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from aiad.channel_watch import LABEL, base_rates, ingest, store

DAY = r"^\d{4}-\d{2}-\d{2}$"


class PostIn(BaseModel):
    """One new message as the extension read it from the page (text, id and time only; an image is a link, never a download)."""
    model_config = ConfigDict(extra="forbid")
    post_id: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_.:-]+$")
    at: str = Field(min_length=10, max_length=40)
    text: str = Field(default="", max_length=8000)
    reply_to: str | None = Field(default=None, max_length=40, pattern=r"^[A-Za-z0-9_.:-]*$")
    has_image: bool = False
    image_url: str | None = Field(default=None, max_length=500)
    chat: str | None = Field(default=None, max_length=120)
    edited: bool = False   # the channel edited this message after it was sent (the extension re-read changed text)


def status_view() -> dict:
    """The watch's state plus what the record is built from."""
    table = base_rates.load_table()
    return {"label": LABEL, **ingest.runtime().status(),
            "base_rates": {"built": table is not None, "source": (table or {}).get("source"), "built_at": (table or {}).get("built_at")}}


def register(app: FastAPI, *, client_guard: Callable[..., str], require_capability: Callable[[str, str], None]) -> None:
    """Mount the routes."""

    @app.post("/v1/channel-watch/posts")
    def channel_post(body: PostIn, client: str = Depends(client_guard)) -> dict:
        """A new message from the extension: processed inside the window, kept as a late read outside it, nothing when off."""
        require_capability(client, "channel/ingest")
        try:
            date.fromisoformat(body.at[:10])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="at must be an ISO time") from exc
        try:
            return ingest.runtime().ingest(body.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="at must be an ISO time") from exc

    @app.get("/v1/channel-watch/window")
    def channel_window(who: str = Query(default="", pattern="^(extension)?$"), client: str = Depends(client_guard)) -> dict:
        """Whether the extension may read now (the session owner's window) and its edges; ``who=extension`` is its heartbeat."""
        require_capability(client, "channel/read")
        return ingest.runtime().window(heartbeat=who == "extension")

    @app.get("/v1/channel-watch/status")
    def channel_status(client: str = Depends(client_guard)) -> dict:
        """The watch's state (off / outside the window / waiting for the extension / reading)."""
        require_capability(client, "channel/read")
        return status_view()

    @app.get("/v1/channel-watch/ideas")
    def channel_ideas(day: str | None = Query(default=None, pattern=DAY), client: str = Depends(client_guard)) -> dict:
        """The day's channel ideas, newest first, each with the evidence built at the post and the after-day check."""
        require_capability(client, "channel/read")
        rt = ingest.runtime()
        conn = store.connect(rt.db)
        try:
            chosen = day or store.latest_day(conn)
            return {"label": LABEL, "day": chosen, "status": status_view(), "items": store.trades_of(conn, chosen) if chosen else [],
                    "decision_support_only": True,
                    "words": "Read-only watch of one channel: every figure is measured on past ideas, labelled UNCALIBRATED, never a forecast and never an order."}
        finally:
            conn.close()

    @app.get("/v1/channel-watch/report")
    def channel_report(day: str | None = Query(default=None, pattern=DAY), client: str = Depends(client_guard)) -> dict:
        """The day's report row (counts, hit rates of the day, how many were takeable), or the newest one."""
        require_capability(client, "channel/read")
        conn = store.connect(ingest.runtime().db)
        try:
            return {"label": LABEL, "report": store.report_of(conn, day), "status": status_view()}
        finally:
            conn.close()
