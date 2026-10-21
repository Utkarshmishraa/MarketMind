"""T-1242 / T-1245: HTTP for the user's own strategies on the Backtest page (RESEARCH / USER only).

The decisions service serves the Backtest page (/api/orchestrator/backtest/*), so it owns these routes. They read
and write ONLY the strategy_lab user store (strategy_lab/user_store.py): this module imports nothing of the idea
pipeline, alerts, inbox, Desk, signal engine or Tracker (tests/ops/test_user_strategies_no_live_path.py).

Read: list, catalogue, results. Write: save (a new immutable version), activate, deactivate. Writes pass the global
cross-site guard (market_observability.web_guard) like every other POST; the page offers them on this PC only.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from strategy_lab.user_spec import LABEL, UserSpecError, catalogue, load_bounds
from strategy_lab.user_store import ActiveLimitError, UserStrategyStore

PREFIX = "/api/orchestrator/strategy-lab/user-strategies"


class SaveBody(BaseModel):
    spec: dict[str, Any]
    strategy_id: Optional[str] = Field(default=None, max_length=40)


def build_router(store: UserStrategyStore | None = None) -> APIRouter:
    router = APIRouter()
    holder: dict = {"store": store}

    def _store() -> UserStrategyStore:
        if holder["store"] is None:
            holder["store"] = UserStrategyStore()
        return holder["store"]

    @router.get(PREFIX)
    def list_strategies():
        items = _store().list()
        return {"label": LABEL, "strategies": items, "active": sum(s["active"] for s in items),
                "max_active": load_bounds().max_active}

    @router.get(PREFIX + "/catalogue")
    def strategy_catalogue():
        return catalogue()

    @router.get(PREFIX + "/results")
    def results(strategy_id: Optional[str] = Query(default=None, max_length=40), limit: int = Query(30, ge=1, le=200)):
        return {"label": LABEL, "runs": _store().runs(strategy_id, limit),
                "note": "Development-split replay of your own rules. Never ranked against the approved families, "
                        "never an alert or a trade."}

    @router.post(PREFIX, status_code=201)
    def save(body: SaveBody):
        try:
            return _store().save(body.spec, body.strategy_id)
        except UserSpecError as exc:
            raise HTTPException(422, {"message": "strategy refused", "problems": exc.problems}) from None
        except KeyError:
            raise HTTPException(404, "unknown strategy") from None

    def _set(strategy_id: str, active: bool):
        try:
            return _store().set_active(strategy_id, active)
        except KeyError:
            raise HTTPException(404, "unknown strategy") from None
        except ActiveLimitError as exc:
            raise HTTPException(409, str(exc)) from None

    @router.post(PREFIX + "/{strategy_id}/activate")
    def activate(strategy_id: str):
        return _set(strategy_id, True)

    @router.post(PREFIX + "/{strategy_id}/deactivate")
    def deactivate(strategy_id: str):
        return _set(strategy_id, False)

    return router
