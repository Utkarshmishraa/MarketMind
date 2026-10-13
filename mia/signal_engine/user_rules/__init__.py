"""User-proposed market rules are disabled until an independently reviewed promotion.

T-634 found no evidence of edge for the EMA44/Supertrend hypotheses. Runtime activation is locked off, including when
a machine-local override requests it. The evaluator and definitions remain research artifacts; the live engine does
not evaluate these rules, create a shadow log, or emit alerts.
"""
from __future__ import annotations

import re
from typing import Optional

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DISABLED_REASON = "DISABLED_UNVALIDATED_RULES"


class Feature:
    """The live user-rule feature is a fixed disabled state."""

    runtime = None
    enabled = False

    def __init__(self, error: str = DISABLED_REASON):
        self.error = error

    def payload(self, day: Optional[str] = None, rule_id: Optional[str] = None, limit: int = 500) -> dict:
        return {"enabled": False, "error": self.error}


def build(engine=None, *, path=None, override_path=None, sync_writes: bool = False,
          db_path=None, history=None) -> Feature:
    """Never load overrides or install the unvalidated user-rule hook in the live service."""
    return Feature()


def register_routes(app, feature: Feature) -> None:
    """Expose an honest disabled state on the legacy read-only endpoints."""
    from fastapi import Query
    from fastapi.responses import JSONResponse

    async def shadow(date: Optional[str] = Query(default=None), rule: Optional[str] = Query(default=None),
                     limit: int = Query(default=500, ge=1, le=5000)):
        if date is not None and not _DATE_RE.fullmatch(date):
            return JSONResponse(status_code=422, content={"error": "INVALID_DATE", "detail": "date must be YYYY-MM-DD"})
        if rule is not None and not re.fullmatch(r"[a-z0-9_]{1,64}", rule):
            return JSONResponse(status_code=422, content={"error": "INVALID_RULE"})
        return feature.payload(None)

    for path in ("/user-rules/shadow", "/api/signal-engine/user-rules/shadow"):
        app.add_api_route(path, shadow, methods=["GET"])


def attach(engine, app) -> Feature:
    """Keep the collector healthy while exposing the disabled research-feature status."""
    try:
        feature = build(engine)
        register_routes(app, feature)
    except Exception as exc:  # feature status must never stop the signal engine from serving
        if engine is not None:
            engine.bar_hook = None
        return Feature(error=f"ATTACH_FAILED: {type(exc).__name__}")
    if engine is not None:
        engine.bar_hook = None
    return feature
