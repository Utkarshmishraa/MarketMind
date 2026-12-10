"""T-1206: one ai knowledge intake request, started by the jobs loop at its batches.yaml cadence (loop.aiad_intake).
T-2143: with --refresh, the knowledge index refresh instead (the after-close chain job knowledge_refresh).
T-3119: with --news-vectors, ai's meaning vectors of the day's news reports (the after-close chain job news_vectors,
before chain_summary so the local model is still up): one task queued on ai's briefing worker.

    python -m jobs.ai_intake [--refresh | --news-vectors]

POST {AI_URL}/v1/knowledge/intake (or /v1/knowledge/refresh, /v1/news/embed) with the ai client token (the file
named by SCHEDULER_AI_TOKEN_FILE). ai runs it in its own container and store (the jobs image has no ai package and
never writes ai's store). Exit: 0 = done (or one already running: 409), AI_OFF = the ai service is not running
(connection refused, name not found, timeout before connecting: AI is off, skipped, never an incident), 1 = any other
failure.
Reads core evidence only; nothing here places, sizes or approves anything."""
from __future__ import annotations

import json
import os
import sys

import httpx

AI_OFF = 3
TOKEN_FILE_ENV = "SCHEDULER_AI_TOKEN_FILE"
INTAKE, REFRESH, NEWS = "/v1/knowledge/intake", "/v1/knowledge/refresh", "/v1/news/embed"
FIELDS = {INTAKE: ("observed", "indexed"), REFRESH: ("documents", "chunks", "fts_added", "fts_removed", "seconds"),
          NEWS: ("queued",)}


def run(transport: httpx.BaseTransport | None = None, timeout: float = 120.0, path: str = INTAKE) -> tuple[int, dict]:
    from shared.contracts.ai_client import client_token
    base = (os.getenv("AI_URL") or os.getenv("AIAD_URL") or "http://127.0.0.1:8766").strip().rstrip("/")
    token = client_token(TOKEN_FILE_ENV)
    if not token:
        return 1, {"status": "UNCONFIGURED", "reason": "no AI client token"}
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
    return 0 if body.get("status") == "OK" else 1, out


def main(argv=None) -> int:  # pragma: no cover - process entry; run() carries the logic
    args = sys.argv[1:] if argv is None else argv
    refresh, news = "--refresh" in args, "--news-vectors" in args
    path = NEWS if news else REFRESH if refresh else INTAKE
    code, out = run(timeout=600.0 if (refresh or news) else 120.0, path=path)
    if code == AI_OFF and (refresh or news):   # owner 10 Dec 2026: AI switched off is a normal state, never a failed job
        print("AI is off: nothing to refresh tonight", flush=True)
        return 0
    if (refresh or news) and out.get("status") == "ALREADY_RUNNING":
        code = 1   # an intake holds the store: the chain's back-off tries the refresh again, never "done"
    if code == 0 and (refresh or news):
        from shared.contracts.batch_result import report
        detail = (f"news vectors {out.get('status')}: {'queued' if out.get('queued') else 'one already queued'}" if news
                  else f"index refresh {out.get('status')}: {out.get('documents')} documents")
        report(1, detail=detail)
    print(json.dumps(out), flush=True)
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
