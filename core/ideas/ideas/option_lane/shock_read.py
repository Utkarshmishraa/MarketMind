"""T-3704: the lane's reads for its shock source (option_lane/shock.py; split out of runner.py to keep each lane module
small, as qualify_read.py): the settings, failing closed, and this close's shock triggers from the Next up scanner's
shocks of the session, with only the shocked names' 1-minute bars read."""
from __future__ import annotations

import logging
from datetime import date, datetime

from ideas.ideas.option_lane import shock
from ideas.ideas.option_lane.types import LaneDeps

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability


def settings(params: dict) -> dict | None:
    """option_lane.shock (shock.settings); an invalid block is logged and the source does nothing (fails closed): the
    rest of the lane is never stopped by it."""
    try:
        return shock.settings(params)
    except shock.ShockConfigError as exc:
        _log.warning("option_lane_shock_invalid error=%s", exc)
        return None


async def lane_triggers(deps: LaneDeps, scfg: dict, day: date, at: datetime, win, done: dict,
                        read) -> list:
    """T-3704: this close's shock triggers (shock.triggers) from the scanner's shocks of the session, whether or not a
    level row watches the same stock (owner 11 Dec 2026: every F&O stock has a level row, and a shock is its own event;
    two alerts on one contract join, option_lane/agree.py). Only the shocked names' 1-minute
    bars are read (the band-freeze test) by ``read`` (runner._bars_of: the lane's own bar path; a series that cannot
    be read is left out, so it is never held on it)."""
    seen = {k: v for k, v in (deps.shock(day) or {}).items() if v}
    if not seen:
        return []
    minutes = await read(deps, sorted({v[0].token for v in seen.values()}), win.opened)
    found, held = shock.triggers(seen, minutes, done, day, at, win, scfg)
    if held:
        _log.info("option_lane_shock_held_at_band close=%s names=%s", at.isoformat(), ",".join(held))
    return found
