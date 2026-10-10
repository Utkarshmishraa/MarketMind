"""Chat with a local model through the router (UI MVP).

Local only: the router picks the model and resource plan; nothing here can reach a cloud provider.
Prompts and replies are not stored; only usage numbers are recorded as an unvalidated observation,
so chat never counts as capability evidence. Closing the generator (the UI's Stop) closes the
upstream request, which stops generation in Ollama.
"""
from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterator
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from aiad.core.local_run import hardware_profile
from aiad.core.router import PrivacyMode, RouteDecision, TaskProfile, route
from aiad.core.types import FailureType
from aiad.hardware.detector import HardwareSnapshot, snapshot
from aiad.hardware.planner import Reserves, max_model_weight_for_gguf_probe, plan
from aiad.models.registry import ModelDefinition, build_registry
from aiad.providers.ollama_discovery import DEFAULT_ENDPOINT, discover
from aiad.providers.ollama_provider import ProviderError, chat_stream
from aiad.storage.observations import Observation, record

CATEGORY = "chat"
SYSTEM_PROMPT = (
    "You are a helpful assistant running locally on the user's own machine. Be concise and honest; "
    "say when you are unsure. Do not claim to have run code or accessed files you were not given."
)
MAX_MESSAGES = 40
MAX_CONTENT_CHARS = 8000
# The resident model's window is small (often 4096 tokens), so history is trimmed by size.
HISTORY_BUDGET_CHARS = 7000
SETTLE_RETRIES = 3
SETTLE_SECONDS = 2.0


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_CONTENT_CHARS)


def trim_history(messages: list[ChatMessage]) -> list[ChatMessage]:
    """Keep the most recent messages that fit the budget; always keep the last user message."""
    if not messages or messages[-1].role != "user":
        raise ValueError("the last message must be from the user")
    kept: list[ChatMessage] = []
    used = 0
    for m in reversed(messages[-MAX_MESSAGES:]):
        if kept and used + len(m.content) > HISTORY_BUDGET_CHARS:
            break
        kept.append(m)
        used += len(m.content)
    kept.reverse()
    while len(kept) > 1 and kept[0].role != "user":  # the first kept turn should be a user turn
        kept.pop(0)
    return kept


def _event(kind: str, **fields: Any) -> dict[str, Any]:
    return {"type": kind, **fields}


def decide_model(
    model: str | None,
    profile: TaskProfile,
    registry: list[ModelDefinition],
    snap: HardwareSnapshot,
    conn: sqlite3.Connection,
) -> RouteDecision:
    """Router choice by default; an explicit model is honored only if it is safe and local."""
    if model is None:
        return route(profile, registry, snap, conn)
    chosen = next((m for m in registry if m.id == model and m.installed), None)
    if chosen is None:
        return RouteDecision(action="blocked", reason=f"model {model!r} is not installed")
    if not chosen.local_verified:
        return RouteDecision(action="blocked", reason=f"{model} is not a verified local model")
    if "text" not in chosen.declared_capabilities:
        return RouteDecision(action="blocked", reason=f"{model} is not a chat model")
    rp = plan(snap, chosen)
    if rp.outcome == "reject":
        return RouteDecision(action="blocked", plan=rp, reason=f"{model}: " + "; ".join(rp.reasons))
    return RouteDecision(
        action="run_local", provider="ollama", model_id=model, plan=rp,
        reason=f"{model}: chosen by you; plan {rp.strategy}",
    )


def stream_chat(
    messages: list[ChatMessage],
    conn: sqlite3.Connection,
    *,
    model: str | None = None,
    max_tokens: int = 700,
    privacy: PrivacyMode = PrivacyMode.LOCAL_ONLY,
    endpoint: str = DEFAULT_ENDPOINT,
    transport: httpx.BaseTransport | None = None,
    snap: HardwareSnapshot | None = None,
) -> Iterator[dict[str, Any]]:
    history = trim_history(messages)
    live = snap is None
    current = snapshot() if live else snap
    # Honor the planner's early CPU/RAM gates before asking Ollama for model metadata.
    for attempt in range(SETTLE_RETRIES + 1):
        cpu = current.cpu.utilization_percent
        limit = Reserves.for_snapshot(current).max_cpu_percent
        if cpu is None or cpu <= limit:
            break
        if not live or attempt == SETTLE_RETRIES:
            yield _event("error", code="NO_LOCAL_PLAN", message=f"CPU load {cpu:.0f}% exceeds limit {limit:.0f}%")
            return
        yield _event("status", message="Waiting for the CPU to settle after the previous request…")
        time.sleep(SETTLE_SECONDS)
        current = snapshot()
    if current.ram.available is None:
        yield _event("error", code="NO_LOCAL_PLAN", message="RAM availability unknown; refusing to guess")
        return

    disc = discover(
        endpoint, transport=transport, include_gguf=True,
        max_model_weight_bytes=max_model_weight_for_gguf_probe(current),
        preferred_tags=(model,) if model else (),
    )
    if disc.status != "ok":
        yield _event("error", code=FailureType.ENVIRONMENT_FAILURE.value, message=disc.error)
        return
    profile = TaskProfile(category=CATEGORY, validation_available=False, privacy_mode=privacy)
    registry = build_registry(disc)
    snap = current
    decision = decide_model(model, profile, registry, current, conn)
    if decision.action != "run_local" or decision.model_id is None or decision.plan is None:
        yield _event("error", code="NO_LOCAL_PLAN", message=decision.reason)
        return
    yield _event(
        "route", model=decision.model_id, strategy=decision.plan.strategy,
        reason=decision.reason, dropped=len(messages) - len(history),
    )
    wire = [{"role": "system", "content": SYSTEM_PROMPT}] + [m.model_dump() for m in history]
    chosen = next((m for m in build_registry(disc) if m.id == decision.model_id), None)
    base = {
        "model_id": decision.model_id, "model_digest": chosen.digest if chosen else None,
        "runtime_version": disc.version, "hardware_profile": hardware_profile(snap),
        "task_category": CATEGORY, "strategy": decision.plan.strategy,
        "num_ctx": decision.plan.num_ctx or (chosen.resident_context if chosen else None),
    }
    stream = chat_stream(
        decision.model_id, wire, endpoint=endpoint, num_ctx=decision.plan.num_ctx,
        max_tokens=max_tokens, transport=transport,
    )
    try:
        for kind, payload in stream:
            if kind == "token":
                yield _event("token", text=payload)
                continue
            result = payload
            record(conn, Observation(
                **base, outcome="completed", latency_seconds=result.total_seconds,
                tokens_per_second=result.tokens_per_second, prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
            ))
            truncated = result.done_reason == "length"
            yield _event(
                "done", model=decision.model_id, truncated=truncated,
                prompt_tokens=result.prompt_tokens, completion_tokens=result.completion_tokens,
                tokens_per_second=round(result.tokens_per_second, 1) if result.tokens_per_second else None,
                seconds=round(result.total_seconds, 1) if result.total_seconds else None,
            )
    except ProviderError as exc:
        record(conn, Observation(**base, outcome="error", failure_type=exc.failure_type))
        yield _event("error", code=exc.failure_type.value, message=str(exc))
    finally:
        stream.close()  # a client Stop lands here: closing the request stops generation
