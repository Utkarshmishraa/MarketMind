"""Event stream for patch proposals: a worker thread plus heartbeats, progress and cancellation.

The proposal is propose-only: the repository is read through the index and never written.
Closing the stream sets the cancel flag; the worker stops at the next attempt boundary, and the
caller keeps the inference lock until the worker has actually finished (so two heavy inferences
never overlap after a Stop).
"""
from __future__ import annotations

import queue
import sqlite3
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from aiad.api.proposals import ProposalStore
from aiad.context.repository import IndexFailure, RepositoryIndex
from aiad.core.agent import (
    DEFAULT_FAST_ATTEMPTS,
    DEFAULT_THINK_ATTEMPTS,
    ProposeResult,
    propose_patch,
)
from aiad.security.redact import redact

_END = object()


def result_payload(result: ProposeResult) -> dict[str, Any]:
    route = result.route
    return {
        "passed": result.passed,
        "diff": redact(result.diff),
        "explanation": redact(result.explanation),
        "files": result.files,
        "route": {
            "action": route.action, "model_id": route.model_id, "reason": redact(route.reason),
            "trust": route.trust.value if route.trust else None,
        },
        "attempts": [
            {"outcome": a.outcome, "failure_type": a.failure_type.value if a.failure_type else None}
            for a in result.attempts
        ],
        "errors": [redact(e)[:600] for e in result.errors[:5]],
        "notes": [redact(n) for n in result.notes],
        "escalation_note": redact(result.escalation_note) if result.escalation_note else None,
    }


def propose_events(
    index_dir: Path,
    project_id: str,
    task: str,
    conn_factory: Callable[[], sqlite3.Connection],
    cancel: threading.Event,
    *,
    store: ProposalStore | None = None,
    heartbeat: float = 2.0,
    **propose_kw: Any,
) -> Iterator[dict[str, Any]]:
    events: queue.Queue[Any] = queue.Queue()

    def worker() -> None:
        index: RepositoryIndex | None = None
        try:
            index = RepositoryIndex(index_dir)
            index.project(project_id)  # raises IndexFailure for an unknown project
            events.put({"type": "stage", "stage": "indexing"})
            index.index(project_id)
            if cancel.is_set():
                events.put({"type": "error", "code": "CANCELLED", "message": "cancelled"})
                return
            events.put({"type": "stage", "stage": "proposing"})
            conn = conn_factory()
            try:
                result = propose_patch(
                    task, index, project_id, conn, cancelled=cancel.is_set,
                    max_attempts=DEFAULT_FAST_ATTEMPTS, think_attempts=DEFAULT_THINK_ATTEMPTS,
                    on_attempt=lambda n, r: events.put(
                        {"type": "attempt", "n": n, "outcome": r.outcome}
                    ),
                    on_stage=lambda stage: events.put({"type": "stage", "stage": stage}),
                    **propose_kw,
                )
            finally:
                conn.close()
            payload = result_payload(result)
            if result.passed and store is not None and result.new_sources:
                payload["proposal_id"] = store.put(project_id, result.new_sources, result.source_hashes)
            events.put({"type": "result", **payload})
        except IndexFailure as exc:
            events.put({"type": "error", "code": "INDEX_ERROR", "message": str(exc)})
        except Exception:  # noqa: BLE001 - never leak raw exception text to the client
            events.put({"type": "error", "code": "INTERNAL", "message": "patch proposal failed"})
        finally:
            if index is not None:
                index.close()
            events.put(_END)

    thread = threading.Thread(target=worker, daemon=True, name="aiad-propose")
    thread.start()
    try:
        while True:
            try:
                item = events.get(timeout=heartbeat)
            except queue.Empty:
                yield {"type": "working"}
                continue
            if item is _END:
                return
            yield item
    finally:
        cancel.set()
        # Wait for the worker without a timeout. The caller releases the inference lock only after
        # this generator closes, so a worker still running here keeps its resource ownership and
        # a second inference cannot overlap it. The wait is bounded by the model request timeouts.
        thread.join()
