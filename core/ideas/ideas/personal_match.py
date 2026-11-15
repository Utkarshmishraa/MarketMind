"""T-861: which of a session's ideas the user actually traded, derived from the Trade Tracker's personal positions.

Links were recorded only when a card was approved (that writer is retired, T-2784), and on 16 Oct 2026 no card was
approved, so session outcomes could never say which ideas were taken. This is a READ MODEL: it derives a match, never
writes a link row, and labels it SESSION_MATCH so it is never mistaken for a recorded link.

Match rule (conservative; anything uncertain stays UNLINKED):
  * same contract: the option's tradingsymbol, or for an equity idea the stock symbol;
  * same side (BUY / SELL);
  * the position's first fill is in the same IST session and at or after the idea's first alert (IDEA / NEW_IDEA /
    ACTIVATED event), so a position opened before the alert is never credited to it;
  * exactly one idea and exactly one position: MATCHED. Two or more candidates on either side: UNLINKED with the
    count, because which idea led to the trade cannot be told apart.
  * T-3460 (13 Nov 2026: RADICO 4750 CE bought for the RADICO 4650 CE idea): with a ``nearby_rule``
    (shared.contracts.nearby_strike.load_rule) an option idea with no position on its own contract is matched to a
    position on a nearby strike of the same series (same underlying, type, expiry; side and time as above) that no idea
    holds on its own contract: MATCHED with ``nearby_label`` ("from the RADICO 4650 CE idea, other strike (4750)"),
    never shown as the exact idea and never priced against the idea's entry.
Pure: no I/O.
"""
from __future__ import annotations

from datetime import date, datetime

from shared.contracts import nearby_strike
from shared.session import IST

BASIS = "SESSION_MATCH (derived from Trade Tracker positions, not a recorded link)"
ALERT_EVENTS = ("IDEA", "NEW_IDEA", "ACTIVATED")


def _at(value) -> datetime | None:
    if not value:
        return None
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return at.astimezone(IST) if at.tzinfo else at.replace(tzinfo=IST)


def alert_at(idea: dict) -> datetime | None:
    """The idea's first alert time (IDEA / NEW_IDEA / ACTIVATED event)."""
    times = [_at(e.get("at")) for e in idea.get("events") or [] if e.get("type") in ALERT_EVENTS]
    times = [t for t in times if t is not None]
    return min(times) if times else None


def _contract(idea: dict) -> str | None:
    if idea.get("kind") == "OPTION":
        return ((idea.get("contract") or {}).get("tradingsymbol") or None)
    return idea.get("symbol") or None


def _opened(position: dict) -> datetime | None:
    return _at(position.get("opened_at") or position.get("first_seen"))


def _position_id(position: dict) -> str:
    return str(position.get("id") or position.get("position_id") or position.get("key"))


def match_inputs(positions: list[dict] | None) -> tuple | None:
    """T-2263: every position field ``match`` reads (contract, side, first fill, id), in list order, or None without a
    list. Two position lists with the same inputs give the same match, so a reader may key a kept result on this
    instead of the whole Tracker body (whose live price and P&L change on every tick in the session)."""
    if positions is None:
        return None
    return tuple((str(p.get("tradingsymbol") or ""), str(p.get("side") or ""),
                  str(p.get("opened_at") or p.get("first_seen") or ""), _position_id(p)) for p in positions)


def match(ideas: list[dict], positions: list[dict], session: date, nearby_rule: dict | None = None) -> dict[str, dict]:
    """{idea_id: {"state": MATCHED | UNLINKED | NONE, "position_id", "reason", "basis", "nearby_label"}} for every idea
    with an alert (``nearby_label`` set only on a nearby-strike match, T-3460)."""
    cands: dict[str, list[dict]] = {}
    timely: dict[str, tuple[str, list[dict]]] = {}
    for idea in ideas:
        key, at = _contract(idea), alert_at(idea)
        if not idea.get("idea_id") or not key or at is None:
            continue
        side = str(idea.get("side") or "BUY").upper()
        timely[idea["idea_id"]] = (key, [p for p in positions or [] if str(p.get("side") or "").upper() == side
                                         and (o := _opened(p)) is not None and o.date() == session and o >= at])
        cands[idea["idea_id"]] = [p for p in timely[idea["idea_id"]][1]
                                  if str(p.get("tradingsymbol") or "").upper() == key.upper()]
    near: dict[str, dict] = {}   # T-3460: idea_id -> nearby label of its one position (the idea has no exact one)
    held = {_position_id(p) for found in cands.values() for p in found}
    for idea_id, (key, found) in timely.items():
        if cands[idea_id] or nearby_rule is None:
            continue
        hits = [(p, n) for p in found if _position_id(p) not in held
                and (n := nearby_strike.nearby(key, p.get("tradingsymbol"), nearby_rule))]
        cands[idea_id] = [p for p, _ in hits]
        if hits:
            near[idea_id] = hits[0][1]
    by_position: dict[str, list[str]] = {}
    for idea_id, found in cands.items():
        for p in found:
            by_position.setdefault(_position_id(p), []).append(idea_id)
    out: dict[str, dict] = {}
    for idea_id, found in cands.items():
        if not found:
            out[idea_id] = {"state": "NONE", "position_id": None, "reason": "no personal position on this contract and side after the alert", "basis": BASIS}
            continue
        pid = _position_id(found[0])
        if len(found) > 1:
            out[idea_id] = {"state": "UNLINKED", "position_id": None, "reason": f"{len(found)} candidate positions", "basis": BASIS}
        elif len(by_position.get(pid, [])) > 1:
            out[idea_id] = {"state": "UNLINKED", "position_id": None, "reason": f"{len(by_position[pid])} candidate ideas for one position", "basis": BASIS}
        else:
            label = (near.get(idea_id) or {}).get("label")
            out[idea_id] = {"state": "MATCHED", "position_id": pid, "reason": label, "basis": BASIS,
                            **({"nearby_label": label} if label else {})}
    return out


def taken(recorded: bool | None, derived: dict | None) -> bool | None:
    """A recorded link wins; else MATCHED = True, NONE = False, UNLINKED / no Tracker read = None (unknown)."""
    if recorded is not None:
        return recorded
    state = (derived or {}).get("state")
    return True if state == "MATCHED" else False if state == "NONE" else None
