"""T-2764: one GIFT NIFTY read, started by the jobs loop at a fixed loop.gift_nifty slot (config/batches.yaml).

    python -m jobs.gift_nifty [--slot basis|night|morning|morning_retry|preopen|startup]

POST {INSIGHT_DATA_BASE_URL}/api/market/gift-nifty/record?slot=<slot>: market-data (the store's one owner) makes one
read-only Kite /quote call, checks the quote is GIFT NIFTY and stores it. Exit: 0 = done (recorded, refused with the
reason logged by market-data, or nothing to read: outside the schedule, or the start-up read found a read for the
coming open); NO_LOGIN = market-data skipped it, Kite not logged in (the loop tries again); DOWN = market-data not
reachable (the stack is starting or resting: skipped, never an incident); 1 = any other failure. Never places, sizes
or approves anything."""
from __future__ import annotations

import argparse
import json
import os
import sys

import httpx

DOWN = 3
NO_LOGIN = 4
PATH = "/api/market/gift-nifty/record"


def run(transport: httpx.BaseTransport | None = None, timeout: float = 30.0, slot: str | None = None) -> tuple[int, dict]:
    base = os.getenv("INSIGHT_DATA_BASE_URL", "http://127.0.0.1:8004").strip().rstrip("/")
    try:
        with httpx.Client(transport=transport, timeout=httpx.Timeout(timeout, connect=5.0)) as client:
            response = client.post(f"{base}{PATH}", params={"slot": slot} if slot else None,
                                   headers={"X-MarketMind-Caller": "jobs-gift-nifty"})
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
    out = {"status": body.get("status"), "detail": str(body.get("detail") or "")[:200]}
    return (NO_LOGIN if body.get("status") == "SKIPPED" else 0), out


def main() -> int:  # pragma: no cover - process entry; run() carries the logic
    parser = argparse.ArgumentParser(prog="jobs.gift_nifty")
    parser.add_argument("--slot", default=None)
    code, out = run(slot=parser.parse_args().slot)
    print(json.dumps(out), flush=True)
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
