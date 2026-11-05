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


# T-2014 (expert review 26 Oct 2026 #6: 10 PE ideas at 09:xx, then 21 CE at 10:xx = one market bet copied across 40
# names): at most ``side_cap.max_open_same_side`` OPTION ideas of one direction (bullish / bearish) raised and live at a
# time across ALL underlyings (table ``idea_side_cap``); an idea over the cap is recorded with reason SIDE_CAP and
# shown as information only, not approvable. UNCALIBRATED. Owner 30 Oct 2026: only LIVE ideas hold a slot (raised, not
# ended, and an entry card still pending or approved: a LAPSED, rejected or information-only card frees it), the cap is
# decided again on every new entry event, and a held idea is decided again when a slot frees (IdeaStore._side_cap,
# _open_same_side, _reopen_side_capped).
SIDE_CAP_KEY = "side_cap"
SIDE_CAP_REASON = "SIDE_CAP"
SIDE_CAP_SLOT_STATUSES = ("PENDING_APPROVAL", "APPROVED")   # an entry card in one of these keeps its idea's slot
SIDE_CAP_DEFAULTS = {"enabled": True, "max_open_same_side": 3}
# T-2914 (research batch 6 Nov 2026, local-data/reviews/2026-11-06-research-batch.txt section 3): the ideas the cap holds
# back did no better or worse than the first ones of a side (holdout -0.02 / -0.04 R a trade, intervals span 0), but the
# cap cut the worst day from -70 R to -7.5 R (CE). It stays a RISK limit and every place that names the hold says so in
# these plain words (the card, the Desk's why-none count, Why no alert): ONE copy of the words.
SIDE_CAP_HELD = "held back by the same-side limit"
SIDE_CAP_RISK_NOTE = "a risk limit (it cuts the worst day), not a quality filter"
# the words in a count ("3 held back (2 same-side limit full, ...)"): the same note, no nested brackets
SIDE_CAP_COUNT_WORDS = "same-side limit full, a risk limit that cuts the worst day, not a quality filter"


def side_cap_settings(params: dict | None = None) -> dict:
    """``side_cap`` from config/ideas.yaml. A risk-reduction cap: unreadable config keeps the default (on, 3)."""
    try:
        if params is None:
            from ideas.ideas.params import load_params
            params = load_params()
        block = params.get("side_cap") or {}
        limit = int(block.get("max_open_same_side", SIDE_CAP_DEFAULTS["max_open_same_side"]))
        if limit < 1:
            raise ValueError(f"side_cap.max_open_same_side must be >= 1, got {limit}")
        return {"enabled": block.get("enabled", True) is not False, "max_open_same_side": limit}
    except Exception:  # noqa: BLE001 - a cap that cuts risk stays on when its config cannot be read
        _log.warning("side_cap_config_unreadable", exc_info=True)
        return dict(SIDE_CAP_DEFAULTS)


def side_cap_fact(capped: bool, open_count: int, limit: int, dirn: int) -> dict:
    """The plain fact an entry carries: whether this idea is over the same-side cap."""
    word = WORD.get(dirn, "same-direction")
    label = (f"Information only: {SIDE_CAP_HELD} ({open_count} {word} option ideas already open, limit {limit}): "
             f"{SIDE_CAP_RISK_NOTE}."
             if capped else f"{open_count} {word} option ideas open before this one (limit {limit}).")
    return {"capped": capped, "open_same_side": open_count, "max_open_same_side": limit, "direction": word,
            "reason": SIDE_CAP_REASON if capped else None, "label": label}
