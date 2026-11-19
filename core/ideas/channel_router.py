"""T-4238 (owner 19 Nov 2026): the thin ideas-side routes of the channel watch (the numbers and the store are ai's, aiad.channel_watch).

READS for the owner's Ideas card and Research line (owner-only at the front door, core/web/lib/front-door-routes.json private):
  GET /api/ideas/channel-ideas   the day's channel ideas with their evidence (AI-labelled, measured, UNCALIBRATED)
  GET /api/ideas/channel-report  the day's report row
PAIRING (owner 19 Nov 2026: no manual file step):
  POST /api/ideas/channel/pair   the app's OWN local token for the extension, made on first use (random, kept in this service's data
                                 folder as ``channel-token``) and returned to the owner who clicked "Pair the channel extension" on
                                 System > Settings; ``{"rotate": true}`` replaces it. Owner only (the web proxy's owner mark, as every
                                 owner write). It is not a Telegram credential: no Telegram token, key or login exists anywhere.
THE EXTENSION'S TWO CALLS (the owner's Chrome extension, tools/channel-extension; each needs that token as
``Authorization: Bearer <token>``):
  GET  /api/ideas/channel/window  may it read now? (the session owner's window, from ai) - also its heartbeat
  POST /api/ideas/channel/ingest  one new message (id, time, text, reply id, image link): relayed to ai, which keeps it as a late read
                                  when it is outside the window. A write route: the service token guard applies as to every write.
A request without the right token is refused (401); no token made yet is 503 "not paired". Read only toward Telegram:
nothing here talks to Telegram, and nothing here is an order, a gate or an approval."""
from __future__ import annotations

import hmac
import logging
import os
import secrets
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
TOKEN_FILE_ENV = "MARKETMIND_CHANNEL_TOKEN_FILE"
TOKEN_NAME = "channel-token"
DAY = r"^\d{4}-\d{2}-\d{2}$"


def token_file(data_dir: Path | None = None) -> Path | None:
    """The token file: MARKETMIND_CHANNEL_TOKEN_FILE (a test, or a machine that keeps it elsewhere), else ``channel-token`` in this
    service's own data folder."""
    named = os.environ.get(TOKEN_FILE_ENV, "").strip()
    if named:
        return Path(named)
    return data_dir / TOKEN_NAME if data_dir is not None else None


def read_token(data_dir: Path | None = None) -> str:
    """The token text, or '' (none made yet, unreadable or empty). Never logged."""
    path = token_file(data_dir)
    try:
        return path.read_text(encoding="utf-8").strip() if path else ""
    except OSError:
        return ""


def make_token(data_dir: Path | None, rotate: bool = False) -> tuple[str, bool]:
    """The token, made on first use (32 random bytes as hex) or replaced on ``rotate``. Returns (token, created)."""
    path = token_file(data_dir)
    if path is None:
        raise HTTPException(status_code=503, detail="this service has no data folder to keep the pairing token in")
    existing = read_token(data_dir)
    if existing and not rotate:
        return existing, False
    path.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_hex(32)
    path.write_text(token, encoding="utf-8")
    return token, True


def require_channel_token(request: Request, data_dir: Path | None = None) -> None:
    """401 without the paired token; 503 when none was made yet (the owner pairs on System > Settings)."""
    expected = read_token(data_dir)
    if not expected:
        raise HTTPException(status_code=503, detail="the channel extension is not paired: click Pair the channel extension on System > Settings")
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


def build_router(ask=ask_ai, data_dir: Path | None = None) -> APIRouter:
    """The five routes; ``ask`` and the data folder are injectable (tests)."""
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
        require_channel_token(request, data_dir)
        return relay(*await ask("GET", "/v1/channel-watch/window", params={"who": "extension"}))

    @router.post("/api/ideas/channel/ingest")
    async def channel_ingest(request: Request) -> Any:
        """One new message from the extension. Needs the channel token (and, as every write, the service token the web server adds)."""
        require_channel_token(request, data_dir)
        try:
            body = await request.json()
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="the body must be JSON") from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=422, detail="the body must be a JSON object")
        return relay(*await ask("POST", "/v1/channel-watch/posts", body=body))

    @router.post("/api/ideas/channel/pair")
    async def channel_pair(request: Request) -> Any:
        """Owner only: the app's own token for the extension (made on first use; ``{"rotate": true}`` replaces it)."""
        from shared.observability.service_token import VIEW_ONLY_REFUSAL, from_this_pc
        if not from_this_pc(request.headers):
            raise HTTPException(status_code=403, detail=VIEW_ONLY_REFUSAL)
        try:
            body = await request.json() if (await request.body()) else {}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="the body must be JSON") from exc
        token, created = make_token(data_dir, rotate=bool(isinstance(body, dict) and body.get("rotate")))
        return {"token": token, "created": created, "note": "The app's own local token for the Chrome extension; not a Telegram credential."}

    return router
