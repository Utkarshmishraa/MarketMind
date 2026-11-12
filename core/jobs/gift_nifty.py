"""T-2764: one GIFT NIFTY read, started by the jobs loop at a fixed loop.gift_nifty slot (config/batches.yaml).

    python -m jobs.gift_nifty [--slot basis|night|morning|morning_retry|preopen|startup]
    python -m jobs.gift_nifty --score <YYYY-MM-DD>     # T-2908: the after-close chain's daily score of a session

POST {INSIGHT_DATA_BASE_URL}/api/market/gift-nifty/record?slot=<slot>: market-data (the store's one owner) makes one
read-only Kite /quote call, checks the quote is GIFT NIFTY and stores it. Exit: 0 = done (recorded, refused with the
reason logged by market-data, or nothing to read: outside the schedule, or the start-up read found a read for the
coming open); NO_LOGIN = market-data skipped it, Kite not logged in (the loop tries again); DOWN = market-data not
reachable (the stack is starting or resting: skipped, never an incident); 1 = any other failure. Never places, sizes
or approves anything.

T-2908 ``--score``: POST /api/market/gift-nifty/score?session=..: market-data scores every fixed read of the session
from Kite history (one GIFT NIFTY minute request, one NIFTY day request; gap-ups and gap-downs alike) and keeps the
reason for a read it cannot score. The job reports the reads scored (shared.contracts.batch_result) for the chain."""
from __future__ import annotations

import argparse
import json
import sys

import httpx

from shared.contracts import market_data_client

DOWN = 3
NO_LOGIN = 4
PATH = "/api/market/gift-nifty/record"
SCORE_PATH = "/api/market/gift-nifty/score"


def run(transport: httpx.BaseTransport | None = None, timeout: float = 30.0, slot: str | None = None,
        score: str | None = None) -> tuple[int, dict]:
    base = market_data_client.base_url()
    path, params = (SCORE_PATH, {"session": score}) if score else (PATH, {"slot": slot} if slot else None)
    try:
        with httpx.Client(transport=transport, timeout=httpx.Timeout(timeout, connect=5.0)) as client:
            response = client.post(f"{base}{path}", params=params,
                                   headers={"X-MarketMind-Caller": "jobs" if score else "jobs-gift-nifty"})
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
    if score:
        rows = body.get("rows") or []
        out["scored"] = sum(1 for r in rows if r.get("status") == "SCORED")
        out["reads"] = len(rows)
    return (NO_LOGIN if body.get("status") == "SKIPPED" else 0), out


def main() -> int:  # pragma: no cover - process entry; run() carries the logic
    parser = argparse.ArgumentParser(prog="jobs.gift_nifty")
    parser.add_argument("--slot", default=None)
    parser.add_argument("--score", default=None, metavar="YYYY-MM-DD")
    args = parser.parse_args()
    code, out = run(slot=args.slot, score=args.score)
    print(json.dumps(out), flush=True)
    if args.score and code == 0:
        from shared.contracts.batch_result import report
        # every read is stored, scored or UNSCORED with its reason: the reads stored are the output
        report(out.get("reads", 0), expected=None, detail=f"{out.get('scored', 0)} of {out.get('reads', 0)} reads scored: "
               f"{out.get('detail', '')}")
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
