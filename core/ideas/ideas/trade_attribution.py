"""Compare personal fills with immutable signal facts, without inferring influence.

``execution_comparison``: entry timing and price against the idea's first entry event.

T-1186 (spec 8.4): the deterministic evidence state of one personal trade (``evidence_state``).

Pure (no I/O). Inputs: the trade's own facts (the Tracker's position view), the association with a system idea (its
state INFERRED / CONFIRMED / REJECTED and idea id) and the idea itself as the decisions service recorded it (read-only
Desk evidence: kind, side, contract, events, entry-event evidence). Output: one of

  SUPPORTED     the linked idea points the same underlying direction and the trade was opened at or after its alert
  CONTRADICTED  the linked idea points the opposite underlying direction
  NO_ALERT      no system idea is linked or inferred (or the user rejected the match): a fact, never "invalid"
  INSUFFICIENT  a linked idea exists, but direction or entry timing cannot be told, or the trade opened before the alert
  STALE         the evidence could not be read (decisions service unavailable, linked idea not found)
  INVALIDATED   it was supported, but the idea's stop / invalidation broke after the trade opened

with the separate checks (underlying direction, contract suitability, entry timing, regime context) and the version
of this rule set. The same inputs always give the same answer. Decision support only: nothing here approves, sizes
or places anything.
"""
from __future__ import annotations

import json
from datetime import datetime
from hashlib import sha256
from math import isfinite


def _time(value):
    try:
        result = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return result if result.tzinfo is not None and result.utcoffset() is not None else None
    except (ValueError, TypeError):
        return None


def _price(value):
    try:
        result = float(value)
        return result if isfinite(result) and result > 0 else None
    except (ValueError, TypeError):
        return None


def execution_comparison(idea, position):
    result = dict(state='UNAVAILABLE', entry_timing='UNKNOWN', activation_delay_s=None,
                  detection_delay_s=None, reference_entry=None, entry_price_delta=None,
                  price_difference_basis='POSITION_AVERAGE_VS_ORIGINAL_SIGNAL_LEVEL')
    if not idea:
        return result
    contract = idea.get('contract') or {}
    if (not contract.get('tradingsymbol') or not contract.get('exchange') or
            any(contract.get(k) != position.get(k) for k in ('tradingsymbol', 'exchange')) or
            (contract.get('instrument_token') is not None and position.get('instrument_token') is not None
             and contract['instrument_token'] != position['instrument_token'])):
        result['state'] = 'CONTRACT_MISMATCH'
        return result
    events = [(event, _time(event.get('at'))) for event in idea.get('events', [])
              if event.get('type') in ENTRY_EVENTS and not event.get('void')]
    events = [(event, at) for event, at in events if at is not None]
    if not events:
        return result
    event, activation = min(events, key=lambda pair: pair[1])
    result['state'] = 'SIGNAL_REFERENCE'
    result['reference_entry'] = _price(event.get('price'))
    average = _price(position.get('avg_price'))
    if average is not None and result['reference_entry'] is not None:
        result['entry_price_delta'] = average - result['reference_entry']
    opened = _time(position.get('opened_at')) if position.get('opened_at_basis') == 'FIRST_FILL' else None
    if opened is not None:
        delay = (opened - activation).total_seconds()
        result['activation_delay_s'] = delay
        result['entry_timing'] = 'BEFORE_ACTIVATION' if delay < 0 else 'AT_ACTIVATION' if delay == 0 else 'AFTER_ACTIVATION'
        detected = _time(event.get('detected_at'))
        if detected is not None:
            result['detection_delay_s'] = (opened - detected).total_seconds()
    return result


VERSION = "trade-evidence/1"
STATES = ("SUPPORTED", "CONTRADICTED", "NO_ALERT", "INSUFFICIENT", "STALE", "INVALIDATED")
ENTRY_EVENTS = ("ACTIVATED", "NEW_IDEA")
INVALIDATING_EVENTS = ("STOP_HIT", "TRAILING_STOP_HIT", "UNDERLYING_INVALIDATED", "INVALIDATED")


def direction(kind, side, option_type) -> str:
    """Underlying direction of a position or idea: LONG / SHORT / UNKNOWN (BUY CE or SELL PE = LONG)."""
    side = str(side or "").upper()
    if side not in ("BUY", "SELL"):
        return "UNKNOWN"
    if str(kind or "").upper() == "OPTION":
        ot = str(option_type or "").upper()
        if ot not in ("CE", "PE"):
            return "UNKNOWN"
        return "LONG" if (side == "BUY") == (ot == "CE") else "SHORT"
    return "LONG" if side == "BUY" else "SHORT"


def _contract_check(position: dict, idea: dict) -> str:
    contract = idea.get("contract") or {}
    sym = str(position.get("tradingsymbol") or "").upper()
    if idea.get("kind") == "OPTION":
        if sym and sym == str(contract.get("tradingsymbol") or "").upper():
            return "SAME_CONTRACT"
        same_under = str(position.get("underlying") or "").upper() == str(contract.get("underlying") or idea.get("symbol") or "").upper()
        return "SAME_UNDERLYING_OTHER_CONTRACT" if same_under and position.get("underlying") else "UNKNOWN"
    if sym and sym == str(idea.get("symbol") or "").upper():
        return "SAME_CONTRACT" if position.get("kind") in (None, "EQUITY") else "SAME_UNDERLYING_OTHER_CONTRACT"
    if position.get("underlying") and str(position.get("underlying")).upper() == str(idea.get("symbol") or "").upper():
        return "SAME_UNDERLYING_OTHER_CONTRACT"
    return "UNKNOWN"


def _inputs_hash(*parts) -> str:
    return sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


# the user's attribution of an idea <-> position link (stored history; its writer route was retired 17 Nov 2026) -> the association state read here
_ASSOCIATION_OF = {"CONFIRMED_IDEA": "CONFIRMED", "INDEPENDENT": "REJECTED", "UNCONFIRMED": "INFERRED"}


def link_association(link: dict | None) -> dict | None:
    """The association ``evidence_state`` reads, from an idea <-> position link: a link the user has not classified is
    INFERRED (contract match only), "this was the idea" CONFIRMED, "independent of the idea" REJECTED."""
    if not link or not link.get("idea_id"):
        return None
    state = _ASSOCIATION_OF.get(str((link.get("attribution") or {}).get("state") or "UNCONFIRMED"), "INFERRED")
    return {"state": state, "idea_id": link["idea_id"]}


def evidence_state(position: dict, association: dict | None, idea: dict | None, read_status: str = "OK") -> dict:
    """``read_status``: OK when the decisions service answered, else UNAVAILABLE (its reason is the caller's)."""
    assoc_state = (association or {}).get("state")
    idea_id = (association or {}).get("idea_id")
    base = {"version": VERSION, "association": assoc_state, "idea_id": idea_id,
            "checks": {"direction": None, "contract": None, "timing": None, "regime": None},
            "inputs_hash": _inputs_hash(position, association, idea, read_status)}

    def out(state, reason, **checks):
        return {**base, "state": state, "reason": reason, "checks": {**base["checks"], **checks}}

    if not idea_id or assoc_state not in ("INFERRED", "CONFIRMED"):
        return out("NO_ALERT", "no system alert is linked to this trade; a trade without an alert is not invalid")
    if read_status != "OK":
        return out("STALE", "the system evidence could not be read now")
    if not idea or idea.get("idea_id") != idea_id:
        return out("STALE", "the linked idea was not found in the evidence read")
    pos_dir = direction(position.get("kind"), position.get("side"), position.get("option_type"))
    contract = idea.get("contract") or {}
    idea_dir = direction(idea.get("kind"), idea.get("side") or "BUY", contract.get("option_type"))
    dir_check = "UNKNOWN" if "UNKNOWN" in (pos_dir, idea_dir) else ("AGREE" if pos_dir == idea_dir else "DISAGREE")
    events = [(e, _time(e.get("at"))) for e in idea.get("events") or [] if not e.get("void")]
    entries = [(e, t) for e, t in events if e.get("type") in ENTRY_EVENTS and t is not None]
    first = min(entries, key=lambda p: p[1]) if entries else None
    regime = ((first[0].get("detail") or {}).get("evidence") or {}).get("regime") if first else None
    opened = _time(position.get("opened_at")) if position.get("opened_at_basis") == "FIRST_FILL" else None
    timing = ("UNKNOWN" if first is None or opened is None
              else "BEFORE_ALERT" if opened < first[1] else "AT_OR_AFTER_ALERT")
    checks = {"direction": dir_check, "contract": _contract_check(position, idea), "timing": timing,
              "regime": {"value": regime, "use": "CONTEXT_ONLY"} if regime is not None else None}
    if dir_check == "DISAGREE":
        return out("CONTRADICTED", f"the idea points {idea_dir}, the trade is {pos_dir} on the underlying", **checks)
    if dir_check == "UNKNOWN":
        return out("INSUFFICIENT", "the direction of the trade or the idea cannot be told", **checks)
    if timing != "AT_OR_AFTER_ALERT":
        return out("INSUFFICIENT", "the trade opened before the alert" if timing == "BEFORE_ALERT"
                   else "the entry time or the alert time is not known", **checks)
    broke = [t for e, t in events if e.get("type") in INVALIDATING_EVENTS and t is not None and t >= opened]
    if broke:
        return out("INVALIDATED", "supported at entry; the idea's stop, on the premium or the underlying, broke after the trade opened",
                   **checks, invalidated_at=min(broke).isoformat())
    return out("SUPPORTED", "same underlying direction, opened at or after the alert", **checks)
