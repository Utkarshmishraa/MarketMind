"""T-1519: the owner's Restart button on System › Health (owner 23 Oct: "if any service is failing user should get
details on how to restart it or just a button for it").

decisions owns platform health (``/api/ideas/system/status``, ``/api/ideas/operations/board``), so it owns the request too. It never
runs anything: this container has no Docker socket and no shell path. It only

* ``GET  /api/ideas/system/restart``: the host watchdog's published allow-list, rules and results (``restarts.json`` in the
  read-only watchdog folder, MARKETMIND_STATE_DIR), plus the request still waiting, if any;
* ``POST /api/ideas/system/restart`` ``{service, reason, confirm_in_session}``: a write, so the app-wide service-token guard
  (T-1190) refuses it without the machine's token before this code runs; then the name must be in the allow-list the
  watchdog published from deploy/docker/services.json, the reason is required, one request may wait at a time, and the
  hourly budget must not be used up. It writes ONE file, ``pending.json`` in MARKETMIND_RESTART_REQUESTS_DIR.

The host watchdog (deploy/docker/watchdog.py) reads that file as untrusted data, re-checks every rule (including the
08:15-15:45 IST in-session guard for the capture services and decisions), runs only ``docker restart
marketmind-prod-<service>`` and publishes the outcome. A watchdog that has not reported recently = no button: the
answer says so and the page shows the command to run by hand.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from ideas import clock as clk

SCHEMA = "mm.owner_restarts.v1"
RESTARTS_FILE = "restarts.json"
PENDING_FILE = "pending.json"
REASON_MAX = 200
REASON_MIN = 3
# The watchdog runs every 1-2 minutes; older than this = not running (the button would only queue a request nobody reads).
WATCHDOG_STALE_SECONDS = 600
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_lock = threading.Lock()
_log = logging.getLogger("ideas.service_restart")


def _parse(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _read(path: Path, limit: int = 262144) -> dict | None:
    try:
        with open(path, "rb") as handle:
            body = json.loads(handle.read(limit).decode("utf-8"))
        return body if isinstance(body, dict) else None
    except (OSError, ValueError, UnicodeDecodeError):
        return None


class RestartRequests:
    def __init__(self, state_dir: Path | None, requests_dir: Path | None,
                 now: Callable[[], datetime] = clk.now):   # T-2126: the one clock (engine path via alerts)
        self.state_dir, self.requests_dir, self.now = state_dir, requests_dir, now

    @classmethod
    def from_env(cls) -> "RestartRequests":
        state = os.getenv("MARKETMIND_STATE_DIR", "").strip()
        requests = os.getenv("MARKETMIND_RESTART_REQUESTS_DIR", "").strip()
        return cls(Path(state) if state else None, Path(requests) if requests else None)

    # ── reads ──────────────────────────────────────────────────────────────────────────────────────────────────
    def published(self) -> tuple[dict | None, str]:
        """(the watchdog's restarts.json, '') or (None | stale body, why the button is unavailable)."""
        if self.requests_dir is None or self.state_dir is None:
            return None, "restart requests are not configured on this machine (no MARKETMIND_RESTART_REQUESTS_DIR)"
        body = _read(self.state_dir / RESTARTS_FILE)
        if not body or body.get("schema") != SCHEMA:
            return None, "the host watchdog has not published its restart list yet (is it installed and running?)"
        checked = _parse(body.get("checked_at"))
        if checked is None or (self.now() - checked).total_seconds() > WATCHDOG_STALE_SECONDS:
            return body, (f"the host watchdog last reported over {WATCHDOG_STALE_SECONDS // 60} min ago: a request would "
                          "not be picked up; run the command by hand")
        return body, ""

    def pending(self) -> dict | None:
        if self.requests_dir is None:
            return None
        body = _read(self.requests_dir / PENDING_FILE, 4096)
        if not body:
            return None
        return {k: body.get(k) for k in ("id", "service", "requested_at", "confirm_in_session")}

    def view(self) -> dict[str, Any]:
        body, why = self.published()
        body = body or {}
        return {"schema": SCHEMA, "available": not why, "unavailable_reason": why or None,
                "checked_at": body.get("checked_at"), "interval_seconds": body.get("interval_seconds"),
                "services": [s for s in body.get("services") or [] if isinstance(s, dict)],
                "rules": body.get("rules") or {}, "results": [r for r in body.get("results") or [] if isinstance(r, dict)],
                "pending": self.pending(), "observed_at": self.now().isoformat()}

    # ── the one write ──────────────────────────────────────────────────────────────────────────────────────────
    def request(self, payload: Any) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise HTTPException(422, "body must be a JSON object {service, reason, confirm_in_session}")
        body, why = self.published()
        if why:
            raise HTTPException(503, why)
        allowed = {s.get("name"): s for s in body.get("services") or [] if isinstance(s, dict)}
        service = payload.get("service")
        if not isinstance(service, str) or service not in allowed:
            raise HTTPException(422, f"unknown service {str(service)[:40]!r}: it must be one of "
                                     f"{', '.join(sorted(n for n in allowed if isinstance(n, str)))}")
        reason = payload.get("reason")
        reason = " ".join(_CONTROL.sub(" ", reason).split()) if isinstance(reason, str) else ""
        if not REASON_MIN <= len(reason) <= REASON_MAX:
            raise HTTPException(422, f"reason is required ({REASON_MIN}-{REASON_MAX} characters): why it needs a restart")
        confirm = payload.get("confirm_in_session", False)
        if not isinstance(confirm, bool):
            raise HTTPException(422, "confirm_in_session must be true or false")
        now = self.now()
        budget = int((body.get("rules") or {}).get("budget_per_hour") or 0)
        recent = [r for r in body.get("results") or [] if isinstance(r, dict) and r.get("service") == service
                  and r.get("outcome") in ("done", "failed")
                  and (lambda t: t is not None and now - t < timedelta(hours=1))(_parse(r.get("decided_at")))]
        if budget and len(recent) >= budget:
            raise HTTPException(429, f"restart budget used: {len(recent)} owner restarts of {service} in the last hour "
                                     f"(limit {budget}); look at its log before another")
        request = {"id": secrets.token_hex(8), "service": service, "reason": reason, "confirm_in_session": confirm,
                   "requested_at": now.isoformat()}
        target = self.requests_dir / PENDING_FILE
        with _lock:
            waiting = self.pending()
            if waiting:
                raise HTTPException(409, f"one request at a time: {waiting.get('service')} is waiting for the watchdog "
                                         f"(asked {waiting.get('requested_at')})")
            self.requests_dir.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(f".{request['id']}.tmp")
            tmp.write_text(json.dumps(request), encoding="utf-8")
            os.replace(tmp, target)   # whole file or none: the watchdog never reads half a request
        _log.info("owner_restart_requested service=%s id=%s confirm_in_session=%s", service, request["id"], confirm,
                  extra={"log_event": "owner_restart_requested"})
        return {"status": "queued", "request": {k: v for k, v in request.items() if k != "reason"},
                "message": f"Asked the host watchdog to restart {service}; it checks every "
                           f"{body.get('interval_seconds') or 60} s and the result shows here."}


def build_router(model: RestartRequests | None = None) -> APIRouter:
    router = APIRouter()
    state: dict[str, RestartRequests] = {}

    def get_model() -> RestartRequests:
        if model is not None:
            return model
        if "m" not in state:
            state["m"] = RestartRequests.from_env()
        return state["m"]

    @router.get("/api/ideas/system/restart")
    def restart_view() -> dict[str, Any]:
        """T-1519: what the watchdog allows, its rules, the waiting request and the latest results. Read-only."""
        return get_model().view()

    @router.post("/api/ideas/system/restart", status_code=202)
    async def restart_request(request: Request):
        """T-1519: record ONE restart request for the host watchdog (the service-token guard runs first)."""
        try:
            payload = json.loads((await request.body())[:4096] or b"null")
        except ValueError:
            return JSONResponse(status_code=422, content={"detail": "body is not JSON"})
        return get_model().request(payload)

    return router
