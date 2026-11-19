"""Pure rules on idea rows: re-derivation marks, compact event lists, lifecycle and successor ids, adopted stored ids,
card levels, IST days, display names and the idea payload. Logic role: no SQL, no file I/O, no clock."""
from __future__ import annotations

import json
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta, timezone
from shared.contracts.event_kinds import closes_idea
from ideas.ideas.level_check import ENTRY_TYPES
from ideas.ideas.lifecycle import STAGED_FAMILIES, Idea, IdeaEvent, instant_key, stable_id
from shared.session import IST
from ideas.ideas.store_schema import ENTRY_STAGE_TYPES, REENTRY_KEY, WITHDRAWAL_EVENT



def rederived_mark(event_at: datetime, version: tuple[str, str], live_since: str | None,
                   stored_by: set[tuple[str, str]], bar_minutes: int = 1) -> dict | None:
    """T-1729: the `rederived` record of a new event of a stored idea, or None. ``version`` is the (rule_version,
    code_commit) deriving it, ``live_since`` that version's first save here, ``stored_by`` the versions of the idea's
    stored events, ``bar_minutes`` the length of the event's bar (``event_at`` is the bar's OPEN). Marked only when the
    version is new to this idea and the event's bar CLOSED before the version went live. Batch 2 review (24 Oct): the
    open time was compared, so a bar that closed after an in-session restart, decided live by the new version, was
    marked re-derived."""
    if not stored_by or version in stored_by or not live_since:
        return None
    if event_at + timedelta(minutes=bar_minutes) >= datetime.fromisoformat(live_since):
        return None
    return {"rule_version": version[0], "code_commit": version[1], "version_live_since": live_since,
            "stored_by": [{"rule_version": r, "code_commit": c} for r, c in sorted(stored_by)]}


# Event-detail keys dropped from non-first events in the compact list view (the full record stays one call away).
_COMPACT_DROP = {"backtest_gate", "backtest_hold", "evidence", "reasons", "loss_filters_at_posting"}


def _compact(events: list[dict]) -> list[dict]:
    """The compact list view of one idea's events: no message except on the last event, no heavy detail keys after
    the first (new dicts; ``events`` is not changed)."""
    last, out = len(events) - 1, []
    for index, event in enumerate(events):
        item = {k: v for k, v in event.items() if k != "message" or index == last}
        if index:
            item["detail"] = {k: v for k, v in event["detail"].items() if k not in _COMPACT_DROP}
        out.append(item)
    return out


def _reentry_fact(events: list[dict]) -> dict | None:
    """T-1351: the re-entry fact stamped on the idea's first entry event (read from the full events)."""
    return next(((e["detail"].get("evidence") or {}).get(REENTRY_KEY) for e in events
                 if isinstance((e["detail"].get("evidence") or {}).get(REENTRY_KEY), dict)), None)


def second_lifecycle_start(events: list[tuple[str, str, bool]]) -> int | None:
    """Index of the first event that starts a second lifecycle in one idea's (type, event_id, final) sequence, else
    None. An entry stage (watchlist / idea / activation) after the position was entered or the idea ended is one."""
    entered = ended = False
    for index, (kind, _, final) in enumerate(events):
        if (entered or ended) and kind in ENTRY_STAGE_TYPES:
            return index
        if kind in ("ACTIVATED", "NEW_IDEA"):
            entered = True
        if closes_idea(kind, final) or kind in ("IDEA_EXPIRED", "IDEA_CANCELLED", WITHDRAWAL_EVENT):
            ended = True
    return None


def successor_id(idea_id: str) -> str:
    """T-361 (H-002): the id a re-derived idea takes once the stored idea with this id was withdrawn, so a withdrawn
    (phantom) idea can never block the genuine later setup that the stable id scheme maps to the same id."""
    return stable_id(idea_id, "after-withdrawal")


def adopt_stored_ids(idea: Idea, stored: list[tuple[str, str, str]]) -> Idea:
    """T-1491: ``idea`` with each event that is already stored (same stage name, same bar time, same occurrence of
    that pair) carrying the stored event id. ``stored``: the idea's stored (event_id, type, at) in rowid order.
    Migration: rows stored before T-1491 have positional ids, which stay as they are; an event of a staged idea
    that is not stored yet keeps its new key (idea id + stage name + bar time). Ids stored with the new key map onto
    themselves. Returns ``idea`` itself when nothing changes."""
    if not stored or idea.family not in STAGED_FAMILIES:
        return idea
    seen: dict[tuple[str, str], int] = {}
    by_key: dict[tuple[str, str, int], str] = {}
    for event_id, type_, at in stored:
        try:
            pair = (type_, instant_key(datetime.fromisoformat(str(at))))
        except (TypeError, ValueError):
            continue
        by_key[(*pair, seen.get(pair, 0))] = event_id
        seen[pair] = seen.get(pair, 0) + 1
    seen.clear()
    events, changed = [], False
    for event in idea.events:
        pair = (event.type, instant_key(event.at))
        stored_id = by_key.get((*pair, seen.get(pair, 0)))
        seen[pair] = seen.get(pair, 0) + 1
        if stored_id is not None and stored_id != event.event_id:
            event, changed = replace(event, event_id=stored_id), True
        events.append(event)
    return _with_events(idea, idea.idea_id, events) if changed else idea


def _with_events(idea: Idea, new_id: str, events: list[IdeaEvent]) -> Idea:
    """``idea`` under ``new_id`` with ``events`` (same order as ``idea.events``); the per-event marks follow."""
    mapping = {old.event_id: new.event_id for old, new in zip(idea.events, events)}
    fresh_idea = replace(idea, idea_id=new_id, events=events,
                         silent_events={mapping.get(e, e) for e in idea.silent_events},
                         annotations={mapping.get(k, k): v for k, v in idea.annotations.items()},
                         silent_reasons={mapping.get(k, k): v for k, v in idea.silent_reasons.items()})
    return fresh_idea


def card_levels(price, stop, targets) -> tuple:
    """T-2399: the levels an entry card states (entry price, stop, targets), in one comparable form (4 decimals)."""
    def num(value):
        return None if value is None else round(float(value), 4)
    return num(price), num(stop), tuple(num(t) for t in targets) if isinstance(targets, (list, tuple)) else None


def pass_levels(idea: Idea) -> dict[str, tuple]:
    """T-2399: {event_id: card_levels} of a derivation's entry events (IDEA / ACTIVATED / NEW_IDEA)."""
    return {e.event_id: card_levels(e.price, (e.detail or {}).get("stop"), (e.detail or {}).get("targets"))
            for e in idea.events if e.type in ENTRY_TYPES}


def _json(value) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False, default=str)


def ended_in_session(idea: dict, day: str) -> bool:
    """T-1752: True when an idea of an earlier session has an event on ``day`` or later (IST): it ended or changed in
    that session, so the session's carry list keeps it like the undated list did."""
    return any((_ist_day(e.get("at")) or "") >= day for e in idea.get("events") or [] if isinstance(e, dict))


def _ist_day(value) -> str | None:
    """IST calendar day (YYYY-MM-DD) of an ISO timestamp; a naive timestamp is taken as UTC; None when unparsable."""
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(IST).date().isoformat()


def with_display_name(idea: dict) -> dict:
    """T-936 (FT-47): a stored option idea written before ``contract_payload`` carried ``display_name`` (old replay
    rows: raw tradingsymbol plus an older-style label) reads with the name a new row gets: the same ``Contract.label``
    (Kite naming) built from the stored contract fields. Read-time only; the stored row is never rewritten."""
    contract = idea.get("contract")
    if not isinstance(contract, dict) or contract.get("display_name") or not contract.get("tradingsymbol"):
        return idea
    try:
        from shared.contracts.option_contract import Contract
        name = Contract(str(contract["tradingsymbol"]), int(contract.get("instrument_token") or 0),
                        str(contract["underlying"]), date.fromisoformat(str(contract["expiry"])[:10]),
                        float(contract["strike"]), str(contract["option_type"]),
                        int(contract.get("lot_size") or 0)).label
    except (KeyError, TypeError, ValueError):
        return idea   # not enough stored fields to name it: the Desk keeps its label / tradingsymbol fallback
    idea["contract"] = {**contract, "display_name": name}
    return idea


def idea_payload(idea: Idea) -> dict:
    data = asdict(idea)
    data.pop("events")
    data["silent_events"] = sorted(idea.silent_events)
    return data
