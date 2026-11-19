"""T-4238 (owner 19 Nov 2026): the thin ideas-side routes of the channel watch (the numbers and the store are ai's, aiad.channel_watch).

READS for the owner's Ideas card and Research line (owner-only at the front door, core/web/lib/front-door-routes.json private):
  GET /api/ideas/channel-ideas   the day's channel ideas with their evidence (AI-labelled, measured, UNCALIBRATED)
  GET /api/ideas/channel-report  the day's report row
THE EXTENSION'S TWO CALLS (the owner's Chrome extension, tools/channel-extension; each needs the owner's local channel token as
``Authorization: Bearer <token>``, a random file made by scripts/channel_token.py in the secrets folder; no Telegram credential exists):
  GET  /api/ideas/channel/window  may it read now? (the session owner's window, from ai) - also its heartbeat
  POST /api/ideas/channel/ingest  one new message (id, time, text, reply id, image link): relayed to ai, which keeps it as a late read
                                  when it is outside the window. A write route: the service token guard applies as to every write.
A request without the right token is refused (401); no token file on this machine is 503 "not set up". Read only toward Telegram:
nothing here talks to Telegram, and nothing here is an order, a gate or an approval."""
from __future__ import annotations

import hmac
import logging
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
TOKEN_FILE_ENV = "MARKETMIND_CHANNEL_TOKEN_FILE"
TOKEN_NAME = "channel-token"
DAY = r"^\d{4}-\d{2}-\d{2}$"


def token_file() -> Path | None:
    """The channel token file: MARKETMIND_CHANNEL_TOKEN_FILE, else ``channel-token`` beside the service token (the secrets folder)."""
    named = os.environ.get(TOKEN_FILE_ENV, "").strip()
    if named:
        return Path(named)
    service = os.environ.get("MARKETMIND_SERVICE_TOKEN_FILE", "").strip()
    return Path(service).with_name(TOKEN_NAME) if service else None


def read_token() -> str:
    """The token text, or '' (no file, unreadable or empty). Never logged."""
    path = token_file()
    try:
        return path.read_text(encoding="utf-8").strip() if path else ""
    except OSError:
        return ""


def require_channel_token(request: Request) -> None:
    """401 without the owner's channel token; 503 when this machine has none (the command that makes it is named)."""
    expected = read_token()
    if not expected:
        raise HTTPException(status_code=503, detail="the channel token is not set up: run python scripts/channel_token.py")
    scheme, _, given = (request.headers.get("authorization") or "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(given.strip().encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="missing or wrong channel token")


def _aiad() -> tuple[str, str]:
    from shared.contracts.ai_client import client_token
    return os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/"), client_token()


async def ask_ai(method: str, path: str, *, params: dict | None = None, body: dict | None = None) -> tuple[int, Any]:
    """One call to ai's channel-watch routes: (status, json). A missing token or an unreachable ai is (503, a plain reason)."""
    base, token = _aiad()
    if not token:
        return 503, {"detail": "the AI service is not set up on this machine (no AI client token)"}
    from ideas.loopback_url import service_client
    try:
        async with service_client(10.0) as client:
            r = await client.request(method, f"{base}{path}", params=params, json=body, headers={"Authorization": f"Bearer {token}"})
    except Exception as exc:  # noqa: BLE001 - an AI service that is off is a normal state, said in words
        import ai_state
        _log.warning("channel_ai_unreachable error=%s", type(exc).__name__)
        return 503, {"detail": ai_state.unreachable_reason(exc)}
    try:
        return r.status_code, r.json()
    except ValueError:
        return 502, {"detail": "the AI service answered something that is not JSON"}


def build_router(ask=ask_ai) -> APIRouter:
    """The four routes; ``ask`` is injectable (tests)."""
    router = APIRouter()

    def relay(status: int, body: Any) -> Any:
        if status != 200:
            raise HTTPException(status_code=status if status in (401, 403, 422, 503) else 502, detail=(body or {}).get("detail") or "the channel watch did not answer")
        return body

    @router.get("/api/ideas/channel-ideas")
    async def channel_ideas(day: str | None = Query(default=None, pattern=DAY)) -> Any:
        """The day's channel ideas with their evidence (owner only at the front door)."""
        return relay(*await ask("GET", "/v1/channel-watch/ideas", params={"day": day} if day else None))

    @router.get("/api/ideas/channel-report")
    async def channel_report(day: str | None = Query(default=None, pattern=DAY)) -> Any:
        """The day's report row (owner only at the front door)."""
        return relay(*await ask("GET", "/v1/channel-watch/report", params={"day": day} if day else None))

    @router.get("/api/ideas/channel/window")
    async def channel_window(request: Request) -> Any:
        """The extension's question: may I read now? Needs the channel token; counts as the extension's heartbeat."""
        require_channel_token(request)
        return relay(*await ask("GET", "/v1/channel-watch/window", params={"who": "extension"}))

    @router.post("/api/ideas/channel/ingest")
    async def channel_ingest(request: Request) -> Any:
        """One new message from the extension. Needs the channel token (and, as every write, the service token the web server adds)."""
        require_channel_token(request)
        try:
            body = await request.json()
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="the body must be JSON") from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=422, detail="the body must be a JSON object")
        return relay(*await ask("POST", "/v1/channel-watch/posts", body=body))

    return router
