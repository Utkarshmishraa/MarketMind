"""Ollama discovery (AI-013): bounded read-only probes. Never starts, pulls or loads anything."""
from __future__ import annotations

import json
import os
import time
from typing import Any, Literal
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field

LOOPBACK_ENDPOINT = "http://127.0.0.1:11434"
DOCKER_HOST_GATEWAY = "host.docker.internal"


def docker_host_is_this_machine() -> bool:
    """T-795: AIAD in a Docker container reaches the host's Ollama at host.docker.internal, the same physical machine
    (its GPU). Only with AIAD_OLLAMA_DOCKER_HOST=1 does that ONE name count as local; any other host never does."""
    return os.environ.get("AIAD_OLLAMA_DOCKER_HOST", "").strip().lower() in {"1", "true", "yes"}


def endpoint_from_env() -> str:
    """AIAD_OLLAMA_URL when it names this machine (loopback, or the Docker host gateway when declared); else loopback."""
    raw = os.environ.get("AIAD_OLLAMA_URL", "").strip().rstrip("/")
    if raw:
        parsed = urlparse(raw)
        if parsed.scheme == "http" and not parsed.path.strip("/") and is_loopback(raw):
            return raw
    return LOOPBACK_ENDPOINT


MAX_SHOW_REQUESTS = 16
MAX_SHOW_TAG_LENGTH = 256
SHOW_TIMEOUT_SECONDS = 0.75
MAX_SHOW_RESPONSE_BYTES = 1024 * 1024
SHOW_CACHE_TTL_SECONDS = 30.0
SHOW_CACHE_MAX_ENTRIES = 256
_show_cache: dict[tuple[str, str, str | None], tuple[float, dict[str, Any] | None]] = {}
_SHOW_METADATA_SUFFIXES = (
    "block_count",
    "full_attention_interval",
    "attention.head_count",
    "attention.head_count_kv",
    "attention.key_length",
    "attention.value_length",
    "embedding_length",
)


class InstalledModel(BaseModel):
    tag: str
    digest: str | None = None
    size_bytes: int | None = None
    family: str | None = None
    parameter_size: str | None = None
    quantization: str | None = None
    # Filtered GGUF fields used only by the resource planner; omitted from serialized model output.
    gguf_metadata: dict[str, Any] | None = Field(default=None, exclude=True)
    # True when tag/details indicate Ollama-hosted cloud inference rather than local weights.
    cloud_backed: bool = False


class RunningModel(BaseModel):
    tag: str
    digest: str | None = None
    size_bytes: int | None = None
    size_vram_bytes: int | None = None
    context_length: int | None = None
    expires_at: str | None = None


# T-2474 / T-2883: the one name of "the model runtime (Ollama) did not answer its inventory read": the operations
# summary's runtime state and the data_quality["runtime"] of an answer that could not run because of it.
RUNTIME_DOWN = "NO_RUNTIME"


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
    return host in {"127.0.0.1", "localhost", "::1"} or (host == DOCKER_HOST_GATEWAY and docker_host_is_this_machine())


DEFAULT_ENDPOINT = endpoint_from_env()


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


def _parse_installed(raw: dict[str, Any], gguf_metadata: dict[str, Any] | None = None) -> InstalledModel:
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
        gguf_metadata=gguf_metadata,
        cloud_backed=_is_cloud(raw),
    )


def _filtered_show_metadata(payload: Any) -> dict[str, Any] | None:
    """Keep only bounded architecture fields needed for a KV-cache estimate."""
    if not isinstance(payload, dict) or not isinstance(payload.get("model_info"), dict):
        return None
    info = payload["model_info"]
    architecture = info.get("general.architecture")
    if not isinstance(architecture, str) or not architecture or len(architecture) > 80:
        return None
    prefix = f"{architecture}."
    filtered: dict[str, Any] = {"general.architecture": architecture}
    for suffix in _SHOW_METADATA_SUFFIXES:
        value = info.get(prefix + suffix)
        if isinstance(value, int) and not isinstance(value, bool) and 0 < value <= 65536:
            filtered[prefix + suffix] = value
    return filtered


def _show_metadata(client: httpx.Client, endpoint: str, tag: str, digest: str | None, timeout: float,
                   *, cache: bool) -> dict[str, Any] | None:
    key = (endpoint.rstrip("/"), tag, digest)
    now = time.monotonic()
    if cache and key in _show_cache:
        expires, metadata = _show_cache[key]
        if expires > now:
            return metadata
        del _show_cache[key]
    metadata = None
    try:
        with client.stream("POST", "/api/show", json={"model": tag, "verbose": False},
                           timeout=min(max(timeout, 0.1), SHOW_TIMEOUT_SECONDS)) as response:
            response.raise_for_status()
            body = bytearray()
            for chunk in response.iter_bytes():
                if len(body) + len(chunk) > MAX_SHOW_RESPONSE_BYTES:
                    body.clear()
                    break
                body.extend(chunk)
            if body:
                metadata = _filtered_show_metadata(json.loads(body))
    except (httpx.HTTPError, ValueError, TypeError):
        # Metadata enriches estimates only; unavailable/malformed /api/show keeps fallback values.
        pass
    if cache:
        if len(_show_cache) >= SHOW_CACHE_MAX_ENTRIES:
            oldest = min(_show_cache, key=lambda item: _show_cache[item][0])
            del _show_cache[oldest]
        _show_cache[key] = (now + SHOW_CACHE_TTL_SECONDS, metadata)
    return metadata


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
    *,
    include_gguf: bool = False,
    max_model_weight_bytes: int | None = None,
    preferred_tags: tuple[str, ...] | list[str] = (),
) -> DiscoveryResult:
    """Read Ollama inventory and bounded loopback GGUF metadata; never starts, loads or changes models.

    GGUF discovery is best-effort: at most ``MAX_SHOW_REQUESTS`` installed models are queried.
    Explicitly preferred models are queried first, then running models, then smaller models by
    size and tag. Estimates for models outside that cap retain the conservative fallback.
    """
    loopback = is_loopback(endpoint)
    try:
        with httpx.Client(base_url=endpoint, timeout=timeout, transport=transport) as client:
            version_payload = client.get("/api/version").raise_for_status().json()
            tags = client.get("/api/tags").raise_for_status().json()
            ps = client.get("/api/ps").raise_for_status().json()
            raw_installed = _model_list(tags)
            raw_running = _model_list(ps)
            show_by_tag: dict[str, dict[str, Any]] = {}
            # Inventory/status views stay at 3 probes. Planner paths opt in; show is loopback-only and bounded.
            if loopback and include_gguf:
                candidates: list[tuple[int, int, str, dict[str, Any]]] = []
                running_keys = set()
                for m in raw_running:
                    running_keys.add(str(m.get("digest") or ""))
                    running_keys.add(str(m.get("name") or m.get("model") or ""))
                preferred_rank = {tag: index for index, tag in reversed(list(enumerate(preferred_tags)))}
                for raw in raw_installed:
                    tag_value = raw.get("name") or raw.get("model")
                    tag = tag_value.strip() if isinstance(tag_value, str) else ""
                    size = raw.get("size")
                    known_size = isinstance(size, int) and not isinstance(size, bool) and size > 0
                    is_running = tag in running_keys or str(raw.get("digest") or "") in running_keys
                    fits_weight_bound = (is_running or max_model_weight_bytes is None or
                                         (known_size and size <= max_model_weight_bytes))
                    if (not _is_cloud(raw) and tag and len(tag) <= MAX_SHOW_TAG_LENGTH
                            and known_size and fits_weight_bound):
                        is_preferred = tag in preferred_rank
                        # Explicit preference wins; running models are next; other candidates
                        # are deterministic and planner-friendly (smallest feasible first).
                        priority = 0 if is_preferred else 1 if is_running else 2
                        secondary = preferred_rank.get(tag, 0) if is_preferred else int(size)
                        candidates.append((priority, secondary, tag, raw))
                candidates.sort(key=lambda item: (item[0], item[1], item[2]))
                for _, _, tag, raw in candidates[:MAX_SHOW_REQUESTS]:
                    digest = raw.get("digest") if isinstance(raw.get("digest"), str) else None
                    metadata = _show_metadata(client, endpoint, tag, digest, timeout, cache=transport is None)
                    if metadata:
                        show_by_tag[tag] = metadata
        version = version_payload.get("version") if isinstance(version_payload, dict) else None
        installed = [_parse_installed(m, show_by_tag.get(str(m.get("name") or m.get("model") or "")))
                     for m in raw_installed]
        running = [_parse_running(m) for m in raw_running]
    except (httpx.ConnectError, httpx.TimeoutException):
        return DiscoveryResult(
            endpoint=endpoint,
            status="unreachable",
            loopback=loopback,
            error=(
                "Ollama is not reachable. Start it yourself (the AI service never starts it); "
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
