"""T-4230 (from T-4219): a stock's NSE industry from the broker's NIFTY 500 member list, read once a day, for the one
event-scope rule (``event_risk.moves_name``). Shared by the trades service (Portfolio risk, the carry check, the strategy
workbench) and the ideas service (the Desk strategy ideas' event lines), so neither keeps its own copy.

Read-only HTTP GET of the broker's member list (no Kite call). A name whose industry is not known (an index, a name
not on the list, a read that failed) answers None, so no event is ever cut on doubt; a failed read is never kept and is
asked again on the next call."""
from __future__ import annotations

import os

from datetime import date

import httpx

LIST_NAME = "NIFTY 500"


class IndustryMembers:
    def __init__(self) -> None:
        self.day: str | None = None
        self.by_symbol: dict[str, str] = {}

    def clear(self) -> None:
        self.day, self.by_symbol = None, {}

    def of(self, root: str, today: date, base_url: str, timeout: float, list_name: str = LIST_NAME) -> str | None:
        """The NSE industry of ``root`` on ``today``'s member list, or None (not known: nothing is cut on doubt)."""
        if self.day != today.isoformat():
            try:
                got = httpx.get(f"{base_url.rstrip('/')}/kite/dashboard/members", params={"symbol": list_name}, timeout=timeout)
                members = got.json().get("members") if got.status_code == 200 else None
            except (httpx.HTTPError, ValueError, AttributeError):
                members = None
            if not members:
                return None
            self.day = today.isoformat()
            self.by_symbol = {str(m.get("symbol") or "").upper(): m.get("sector")
                              for m in members if isinstance(m, dict) and m.get("sector")}
        return self.by_symbol.get(str(root or "").upper())


def broker_base_url() -> str:
    """The broker service's internal address (the one place that builds it for the ideas service; docker network aware)."""
    docker = os.getenv("MARKETMIND_DOCKER_NETWORK") == "1"
    return (os.getenv("SERVER_INTERNAL_URL") or ("http://broker:8000" if docker else "http://127.0.0.1:8000")).rstrip("/")
