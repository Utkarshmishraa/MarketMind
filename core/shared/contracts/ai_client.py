"""The ai client settings, read the one way every core caller of ai reads them (Server, Orchestrator, the jobs loop).

AI_CLIENT_TOKEN, else the file named by ``file_env`` (T-795: Docker mounts a machine-only file read-only, so the token
is never in the image, the compose file or `docker inspect`). Legacy AIAD names are fallback-only during the platform
transition. T-1206: the jobs loop names its file SCHEDULER_AI_TOKEN_FILE, so the idea validation in jobs (which reads
AI_CLIENT_TOKEN_FILE) stays off (T-1540).
The token is never logged or returned to a browser."""
from __future__ import annotations

import os

TOKEN_FILE_ENV = "AI_CLIENT_TOKEN_FILE"
LEGACY_ENV = {
    "AI_CLIENT_TOKEN": "AIAD_CLIENT_TOKEN",
    "AI_CLIENT_TOKEN_FILE": "AIAD_CLIENT_TOKEN_FILE",
    "SCHEDULER_AI_TOKEN_FILE": "SCHEDULER_AIAD_TOKEN_FILE",
}


def client_token(file_env: str = TOKEN_FILE_ENV) -> str:
    token = (os.getenv("AI_CLIENT_TOKEN") or os.getenv(LEGACY_ENV["AI_CLIENT_TOKEN"]) or "").strip()
    path = (os.getenv(file_env) or os.getenv(LEGACY_ENV.get(file_env, "")) or "").strip()
    if token or not path:
        return token
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""
