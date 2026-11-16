"""T-3194 (owner 7 Nov 2026, measured 2-6 Nov on his trades: 353 action or critical alerts, 78 on 6 Nov; "our system keeps
buzzing"): one state per held position; only a change of that state reaches the alert service. Nothing is lost: every event
stays in ``personal_events``, so in the position's Events, with why it stayed quiet; only ``delivered`` differs (FOLDED).

What sounds, per position and session:
  * a stop hit on a level not yet hit (a restart followed by a re-hit of the same level is the same state: M&M 136.55 at
    10:31 / 10:32, BANKNIFTY 58000 CE 653.85 four times);
  * the same level again only when the price has gone ``deeper_r`` R past it, once, so holding past a stop is never silence
    on a real fall;
  * STOP_NEAR on a stop not yet hit and not yet warned about (HEROMOTOCO: STOP_NEAR after its STOP_HIT);
  * the first target reached (RUNNER); T2 to T6 are the state line;
  * "price not believable" once per level; the opening wait's note never;
  * one alert per dip at the 20 EMA line (owner's review 7 Nov 2026, final report section 5; BANKNIFTY 58000 CE 6 Nov: 4
    trailing hits on the 5m line 10:40-11:52 plus a pullback read): the first stop hit inside the line's band sounds and
    carries the pullback read (trades/pullback_read.stop_read_words); further stop hits inside the band and the read's own
    first alert are History only until the dip ends (a stop hit away from the line, or a target reached). The 'deeper'
    rule still sounds a real fall. Stops away from the line are unchanged.
TRAIL_MOVED, TARGETS_EXTENDED and PLAN_RESTARTED change details of the state: History only. Every other kind (opened, closed,
plan exit, watch lost, ...) is delivered as before and its tier decides.

Pure. An unreadable config delivers everything (a config fault never hides an alert). Decision support only: nothing here
places, modifies or cancels an order.
"""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from shared.contracts.event_kinds import STOP_HIT_KINDS, target_number
from shared.contracts.money import rupees
from shared.contracts.session_date import IST
from shared import session as market_session
from trades.personal_rules import _fmt_price, _hit_time, _parse, stop_in_force
from shared.contracts.numeric import parse_number
from trades.stop_read import STOP_PRICE_DOUBT

FOLDED = 3   # personal_events.delivered: kept in History, never sent to the alert service (0 pending, 1 sent, 2 rejected)
STATE_DETAILS = ("TRAIL_MOVED", "TARGETS_EXTENDED", "PLAN_RESTARTED")
PULLBACK_READ = "PULLBACK_READ"   # trades/pullback_read.py: the read's first alert of a leg in a session
STOP_CHANGES = frozenset({"TRAIL_MOVED", "STOP_TRAILED", "STOP_TO_COST", "USER_STOP_MOVED", "PLAN_RESTARTED"})
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "ideas.yaml"
log = logging.getLogger(__name__)


def load_config(path: Path | str | None = None) -> dict | None:
    """exits.position_alerts {deeper_r}; None when missing or invalid (logged): every event is delivered then."""
    from config_cache import load_yaml_view
    try:
        raw = ((load_yaml_view(path or CONFIG_PATH) or {}).get("exits") or {}).get("position_alerts") or {}
    except (OSError, ValueError) as exc:
        log.warning("position_alerts config unreadable (every event delivered): %s", exc)
        return None
    deeper = parse_number(raw.get("deeper_r"))
    if deeper is None or deeper <= 0:
        log.warning("position_alerts config invalid (every event delivered): %r", raw)
        return None
    return {"deeper_r": deeper}


def _key(level) -> str | None:
    number = parse_number(level)
    return None if number is None else f"{number:.2f}"


def decide(memory: dict | None, kind: str, level, day: str, *, quiet: bool = False, deeper: bool = False,
           at_line: str | None = None, cfg: dict | None) -> tuple[bool, str, dict]:
    """(sounds, why, the leg's new memory) of one new event. ``memory`` is the leg's ``alert_memory``, started afresh on a
    new session; the caller keeps the returned one only when the event was really new. ``at_line``: the timeframe of the
    stop event's at-the-line fact (trades/at_line.py), None when the stop is away from the line."""
    was = memory if isinstance(memory, dict) and memory.get("day") == day else {}
    out = {"day": day, "stops": list(was.get("stops") or []), "near": list(was.get("near") or []),
           "doubts": list(was.get("doubts") or []), "deeper": list(was.get("deeper") or []),
           "target": bool(was.get("target")), "dip": was.get("dip")}
    if cfg is None:
        return True, "no fold rule read", out
    key = _key(level)
    if kind in STATE_DETAILS:
        return False, "a detail of the position's state", out
    if kind in STOP_HIT_KINDS:
        if deeper:
            out["deeper"].append(key)
            return True, "the price went further past a stop already hit", out
        if key is not None and key in out["stops"]:
            return False, "this stop level was already reported today", out
        if key is not None:
            out["stops"].append(key)
        if at_line and out["dip"]:
            return False, "a stop hit in the same dip at the line: its first alert carried the pullback read", out
        if at_line:
            out["dip"] = at_line
            return True, "a new stop hit at the line, with the pullback read", out
        out["dip"] = None
        return True, "a new stop hit", out
    if kind == PULLBACK_READ and out["dip"]:
        return False, "the stop alert at the line carried this read", out
    if kind == "STOP_NEAR":
        if key is not None and (key in out["stops"] or key in out["near"]):
            return False, "this stop was already reported today", out
        if key is not None:
            out["near"].append(key)
        return True, "a new stop warning", out
    if target_number(kind) is not None:
        out["dip"] = None   # the price left the line: the dip is over
        if out["target"]:
            return False, "a further target: the state line says it", out
        out["target"] = True
        return True, "the first target of the session", out
    if kind == STOP_PRICE_DOUBT:
        if quiet:
            return False, "the opening wait: read again when it ends", out
        if key in out["doubts"]:
            return False, "already said for this stop level", out
        out["doubts"].append(key)
        return True, "a price through the stop that is not believed", out
    return True, "delivered as always", out


def day_of(now: datetime) -> str:
    return now.astimezone(IST).date().isoformat()


def deeper_level(pos: dict, sign: int, cfg: dict | None, day: str) -> tuple[float, float] | None:
    """(the level the price must pass, the stop level it belongs to) while a stop hit of today has not had its one 'deeper'
    alert; None otherwise. R = the leg's entry to its stop at entry."""
    memory = pos.get("alert_memory")
    if cfg is None or not isinstance(memory, dict) or memory.get("day") != day or not memory.get("stops"):
        return None
    last = memory["stops"][-1]
    if last in (memory.get("deeper") or []):
        return None
    entry, initial, level = parse_number(pos.get("anchor_entry")), parse_number((pos.get("levels") or {}).get("stop")), parse_number(last)
    if entry is None or initial is None or level is None or entry == initial:
        return None
    return level - sign * cfg["deeper_r"] * abs(entry - initial), level


def settle_deeper(pos: dict, sign: int, cfg: dict | None, day: str) -> None:
    """T-3382: after a session's escalated stop alert, a price already beyond today's 'deeper' level needs no second alert
    for the same fall: that level counts as said (the escalated alert carried the distance)."""
    found = deeper_level(pos, sign, cfg, day)
    ltp = parse_number(pos.get("ltp"))
    if found is not None and ltp is not None and sign * (ltp - found[0]) <= 0:
        pos["alert_memory"]["deeper"] = [*(pos["alert_memory"].get("deeper") or []), _key(found[1])]


def through_stop(pos: dict) -> bool:
    """Committee review 13 Nov 2026 (action 7, live: NIFTY 25500 CE at 102.60 under its stop 113.20 read ON PLAN): the live
    price is at or through the stop in force (personal_rules.stop_in_force: own plan > broker GTT > rule), by the side: a
    bought leg at or under it, a sold leg at or over it. False when the price or the stop is not known."""
    price, stop = parse_number(pos.get("ltp")), parse_number(stop_in_force(pos)["stop"])
    if price is None or stop is None:
        return False
    return price <= stop if str(pos.get("side") or "BUY").upper() == "BUY" else price >= stop


def distance_past(price, stop, side) -> dict | None:
    """T-3382: how far ``price`` is through ``stop``, by the side (a bought leg under it, a sold leg over it): {points,
    pct} with pct = points / stop x 100. None when either is unknown or the price is on the safe side of the stop."""
    price, stop = parse_number(price), parse_number(stop)
    if price is None or stop is None or stop == 0:
        return None
    points = (stop - price) if str(side or "BUY").upper() == "BUY" else (price - stop)
    if points < 0:
        return None
    return {"points": round(points, 2), "pct": round(points / abs(stop) * 100, 1)}


def breach_since(events) -> dict | None:
    """T-3382: the stop hit that started the leg's current time past its stop: the FIRST stop hit after the latest stop
    change (a trail move, a plan restart, your own stop moved), so a re-hit or a session reminder never restarts the
    count. ``events``: [{type, at, ...}] in any order. None without a stop hit since the latest change."""
    rows = sorted((e for e in events or [] if isinstance(e, dict) and e.get("at")), key=lambda e: str(e["at"]))
    since = None
    for e in rows:
        kind = str(e.get("type") or "").upper()
        if kind in STOP_CHANGES:
            since = None
        elif kind in STOP_HIT_KINDS and since is None:
            since = e
    return since


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def past_stop(price, stop, side, since: dict | None, now: datetime, schedule=None) -> dict | None:
    """T-3382 (12 Nov review: a protective put 41% past its stop read a static "At stop" for 3 sessions): the live facts
    of a leg through its stop in force: {points, pct, stop, since, session, words}. ``session`` = 1 on the session of the
    hit that started it (``breach_since``), counted in trading sessions (shared.session) so it grows every session the
    leg stays through; ``words`` = "589.55 (40.9%) past the stop 1,441.55 · 3rd session past it (hit Mon 10:17)" and
    ``session_words`` its session part.
    None when the price is on the safe side or a value is unknown. Pure."""
    gap = distance_past(price, stop, side)
    if gap is None:
        return None
    at = _parse(since.get("at")) if since and since.get("at") else None
    n = None
    if at is not None:
        n = market_session.sessions_between(at.astimezone(IST).date(), now.astimezone(IST).date(),
                                            schedule=schedule) + 1
    when = f"{_ordinal(n)} session past it (hit {_hit_time(since.get('at'))})" if n is not None else ""
    words = f"{_fmt_price(gap['points'])} ({gap['pct']:g}%) past the stop {_fmt_price(parse_number(stop))}"
    return {**gap, "stop": parse_number(stop), "since": since.get("at") if since else None, "session": n,
            "session_words": when, "words": f"{words} · {when}" if when else words}


def word_of(pos: dict) -> str:
    """The position's one state word. A state, never an alarm: a leg up after its rule stop is a runner. The live price
    against the stop in force counts as well as the stop events seen (a leg that arrived already through its stop has no
    event, and is still past it)."""
    seen = set(pos.get("events_seen") or [])
    if pos.get("stop_doubt"):
        return "PRICE NOT BELIEVABLE"
    if STOP_HIT_KINDS & seen or through_stop(pos):
        return "PAST RULE STOP"
    if int(pos.get("targets_hit") or 0) > 0:
        return "RUNNER"
    if pos.get("plan_restarts"):
        return "BACK OVER RULE STOP"
    return "ON PLAN"


def state_line(pos: dict) -> str:
    """"BANKNIFTY NOV 58000 CE · RUNNER · +₹7,370 open, ₹44,244 booked · T6 passed"."""
    name = pos.get("display_name") or pos.get("tradingsymbol") or "Position"
    money = []
    if (opened := parse_number(pos.get("unrealised"))) is not None:
        money.append(f"{rupees(opened, signed=True)} open")
    if (booked := parse_number(pos.get("realised"))):
        money.append(f"{rupees(booked)} booked")
    parts = [name, word_of(pos)]
    if money:
        parts.append(", ".join(money))
    if (hit := int(pos.get("targets_hit") or 0)) > 0:
        parts.append(f"T{hit} passed")
    if pos.get("stop_doubt"):
        parts.append("stop not read on this price")
    return " · ".join(parts)
