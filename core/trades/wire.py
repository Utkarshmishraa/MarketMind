"""The trades service's HTTP wire helpers and the closed-leg list facts (moved out of personal_trades.py for the
Trades page rebuild, owner 8 Nov 2026): a body's bytes and strong ETag, the conditional 200 / 304 answer, the exact bytes
FastAPI sends for a dict, the one caller rule of a service read, and the list facts of one closed leg."""
from __future__ import annotations

import json
from hashlib import sha256

from fastapi import Request, Response


# T-2241 (live 29 Oct: the 30-day closed-trades read was 1.14 MB / 87 KB gzip for 140 legs, re-read every 30 s in
# session; execution facts alone 430 KB): the Trades list reads `view=list` = these list facts of each leg (the row,
# its chips, the closed summary, the KPIs' rule counts, the contract quick view and Performance's R buckets and rule
# adherence, core/web/components/personal), the review as its verdict and checks' id / status (each check's label once,
# in the body's `check_labels`). Everything else (execution, fills, the review's details and lesson, levels at entry,
# charges and their parts, today's contract, every basis text, events) is in the per-trade read
# GET /api/trades/personal/closed/{id}. `rev` = the hash of the whole leg: the web re-reads a trade's file only when it
# changed. Acceptance: 140 legs <= 15 KB gzip.
LIST_FIELDS = (
    "id", "source", "tradingsymbol", "name", "kind", "underlying", "side", "product", "entry_at", "exit_at",
    "option_type", "expiry", "strike", "exchange", "carried", "close_kind", "r_multiple", "r_net", "stop", "stop_source",
    "gross_since_entry", "gross_since_entry_reason", "net_since_entry", "net_since_entry_reason",
    "charges_since_entry_reason", "rev")
LIST_CHECK_KEYS = ("id", "status")


def check_labels(items: list[dict]) -> dict[str, str]:
    """T-2241: each review check's label from the first leg (exit order) that has it: what Performance's rule adherence
    names a check by (it keeps the first label per check)."""
    out: dict[str, str] = {}
    for item in items:
        for c in ((item.get("review") or {}).get("checks") or []) if isinstance(item.get("review"), dict) else []:
            if isinstance(c, dict) and c.get("id") and c.get("label") is not None:
                out.setdefault(str(c["id"]), c["label"])
    return out


def leg_rev(item: dict) -> str:
    """T-2241: a short hash of the whole closed-leg view (sorted keys), the same in the list and the per-trade read."""
    return sha256(json.dumps(item, sort_keys=True, default=str).encode()).hexdigest()[:12]


def list_item(item: dict) -> dict:
    """T-2241: one closed leg's list facts (LIST_FIELDS) with the review cut to its verdict and checks' id / status."""
    out = {k: item.get(k) for k in LIST_FIELDS}
    review = item.get("review")
    if isinstance(review, dict):
        out["review"] = {"verdict": review.get("verdict"),
                         "checks": [{k: c.get(k) for k in LIST_CHECK_KEYS} for c in review.get("checks") or []
                                    if isinstance(c, dict)]}
    else:
        out["review"] = review
    out["view"] = "list"
    return out


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    """RFC 9110 weak comparison: any listed tag (or *) equal to ``etag`` ignoring the W/ prefix."""
    if not if_none_match:
        return False
    want = etag.removeprefix("W/")
    return any(t.strip() == "*" or t.strip().removeprefix("W/") == want for t in if_none_match.split(","))


def wire_of(body: dict, name: str) -> tuple[bytes, str]:
    """T-2241: the body's bytes and its strong ETag over them."""
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False).encode()
    return raw, f'"{name}-{sha256(raw).hexdigest()[:24]}"'


def conditional_wire(request: Request, raw: bytes, etag: str) -> Response:
    """T-2241: the bytes with their ETag, or 304 with no body when If-None-Match names it (an unchanged closed-trades
    list re-read every 30 s in session then costs ~200 bytes instead of the whole list).
    ``Cache-Control: no-cache``: the browser may keep it but must ask again each time."""
    headers = {"ETag": etag, "Cache-Control": "no-cache"}
    if _etag_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return Response(content=raw, media_type="application/json", headers=headers)


def conditional_json(request: Request, body: dict, name: str) -> Response:
    return conditional_wire(request, *wire_of(body, name))


def json_bytes(body: dict) -> bytes:
    """T-2258: the exact bytes FastAPI sends for a dict answer (jsonable_encoder + JSONResponse), so a kept answer is
    byte-for-byte the one a per-request build sends."""
    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import JSONResponse
    return JSONResponse(jsonable_encoder(body)).body


SHARED_CALLERS_EXCLUDED = frozenset({"browser", "web-server", "other"})


def service_reader(request: Request) -> bool:
    """T-2258: another MIA service's read (a Python HTTP client or an explicit X-MarketMind-Caller tag), by the one
    caller rule of the request log (shared.observability.client.caller_class)."""
    from shared.observability.client import caller_class
    return caller_class(request.headers.get("x-marketmind-caller"),
                        request.headers.get("user-agent")) not in SHARED_CALLERS_EXCLUDED
