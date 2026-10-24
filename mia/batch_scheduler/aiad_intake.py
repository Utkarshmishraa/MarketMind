"""T-1206: one AIAD knowledge intake request, started by the jobs loop at its batches.yaml cadence (loop.aiad_intake).

    python -m batch_scheduler.aiad_intake

POST {AIAD_URL}/v1/knowledge/intake with the AIAD client token (the file named by SCHEDULER_AIAD_TOKEN_FILE). AIAD runs
the intake in its own container and store (the jobs image has no AIAD package and never writes AIAD's store). Exit:
0 = done (or one already running: 409), AI_OFF = the ai service is not running (connection refused, name not found,
timeout before connecting: AI is off, skipped, never an incident), 1 = any other failure. Reads MIA evidence only;
nothing here places, sizes or approves anything."""
from __future__ import annotations

import json
import os
import sys

import httpx

AI_OFF = 3
TOKEN_FILE_ENV = "SCHEDULER_AIAD_TOKEN_FILE"


def run(transport: httpx.BaseTransport | None = None, timeout: float = 120.0) -> tuple[int, dict]:
    from market_contracts.aiad_client import client_token
    base = os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/")
    token = client_token(TOKEN_FILE_ENV)
    if not token:
        return 1, {"status": "UNCONFIGURED", "reason": "no AIAD client token"}
    try:
        with httpx.Client(transport=transport, timeout=httpx.Timeout(timeout, connect=5.0)) as client:
            response = client.post(f"{base}/v1/knowledge/intake", headers={"Authorization": f"Bearer {token}"})
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return AI_OFF, {"status": "AI_OFF"}
    except httpx.HTTPError as exc:
        return 1, {"status": "FAILED", "reason": type(exc).__name__}
    if response.status_code == 409:
        return 0, {"status": "ALREADY_RUNNING"}
    if response.status_code != 200:
        return 1, {"status": "FAILED", "reason": f"HTTP {response.status_code}"}
    body = response.json()
    return (0 if body.get("status") == "OK" else 1), {"status": body.get("status"), "observed": body.get("observed"),
                                                     "indexed": body.get("indexed")}


def main() -> int:  # pragma: no cover - process entry; run() carries the logic
    code, out = run()
    print(json.dumps(out), flush=True)
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
