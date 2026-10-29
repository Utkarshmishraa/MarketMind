"""T-1206: one AIAD knowledge intake request, started by the jobs loop at its batches.yaml cadence (loop.aiad_intake).
T-2143: with --refresh, the knowledge index refresh instead (the after-close chain job knowledge_refresh).
T-2151: with --news-summaries, AIAD's news summaries (the after-close chain job news_summaries, before chain_summary so
the local model is still up): AIAD summarises the newest unsummarised stories with its local model.

    python -m batch_scheduler.aiad_intake [--refresh | --news-summaries]

POST {AIAD_URL}/v1/knowledge/intake (or /v1/knowledge/refresh, /v1/news/summaries) with the AIAD client token (the file
named by SCHEDULER_AIAD_TOKEN_FILE). AIAD runs it in its own container and store (the jobs image has no AIAD package and
never writes AIAD's store). Exit: 0 = done (or one already running: 409; for the summaries also PARTIAL: some stories
summarised), AI_OFF = the ai service is not running (connection refused, name not found, timeout before connecting: AI
is off, skipped, never an incident), 1 = any other failure. A summaries run that summarised nothing (the model is off
or failing) is logged as a warning through market_observability and exits 1, so the chain's back-off tries again.
Reads MIA evidence only; nothing here places, sizes or approves anything."""
from __future__ import annotations

import json
import logging
import os
import sys

import httpx

AI_OFF = 3
TOKEN_FILE_ENV = "SCHEDULER_AIAD_TOKEN_FILE"
INTAKE, REFRESH, NEWS = "/v1/knowledge/intake", "/v1/knowledge/refresh", "/v1/news/summaries"
FIELDS = {INTAKE: ("observed", "indexed"), REFRESH: ("documents", "chunks", "fts_added", "fts_removed", "seconds"),
          NEWS: ("pending", "summarised", "failed", "provider", "model", "reason")}
OK_STATUSES = {INTAKE: {"OK"}, REFRESH: {"OK"}, NEWS: {"OK", "PARTIAL"}}
log = logging.getLogger("batch_scheduler.aiad_intake")


def run(transport: httpx.BaseTransport | None = None, timeout: float = 120.0, path: str = INTAKE) -> tuple[int, dict]:
    from market_contracts.aiad_client import client_token
    base = os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/")
    token = client_token(TOKEN_FILE_ENV)
    if not token:
        return 1, {"status": "UNCONFIGURED", "reason": "no AIAD client token"}
    try:
        with httpx.Client(transport=transport, timeout=httpx.Timeout(timeout, connect=5.0)) as client:
            response = client.post(f"{base}{path}", headers={"Authorization": f"Bearer {token}"})
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return AI_OFF, {"status": "AI_OFF"}
    except httpx.HTTPError as exc:
        return 1, {"status": "FAILED", "reason": type(exc).__name__}
    if response.status_code == 409:
        return 0, {"status": "ALREADY_RUNNING"}
    if response.status_code != 200:
        return 1, {"status": "FAILED", "reason": f"HTTP {response.status_code}"}
    body = response.json()
    out = {"status": body.get("status"), **{k: body.get(k) for k in FIELDS[path]}}
    code = 0 if body.get("status") in OK_STATUSES[path] else 1
    if path == NEWS and body.get("failed"):
        log.warning("news_summaries_failed", extra={"log_event": "news_summaries_failed", "log_fields": {
            "status": out["status"], "summarised": out["summarised"], "failed": out["failed"], "reason": out["reason"]}})
    return code, out


def main(argv=None) -> int:  # pragma: no cover - process entry; run() carries the logic
    args = sys.argv[1:] if argv is None else argv
    refresh, news = "--refresh" in args, "--news-summaries" in args
    path = NEWS if news else REFRESH if refresh else INTAKE
    if news:
        from market_observability.client import configure
        configure("BATCH_SCHEDULER")
    code, out = run(timeout=600.0 if (refresh or news) else 120.0, path=path)
    if (refresh or news) and out.get("status") == "ALREADY_RUNNING":
        code = 1   # an intake holds the store: the chain's back-off tries the refresh again, never "done"
    if code == 0 and (refresh or news):
        from batch_scheduler.result import report
        detail = (f"news summaries {out.get('status')}: {out.get('summarised')} of {out.get('pending')} stories "
                  f"({out.get('provider')} {out.get('model')})" if news
                  else f"index refresh {out.get('status')}: {out.get('documents')} documents")
        report(1, detail=detail)
    print(json.dumps(out), flush=True)
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
