"""T-1353: one direction arbiter per underlying (live engine review 22 Oct 2026: DRREDDY 1250 CE vs 1220 PE, INFY, LTM,
MANKIND, COFORGE). The staged breakout and breakdown lanes, the intraday lane and the equity lane decide independently,
so a bullish idea and a bearish idea on the same stock could both be live while the Desk only said "Conflict: engines
disagree". The idea store (the owner of idea state, ``IdeaStore.save_ideas``) is the one arbiter:

* always on, a label only: when an idea posts (IDEA / NEW_IDEA) while an idea of the OPPOSITE direction on the same
  underlying is live the same session, the pair is recorded (``idea_direction_conflicts``) and both ideas carry a plain
  fact (the new one on its entry evidence and alert text, the older one on the idea read);
* the rule itself is the owner's decision (changes to alert rules are approve-first) and ships OFF:
  ``config/ideas.yaml direction_arbiter.rule`` = ``off`` (default) | ``withdraw_older`` (withdraw the older side while it
  is still PENDING / APPROACHING, labelled; an ACTIVE older side is never withdrawn) | ``hold_newer`` (the newer side's
  entries are shown as information, not approvable, while the older side is live).
Replay comparison for the owner: docs/reviews/2026-10/t1353-direction-arbiter.md (backtest/tools/direction_rules_study.py).
"""
from __future__ import annotations

import logging

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

BULLISH, BEARISH = 1, -1
WORD = {BULLISH: "bullish", BEARISH: "bearish"}
RULES = ("off", "withdraw_older", "hold_newer")
DEFAULTS = {"rule": "off"}
# An idea on the other side counts as live from its post until it ends; a watchlist (WATCH / WATCH_ONLY) is not an idea.
LIVE_STATUSES = ("PENDING", "APPROACHING", "ACTIVE")
PENDING_STATUSES = ("PENDING", "APPROACHING")   # withdraw_older acts only before the older side's entry traded
POST_TYPES = ("IDEA", "NEW_IDEA")
# The older side is live from its first notice: live 22 Oct DRREDDY 1250 CE was APPROACHING (11:25, never an IDEA, still
# APPROACHING at the close) when 1220 PE posted its IDEA at 12:53.
SINCE_TYPES = ("APPROACHING", "IDEA", "NEW_IDEA")
CONFLICT_KEY = "direction_conflict"
WITHDRAWN_OLDER, HELD_NEWER, LABEL_ONLY = "WITHDREW_OLDER", "HELD_NEWER", "LABEL_ONLY"
WITHDRAW_REASON = "an opposite-direction idea on the same underlying posted (direction arbiter, T-1353)"


def direction(kind: str | None, side: str | None, contract: dict | None) -> int | None:
    """+1 bullish / -1 bearish / None unknown. Option: a bought CE is bullish, a bought PE bearish (a sold one the
    mirror); a stock: BUY bullish, SELL bearish."""
    sign = {"BUY": 1, "SELL": -1}.get(str(side or "").upper())
    if sign is None:
        return None
    if kind == "OPTION":
        base = {"CE": 1, "PE": -1}.get(str((contract or {}).get("option_type") or "").upper())
        return None if base is None else base * sign
    return sign


def side_word(kind: str | None, contract: dict | None, dirn: int | None) -> str:
    """'PE idea (bearish)' / 'stock idea (bullish)'."""
    what = str((contract or {}).get("option_type") or "").upper() if kind == "OPTION" else "stock"
    return f"{what or kind or 'idea'} idea ({WORD.get(dirn, 'direction unknown')})"


def settings(params: dict | None = None) -> dict:
    """``direction_arbiter`` from config/ideas.yaml. Unreadable or unknown: the rule is off (labels still on)."""
    try:
        if params is None:
            from ideas.ideas.params import load_params
            params = load_params()
        block = params.get("direction_arbiter") or {}
        rule = str(block.get("rule", "off"))
        if rule not in RULES:
            _log.warning("direction_arbiter_unknown_rule rule=%s (treated as off)", rule)
            rule = "off"
        return {"rule": rule}
    except Exception:  # noqa: BLE001 - a rule that is off by default stays off when its config cannot be read
        _log.warning("direction_arbiter_config_unreadable", exc_info=True)
        return dict(DEFAULTS)


def fact(new_word: str, other_word: str, other_label: str, other_hhmm: str | None, new_hhmm: str | None,
         action: str) -> str:
    """Plain conflict text carried by the newer idea."""
    after = {WITHDRAWN_OLDER: " The older idea was withdrawn (direction arbiter rule).",
             HELD_NEWER: " This idea is shown as information only while the other is live (direction arbiter rule)."}
    return (f"CONFLICT: a {other_word} on the same stock ({other_label}) is live since {other_hhmm or '?'}; "
            f"this {new_word} posted at {new_hhmm or '?'}. The two disagree.{after.get(action, '')}")


def older_fact(row: dict, hhmm: str | None) -> str:
    """Plain conflict text the older idea carries on the idea read."""
    after = {WITHDRAWN_OLDER: " This idea was withdrawn (direction arbiter rule).",
             HELD_NEWER: " The newer idea is shown as information only (direction arbiter rule)."}
    return (f"CONFLICT: a {row['idea_side']} on the same stock ({row['idea_label']}) posted at {hhmm or '?'}; "
            f"the two disagree.{after.get(row['action'], '')}")


# T-3093 (owner 6 Nov 2026: "the same-side limit did protect you on bad days: then somehow we have to optimize this"): the
# same-side cap is deleted; no count blocks an idea. What it knew is stated instead: how many ideas of this direction are
# live and how many positions you hold that way. Information only, never a gate.
def _ordinal(n: int) -> str:
    tail = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{tail}"


def exposure_fact(dirn: int, place: int, held: int) -> dict:
    """{direction, place, held, text}: this idea is the ``place``-th live idea of its direction; you hold ``held`` positions
    that way."""
    word = WORD.get(dirn, "same-direction")
    hold = f"; you hold {held} {word} position{'' if held == 1 else 's'}" if held else ""
    together = ": these tend to win or lose together" if place + held > 1 else ""
    return {"direction": word, "place": place, "held": held, "text": f"{_ordinal(place)} {word} idea open now{hold}{together}."}


def position_direction(row: dict) -> int | None:
    """The direction of one open position row (a bought CE is bullish, a bought PE bearish; a stock by its side)."""
    symbol = str(row.get("tradingsymbol") or "").upper()
    option = symbol[-2:] if symbol[-2:] in ("CE", "PE") else None
    return direction("OPTION" if option else "EQUITY", row.get("side"), {"option_type": option})


def exposure_of(live: list[dict], active: list[dict] | None) -> dict[str, dict]:
    """{idea_id: exposure_fact}. ``live``: today's live ideas {idea_id, kind, side, option_type}, oldest first; ``active``:
    the open position rows (None: unknown, counted as none held and not claimed)."""
    held: dict[int, int] = {}
    for row in active or []:
        if isinstance(row, dict) and not row.get("closing") and (dirn := position_direction(row)) is not None:
            held[dirn] = held.get(dirn, 0) + 1
    seen: dict[int, int] = {}
    out: dict[str, dict] = {}
    for idea in live:
        dirn = direction(idea.get("kind"), idea.get("side"), {"option_type": idea.get("option_type")})
        if dirn is None:
            continue
        seen[dirn] = seen.get(dirn, 0) + 1
        out[str(idea["idea_id"])] = exposure_fact(dirn, seen[dirn], held.get(dirn, 0))
    return out
