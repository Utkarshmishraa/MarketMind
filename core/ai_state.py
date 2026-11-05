"""The one answer to "is the AI off, or did it fail?" for every MIA service that calls AIAD (T-1195).

T-1172 put the AI service behind the on-demand 'ai' profile, so on most days it is simply not running. Callers in the
server and the Orchestrator still reported that as an error ("AIAD unreachable: ConnectError"). Here: a call that made
no connection (the ai container is stopped, or its name does not resolve) on an on-demand host is the plain off state,
``AI_OFF_TEXT``; on a host that runs the AI always it stays a failure. A connected but slow AIAD is never "off".
Pure (no I/O); the host mode comes from deploy/docker/AiMode.ps1 via MARKETMIND_AI_MODE.
"""
from __future__ import annotations

import os

import httpx

AI_OFF_TEXT = "AI is off: start it on System"


def ai_mode() -> str:
    """This host's AI mode (deploy/docker/AiMode.ps1 -> MARKETMIND_AI_MODE in compose); unset = on-demand."""
    mode = os.getenv("MARKETMIND_AI_MODE", "").strip().lower()
    return mode if mode in ("always", "on-demand") else "on-demand"


def is_off(exc: BaseException) -> bool:
    """True when the failed AIAD call never connected on an on-demand host: the AI is off, not broken."""
    return ai_mode() != "always" and isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))


RUNTIME_DOWN = "NO_RUNTIME"   # AIAD's name for "the model runtime (Ollama) did not answer" (ai ollama_discovery)


def runtime_down(result: dict) -> bool:
    """T-2883 (live 5 Nov 2026: Ollama was stopped and every Desk AI note showed AIAD's raw "no installed local model
    ... LOCAL_ONLY forbids cloud escalation"): an AIAD answer that could not run because the model runtime was down
    (``data_quality.runtime``) is the AI being off, on any host: the reader is told to start it, not shown the error."""
    dq = result.get("data_quality") if isinstance(result, dict) else None
    return isinstance(dq, dict) and dq.get("runtime") == RUNTIME_DOWN


def unreachable_reason(exc: BaseException) -> str:
    """The reason a reader is shown for a failed AIAD call."""
    return AI_OFF_TEXT if is_off(exc) else f"AI service unreachable: {type(exc).__name__}"
