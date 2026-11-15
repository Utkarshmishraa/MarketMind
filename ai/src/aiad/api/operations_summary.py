"""T-1215: one read-only operations summary for a host's AI admin board (MIA reads it with its client token).

Everything comes from stores AIAD already keeps: the service-request log (intelligence_requests), the in-memory
job queue, the hardware snapshot and admission planner, the knowledge store and its intake runs and the
validation records (capability_observations). Nothing here loads, unloads or runs a
model, and no path, prompt, answer or token is returned.
"""
from __future__ import annotations

import json
import math
import sqlite3
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from aiad.intelligence import pullback_prompts, pullback_store
from aiad.providers.ollama_discovery import RUNTIME_DOWN   # T-2883: the one name of "Ollama did not answer"

SCHEMA ="aiad.operations_summary.v1"
IST = timezone(timedelta(hours=5, minutes=30))
WINDOW_DAYS = 7                      # requests by day / task / client and the validation rate
LATENCY_WINDOW_HOURS = 24            # p50 / p95 of model requests
ERROR_STATUSES = frozenset({"error", "unavailable", "rejected"})
MODEL_CAPABILITY_PREFIXES = ("market/", "text/")   # requests that ran (or tried) a model; knowledge/* do not


def _percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(len(ordered) * p) - 1)], 3)


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


RUNTIME_MAX_AGE_SECONDS = 15.0     # T-1296: the GPU / Ollama / knowledge facts are re-read in the background
FIRST_READ_WAIT_SECONDS = 2.0      # the very first summary waits this long for the first read, never longer


class CachedView:
    """T-1296 (live 22 Oct: News said 'AI is off' while the model answered): the summary blocked on the GPU probe,
    Ollama and the knowledge store while the model was busy, so MIA's 8 s status read timed out. Now the summary
    answers at once from the last facts read; a read older than max_age starts ONE background refresh. The value
    carries `checked_at` and `age_seconds`, so a caller can say how old the facts are. Only the very first call waits,
    at most first_wait seconds; without any facts yet the state is CHECKING."""

    def __init__(self, compute: Callable[[], dict[str, Any]], *, max_age: float = RUNTIME_MAX_AGE_SECONDS,
                 first_wait: float = FIRST_READ_WAIT_SECONDS, clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._compute, self.max_age, self.first_wait = compute, max_age, first_wait
        self._clock, self._wall = clock, wall
        self._lock = threading.Lock()
        self._value: dict[str, Any] | None = None
        self._mark = 0.0
        self._at: datetime | None = None
        self._running: threading.Event | None = None

    def _refresh(self, done: threading.Event) -> None:
        try:
            value = self._compute()
        except Exception as exc:  # noqa: BLE001 - a failed read is a state; the last good facts stay served
            value = {"state": "UNKNOWN", "reason": type(exc).__name__}
        with self._lock:
            self._value, self._mark, self._at, self._running = value, self._clock(), self._wall(), None
        done.set()

    def get(self) -> dict[str, Any]:
        with self._lock:
            due = self._value is None or self._clock() - self._mark >= self.max_age
            running = self._running
            if due and running is None:
                running = self._running = threading.Event()
                threading.Thread(target=self._refresh, args=(running,), name="aiad-summary-refresh", daemon=True).start()
            first = self._value is None
        if first and running is not None:
            running.wait(self.first_wait)
        with self._lock:
            if self._value is None:
                return {"state": "CHECKING", "reason": "the first status read is still running",
                        "checked_at": None, "age_seconds": None, "refreshing": True}
            return {**self._value, "checked_at": self._at.isoformat() if self._at else None,
                    "age_seconds": round(max(0.0, self._clock() - self._mark), 1),
                    "refreshing": self._running is not None}


# T-2177 (live 29 Oct: 28 of 100 decision explanations 'unavailable', the reason only inside each row): why a request
# ended without an answer, read from its own stored result (runner.py: withheld, model_path, warnings; compacted rows
# keep model_path and the first warnings). The AI page says each code in words (core/web/lib/ui-core/plain-words.js).
FAILURE_REASONS = ("answer_withheld", "answer_failed_checks", "answer_too_long", "model_timeout", "model_busy",
                   "model_off", "model_down", "request_cancelled", "request_rejected", "service_error", "unknown_reason")
_LAST_FAILURE = {"VALIDATION_FAILURE": "answer_failed_checks", "CONTEXT_FAILURE": "answer_too_long",
                 "ENVIRONMENT_FAILURE": "model_down"}


def failure_reason(status: str, result: Any) -> str:
    """One reason code (FAILURE_REASONS) for a request that ended error / unavailable / rejected."""
    if status == "rejected":
        return "request_rejected"
    if not isinstance(result, dict):
        return "service_error" if status == "error" else "unknown_reason"
    warnings = [str(w) for w in result.get("warnings") or []]
    said = " ".join(warnings).lower()
    # the output guard's verdict comes first: a later truncated retry does not change why the answer was refused
    if result.get("withheld") or any(w.startswith("Answer withheld") for w in warnings):
        return "answer_withheld"
    if status == "error" or result.get("error"):
        return "service_error"
    if ": cancelled" in said:
        return "request_cancelled"
    # T-3040: the model runtime (Ollama) did not answer: the AI was off, a state of the machine, not a failed answer
    quality = result.get("data_quality")
    if isinstance(quality, dict) and quality.get("runtime") == RUNTIME_DOWN:
        return "model_off"
    path = [p for p in result.get("model_path") or [] if isinstance(p, dict)]
    last = next((p.get("failure_type") for p in reversed(path) if p.get("failure_type")), None)
    if last == "RESOURCE_FAILURE":
        return "model_timeout" if ("no response within" in said or "no data for" in said) else "model_busy"
    if last in _LAST_FAILURE:
        return _LAST_FAILURE[last]
    if "can run safely now" in said or "exceeds limit" in said:
        return "model_busy"          # the admission planner refused to start the model (CPU / GPU too busy)
    if "unavailable" in said:
        return "model_down"          # no model or provider could answer at all
    return "unknown_reason"


def requests_view(conn: sqlite3.Connection, now: datetime) -> dict[str, Any]:
    since = now - timedelta(days=WINDOW_DAYS)
    # T-2177: result_json is read only for failed rows (a successful answer's text is never loaded here)
    marks = ",".join("?" * len(ERROR_STATUSES))
    rows = conn.execute(
        "SELECT created_at, client, capability, status, seconds, "
        f"CASE WHEN status IN ({marks}) THEN result_json END FROM intelligence_requests WHERE created_at >= ?",
        (*sorted(ERROR_STATUSES), since.isoformat())).fetchall()
    by_day: Counter[str] = Counter()
    by_task: dict[str, Counter[str]] = defaultdict(Counter)
    by_reason: dict[str, Counter[str]] = defaultdict(Counter)
    by_client: Counter[str] = Counter()
    latency: list[float] = []
    errors_24h = total_24h = off_24h = 0
    latency_since = now - timedelta(hours=LATENCY_WINDOW_HOURS)
    for created, client, capability, status, seconds, raw in rows:
        at = _parse(created)
        if at is None:
            continue
        by_day[at.astimezone(IST).date().isoformat()] += 1
        by_task[capability][status] += 1
        by_client[client] += 1
        reason = None
        if status in ERROR_STATUSES:
            try:
                result = json.loads(raw) if raw else None
            except ValueError:
                result = None
            reason = failure_reason(status, result)
            by_reason[capability][reason] += 1
        if at >= latency_since:
            # T-3040 (live 6 Nov: Errors 86%, Answer time 0.0 s, the day after Ollama stayed stopped all session): a
            # request made while the AI was off is counted apart, not as a failed answer; a time is an answer's time
            # (a failed call stores usage.seconds 0.0, and 1,766 of those made the median 0).
            if reason == "model_off":
                off_24h += 1
            else:
                total_24h += 1
                errors_24h += reason is not None
            if (status == "ok" and capability.startswith(MODEL_CAPABILITY_PREFIXES)
                    and isinstance(seconds, (int, float)) and seconds > 0):
                latency.append(float(seconds))
    days = [(now.astimezone(IST).date() - timedelta(days=d)).isoformat() for d in range(WINDOW_DAYS - 1, -1, -1)]
    return {
        "window_days": WINDOW_DAYS,
        "total": len(rows),
        "by_day": [{"day": d, "count": by_day.get(d, 0)} for d in days],
        "by_task": [{"task": t, "count": sum(c.values()), "by_status": dict(c),
                     "by_reason": dict(by_reason[t].most_common())}
                    for t, c in sorted(by_task.items(), key=lambda kv: -sum(kv[1].values()))],
        "by_client": [{"client": c, "count": n} for c, n in by_client.most_common()],
        "latency": {"window_hours": LATENCY_WINDOW_HOURS, "sample_size": len(latency),
                    "p50_seconds": _percentile(latency, 0.50), "p95_seconds": _percentile(latency, 0.95),
                    "scope": "answered model requests (market/*, text/*); failed and knowledge calls excluded"},
        "errors": {"window_hours": LATENCY_WINDOW_HOURS, "requests": total_24h, "errors": errors_24h,
                   "ai_off_requests": off_24h,   # asked while the model runtime was off: not in requests or errors
                   "error_rate": round(errors_24h / total_24h, 4) if total_24h else None,
                   "statuses": sorted(ERROR_STATUSES)},
    }


def usefulness_view(conn: sqlite3.Connection, now: datetime) -> dict[str, Any]:
    """No user usefulness rating is recorded anywhere yet; the closest evidence is the validator's verdict on each
    model answer (capability_observations). Shown as such, never as a rating."""
    since = (now - timedelta(days=WINDOW_DAYS)).isoformat()
    rows = conn.execute(
        "SELECT task_category, SUM(outcome='pass'), SUM(outcome='fail'), COUNT(*) FROM capability_observations "
        "WHERE observed_at >= ? GROUP BY task_category ORDER BY task_category", (since,)).fetchall()
    by_task = []
    passed_total = judged_total = 0
    for category, passed, failed, runs in rows:
        judged = int(passed or 0) + int(failed or 0)
        passed_total += int(passed or 0)
        judged_total += judged
        by_task.append({"task": category, "runs": int(runs), "validated_pass": int(passed or 0),
                        "validated_fail": int(failed or 0),
                        "pass_rate": round(int(passed or 0) / judged, 4) if judged else None})
    return {"ratings": {"state": "NOT_RECORDED", "count": 0,
                        "note": "No usefulness rating is collected yet; the validator pass rate is shown instead."},
            "validation": {"window_days": WINDOW_DAYS, "judged": judged_total, "passed": passed_total,
                           "pass_rate": round(passed_total / judged_total, 4) if judged_total else None,
                           "by_task": by_task}}


TEXT_CAPABILITY = "text/generate"   # admission.CATEGORIES: the capability Ask MarketMind and every text answer need
# T-2474 (live 30 Oct 21:17: System > Health said "AI Ready" while the night rest had stopped Ollama and Ask got "no
# installed local model with the required capabilities (text)"): an unreachable model runtime is its own state,
# RUNTIME_DOWN (imported above from the discovery module, the one name).


def runtime_view(snapshot_fn: Callable[[], Any], discover_fn: Callable[[Any], Any], registry_fn: Callable[[Any], list],
                 admission_fn: Callable[[Any, list], dict]) -> dict[str, Any]:
    """Loaded models, GPU memory/utilisation as the detector already measures them, and the admission decision per
    service capability. A failure is reported as UNKNOWN with the error type, never raised.
    T-2474: ``runtime_reachable`` is True only when the model runtime (Ollama) answered its inventory read
    (``discover_fn`` -> DiscoveryResult with status "ok"); unreachable or an error is state NO_RUNTIME, never READY.
    ``text_ready``: the text capability would run on a local model now."""
    try:
        snap = snapshot_fn()
        found = discover_fn(snap)
        models = registry_fn(found)
        admission = admission_fn(snap, models)
    except Exception as exc:  # noqa: BLE001 - Ollama or the GPU probe being down is a state, not an error
        return {"state": "UNKNOWN", "reason": type(exc).__name__, "runtime_reachable": False, "text_ready": False,
                "loaded": [], "gpus": [], "admission": {}}
    reachable = getattr(found, "status", None) == "ok"
    decisions = admission.get("decisions") or {}
    actions = {cap: d.get("action") for cap, d in decisions.items()}
    if not reachable:
        state = RUNTIME_DOWN
    else:
        state = "READY" if any(a == "run_local" for a in actions.values()) else ("BLOCKED" if actions else "NO_MODEL")
    return {
        "state": state,
        "runtime_reachable": reachable,
        "text_ready": reachable and actions.get(TEXT_CAPABILITY) == "run_local",
        "loaded": admission.get("loaded") or [],
        "installed": [m["id"] for m in admission.get("models") or []],
        "gpus": [{"name": g.get("name"), "vram_total": g.get("vram_total"), "vram_free": g.get("vram_free"),
                  "utilization_percent": g.get("utilization_percent")} for g in admission.get("gpus") or []],
        "admission": {cap: {"action": d.get("action"), "model_id": d.get("model_id")} for cap, d in decisions.items()},
    }


def knowledge_view(metrics_fn: Callable[[], dict], indexed_since_fn: Callable[[str], int | None],
                   now: datetime, index_fn: Callable[[datetime], dict] | None = None) -> dict[str, Any]:
    """The library's size and last addition; T-2143: plus `index` (index_fn = store.index_state: the newest document's
    own date, the last index refresh and the retrieval engine), so the AI page shows the index state."""
    try:
        metrics = metrics_fn()
    except Exception as exc:  # noqa: BLE001 - a locked or missing store is shown, not raised
        return {"state": "UNAVAILABLE", "reason": type(exc).__name__}
    docs = metrics.get("documents") or {}
    start_ist = datetime.combine(now.astimezone(IST).date(), datetime.min.time(), IST).astimezone(UTC)
    try:
        today = indexed_since_fn(start_ist.isoformat())
    except Exception:  # noqa: BLE001
        today = None
    try:
        index = index_fn(now) if index_fn else None
    except Exception as exc:  # noqa: BLE001 - shown as not available, never a failed summary
        index = {"state": "UNAVAILABLE", "reason": type(exc).__name__}
    return {"state": "OK" if metrics.get("status") == "ok" else "UNAVAILABLE",
            "documents": docs.get("count"), "chunks": docs.get("chunks"), "indexed_today": today,
            "last_ingest_at": docs.get("latestIndexedAt"),
            "last_ingest_age_seconds": docs.get("latestIndexedAgeSeconds"),
            "source_types": docs.get("sourceTypes") or [], "index": index}


def news_job(news_runs: list[dict], interval_seconds: int) -> dict[str, Any]:
    """T-2142: AIAD's news job (the one news writer since T-1159), from its own run records (news_runs)."""
    return {"id": "aiad-news", "name": "Market news collection", "owner": "AI / News",
            "interval_seconds": interval_seconds, "status": news_runs[0]["status"] if news_runs else "NO_RUNS",
            "last_run_at": news_runs[0]["at"] if news_runs else None,
            "result": {k: news_runs[0].get(k) for k in ("sources_ok", "sources_total", "stored", "new")} if news_runs else {},
            "history": news_runs,
            "coverage": f"Every {interval_seconds // 60} min, one rotating batch of feeds; new stories are stored once "
                        "and added to the AI knowledge library."}


def refresh_job(runs: list[dict]) -> dict[str, Any]:
    """T-2143: the knowledge index refresh, started by MIA's after-close chain (job knowledge_refresh)."""
    keep = ("documents", "chunks", "fts_added", "fts_removed", "cache_expired", "seconds", "newest_document_at")
    return {"id": "aiad-knowledge-refresh", "name": "Knowledge index refresh", "owner": "AI / Knowledge",
            "interval_seconds": None, "status": runs[0]["status"] if runs else "NO_RUNS",
            "last_run_at": runs[0]["at"] if runs else None,
            "result": {k: runs[0].get(k) for k in keep} if runs else {},
            "history": [{"at": r["at"], "status": r["status"], **{k: r.get(k) for k in keep}} for r in runs],
            "coverage": "Once per session in the after-close chain (after-close job knowledge_refresh): repairs and merges the "
                        "search index on the CPU (hashed vectors; no GPU or embedding model needed)."}


def retrieval_view(conn: sqlite3.Connection, now: datetime, latest: int = 3) -> dict[str, Any]:
    """T-2143: how often desk answers used the knowledge library (7 days) and the newest answers' sources, for the AI
    page. Read from the request log's stored results; no prompt, answer text or evidence is returned."""
    since = (now - timedelta(days=WINDOW_DAYS)).isoformat()
    rows = conn.execute("SELECT created_at, status, result_json FROM intelligence_requests WHERE created_at >= ? "
                        "AND capability = 'market/answer_question' ORDER BY created_at DESC", (since,)).fetchall()
    answered = with_sources = 0
    newest: list[dict[str, Any]] = []
    for created, status, raw in rows:
        if status != "ok":
            continue
        answered += 1
        try:
            result = json.loads(raw or "{}")
        except ValueError:
            continue
        sources = [s for s in result.get("sources") or [] if isinstance(s, dict)]
        if sources:
            with_sources += 1
            if len(newest) < latest:
                newest.append({"at": created, "sources": [{k: s.get(k) for k in ("title", "published_at", "source_type")}
                                                         for s in sources]})
    return {"window_days": WINDOW_DAYS, "answers": answered, "with_sources": with_sources, "latest": newest}


def jobs_view(intake_runs: list[dict], *, news: dict[str, Any] | None = None,
              refresh_runs: list[dict] | None = None) -> list[dict[str, Any]]:
    """AIAD's scheduled jobs: news (the one news writer), evidence intake and the index refresh (also
    GET /v1/operations/jobs). T-2150 (owner 1 Nov): the daily reference comparison is retired."""
    runs = intake_runs
    return ([news] if news else []) + [
        {"id": "aiad-knowledge-intake", "name": "Decision evidence intake", "owner": "AI / Knowledge",
         "interval_seconds": None, "status": runs[0]["status"] if runs else "NO_RUNS",
         "last_run_at": runs[0]["at"] if runs else None,
         "history": [{"at": r["at"], "status": r["status"], "observed": r.get("observed"),
                      "indexed": r.get("indexed"), "error_count": len(r.get("errors") or [])} for r in runs],
         "coverage": runs[0]["coverage"] if runs else "No fixed interval is published by the AI service."},
        refresh_job(refresh_runs or []),
    ]


def pullback_view(conn: sqlite3.Connection) -> dict[str, Any]:
    """T-3623: the pullback read's record for the AI page, read by read: the AI's call and the verdict each against saying
    'fails' every time on the same reads, and the hallucination count (aiad.intelligence.pullback_store)."""
    rec = pullback_store.record(conn)
    return {"record_line": pullback_store.record_line(rec), "verdict_record_line": pullback_store.verdict_record_line(rec),
            "hallucination_line": pullback_store.hallucination_line(rec), "versus_fails": rec["versus_fails"],
            "verdict": rec["verdict"], "grounding": rec["grounding"], "model_record_line": pullback_store.model_record_line(rec),
            "prompts": prompt_rows(conn), "registry": pullback_prompts.registry(conn)}


def prompt_rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """T-3623: each prompt version's latest test-set scores, the one in use first (aiad.intelligence.pullback_prompts)."""
    keep = ("runs", "called", "right", "fails_right", "edge", "brier", "brier_base_rate", "hallucination_rate", "p50_seconds",
            "p90_seconds", "no_worse_than_base_rate")
    return [{"version": r["version"], "in_use": r["in_use"], "decision": r["decision"], "scored_at": r["scored_at"],
             "why": r["why"], **{k: r["scores"].get(k) for k in keep}} for r in pullback_prompts.latest(conn)]


def build(conn: sqlite3.Connection, *, queue: dict[str, Any], runtime: dict[str, Any], knowledge: dict[str, Any],
          jobs: list[dict[str, Any]], now: datetime | None = None) -> dict[str, Any]:
    """T-2143: `retrieval` = how desk answers used the knowledge library (retrieval_view)."""
    at = now or datetime.now(UTC)
    requests = requests_view(conn, at)
    return {
        "schema": SCHEMA,
        "generated_at": at.isoformat(),
        "runtime": runtime,
        "queue": queue,
        "requests": {k: requests[k] for k in ("window_days", "total", "by_day", "by_task", "by_client")},
        "latency": requests["latency"],
        "errors": {**requests["errors"], "timeouts_expired_jobs": (queue.get("by_status") or {}).get("expired", 0),
                   "timeouts_scope": "jobs that waited past their deadline, in memory (last hour)"},
        "usefulness": usefulness_view(conn, at),
        "knowledge": knowledge,
        "retrieval": retrieval_view(conn, at),
        "pullback": pullback_view(conn),
        "jobs": [{k: j[k] for k in ("id", "name", "status", "last_run_at", "interval_seconds")} for j in jobs],
        "read_only": True,
    }
