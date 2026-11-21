"""The System page's parts and views: which existing read each part is, when it changes, and which view shows it.

Each part is the service's own read, asked in process (its route, caches and rules unchanged), so this file holds no
second copy of any rule. The fingerprints are what tells a part its data changed:
  jobs      the scheduler state file, the after-close chain summary, the newest batch or worker incident, the ban list
            of today (a job's end writes one of them), and the IST day
  storage   the host's storage survey file (sizes every 6 h; copies and free space every minute)
  others    their own max age (the board's services and Kite login, the slow list, data collection, reliability)
The broker's job list (news, fill capture) is read from the broker inside the stack. A LOCAL part has no route of its
own: ``strategies`` (System > Strategies) is built in process from its sources (system_view.strategies), and
``readiness`` (T-3509, System > Health and the morning go / no-go) from the board, the data-collection stream facts and
the services' /health/ready bodies (system_view.readiness).
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx

from ideas.system_view.prepared import Part, Prepared
# a prepared build is the service's own cache build, no user's wait: tagged like the start-up warm so the read-time
# judgements (slow list, restart measure) leave it out
from shared.observability.client import STARTUP_WARM_CALLER as BUILD_CALLER

# the views and their parts (the page reads one view per tab)
VIEWS: dict[str, tuple[str, ...]] = {
    "health": ("board", "collection", "reliability", "restarts", "jobs", "storage", "readiness"),
    "readiness": ("readiness",),   # T-3509: the staged readiness alone (the morning go / no-go reads it)
    "jobs": ("jobs", "server_jobs"),
    "storage": ("storage",),
    "kite": ("board",),
    "settings": ("settings", "test_mode", "engine", "alert_cap", "day_loss", "switches", "jobs", "session_today"),
    "strategies": ("strategies",),
}
# parts built in process from their own reads (no route): part -> max age in seconds
LOCAL: dict[str, float] = {
    "strategies": 30.0,   # the options lane's strategies (system_view.strategies): collector, lane log, registries
    "readiness": 15.0,    # T-3509: the staged readiness (system_view.readiness): board, stream, /health/ready bodies
}

# part -> (in-process path, max age in seconds); "server:" paths are the broker's
ROUTES: dict[str, tuple[str, float]] = {
    "board": ("/api/ideas/operations/board", 15.0),
    "collection": ("/api/ideas/operations/data-collection", 60.0),
    "reliability": ("/api/ideas/operations/reliability", 120.0),
    "restarts": ("/api/ideas/system/restart", 30.0),
    "jobs": ("/api/ideas/batch-health", 600.0),
    "server_jobs": ("server:/operations/batches", 60.0),
    "storage": ("/api/ideas/operations/storage", 300.0),
    "settings": ("/api/ideas/settings-overview", 300.0),
    "test_mode": ("/api/ideas/test-mode", 120.0),
    "engine": ("/api/ideas/signal-engine", 120.0),
    "alert_cap": ("/api/ideas/ui-prefs/alert-cap", 60.0),
    "day_loss": ("/api/ideas/ui-prefs/day-loss", 60.0),
    "switches": ("/api/ideas/ui-prefs/switches", 30.0),
    "session_today": ("server:/session/today", 60.0),
}
# the quick parts the owner changes from the page (a switch, a limit, a restart request, a Kite login): the page asks
# for them again at once after its own write; every other part waits for its data to change
REBUILDABLE = frozenset({"switches", "alert_cap", "day_loss", "restarts", "board"})
SERVER_TIMEOUT_S = 6.0


def mtime(path: str | os.PathLike | None) -> int | None:
    try:
        return os.stat(path).st_mtime_ns if path else None
    except OSError:
        return None


def loopback_json(app: Any, path: str) -> Callable[[], Awaitable[Any]]:
    """One in-process GET of this service's own route; a non-200 answer is a failed build with its status."""
    from ideas.loopback_url import service_client

    async def read() -> Any:
        async with service_client(None, transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as http:
            response = await http.get(path, headers={"X-MarketMind-Caller": BUILD_CALLER})
        if response.status_code != 200:
            raise RuntimeError(f"HTTP {response.status_code}")
        return response.json()
    return read


def server_json(path: str, http_get: Callable | None = None) -> Callable[[], Awaitable[Any]]:
    from ideas import ops_board
    from ideas.server_address import broker_base_url

    async def read() -> Any:
        code, body = await (http_get or ops_board._http_get)(f"{broker_base_url()}{path}", {}, SERVER_TIMEOUT_S)
        if code != 200 or body is None:
            raise RuntimeError(f"the MarketMind server answered HTTP {code}")
        return body
    return read


def jobs_fingerprint(operations: Any = None, ban_store: Any = None) -> Callable[[], tuple]:
    """What changes when a job ends (batch_health.state_fingerprint: the one reader of the jobs' state files)."""
    from ideas import batch_health
    return lambda: batch_health.state_fingerprint(operations, ban_store)


def storage_fingerprint(state_dir: str | None = None) -> Callable[[], Any]:
    path = Path(state_dir or os.getenv("MARKETMIND_STATE_DIR", "/var/lib/marketmind")) / "storage.json"
    return lambda: mtime(path)


def system_parts(app: Any, *, operations: Any = None, ban_store: Any = None, idea_store: Any = None,
                 tracker_url: str | None = None) -> Prepared:
    """The prepared System views of this service (wired in api.py)."""
    from ideas.system_view import readiness, strategies
    marks = {"jobs": jobs_fingerprint(operations, ban_store), "storage": storage_fingerprint()}
    parts = []
    for name, (path, max_age) in ROUTES.items():
        build = server_json(path.removeprefix("server:")) if path.startswith("server:") else loopback_json(app, path)
        parts.append(Part(name, build, max_age, marks.get(name)))
    local = {"strategies": strategies.reader(idea_store), "readiness": readiness.reader(app, tracker_url=tracker_url)}
    parts += [Part(name, local[name], max_age) for name, max_age in LOCAL.items()]
    return Prepared(parts, VIEWS, rebuildable=REBUILDABLE)
