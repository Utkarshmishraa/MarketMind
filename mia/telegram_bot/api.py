from __future__ import annotations

import logging
import asyncio
import os
import re
from urllib.parse import urlparse
from contextlib import asynccontextmanager
from pathlib import Path
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, HTTPException
from market_contracts.notify_format import format_message
from telegram_bot.storage import NotificationRepository

_log = logging.getLogger(__name__)

_TELEGRAM_API = "https://api.telegram.org"
_ALERT_TOKENS = frozenset({"ALERT_CE", "ALERT_PE", "ARMED_CE", "ARMED_PE"})
_format_message = format_message   # T-453: the formatter lives in market_contracts.notify_format


async def send_telegram_message(text: str, bot_token: str, chat_id: str) -> bool:
    url = f"{_TELEGRAM_API}/bot{bot_token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(url, json={"chat_id": chat_id, "text": text})
            resp.raise_for_status()
        return resp.json().get('ok') is True
    except Exception as exc:
        _log.warning("Telegram send failed (%s)", type(exc).__name__)
        return False


async def evidence_photo(payload, client):
    bundle = payload.get('evidence_bundle_id')
    if not bundle:
        return None
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,120}', str(bundle)):
        raise ValueError('Invalid evidence identity')
    base = os.getenv('ORCHESTRATOR_API_BASE_URL', 'http://127.0.0.1:8001').rstrip('/')
    parsed = urlparse(base)
    if parsed.scheme not in {'http', 'https'} or parsed.hostname not in {'localhost', '127.0.0.1', '::1'} or parsed.username or parsed.password:
        raise ValueError('Evidence source must be local')
    response = await client.get(f'{base}/api/orchestrator/evidence/{bundle}/image')
    response.raise_for_status()
    content = response.content
    if not content.startswith(b'\x89PNG\r\n\x1a\n') or len(content) > 8_000_000:
        raise ValueError('Invalid evidence image')
    return content


async def deliver_event(event, repo, bot_token, chat_id, client):
    # Preparing an image has no Telegram side effect and can safely retry.
    try:
        photo = await evidence_photo(event['payload'], client)
    except Exception:
        repo.finish(event['event_id'], 'FAILED_RETRYABLE', delay=30)
        return
    try:
        text = _format_message(event['payload'])
        if photo is None:
            sent = await send_telegram_message(text, bot_token, chat_id)
        else:
            response = await client.post(f'{_TELEGRAM_API}/bot{bot_token}/sendPhoto', data={'chat_id': chat_id, 'caption': text[:1024]}, files={'photo': ('evidence.png', photo, 'image/png')})
            response.raise_for_status()
            sent = response.json().get('ok') is True
    except Exception:
        sent = False
    # A network timeout can follow a successful delivery: never blindly resend.
    repo.finish(event['event_id'], 'DELIVERED' if sent else 'DELIVERY_UNKNOWN')


def create_app(repository: NotificationRepository | None = None) -> FastAPI:
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
    delivery_enabled = os.getenv('TELEGRAM_DELIVERY_ENABLED', 'false').lower() in {'true', '1', 'yes'}
    repo = repository or NotificationRepository(Path(os.getenv("NOTIFICATION_DB_PATH", str(Path(__file__).parent / "data" / "notifications.sqlite3"))))

    async def worker():
        while True:
            if delivery_enabled and bot_token and chat_id:
                event = repo.claim()
                if event:
                    async with httpx.AsyncClient(timeout=10) as client:
                        await deliver_event(event, repo, bot_token, chat_id, client)
            await asyncio.sleep(1)

    @asynccontextmanager
    async def lifespan(app):
        repo.initialize()
        task = asyncio.create_task(worker())
        yield
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    app = FastAPI(
        title="Telegram Alert Bot",
        version="0.1.0",
        description="Forwards Market Inteli Assist decision alerts to a Telegram chat.",
        lifespan=lifespan,
    )
    from market_observability.client import configure, RequestTelemetry
    app.add_middleware(RequestTelemetry, client=configure('NOTIFIER'))
    from market_observability.web_guard import install_cross_site_guard
    install_cross_site_guard(app)
    from market_observability.version import install_version_route
    install_version_route(app, 'notifier')

    @app.get("/api/telegram/status")
    async def status() -> dict[str, Any]:
        configured = bool(bot_token and chat_id)
        return {
            "service": "telegram-alert-bot",
            "status": "ok",
            "configured": configured,
            "delivery_enabled": delivery_enabled,
            "bot_token_set": bool(bot_token),
            "chat_id_set": bool(chat_id),
        }

    @app.post("/api/telegram/alert")
    async def send_alert(body: dict[str, Any]) -> dict[str, Any]:
        """Receive an alert dict from the Orchestrator and forward to Telegram."""
        # TODO(T-367): require the same local API token as the other mutating routes once that scheme lands (the
        # token scheme is owned by the T-367 security work; do not invent one here). Until then this route relies on
        # the loopback-only bind and the cross-site guard installed in create_app.
        token = body.get("decision", "")
        mode = body.get("mode", "SHADOW")
        if mode == "SHADOW":
            return {"status": "skipped", "reason": "SHADOW mode — trade notifications disabled"}
        event_id = body.get("event_id") or body.get("decision_id")
        if not isinstance(event_id, str) or not event_id.strip():
            raise HTTPException(422, "A stable event_id is required")
        if mode not in {"PAPER", "ALERT"}:
            raise HTTPException(422, "Unsupported notification mode")
        try:
            event = repo.accept(event_id, body)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"status": "accepted", **event}

    @app.get("/api/telegram/events/{event_id}")
    async def delivery_status(event_id: str):
        event = repo.get(event_id)
        if not event:
            raise HTTPException(404, "Event not found")
        return event

    return app
