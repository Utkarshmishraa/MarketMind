"""The AIAD client token, read the one way every MIA caller of AIAD reads it (Server, Orchestrator, the jobs loop).

AIAD_CLIENT_TOKEN, else the file named by ``file_env`` (T-795: Docker mounts a machine-only file read-only, so the token
is never in the image, the compose file or `docker inspect`). T-1206: the jobs loop names its file
SCHEDULER_AIAD_TOKEN_FILE, so the idea validation in jobs (which reads AIAD_CLIENT_TOKEN_FILE) stays off (T-1540).
The token is never logged or returned to a browser."""
from __future__ import annotations

import os

TOKEN_FILE_ENV = "AIAD_CLIENT_TOKEN_FILE"


def client_token(file_env: str = TOKEN_FILE_ENV) -> str:
    token = os.getenv("AIAD_CLIENT_TOKEN", "").strip()
    path = os.getenv(file_env, "").strip()
    if token or not path:
        return token
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""
