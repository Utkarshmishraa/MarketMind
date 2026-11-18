"""T-2430 (owner 31 Oct 2026): the live option-bar switches the owner flips in session, with no deploy.

A config change goes live only through a gated deploy (in session it restarts the services that read the file), so
the two live data-path switches of the fast pass are owner-adjustable at runtime with no deploy, like the alerts-per-day cap and the
daily-loss limit (the same ``ui_prefs`` store, newest row wins, shared by every device):

* ``option_bars_source`` (``kite_history`` | ``measure`` | ``stream``): where option contracts' 1-minute bars come
  from (``ideas.bar_source.option_bars_source``, the one reader);
* ``option_bars_lease_picks`` (on / off): whether the fast pass subscribes the contracts it picks
  (``ideas.ideas.stream_leases.pick_lease_max``, the one reader);
* ``ai_hidden`` (on / off; T-1082, owner 1 Nov 2026): hide every AI element of the trader's pages for a client demo.
  Read only by the web app (``core/web/lib/ai-visibility.ts``); decisions ignore it. Default off: AI shows as usual.

* ``scenario.<ID>`` (on / off; T-3299 MM-MVP-003 + 029): one per entry of ``option_lane.scenarios.entries`` (B1, R, B2,
  ..., T1), laid over that entry's ``enabled`` before ``option_lane.scenarios.registry.load`` reads it (every reader of
  the lane goes through ``apply``). Owner decision 12 Nov 2026 18:45: "OFF only in session" -- a scenario can be
  switched OFF at any time; switching it ON is refused inside the change freeze (``shared.session.change_freeze``: the
  deploy/ops.conf FREEZE_START / FREEZE_END window on a trading day, never a time written here) and allowed after.
  The switch is recorded apart from the scenario's content, so it never changes the scenario's config hash. Fail
  closed: an unreadable store or a bad row gives the config value, so a scenario the config has OFF is never turned
  on by a broken store.
* ``strategy.<FAMILY>`` (on / off; T-3426, owner 13 Nov 2026 00:00): one per live My strategy of config/my_strategies.yaml
  (MY_<ID>), laid over the setup's live flag by ``my_strategies.load`` (every live reader of the setups goes through it), so
  an OFF setup fires no alert and gets no priority. The scenarios' rule applies: OFF at any time, ON only outside the change
  freeze. The setup file is unchanged. An unreadable store keeps the last good values (a setup the owner switched OFF stays
  off). A research rule has no switch here: it never raises an alert (CLAUDE.md: a rule goes live only once certified and
  approved), the Backtest page says so on its row.

* ``kite.<id>`` (on / off; T-3418, owner 12 Nov 2026): one per read-only Kite reader the Kite API list marks
  ``switch: true`` (core/config/kite_api_catalogue.yaml via shared.contracts.kite_api_catalogue: charges, basket margin,
  auctions, alerts, continuous history). Default on (the readers are in use). OFF: market-data does not call that
  reader and answers "switched off" (market_data/kite_switches.py reads GET /api/ideas/ui-prefs/switches). An order,
  GTT, alert or position change has no switch: the catalogue refuses one.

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
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

import shared.session
from ideas import clock as clk
from shared.contracts.ideas_params import load_params
from shared.contracts import kite_api_catalogue

PREF_PREFIX = "switch."
CHOICES: dict[str, tuple] = {
    "option_bars_source": ("kite_history", "measure", "stream"),
    "option_bars_lease_picks": (True, False),
    "ai_hidden": (True, False),   # T-1082
}
ON_OFF = frozenset(name for name, choices in CHOICES.items() if choices == (True, False))
SCENARIO_PREFIX = "scenario."   # T-3299: scenario.<ID>, one per option_lane.scenarios entry (on / off)
STRATEGY_PREFIX = "strategy."   # T-3426: strategy.<FAMILY>, one per live My strategy (on / off)
ON_AFTER_FREEZE = (SCENARIO_PREFIX, STRATEGY_PREFIX)   # owner 12 Nov 2026 18:45 "OFF only in session", applied to both
FILE = "core/config/ideas.yaml"
_log = logging.getLogger(__name__)
_state: dict[str, Any] = {"repo": None, "rows": {}}


def bind(repo) -> None:
    """The live app's settings store (core/ideas/api.py). Unbound (tests, sandbox and replay runs): no override."""
    _state["repo"], _state["rows"] = repo, {}


class SwitchRefused(Exception):
    """A valid value the switch may not take now (a scenario switched ON inside the change freeze); says why."""


def _entries(params: dict | None) -> dict:
    """option_lane.scenarios.entries of ``params`` (only the entries written as a block); {} when absent."""
    lane = (params or {}).get("option_lane")
    block = lane.get("scenarios") if isinstance(lane, dict) else None
    entries = block.get("entries") if isinstance(block, dict) else None
    return {sid: e for sid, e in entries.items() if isinstance(e, dict)} if isinstance(entries, dict) else {}


def scenario_names(params: dict | None = None) -> list[str]:
    """The scenario switches the config offers: scenario.<ID> for each option_lane.scenarios entry."""
    return [SCENARIO_PREFIX + sid for sid in _entries(load_params() if params is None else params)]


def kite_names() -> list[str]:
    """T-3418: kite.<id> for each Kite reader the Kite API list gives an owner switch."""
    return [kite_api_catalogue.SWITCH_PREFIX + rid for rid in kite_api_catalogue.switch_ids()]



def strategy_names() -> list[str]:
    """T-3426: the My strategy switches: strategy.<FAMILY> for each live setup of config/my_strategies.yaml."""
    from ideas.ideas import my_strategies as my   # the setups file's one reader (it reads the owner's values from here)
    return [STRATEGY_PREFIX + s.family for s in my.parse_file().strategies]


def _names() -> list[str]:
    return [*CHOICES, *scenario_names(), *strategy_names(), *kite_names()]


def _on_off_switch(name: str) -> bool:
    return name in ON_OFF or name.startswith(ON_AFTER_FREEZE) or name.startswith(kite_api_catalogue.SWITCH_PREFIX)


def strategy_on(family: str, configured: bool) -> bool:
    """T-3426: the owner's value of strategy.<family> when one is stored, else ``configured`` (the setups file's)."""
    row = _state["rows"].get(STRATEGY_PREFIX + family)
    return row["value"] if row and row["value"] in (True, False) else configured


def _parse(name: str, value: Any) -> Any:
    """The stored form of ``value`` for switch ``name``; ValueError for anything not one of its choices."""
    if _on_off_switch(name):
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
    names = _names()
    with repo.connect() as c:
        for name in names:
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
        # T-3299 fail closed: the scenario switches drop to the config value (a scenario the config has OFF is never
        # kept on by a store that cannot be read); the option-bar switches keep their last good value as before
        _state["rows"] = {n: r for n, r in _state["rows"].items() if not n.startswith(SCENARIO_PREFIX)}
        _log.warning("runtime_switches_unreadable error=%s kept=%s", type(exc).__name__, sorted(_state["rows"]))


def apply(params: dict) -> dict:
    """``params`` (the caller's own copy) with the owner's values laid over the yaml defaults. A scenario switch sets
    ``enabled`` of its option_lane.scenarios entry (copied, never the caller's nested dicts) before registry.load reads
    it; a switch whose entry the config no longer has is ignored."""
    for name, row in _state["rows"].items():
        if name.startswith(kite_api_catalogue.SWITCH_PREFIX):   # T-3418: read by market-data, not a decisions param
            continue
        if name in CHOICES:
            params[name] = row["value"]
            continue
        if not name.startswith(SCENARIO_PREFIX):   # T-3426: a strategy switch is read by my_strategies.load, not a param
            continue
        sid, entries = name[len(SCENARIO_PREFIX):], _entries(params)
        if sid not in entries or row["value"] not in (True, False):
            continue
        lane = params["option_lane"]
        block = lane["scenarios"]
        params["option_lane"] = {**lane, "scenarios": {**block, "entries": {
            **block["entries"], sid: {**entries[sid], "enabled": row["value"]}}}}
    return params


def view(defaults: dict | None = None) -> dict:
    """Each switch: {value, source, default, set_at, set_by, previous, choices} (``source`` owner or the yaml file)."""
    defaults = load_params() if defaults is None else defaults
    out = {}

    def one(name: str, default: Any, choices) -> dict:
        row = _state["rows"].get(name)
        return {"value": row["value"] if row else default, "default": default,
                "source": "owner (System > Every setting)" if row else FILE,
                "set_at": row and row["set_at"], "set_by": row and row["set_by"],
                "previous": row and row["previous"], "choices": list(choices)}

    for name, choices in CHOICES.items():
        out[name] = one(name, defaults.get(name), choices)
    for sid, entry in _entries(defaults).items():   # T-3299: one on / off switch per option-lane scenario
        out[SCENARIO_PREFIX + sid] = {**one(SCENARIO_PREFIX + sid, entry.get("enabled") is True, (True, False)),
                                      "kind": "scenario", "scenario_id": sid, "label": str(entry.get("name") or sid),
                                      "maturity": entry.get("maturity")}
    for name in kite_names():   # T-3418: one on / off switch per switchable Kite reader, default on
        out[name] = {**one(name, True, (True, False)), "kind": "kite_api",
                     "row_id": name[len(kite_api_catalogue.SWITCH_PREFIX):]}
    from ideas.ideas import my_strategies as my
    for s in my.parse_file().strategies:   # T-3426: one on / off switch per live My strategy
        out[STRATEGY_PREFIX + s.family] = {**one(STRATEGY_PREFIX + s.family, s.enabled, (True, False)), "kind": "strategy",
                                           "family": s.family, "label": s.name}
    return out


def on_refusal(at: datetime, what: str = "A scenario") -> str | None:
    """Why a scenario (T-3426: or a My strategy) may not be switched ON at ``at``, else None. Owner decision 12 Nov 2026
    18:45: "OFF only in session" -- ON is refused inside the change freeze (shared.session.change_freeze: deploy/ops.conf
    FREEZE_START / FREEZE_END on a trading day; an unverified day is held, fail closed) and allowed after."""
    frozen = shared.session.change_freeze(at)
    if not frozen["held"]:
        return None
    return (f"{what} can be switched on only outside market hours: the change freeze runs {frozen['start']}-"
            f"{frozen['end']} IST today ({frozen['clock']} IST now). Switching off works at any time; switch it on "
            f"after {frozen['end']} IST.")


def set_switch(repo, name: str, value: Any, by: str) -> dict:
    """Store the owner's value of ``name`` (with who, when and the value it replaced); the snapshot follows at once."""
    if name not in _names():
        raise KeyError(name)
    stored = _parse(name, value)
    if name.startswith(ON_AFTER_FREEZE) and stored is True:   # "OFF only in session" (owner 12 Nov 2026 18:45)
        why = on_refusal(clk.now(), "A scenario" if name.startswith(SCENARIO_PREFIX) else "A strategy")
        if why:
            raise SwitchRefused(why)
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
        if name not in await asyncio.to_thread(_names):
            raise HTTPException(404, f"no switch {name}")
        by = "owner via Tailscale" if request.headers.get("tailscale-user-login") else "owner on this PC"
        try:
            return await asyncio.to_thread(set_switch, repo, name, body.get("value"), by)
        except SwitchRefused as exc:   # T-3299 / T-3426: a scenario or setup switched ON in the change freeze, in plain words
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    return router
