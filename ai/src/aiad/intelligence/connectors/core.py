"""Read-only connector that pulls market evidence from core's existing HTTP API.

ai owns all AI logic and all validation, so it fetches and checks the data itself; core needs no
changes until its own AI call sites are cleaned up later. The connector can only GET a fixed
allowlist of core endpoints, only talks to loopback or private addresses, caps response size, never
follows redirects, never sends credentials, and turns every failure into a short safe message.
Everything returned is validated before ai uses it.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
from typing import Any
from urllib.parse import urlsplit

import httpx

from aiad.intelligence.safety import ContextRejected, check_context

DEFAULT_URL = "http://127.0.0.1:8001"
# T-2458: the reads of the deleted /v1/market/* routes (NIFTY context, decision history, paper trades, the personal
# summary, test mode) are gone with them; the evidence intake reads ideas and an idea's review.
ALLOWED_GET = frozenset({
    "/health",
    "/api/ideas/list",
})
_REVIEW_PATH = re.compile(r"^/api/ideas/list/[A-Za-z0-9_.:-]{1,120}/review$")
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
PAGE = 200


class ConnectorError(Exception):
    """A short message that is safe to show to a user; never contains response bodies or secrets."""


_SERVICE_NAME = re.compile(r"[a-z][a-z0-9-]{0,62}")   # a Docker Compose service name: one DNS label, no dots


def validate_base_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ConnectorError("ideas service URL must be http(s) with a host")
    if parts.username or parts.password or parts.query or parts.fragment or parts.path.strip("/"):
        raise ConnectorError("ideas service URL must be just scheme://host:port, with no credentials or path")
    host = parts.hostname
    # T-1881: in the Docker stack core is the `decisions` service on the private backend network (compose sets
    # AI_CORE_URL=http://ideas:8001). A single-label name is a service on that network, never an internet host;
    # dotted names stay refused. Before this, 127.0.0.1 (the default) pointed at the ai container itself.
    if host != "localhost" and not _SERVICE_NAME.fullmatch(host):
        try:
            ip = ipaddress.ip_address(host)
        except ValueError as exc:
            raise ConnectorError("ideas service URL host must be localhost or a private IP address") from exc
        if not (ip.is_loopback or ip.is_private):
            raise ConnectorError("ideas service URL must point at this machine or a private network, not the internet")
    return f"{parts.scheme}://{parts.netloc}"


class CoreConnector:
    def __init__(
        self,
        base_url: str | None = None,
        *,
        timeout: float = 5.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = validate_base_url(
            base_url or os.environ.get("AI_CORE_URL") or os.environ.get("AIAD_MIA_URL") or DEFAULT_URL
        )
        self._timeout = timeout
        self._transport = transport

    # -- transport --------------------------------------------------------------------------

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        if path not in ALLOWED_GET and not _REVIEW_PATH.match(path):
            raise ConnectorError("that ideas service endpoint is not allowed")
        try:
            with httpx.Client(
                base_url=self.base_url, timeout=self._timeout, transport=self._transport,
                follow_redirects=False,
            ) as client, client.stream("GET", path, params=params) as resp:
                if resp.status_code != 200:
                    raise ConnectorError(f"The ideas service returned HTTP {resp.status_code}")
                body = bytearray()
                for chunk in resp.iter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_RESPONSE_BYTES:
                        raise ConnectorError("ideas service response is larger than the allowed size")
        except httpx.TimeoutException as exc:
            raise ConnectorError("The ideas service did not answer in time") from exc
        except httpx.HTTPError as exc:
            raise ConnectorError("The ideas service is not reachable") from exc
        try:
            return json.loads(bytes(body))
        except ValueError as exc:
            raise ConnectorError("The ideas service returned something that is not JSON") from exc

    # -- validated reads --------------------------------------------------------------------

    def health(self) -> dict[str, Any]:
        try:
            data = self._get("/health")
        except ConnectorError as exc:
            return {"reachable": False, "detail": str(exc)}
        report = data if isinstance(data, dict) else {}
        # core's health reports per-service states under "platform"; older shapes use "status".
        return {"reachable": True, "status": report.get("status") or report.get("platform")}

    def ideas(self, mode: str = "live", limit: int = 200, session: str | None = None,
              offset: int = 0) -> list[dict[str, Any]]:
        """core's alert ideas with their events (evidence intake, session reads). Read-only.
        `session` (YYYY-MM-DD, IST) asks for the ideas opened on that trading day. `mode="test"` reads core's replay
        store (core calls it `mode=replay`; `test` was sent before and core answered HTTP 422)."""
        if mode not in {"live", "test"}:
            raise ConnectorError("unsupported ideas mode")
        params: dict[str, Any] = {"mode": "replay" if mode == "test" else "live", "limit": max(1, min(limit, PAGE))}
        if offset:
            params["offset"] = max(0, offset)
        if session is not None:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", session):
                raise ConnectorError("session must be YYYY-MM-DD")
            params["session"] = session
        data = self._get("/api/ideas/list", params)
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise ConnectorError("ideas service ideas have an unexpected shape")
        out = []
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                check_context(item)
            except ContextRejected:
                continue  # a record with credential-like content is dropped, not forwarded
            out.append(item)
        return out

    def idea_review(self, idea_id: str) -> dict[str, Any]:
        """Deterministic review of a closed idea (no narrative). Read-only."""
        data = self._get(f"/api/ideas/list/{idea_id}/review", {"mode": "live", "narrative": "false"})
        if not isinstance(data, dict):
            raise ConnectorError("ideas service review has an unexpected shape")
        return data
