"""Independent AI validation of Orchestrator signals by AIAD (MarketMind AI platform).

MIA's deterministic pipeline stays authoritative. For meaningful signals (WATCH/ARMED/ALERT, never every
tick) this module asks AIAD's capability API (`market/explain_decision`) to analyse the decision's own
evidence. It runs on one background worker with a small bounded queue, so AIAD being down, slow, or
returning garbage can never block, delay or change a decision. Every attempt — including failures —
is stored in `ai_validations`, keyed by decision_id, for post-market review.

Configuration (environment, /etc/mia/ideas.env):
  AIAD_CLIENT_TOKEN   bearer token from `ai-router client add mia` (absent = feature off)
  AIAD_URL            default http://127.0.0.1:8766
"""
from __future__ import annotations

import json
import logging
import os
import queue
import threading
import time
from concurrent.futures import Future
from datetime import datetime, timezone
from typing import Any

import httpx

from ideas import memory_policy

log = logging.getLogger(__name__)

# Saved-decision labels eligible for AIAD validation; live ideas use the separate ACTIVATED path.
ACTIONABLE = frozenset({"WATCH_CE", "WATCH_PE", "ARMED_CE", "ARMED_PE", "ALERT_CE", "ALERT_PE"})
COOLDOWN_SECONDS = 900          # same instrument+decision+forecast is validated once per 15 minutes
MAX_PENDING = 8                 # queued (not started) validations; T-1160: a newer one drops the OLDEST, recorded RESOURCE_EXHAUSTED
DEADLINE_SECONDS = 600          # give up waiting for AIAD after 10 minutes
ASSESSMENT_RULE = "mia-aiad-v1: contradictions>0 -> CONTRADICTED; data not LIVE_FRESH or missing info -> INCONCLUSIVE; else SUPPORTED"
# Ideas come from one source by design (Kite candles), which AIAD honestly rates DEGRADED; that alone must not
# make every idea INCONCLUSIVE, while stale data or missing information still does.
IDEA_ASSESSMENT_RULE = ("mia-aiad-idea-v1: contradictions>0 -> CONTRADICTED; data LIVE_FRESH or single-source DEGRADED "
                        "with no missing info -> SUPPORTED; else INCONCLUSIVE")
IDEA_EVENTS = frozenset({"ACTIVATED"})
# T-193: AIAD states its own label (T-128, `result["assessment"]`); MIA uses it when it is well-formed and keeps
# the rules above as the fallback for older AIAD versions or a malformed field.
AIAD_LABELS = frozenset({"SUPPORTED", "CONTRADICTED", "INCONCLUSIVE", "UNAVAILABLE", "ERROR"})
CONTEXT_FIELDS = ("decision_id", "instrument", "decision", "mode", "data_confidence", "data_conflict", "conflicts",
                  "independent_live_sources", "created_at", "provider_results", "observations", "reasons",
                  "setup", "risk", "regime", "direction")

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_validations (
    decision_id TEXT PRIMARY KEY,
    requested_at TEXT NOT NULL,
    completed_at TEXT,
    instrument TEXT NOT NULL,
    decision TEXT NOT NULL,
    status TEXT NOT NULL,
    error_code TEXT,
    model_used TEXT,
    latency_ms INTEGER,
    request_json TEXT NOT NULL,
    result_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_ai_validations_requested ON ai_validations(requested_at DESC);
"""


class _DaemonWorker:
    """One daemon worker thread (T-223). A ThreadPoolExecutor thread is joined at interpreter exit, so an
    in-flight AIAD call (up to the 10 min deadline) held every Orchestrator stop until systemd's SIGKILL.
    Validation is advisory: on shutdown queued work is dropped and an in-flight call stops polling (or is
    abandoned with the process); those `ai_validations` rows stay PENDING."""

    def __init__(self, capacity: int | None = None) -> None:
        # T-1160: a bounded queue of work not yet started. A submit never blocks: past ``capacity`` the OLDEST queued
        # item is dropped (its future cancelled, its ``on_drop`` called, ``dropped`` counted).
        self._queue: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self.capacity = capacity
        self.dropped = 0
        self._thread: threading.Thread | None = None
        self._start_lock = threading.Lock()

    def submit(self, fn, *args, on_drop=None) -> Future:
        _stop.clear()  # new work means the process is running (tests start and stop many apps)
        future: Future = Future()
        evicted = []
        with self._lock:
            self._queue.put_nowait((future, fn, args, on_drop))
            while self.capacity is not None and self._queue.qsize() > self.capacity:
                try:
                    evicted.append(self._queue.get_nowait())
                except queue.Empty:
                    break
            self.dropped += len(evicted)
        with self._start_lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._work, name="aiad-validation", daemon=True)
                self._thread.start()
        for old, _fn, _args, callback in evicted:
            old.cancel()
            if callback is not None:
                try:
                    callback()
                except Exception:  # noqa: BLE001 - the drop is advisory bookkeeping; the submit must not fail
                    log.exception("aiad validation drop bookkeeping failed")
        return future

    def queued(self) -> int:
        return self._queue.qsize()

    def drain(self) -> int:
        dropped = 0
        while True:
            try:
                future, *_ = self._queue.get_nowait()
            except queue.Empty:
                return dropped
            if future.cancel():
                dropped += 1

    def _work(self) -> None:
        while True:
            future, fn, args, _on_drop = self._queue.get()
            if not future.set_running_or_notify_cancel():
                continue
            try:
                future.set_result(fn(*args))
            except BaseException as exc:  # noqa: BLE001 - delivered to the future like ThreadPoolExecutor
                future.set_exception(exc)


_stop = threading.Event()
_executor = _DaemonWorker(MAX_PENDING)
_lock = threading.Lock()
_pending = 0
_recent: dict[tuple, float] = memory_policy.BoundedDict(memory_policy.SEEN_KEYS_MAX)   # T-3062
_schema_ready: set[str] = set()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def settings() -> dict[str, Any]:
    from ideas.aiad_text import _token
    token = _token()   # T-795: env or the mounted machine-only token file
    return {
        "enabled": bool(token),   # T-2122: the token is the one switch (AIAD_VALIDATION is deleted)
        "url": os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/"),
        "token": token,
    }


def _ensure_schema(repository) -> None:
    key = str(repository.database_path)
    if key in _schema_ready:
        return
    with repository.connect() as connection:
        connection.executescript(SCHEMA)
    _schema_ready.add(key)


ensure_schema = _ensure_schema   # T-948: api.py's startup creates ai_validations, so GET /ai-validations finds it made


def _write(repository, row: dict[str, Any]) -> None:
    _ensure_schema(repository)
    cols = ", ".join(row)
    with repository.connect() as connection:
        if "requested_at" not in row:  # completion of an existing PENDING row
            sets = ", ".join(f"{c}=?" for c in row if c != "decision_id")
            values = [v for c, v in row.items() if c != "decision_id"]
            connection.execute(f"UPDATE ai_validations SET {sets} WHERE decision_id=?", (*values, row["decision_id"]))
            return
        connection.execute(
            f"INSERT INTO ai_validations ({cols}) VALUES ({', '.join('?' * len(row))}) "
            f"ON CONFLICT(decision_id) DO UPDATE SET " + ", ".join(f"{c}=excluded.{c}" for c in row if c != "decision_id"),
            tuple(row.values()),
        )


IDEA_FRESHNESS_SLACK_SECONDS = 120   # review 8 Oct S7: bar length + 120 s for an idea event


def build_request(decision: dict[str, Any]) -> dict[str, Any]:
    """Small, relevant evidence only: the decision's own fields, never raw market history.

    T-500 (review 8 Oct S7): an idea event's observation time is its BAR time, so AIAD's default 120 s freshness made
    every idea validation STALE by construction ("decision is 145 seconds old"). A live idea carries its bar length and
    the request allows bar length + IDEA_FRESHNESS_SLACK_SECONDS; a judgement made later than that is still STALE."""
    context = {k: decision[k] for k in CONTEXT_FIELDS if decision.get(k) is not None}
    constraints: dict[str, Any] = {"priority": "high", "deadline_seconds": DEADLINE_SECONDS}
    bar = decision.get("bar_seconds")
    if decision.get("mode") == "LIVE_IDEA" and isinstance(bar, (int, float)) and not isinstance(bar, bool) and bar > 0:
        constraints["freshness_seconds"] = float(bar) + IDEA_FRESHNESS_SLACK_SECONDS
    return {"request_id": decision["decision_id"][:80], "domain": "market", "task": "explain_decision",
            "context": context, "constraints": constraints}


def _explicit_assessment(result: dict[str, Any]) -> tuple[str, str | None, str] | None:
    """AIAD's explicit (label, code, rule) when present and well-formed; otherwise None."""
    explicit = result.get("assessment")
    if not isinstance(explicit, dict):
        return None
    label, code, rule = explicit.get("label"), explicit.get("code"), explicit.get("rule")
    if label not in AIAD_LABELS or not isinstance(rule, str) or not rule.strip():
        return None
    if code is not None and not isinstance(code, str):
        return None
    return label, code or None, rule.strip()[:300]


def assess_with_rule(result: dict[str, Any], idea: bool = False) -> tuple[str, str | None, str]:
    """(status, error_code, assessment_rule): AIAD's explicit assessment first (T-193), MIA's rule as fallback."""
    explicit = _explicit_assessment(result)
    if explicit is not None:
        return explicit
    status, code = _fallback_assess(result, idea)
    return status, code, IDEA_ASSESSMENT_RULE if idea else ASSESSMENT_RULE


def assess(result: dict[str, Any], idea: bool = False) -> tuple[str, str | None]:
    """Map AIAD's advisory result to (status, error_code). Deterministic and recorded; no invented confidence."""
    status, code, _rule = assess_with_rule(result, idea)
    return status, code


def _fallback_assess(result: dict[str, Any], idea: bool = False) -> tuple[str, str | None]:
    """MIA's own rule (mia-aiad-v1 / mia-aiad-idea-v1), used when AIAD sends no explicit assessment."""
    status = result.get("status")
    if status == "rejected":
        return "ERROR", "CONTEXT_ERROR"
    if status != "ok" or not result.get("result"):
        failures = [p.get("failure_type") for p in result.get("model_path") or [] if p.get("failure_type")]
        if not result.get("model_path"):
            return "UNAVAILABLE", "MODEL_UNAVAILABLE"
        return "UNAVAILABLE", ("TIMEOUT" if any("timeout" in str(f).lower() for f in failures) else "INVALID_RESPONSE")
    out = result["result"]
    if out.get("contradictions"):
        return "CONTRADICTED", None
    quality = result.get("data_quality") or {}
    acceptable = quality.get("level") == "LIVE_FRESH" or (
        idea and quality.get("level") == "DEGRADED"
        and all("independent live sources" in r for r in quality.get("reasons") or []))
    if not acceptable or out.get("missing_information"):
        return "INCONCLUSIVE", None
    return "SUPPORTED", None


def _call(cfg: dict[str, Any], payload: dict[str, Any], client: httpx.Client | None = None) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {cfg['token']}"}
    own = client is None
    client = client or httpx.Client(base_url=cfg["url"], timeout=130.0)
    try:
        response = client.post("/v1/intelligence/analyze", params={"wait": 120}, json=payload, headers=headers)
        if response.status_code == 202:
            job_id = response.json()["job_id"]
            deadline = time.monotonic() + DEADLINE_SECONDS
            while time.monotonic() < deadline:
                if _stop.wait(5):
                    raise TimeoutError("ideas service shutting down")
                response = client.get(f"/v1/intelligence/jobs/{job_id}", headers=headers)
                response.raise_for_status()
                if response.json().get("status") not in {"queued", "running"}:
                    break
            else:
                client.delete(f"/v1/intelligence/jobs/{job_id}", headers=headers)
                raise TimeoutError("AI job exceeded deadline")
        response.raise_for_status()
        body = response.json()
        if "result" not in body:
            raise RuntimeError(f"AI job ended without a result: {body.get('error') or body.get('status')}")
        return body["result"]
    finally:
        if own:
            client.close()


def _run(repository, decision: dict[str, Any], payload: dict[str, Any], cfg: dict[str, Any],
         client: httpx.Client | None = None, idea: bool = False, queued_at: float | None = None) -> None:
    global _pending
    started = time.monotonic()
    # T-500: time spent waiting for the single worker (submit -> start), next to latency_ms (start -> answer)
    queue_wait_ms = int((started - queued_at) * 1000) if queued_at is not None else None
    row: dict[str, Any] = {"decision_id": decision["decision_id"]}
    try:
        from ideas import aiad_text
        if aiad_text.runtime_off():   # T-3040: recorded like an unreachable AI; no request while the model is off
            row.update(status="UNAVAILABLE", error_code="AIAD_UNAVAILABLE")
        else:
            result = _call(cfg, payload, client)
            aiad_text.note_runtime(result)
            status, code, rule = assess_with_rule(result, idea=idea)
            models = [p.get("model_id") for p in result.get("model_path") or [] if p.get("model_id")]
            row.update(status=status, error_code=code, model_used=models[-1] if models else None,
                       result_json=json.dumps({**result, "assessment_rule": rule, "queue_wait_ms": queue_wait_ms},
                                              default=str))
    except httpx.TimeoutException:
        row.update(status="ERROR", error_code="TIMEOUT")
    except TimeoutError:
        row.update(status="ERROR", error_code="TIMEOUT")
    except httpx.ConnectError:
        row.update(status="UNAVAILABLE", error_code="AIAD_UNAVAILABLE")
    except httpx.HTTPStatusError as exc:
        code = {401: "AUTH_FAILED", 403: "AUTH_FAILED", 429: "RESOURCE_EXHAUSTED"}.get(exc.response.status_code, "AIAD_ERROR")
        row.update(status="ERROR", error_code=code, result_json=json.dumps({"http_status": exc.response.status_code}))
    except Exception as exc:  # never propagate: AI is advisory
        row.update(status="ERROR", error_code="AIAD_ERROR", result_json=json.dumps({"error": type(exc).__name__}))
    finally:
        with _lock:
            _pending -= 1
    row.update(completed_at=_now(), latency_ms=int((time.monotonic() - started) * 1000))
    if "result_json" not in row:   # failures keep the measured wait too
        row["result_json"] = json.dumps({"queue_wait_ms": queue_wait_ms})
    try:
        _write(repository, row)
        log.info("aiad validation %s %s -> %s %s (%d ms, queued %s ms)", decision["decision_id"], decision.get("decision"),
                 row["status"], row.get("error_code") or "", row["latency_ms"],
                 "?" if queue_wait_ms is None else queue_wait_ms)
    except Exception:
        log.exception("could not store aiad validation for %s", decision["decision_id"])


def _dropped(repository, decision_id: str) -> None:
    """T-1160: a queued validation pushed out by a newer one (queue full): recorded, never silently lost."""
    global _pending
    with _lock:
        _pending = max(0, _pending - 1)
    _write(repository, {"decision_id": decision_id, "status": "ERROR", "error_code": "RESOURCE_EXHAUSTED",
                        "completed_at": _now(), "result_json": json.dumps({"dropped": "oldest queued, queue full"})})


def submit(repository, decision: dict[str, Any], *, idea: bool = False) -> str | None:
    """Queue validation for a saved decision (or a live idea event). Returns the initial status, or None if
    skipped. Never raises."""
    global _pending
    try:
        cfg = settings()
        if not cfg["enabled"] or (not idea and decision.get("decision") not in ACTIONABLE):
            return None
        key = (decision.get("instrument"), decision.get("decision"), decision.get("forecast_id"))
        now = time.monotonic()
        with _lock:
            if now - _recent.get(key, -1e9) < COOLDOWN_SECONDS:
                return None
            _recent[key] = now
            _pending += 1
        payload = build_request(decision)
        base = {"decision_id": decision["decision_id"], "requested_at": _now(),
                "instrument": decision.get("instrument") or "", "decision": decision["decision"],
                "request_json": json.dumps(payload, default=str)}
        try:
            _write(repository, {**base, "status": "PENDING"})
            _executor.submit(_run, repository, decision, payload, cfg, None, idea, time.monotonic(),
                             on_drop=lambda: _dropped(repository, decision["decision_id"]))
        except Exception:
            with _lock:
                _pending -= 1
            raise
        return "PENDING"
    except Exception:
        log.exception("aiad validation submit failed for %s", decision.get("decision_id"))
        return None


def idea_context(idea: dict[str, Any], event: Any) -> dict[str, Any]:
    """A live idea event as decision-shaped evidence for AIAD (same capability, no new contract)."""
    contract = idea.get("contract") or {}
    option_type = str(contract.get("option_type") or "").upper()
    at = event.at.isoformat() if hasattr(event.at, "isoformat") else str(event.at)
    label = f"IDEA_{idea.get('kind')}_{option_type or idea.get('side')}"
    from ideas.ideas.service import bar_minutes   # lazy: the idea engine imports this module's caller
    return {
        "decision_id": f"idea:{idea['idea_id']}:{event.event_id}", "instrument": idea.get("symbol"), "decision": label,
        "mode": "LIVE_IDEA", "created_at": at, "forecast_id": idea["idea_id"],
        "bar_seconds": 60 * bar_minutes(idea.get("family"), idea.get("kind")),   # T-500: the freshness basis
        "observations": [{"source": "ZERODHA", "instrument": contract.get("tradingsymbol") or idea.get("symbol"),
                          "observed_at": at, "price": event.price, "mode": "LIVE", "status": "VALID"}],
        "independent_live_sources": ["ZERODHA"],
        "reasons": [str(r) for r in (idea.get("reasons") or [])][:8],
        "setup": {k: idea.get(k) for k in ("kind", "side", "family", "horizon", "entry", "stop", "targets", "score")
                  if idea.get(k) is not None} | {"contract": {k: contract.get(k) for k in
                                                              ("tradingsymbol", "option_type", "strike", "expiry") if contract.get(k)}},
        "direction": {"bias": option_type or idea.get("side")},
    }


def submit_idea(store, idea: dict[str, Any], event: Any) -> str | None:
    """Advisory AIAD analysis of a live idea when its entry triggers (ACTIVATED). Never raises."""
    try:
        if getattr(event, "type", None) not in IDEA_EVENTS:
            return None
        return submit(store, idea_context(idea, event), idea=True)
    except Exception:
        log.exception("aiad idea validation skipped")
        return None


def list_validations(repository, limit: int = 50, decision_id: str | None = None) -> list[dict[str, Any]]:
    _ensure_schema(repository)
    with repository.connect() as connection:
        if decision_id:
            rows = connection.execute("SELECT * FROM ai_validations WHERE decision_id=?", (decision_id,)).fetchall()
        else:
            rows = connection.execute("SELECT * FROM ai_validations ORDER BY requested_at DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        for field in ("request_json", "result_json"):
            raw = item.pop(field, None)
            item[field[:-5]] = json.loads(raw) if raw else None
        out.append(item)
    return out


def summary(repository) -> dict[str, Any]:
    cfg = settings()
    _ensure_schema(repository)
    with repository.connect() as connection:
        counts = {r[0]: r[1] for r in connection.execute("SELECT status, COUNT(*) FROM ai_validations GROUP BY status")}
    return {"enabled": cfg["enabled"], "aiad_url": cfg["url"], "pending": _pending, "counts": counts,
            "queued": _executor.queued(), "dropped_oldest": _executor.dropped,
            "assessment_rule": ASSESSMENT_RULE}


def shutdown() -> None:
    """Stop polling AIAD and drop queued validations so the Orchestrator can exit promptly (T-223)."""
    global _pending
    _stop.set()
    dropped = _executor.drain()
    with _lock:
        _pending = max(0, _pending - dropped)
