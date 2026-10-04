"""Ollama discovery (AI-013): bounded read-only probes. Never starts, pulls or loads anything."""
from __future__ import annotations

from typing import Any, Literal
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field

DEFAULT_ENDPOINT = "http://127.0.0.1:11434"


class InstalledModel(BaseModel):
    tag: str
    digest: str | None = None
    size_bytes: int | None = None
    family: str | None = None
    parameter_size: str | None = None
    quantization: str | None = None
    # True when tag/details indicate Ollama-hosted cloud inference rather than local weights.
    cloud_backed: bool = False


class RunningModel(BaseModel):
    tag: str
    digest: str | None = None
    size_bytes: int | None = None
    size_vram_bytes: int | None = None
    context_length: int | None = None
    expires_at: str | None = None


class DiscoveryResult(BaseModel):
    endpoint: str
    status: Literal["ok", "unreachable", "error"]
    # Loopback is necessary, not sufficient, for "local": the daemon may still proxy to cloud.
    loopback: bool = False
    version: str | None = None
    installed: list[InstalledModel] = Field(default_factory=list)
    running: list[RunningModel] = Field(default_factory=list)
    error: str | None = None


def is_loopback(endpoint: str) -> bool:
    """A non-loopback endpoint cannot be assumed to run models locally or privately."""
    host = (urlparse(endpoint).hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def _model_list(payload: Any) -> list[dict[str, Any]]:
    """Validate the shape of an Ollama list response; raise ValueError if malformed."""
    if not isinstance(payload, dict):
        raise TypeError("response is not an object")
    models = payload.get("models") or []
    if not isinstance(models, list) or not all(isinstance(m, dict) for m in models):
        raise ValueError("models is not a list of objects")
    return models


def _is_cloud(raw: dict[str, Any]) -> bool:
    name = str(raw.get("name") or raw.get("model") or "")
    return name.endswith("-cloud") or ":cloud" in name or bool(raw.get("remote_host"))


def _parse_installed(raw: dict[str, Any]) -> InstalledModel:
    d = raw.get("details") or {}
    if not isinstance(d, dict):
        raise TypeError("details is not an object")
    return InstalledModel(
        tag=str(raw.get("name") or raw.get("model")),
        digest=raw.get("digest"),
        size_bytes=raw.get("size"),
        family=d.get("family"),
        parameter_size=d.get("parameter_size"),
        quantization=d.get("quantization_level"),
        cloud_backed=_is_cloud(raw),
    )


def _parse_running(raw: dict[str, Any]) -> RunningModel:
    return RunningModel(
        tag=str(raw.get("name") or raw.get("model")),
        digest=raw.get("digest"),
        size_bytes=raw.get("size"),
        size_vram_bytes=raw.get("size_vram"),
        context_length=raw.get("context_length"),
        expires_at=raw.get("expires_at"),
    )


def discover(
    endpoint: str = DEFAULT_ENDPOINT,
    timeout: float = 3.0,
    transport: httpx.BaseTransport | None = None,
) -> DiscoveryResult:
    """GET /api/version, /api/tags, /api/ps only. Errors become actionable results, not exceptions."""
    loopback = is_loopback(endpoint)
    try:
        with httpx.Client(base_url=endpoint, timeout=timeout, transport=transport) as client:
            version_payload = client.get("/api/version").raise_for_status().json()
            tags = client.get("/api/tags").raise_for_status().json()
            ps = client.get("/api/ps").raise_for_status().json()
        version = version_payload.get("version") if isinstance(version_payload, dict) else None
        installed = [_parse_installed(m) for m in _model_list(tags)]
        running = [_parse_running(m) for m in _model_list(ps)]
    except (httpx.ConnectError, httpx.TimeoutException):
        return DiscoveryResult(
            endpoint=endpoint,
            status="unreachable",
            loopback=loopback,
            error=(
                "Ollama is not reachable. Start it yourself (AIAD never starts it); "
                "no cloud fallback is used."
            ),
        )
    except (httpx.HTTPError, ValueError, TypeError):  # ValidationError is a ValueError
        return DiscoveryResult(
            endpoint=endpoint,
            status="error",
            loopback=loopback,
            error="Ollama returned an unexpected response.",
        )
    return DiscoveryResult(
        endpoint=endpoint,
        status="ok",
        loopback=loopback,
        version=version if isinstance(version, str) else None,
        installed=installed,
        running=running,
    )
