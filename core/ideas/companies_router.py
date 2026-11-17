"""GET /api/ideas/companies and /api/ideas/companies/{symbol} (T-3801, Research > Companies; owner only at the front
door): the company research store as it is today (fundamentals.view, the jobs-owned store read-only), with the two
after-close jobs that fill it, when they last ran and run next, and what the config waits on from the owner.
Information only: never advice, a gate or an order."""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Callable

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

ROUTE = "/api/ideas/companies"
JOBS = {"fundamentals_refresh": ("Company filings refresh",
                                 "reads the watchlist companies' new exchange filings (and their investor-relations pages "
                                 "once named) and has the AI pull out results and order figures"),
        "fundamentals_news": ("Facts from stored news",
                              "has the AI pull facts out of the stored news of your watch names (holdings and today's ideas)")}
LABEL = "INFORMATION ONLY"
WHY_EMPTY = {"NO_STORE": "The company research store does not exist yet: neither job has stored anything on this machine.",
             "EMPTY": "The company research store holds no company yet."}


def _needs(config_of: Callable[[], dict]) -> list[str]:
    from fundamentals.view import owner_needs
    try:
        return owner_needs(config_of())
    except (OSError, ValueError) as exc:
        _log.warning("companies_config_unreadable error=%s", type(exc).__name__)
        return ["The company research settings could not be read now."]


def list_view(listing: dict, statuses: list[dict], needs: list[str]) -> dict:
    jobs = [{**s, "name": JOBS.get(s["job"], (s["job"], ""))[0], "does": JOBS.get(s["job"], ("", ""))[1]} for s in statuses]
    base = {"label": LABEL, "jobs": jobs, "owner_needs": needs, "sources_disabled": listing.get("sources_disabled") or []}
    if listing["state"] != "OK":
        return {**base, "state": "EMPTY", "reason": WHY_EMPTY[listing["state"]], "companies": []}
    return {**base, "state": "OK", "companies": listing["companies"]}


def build_router(path: Path | str | None = None, now: Callable[[], datetime] | None = None,
                 status_of: Callable[[str, datetime], dict] | None = None, config_of: Callable[[], dict] | None = None):
    from fastapi import APIRouter, Path as PathParam
    import fundamentals.view as fview
    from fundamentals.config import load_config
    router = APIRouter()

    @router.get(ROUTE)
    def companies() -> dict:
        from ideas import clock as clk
        from ideas.research_job_status import job_status
        at = (now or clk.now)()
        statuses = [(status_of or job_status)(job, at) for job in JOBS]
        try:
            return list_view(fview.companies(path), statuses, _needs(config_of or load_config))
        except Exception as exc:  # noqa: BLE001 - display read: unreadable is said, never an empty list
            _log.warning("companies_unreadable error=%s", type(exc).__name__)
            return {"label": LABEL, "state": "UNAVAILABLE", "companies": [], "jobs": list_view({"state": "EMPTY"}, statuses, [])["jobs"], "owner_needs": [],
                    "reason": "The company research store could not be read now."}

    @router.get(ROUTE + "/{symbol}")
    def company(symbol: str = PathParam(..., max_length=40, pattern=r"^[A-Za-z0-9&_.-]{1,40}$")) -> dict:
        try:
            return {"label": LABEL, **fview.company(symbol, path)}
        except Exception as exc:  # noqa: BLE001 - display read: unreadable is said
            _log.warning("company_unreadable error=%s", type(exc).__name__)
            return {"label": LABEL, "state": "UNAVAILABLE",
                    "reason": "The company research store could not be read now."}
    return router
