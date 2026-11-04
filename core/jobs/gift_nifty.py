"""T-2764: one GIFT NIFTY recording, started by the jobs loop at its batches.yaml cadence (loop.gift_nifty).

    python -m jobs.gift_nifty

POST {INSIGHT_DATA_BASE_URL}/api/market/gift-nifty/record: market-data (the store's one owner) makes one read-only Kite
/quote call, checks the quote is GIFT NIFTY and stores it. Exit: 0 = recorded, or nothing to record (outside the window
the schedule knows, or refused: the refusal is logged by market-data with its reason); DOWN = market-data not reachable
(the stack is starting or resting: skipped, never an incident); 1 = any other failure. Never places, sizes or approves
anything."""
from __future__ import annotations

import json
import os
import sys

import httpx

DOWN = 3
PATH = "/api/market/gift-nifty/record"


def run(transport: httpx.BaseTransport | None = None, timeout: float = 30.0) -> tuple[int, dict]:
    base = os.getenv("INSIGHT_DATA_BASE_URL", "http://127.0.0.1:8004").strip().rstrip("/")
    try:
        with httpx.Client(transport=transport, timeout=httpx.Timeout(timeout, connect=5.0)) as client:
            response = client.post(f"{base}{PATH}", headers={"X-MarketMind-Caller": "jobs-gift-nifty"})
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return DOWN, {"status": "DOWN"}
    except httpx.HTTPError as exc:
        return 1, {"status": "FAILED", "reason": type(exc).__name__}
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code != 200:
        return 1, {"status": "FAILED", "reason": f"HTTP {response.status_code}",
                   "detail": str((body or {}).get("detail") or "")[:200]}
    return 0, {"status": body.get("status"), "detail": str(body.get("detail") or "")[:200]}


def main() -> int:  # pragma: no cover - process entry; run() carries the logic
    code, out = run()
    print(json.dumps(out), flush=True)
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
