"""T-643: the user's own rules, forward-tested in SHADOW beside the signal engine (a separate, switchable feature).

Switch: ``user_rules.enabled`` in ``mia/config/user_rules.yaml`` (default false), or the machine-local override
``/etc/mia/user_rules.override.yaml`` (``enabled: true|false``; env ``MIA_USER_RULES_OVERRIDE``). Read once when the
engine starts: after a change, ``sudo systemctl restart mia-collector``.

OFF (or a refused file): :func:`attach` installs nothing on the engine (``Engine.bar_hook`` stays None, so the hook in
``_dispatch`` is skipped), opens no database and evaluates nothing; the endpoint answers ``{"enabled": false}``.
ON: closed candles are evaluated and every trigger is written to the shadow log only. Rules never create an alert, an
inbox item, an idea or an order: this package holds no reference to the gateway or the Orchestrator.

Read the log: ``GET http://127.0.0.1:8005/user-rules/shadow?date=YYYY-MM-DD`` (alias
``/api/signal-engine/user-rules/shadow``).
"""
from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Optional

from .loader import LABEL, UserRulesError, load

log = logging.getLogger("signal_engine.user_rules")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _emit(event: str, **fields) -> None:
    log.info(event, extra={"athena_event": event, "athena_fields": fields})


class Feature:
    """What attach() decided; the endpoint reads it."""

    def __init__(self, runtime=None, error: Optional[str] = None, ruleset=None):
        self.runtime = runtime
        self.error = error
        self.ruleset = ruleset

    @property
    def enabled(self) -> bool:
        return self.runtime is not None

    def payload(self, day: Optional[str], rule_id: Optional[str] = None, limit: int = 500) -> dict:
        if self.runtime is None:
            out: dict = {"enabled": False}
            if self.error:
                out["error"] = self.error
            return out
        rs = self.ruleset
        rows = self.runtime.store.rows(day, rule_id, limit)
        return {"enabled": True, "mode": "SHADOW", "owner": "user", "advisory": True, "label": LABEL,
                "note": "Shadow forward-test of the user's rules: no alert, no inbox item, no order. UNPROVEN (T-634).",
                "switch": {"file": rs.path, "key": "user_rules.enabled", "source": rs.enabled_source,
                           "restart_needed": "sudo systemctl restart mia-collector"},
                "rule_file_hash": rs.file_hash, "session": day,
                "rules": [{"id": r.id, "name": r.name, "instrument": r.instrument, "check_on": r.check_on,
                           "active_hours": [r.active_from, r.active_to], "cooldown_minutes": r.cooldown_minutes,
                           "max_per_day": r.max_per_day, "exits": {"stop_atr": r.exits.stop_atr,
                                                                   "targets_atr": list(r.exits.targets_atr),
                                                                   "time_exit": r.exits.time_exit},
                           "rule_hash": r.rule_hash} for r in rs.rules],
                "diagnostics": self.runtime.diagnostics(), "count": len(rows), "rows": rows}


def build(engine, *, path: Optional[Path] = None, override_path: Optional[Path] = None, sync_writes: bool = False,
          db_path: Optional[Path] = None, history=None) -> Feature:
    """Load the switch and rules; when ON, create the runtime and install ``engine.bar_hook``. Never raises."""
    try:
        rs = load(path, override_path)
    except UserRulesError as exc:
        _emit("user_rules_refused", problems=exc.problems[:10])
        return Feature(error=str(exc))
    if not rs.enabled:
        return Feature(ruleset=rs)
    if engine is None or getattr(engine, "disabled", True) or not rs.rules:
        return Feature(ruleset=rs, error="switched on, but the signal engine is disabled or no rule is enabled")
    from .runtime import UserRulesRuntime
    from .store import ShadowStore
    try:
        store = ShadowStore(db_path or (engine.cfg.data_root / "state" / "engine.sqlite3"))
    except Exception as exc:
        _emit("user_rules_store_unavailable", error=type(exc).__name__)
        return Feature(ruleset=rs, error=f"STORAGE_UNAVAILABLE: {type(exc).__name__}")
    rt = UserRulesRuntime(rs, store, now=engine.now, sync_writes=sync_writes, history=history)
    engine.bar_hook = rt.on_dispatch
    _emit("user_rules_enabled", rules=[r.id for r in rs.rules], source=rs.enabled_source, mode="SHADOW")
    return Feature(runtime=rt, ruleset=rs)


def register_routes(app, feature: Feature) -> None:
    """Read-only GET endpoints on the engine app (loopback :8005)."""
    from fastapi import Query
    from fastapi.responses import JSONResponse

    async def shadow(date: Optional[str] = Query(default=None), rule: Optional[str] = Query(default=None),
                     limit: int = Query(default=500, ge=1, le=5000)):
        if date is not None and not _DATE_RE.fullmatch(date):
            return JSONResponse(status_code=422, content={"error": "INVALID_DATE", "detail": "date must be YYYY-MM-DD"})
        if rule is not None and not re.fullmatch(r"[a-z0-9_]{1,64}", rule):
            return JSONResponse(status_code=422, content={"error": "INVALID_RULE"})
        if not feature.enabled:
            return feature.payload(None)
        if date is None:
            from .evaluator import IST
            date = feature.runtime.now().astimezone(IST).date().isoformat()
        return await asyncio.to_thread(feature.payload, date, rule, limit)

    for path in ("/user-rules/shadow", "/api/signal-engine/user-rules/shadow"):
        app.add_api_route(path, shadow, methods=["GET"])


def attach(engine, app) -> Feature:
    """Wire the feature into a running service (called once from service.serve). OFF -> nothing but the endpoint."""
    try:
        feature = build(engine)
        register_routes(app, feature)
    except Exception as exc:                 # the feature must never stop the engine from serving
        _emit("user_rules_attach_failed", error=type(exc).__name__)
        if engine is not None:
            engine.bar_hook = None
        return Feature(error=f"ATTACH_FAILED: {type(exc).__name__}")
    if feature.enabled:
        try:
            asyncio.get_running_loop().create_task(feature.runtime.finalize_loop(), name="user_rules_finalize")
        except RuntimeError:
            pass
    return feature
