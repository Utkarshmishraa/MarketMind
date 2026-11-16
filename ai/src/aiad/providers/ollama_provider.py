"""Ollama chat execution (AI-014, minimal). Credential-free, bounded, non-streaming.

Never loads, pulls or unloads models explicitly; it only sends one chat request.
"""
from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator, Mapping
from typing import Any

import httpx
from pydantic import BaseModel

from aiad.core.types import FailureType
from aiad.providers.ollama_discovery import DEFAULT_ENDPOINT

# Options that change how Ollama loads a model. A request whose values differ from the loaded
# instance makes Ollama reload it, so sharing a resident model requires matching them exactly.
RUNTIME_OPTION_KEYS = frozenset({"num_gpu", "num_ctx", "num_batch", "num_thread"})
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)
NS = 1e9


class ProviderError(Exception):
    def __init__(self, failure_type: FailureType, message: str) -> None:
        super().__init__(message)
        self.failure_type = failure_type


class ChatResult(BaseModel):
    model: str
    content: str
    done_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_seconds: float | None = None
    load_seconds: float | None = None
    tokens_per_second: float | None = None


def strip_thinking(text: str) -> str:
    """Remove Qwen3-style <think> blocks; they are never stored as output."""
    return _THINK.sub("", text).strip()


def _classify_http(status: int, body: str) -> ProviderError:
    low = body.lower()
    if "memory" in low or "out of" in low:
        return ProviderError(FailureType.RESOURCE_FAILURE, "runtime reported insufficient memory")
    if status == 404:
        return ProviderError(FailureType.ENVIRONMENT_FAILURE, "model not installed")
    return ProviderError(FailureType.ENVIRONMENT_FAILURE, f"Ollama returned HTTP {status}")


def _seconds(value: Any) -> float | None:
    return value / NS if isinstance(value, int) else None


def env_num_thread() -> int | None:
    """AIAD_NUM_THREAD: CPU threads Ollama may use for the layers that do not fit on the GPU (user, 8 Oct: up to
    half the CPU, so MIA keeps headroom). Unset, invalid or < 1 -> None (Ollama's default: every physical core).
    It is a load option, so every AIAD request and the warm load send the same value (no reload between them)."""
    raw = os.environ.get("AIAD_NUM_THREAD", "").strip()
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value >= 1 else None


# T-2668 (owner 6 Nov 2026: "Ollama only on GPU"): every request and the warm load ask Ollama for all layers on the
# GPU. num_gpu is the number of layers Ollama offloads; a value above any model's layer count means all of them.
ALL_LAYERS_ON_GPU = 999


def env_num_gpu() -> int | None:
    """AIAD_NUM_GPU: layers Ollama puts on the GPU. Unset, empty, invalid or negative -> ALL_LAYERS_ON_GPU (the
    owner's rule); "auto" -> None (Ollama decides and may split the model into host RAM); an integer >= 0 -> that
    many layers (0 = CPU only). Read only here: chat requests and the warm load both go through `load_options`."""
    raw = os.environ.get("AIAD_NUM_GPU", "").strip()
    if raw.lower() == "auto":
        return None
    try:
        value = int(raw)
    except ValueError:
        return ALL_LAYERS_ON_GPU
    return value if value >= 0 else ALL_LAYERS_ON_GPU


def load_options(num_ctx: int | None) -> dict[str, Any]:
    """The Ollama load options of every AIAD request and of the warm load (context, GPU layers, CPU threads). They
    must be identical between the warm load and a chat, or Ollama reloads the model on the first chat."""
    options: dict[str, Any] = {}
    if num_ctx is not None:
        options["num_ctx"] = num_ctx
    if (layers := env_num_gpu()) is not None:
        options["num_gpu"] = layers
    if (threads := env_num_thread()) is not None:
        options["num_thread"] = threads
    return options


def _build_body(
    model: str,
    messages: list[dict[str, str]],
    *,
    max_tokens: int,
    num_ctx: int | None,
    json_mode: bool,
    runtime_options: Mapping[str, Any] | None,
    stream: bool,
    temperature: float = 0,
    think: bool = False,
    json_schema: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    # The load options first (context, all layers on the GPU, threads); explicit runtime_options win below.
    options: dict[str, Any] = {"temperature": temperature, "num_predict": max_tokens, **load_options(num_ctx)}
    keep_alive = None
    for key, value in (runtime_options or {}).items():
        # Only placement-related knobs may be passed through; anything else is refused so
        # configuration cannot smuggle arbitrary request fields (e.g. a different model or format).
        if key == "keep_alive":
            keep_alive = value
        elif key in RUNTIME_OPTION_KEYS:
            options[key] = value
        else:
            raise ValueError(f"unsupported runtime option: {key}")
    body: dict[str, Any] = {
        "model": model, "messages": messages, "stream": stream, "think": think, "options": options,
    }
    if json_schema is not None:
        # schema-locked output (Ollama structured outputs: `format` takes a JSON schema); the caller still validates
        body["format"] = dict(json_schema)
    elif json_mode:
        body["format"] = "json"
    if keep_alive is None:
        # Bounded, never -1 (owner, 21 Oct): the idle value, never beyond the told session end (aiad.core.warm, T-2206).
        from aiad.core.warm import session_keep_alive
        keep_alive = session_keep_alive()
    body["keep_alive"] = keep_alive
    return body


def chat(
    model: str,
    messages: list[dict[str, str]],
    *,
    endpoint: str = DEFAULT_ENDPOINT,
    num_ctx: int | None = None,
    max_tokens: int = 512,
    timeout: float = 180.0,
    json_mode: bool = False,
    runtime_options: Mapping[str, Any] | None = None,
    think: bool = False,
    transport: httpx.BaseTransport | None = None,
    json_schema: Mapping[str, Any] | None = None,
) -> ChatResult:
    body = _build_body(
        model, messages, max_tokens=max_tokens, num_ctx=num_ctx, json_mode=json_mode,
        runtime_options=runtime_options, stream=False, think=think, json_schema=json_schema,
    )
    try:
        with httpx.Client(base_url=endpoint, timeout=timeout, transport=transport) as client:
            resp = client.post("/api/chat", json=body)
    except httpx.ConnectError as exc:
        raise ProviderError(FailureType.ENVIRONMENT_FAILURE, "Ollama is not reachable") from exc
    except httpx.TimeoutException as exc:
        raise ProviderError(FailureType.RESOURCE_FAILURE, f"no response within {timeout:.0f}s") from exc
    if resp.status_code != 200:
        raise _classify_http(resp.status_code, resp.text[:500])
    try:
        data = resp.json()
        content = data["message"]["content"]
        if not isinstance(content, str):
            raise TypeError
    except (ValueError, KeyError, TypeError) as exc:
        raise ProviderError(FailureType.ENVIRONMENT_FAILURE, "malformed chat response") from exc
    eval_s = _seconds(data.get("eval_duration"))
    n_out = data.get("eval_count") if isinstance(data.get("eval_count"), int) else None
    return ChatResult(
        model=model,
        content=strip_thinking(content),
        done_reason=data.get("done_reason"),
        prompt_tokens=data.get("prompt_eval_count"),
        completion_tokens=n_out,
        total_seconds=_seconds(data.get("total_duration")),
        load_seconds=_seconds(data.get("load_duration")),
        tokens_per_second=(n_out / eval_s) if n_out and eval_s else None,
    )


def _final_result(model: str, content: str, data: dict[str, Any]) -> ChatResult:
    eval_s = _seconds(data.get("eval_duration"))
    n_out = data.get("eval_count") if isinstance(data.get("eval_count"), int) else None
    return ChatResult(
        model=model,
        content=content,
        done_reason=data.get("done_reason"),
        prompt_tokens=data.get("prompt_eval_count"),
        completion_tokens=n_out,
        total_seconds=_seconds(data.get("total_duration")),
        load_seconds=_seconds(data.get("load_duration")),
        tokens_per_second=(n_out / eval_s) if n_out and eval_s else None,
    )


def chat_stream(
    model: str,
    messages: list[dict[str, str]],
    *,
    endpoint: str = DEFAULT_ENDPOINT,
    num_ctx: int | None = None,
    max_tokens: int = 512,
    timeout: float = 120.0,
    runtime_options: Mapping[str, Any] | None = None,
    temperature: float = 0.3,
    transport: httpx.BaseTransport | None = None,
) -> Iterator[tuple[str, Any]]:
    """Stream a chat reply. Yields ("token", text) pieces, then ("done", ChatResult).

    Closing the generator closes the HTTP request, which stops generation in Ollama (this is how
    the UI's Stop works). `timeout` bounds the wait for each chunk, not the whole reply.
    """
    body = _build_body(
        model, messages, max_tokens=max_tokens, num_ctx=num_ctx, json_mode=False,
        runtime_options=runtime_options, stream=True, temperature=temperature,
    )
    parts: list[str] = []
    try:
        with httpx.Client(base_url=endpoint, timeout=timeout, transport=transport) as client,                 client.stream("POST", "/api/chat", json=body) as resp:
            if resp.status_code != 200:
                resp.read()
                raise _classify_http(resp.status_code, resp.text[:500])
            for line in resp.iter_lines():
                if not line.strip():
                    continue
                try:
                    data = json.loads(line)
                    piece = data.get("message", {}).get("content", "")
                    if not isinstance(piece, str):
                        raise TypeError
                except (ValueError, TypeError, AttributeError) as exc:
                    raise ProviderError(
                        FailureType.ENVIRONMENT_FAILURE, "malformed chat stream"
                    ) from exc
                if piece:
                    parts.append(piece)
                    yield "token", piece
                if data.get("done"):
                    yield "done", _final_result(model, strip_thinking("".join(parts)), data)
                    return
    except httpx.ConnectError as exc:
        raise ProviderError(FailureType.ENVIRONMENT_FAILURE, "Ollama is not reachable") from exc
    except httpx.TimeoutException as exc:
        raise ProviderError(
            FailureType.RESOURCE_FAILURE, f"no data for {timeout:.0f}s; the model may be overloaded"
        ) from exc
    raise ProviderError(FailureType.ENVIRONMENT_FAILURE, "chat stream ended without a result")
