"""After the close (config/batches.yaml pullback_prompt_eval, T-3623, owner 15 Nov 2026): score the pullback read's prompt versions
on ai/'s fixed test set (development-span touches with known outcomes) and let a version replace the one in use only when it
beats it. ai/ does the work (intelligence/pullback_eval.py); this job is the market clock: it asks shared.session first and never
starts while the change-freeze window holds (08:15-15:45 IST on a trading day, deploy/ops.conf), since the run uses the local
model the live reads use. It reads no market data, writes nothing here and is never an order.

Exit 0 when done, when held (``HELD``: nothing ran) or when the AI is off (``AI_OFF``: the next night runs it).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from typing import Any

import httpx

import shared.session
from shared.contracts.aiad_client import client_token

TOKEN_FILE_ENV = "SCHEDULER_AIAD_TOKEN_FILE"
TIMEOUT_SECONDS = 3000.0   # two prompt versions over 80 touches at a few seconds each, with room (the job's own limit is above)


def run(now: datetime, *, transport: httpx.BaseTransport | None = None, schedule: Any = None, anchors: tuple | None = None) -> dict[str, Any]:
    freeze = shared.session.change_freeze(now, schedule, anchors)
    if freeze["held"]:
        return {"status": "HELD", "why": f"change freeze {freeze['start']}-{freeze['end']} IST on {freeze['day']}: the test-set run is off-market only"}
    token = client_token(TOKEN_FILE_ENV)
    if not token:
        return {"status": "AI_OFF"}
    base = os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/")
    try:
        with httpx.Client(timeout=TIMEOUT_SECONDS, transport=transport) as client:
            answer = client.post(f"{base}/v1/pullback/eval", json={"off_market": True},
                                 headers={"Authorization": f"Bearer {token}"})
            answer.raise_for_status()
            body = answer.json()
    except (httpx.HTTPError, ValueError):
        return {"status": "AI_OFF"}
    scores = {v: {k: s.get(k) for k in ("called", "right", "fails_right", "edge", "hallucination_rate", "p50_seconds")}
              for v, s in (body.get("scores") or {}).items()}
    return {"status": "OK", "in_use_before": body.get("in_use_before"), "in_use": body.get("in_use"), "scores": scores}


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    print(json.dumps(run(datetime.now(UTC))), flush=True)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
