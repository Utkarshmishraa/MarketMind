"""The server's one client of the news service (compose service ``ai``, the news writer and store).

Configuration (environment):
  AI_CLIENT_TOKEN  bearer token of that service's client `mia` (absent = no news service on this machine)
  AI_URL           default http://127.0.0.1:8766
"""
from __future__ import annotations

import os

import httpx

from src.core.swr import SWRCache


def _token() -> str:
    """The client token (shared.contracts.ai_client: the one reader, T-795 read-only file)."""
    from shared.contracts.ai_client import client_token
    return client_token()


def _cfg() -> tuple[str, str]:
    return (os.getenv("AI_URL", "http://127.0.0.1:8766").strip().rstrip("/"), _token())


def configured() -> bool:
    return bool(_cfg()[1])


def request(method: str, path: str, *, timeout: float = 10.0, **kw) -> httpx.Response:
    """Authenticated call to the news service (raises on transport errors)."""
    base, token = _cfg()
    return httpx.request(method, f"{base}{path}", headers={"Authorization": f"Bearer {token}"}, timeout=timeout, **kw)


def _read_jobs(_key=None) -> list[dict]:
    body = None
    if configured():
        try:
            r = request("GET", "/v1/operations/jobs", timeout=5.0)
            body = r.json() if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            body = None
    if body is None:
        return [{"id": "aiad-jobs", "name": "News service jobs", "owner": "News service", "status": "UNAVAILABLE",
                 "history": [], "result": {},
                 "coverage": "The news service is not configured or not reachable; its jobs cannot be shown."}]
    return list(body.get("jobs") or [])


# T-3288: a Jobs read never waits for the news service: the answer is kept JOBS_FRESH_SECONDS and, up to
# JOBS_STALE_SECONDS, served at once while ONE background read replaces it (src/core/swr.py). Keyed on whether the
# service is configured, so a configuration change is never served from before it.
JOBS_FRESH_SECONDS = 30.0
JOBS_STALE_SECONDS = 900.0
_JOBS = None


def news_jobs() -> list[dict]:
    """The news service's scheduled jobs for the Batch page; one UNAVAILABLE row when it cannot be asked."""
    global _JOBS
    if _JOBS is None:
        _JOBS = SWRCache("aiad-jobs", _read_jobs, fresh_seconds=JOBS_FRESH_SECONDS,
                         stale_seconds=JOBS_STALE_SECONDS, max_keys=2)
    return [dict(job) for job in _JOBS.get(configured()).value]
