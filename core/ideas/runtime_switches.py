"""T-2430 (owner 31 Oct 2026): the live option-bar switches the owner flips in session, with no deploy.

The deploy freeze (08:15-15:45 on trading days) refuses config changes and the hotfix lane refuses ``core/config/``, so
the two live data-path switches of the fast pass are owner-adjustable at runtime, like the alerts-per-day cap and the
daily-loss limit (the same ``ui_prefs`` store, newest row wins, shared by every device):

* ``option_bars_source`` (``kite_history`` | ``measure`` | ``stream``): where option contracts' 1-minute bars come
  from (``ideas.bar_source.option_bars_source``, the one reader);
* ``option_bars_lease_picks`` (on / off): whether the fast pass subscribes the contracts it picks
  (``ideas.ideas.stream_leases.pick_lease_max``, the one reader);
* ``ai_hidden`` (on / off; T-1082, owner 1 Nov 2026): hide every AI element of the trader's pages for a client demo.
  Read only by the web app (``core/web/lib/ai-visibility.js``); decisions ignore it. Default off: AI shows as usual.

``core/config/ideas.yaml`` holds the default; an owner-set value wins. ``apply`` lays the owner's values over the ideas
params (``IdeasService.params``), so both readers see the effective value without a second reader; every pass calls
``refresh`` first (one SQLite read, off the event loop) and a save updates the snapshot at once, so a flip applies on
the next pass with no restart. Each row records the value, who set it, when, and the value it replaced.

Writes: GET/POST /api/ideas/ui-prefs/switches[/{name}]. The POST is behind the service token (app-wide guard, T-1190)
and the web proxy's owner marker (``from_this_pc``: set only for the owner's writes, T-1768); a viewer reads, never
writes. Nothing here places, modifies or cancels an order, approves or sizes anything.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from ideas import clock as clk
from ideas.ideas.params import load_params

PREF_PREFIX = "switch."
CHOICES: dict[str, tuple] = {
    "option_bars_source": ("kite_history", "measure", "stream"),
    "option_bars_lease_picks": (True, False),
    "ai_hidden": (True, False),   # T-1082
}
ON_OFF = frozenset(name for name, choices in CHOICES.items() if choices == (True, False))
FILE = "core/config/ideas.yaml"
_log = logging.getLogger(__name__)
_state: dict[str, Any] = {"repo": None, "rows": {}}


def bind(repo) -> None:
    """The live app's settings store (core/ideas/api.py). Unbound (tests, sandbox and replay runs): no override."""
    _state["repo"], _state["rows"] = repo, {}


def _parse(name: str, value: Any) -> Any:
    """The stored form of ``value`` for switch ``name``; ValueError for anything not one of its choices."""
    if name in ON_OFF:
        text = str(value).strip().lower()
        if value is True or text in ("true", "on"):
            return True
        if value is False or text in ("false", "off"):
            return False
        raise ValueError("value must be on or off")
    text = str(value or "").strip().lower()
    if text not in CHOICES[name]:
        raise ValueError(f"value must be one of {', '.join(CHOICES[name])}")
    return text


def _read_rows(repo) -> dict[str, dict]:
    """The newest owner row of each switch: {name: {value, set_at, set_by, previous}}; a bad row is logged, not used."""
    out: dict[str, dict] = {}
    with repo.connect() as c:
        for name in CHOICES:
            row = c.execute("SELECT value, set_at, source FROM ui_prefs WHERE pref=? ORDER BY id DESC LIMIT 1",
                            (PREF_PREFIX + name,)).fetchone()
            if row is None:
                continue
            try:
                stored = json.loads(row["value"])
                out[name] = {"value": _parse(name, stored["value"]), "set_at": row["set_at"],
                             "set_by": row["source"], "previous": stored.get("previous")}
            except (TypeError, ValueError, KeyError):   # never written by set_switch: the yaml default applies
                _log.warning("runtime_switch_row_invalid switch=%s using=%s", name, FILE)
    return out


async def refresh() -> None:
    """Re-read the owner's values (each pass, before it reads its params). An unreadable store keeps the last good
    snapshot: a pass never fails on it."""
    repo = _state["repo"]
    if repo is None:
        return
    try:
        _state["rows"] = await asyncio.to_thread(_read_rows, repo)
    except Exception as exc:   # noqa: BLE001 - the last values read stay in force; the yaml default if none was ever read
        _log.warning("runtime_switches_unreadable error=%s kept=%s", type(exc).__name__, sorted(_state["rows"]))


def apply(params: dict) -> dict:
    """``params`` (the caller's own copy) with the owner's values laid over the yaml defaults."""
    for name, row in _state["rows"].items():
        params[name] = row["value"]
    return params


def view(defaults: dict | None = None) -> dict:
    """Each switch: {value, source, default, set_at, set_by, previous, choices} (``source`` owner or the yaml file)."""
    defaults = load_params() if defaults is None else defaults
    out = {}
    for name, choices in CHOICES.items():
        row = _state["rows"].get(name)
        default = defaults.get(name)
        out[name] = {"value": row["value"] if row else default, "default": default,
                     "source": "owner (System > Every setting)" if row else FILE,
                     "set_at": row and row["set_at"], "set_by": row and row["set_by"],
                     "previous": row and row["previous"], "choices": list(choices)}
    return out


def set_switch(repo, name: str, value: Any, by: str) -> dict:
    """Store the owner's value of ``name`` (with who, when and the value it replaced); the snapshot follows at once."""
    if name not in CHOICES:
        raise KeyError(name)
    stored = _parse(name, value)
    _state["rows"] = _read_rows(repo)
    previous = view()[name]["value"]
    with repo.connect() as c:
        c.execute("INSERT INTO ui_prefs (pref, value, set_at, source) VALUES (?, ?, ?, ?)",
                  (PREF_PREFIX + name, json.dumps({"value": stored, "previous": previous}), clk.now().isoformat(),
                   by[:40]))
    _state["rows"] = _read_rows(repo)
    return view()[name]


def build_router(repo) -> APIRouter:
    bind(repo)
    router = APIRouter()

    @router.get("/api/ideas/ui-prefs/switches")
    async def switches():
        """The live switches: the effective value, its source, and who changed it when. T-1082: re-read first, so a
        page reads the owner's value even before the first pass after a restart (off-market no pass may run)."""
        await refresh()
        return {"switches": await asyncio.to_thread(view), "applies": "on the next pass (within a minute), no deploy"}

    @router.post("/api/ideas/ui-prefs/switches/{name}")
    async def set_one(name: str, request: Request, body: dict = Body(...)):
        from shared.observability.service_token import VIEW_ONLY_REFUSAL, from_this_pc
        if not from_this_pc(request.headers):
            raise HTTPException(403, VIEW_ONLY_REFUSAL)
        if name not in CHOICES:
            raise HTTPException(404, f"no switch {name}")
        by = "owner via Tailscale" if request.headers.get("tailscale-user-login") else "owner on this PC"
        try:
            return await asyncio.to_thread(set_switch, repo, name, body.get("value"), by)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    return router
