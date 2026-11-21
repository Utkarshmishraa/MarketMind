"""What happened on one closed trade, from its stored events (owner 21 Nov 2026: the trade file listed 31 bare event names
with no time and no price on one trade and nothing at all on another that had no recorded levels).

Pure functions over a leg and its events. ``event_rows`` turns the stored event payloads into rows {type, at, level,
traded}; ``story`` turns those rows into the one block every closed trade shows: how the targets went, how the stop
moved and why the trade ended. A trade with no recorded rule levels says so in a plain sentence (and why); a level the
trade never had is never shown. Decision support only.
"""
from __future__ import annotations

from shared.contracts.event_kinds import STOP_HIT_KINDS
from shared.contracts.numeric import parse_number
from shared.contracts.session_date import IST
from trades.personal_rules import event_level, no_stop_reason_of, _parse

TARGET_HIT = "_HIT"


def event_rows(payloads: list[dict]) -> list[dict]:
    """Stored event payloads (oldest first) as {type, at, level, traded}: ``level`` is the level the event is about (the
    target reached, the stop moved TO, the stop hit), ``traded`` the price that traded when it fired."""
    return [{"type": p.get("event_type"), "at": p.get("event_timestamp"), "level": event_level(p),
             "traded": parse_number(p.get("price"))} for p in payloads or [] if p.get("event_type")]


def _hm(value) -> str | None:
    at = _parse(value) if value else None
    return at.astimezone(IST).strftime("%H:%M") if at else None


def _at(row: dict) -> str:
    return f" at {_hm(row.get('at'))}" if _hm(row.get("at")) else " (time not recorded)"


def _target_n(row: dict) -> int | None:
    kind = str(row.get("type") or "")
    if kind.startswith("TARGET_") and kind.endswith(TARGET_HIT):
        try:
            return int(kind.split("_")[1])
        except ValueError:
            return None
    return None


def _num(value) -> str:
    return f"{value:,.2f}"


def targets_line(pos: dict, rows: list[dict]) -> dict:
    """{state, hit, known, first, last, text}. state: NOT_TRACKED (no rule levels were recorded: the reason is said),
    NONE_REACHED (levels were set, no target was reached) or REACHED."""
    hits = sorted(((n, r) for r in rows if (n := _target_n(r)) is not None), key=lambda x: x[0])
    at_entry = (pos.get("levels_at_entry") or {}).get("targets") or []
    known = max(len(at_entry), hits[-1][0] if hits else 0)
    if not known:
        why = no_stop_reason_of(pos) if parse_number((pos.get("levels_at_entry") or {}).get("stop")) is None else "no targets were set"
        return {"state": "NOT_TRACKED", "hit": 0, "known": 0, "first": None, "last": None,
                "text": f"No targets were tracked for this trade: no rule levels were recorded ({why})."}
    if not hits:
        first = parse_number(at_entry[0]) if at_entry else None
        return {"state": "NONE_REACHED", "hit": 0, "known": known, "first": None, "last": None,
                "text": f"No target was reached: 0 of {known} targets"
                        + (f", the first at {_num(first)}." if first is not None else ".")}
    (n1, r1), (n2, r2) = hits[0], hits[-1]
    first = {"n": n1, "level": r1.get("level"), "at": r1.get("at")}
    last = {"n": n2, "level": r2.get("level"), "at": r2.get("at")}
    lv = lambda r: f" {_num(r['level'])}" if r.get("level") is not None else ""   # noqa: E731
    if len(hits) == 1:
        text = f"Target {n1}{lv(r1)} was reached{_at(r1)}: 1 of {known} targets."
    else:
        text = (f"{len(hits)} of {known} targets reached: target {n1}{lv(r1)}{_at(r1)}, "
                f"then up to target {n2}{lv(r2)}{_at(r2)}.")
    return {"state": "REACHED", "hit": len(hits), "known": known, "first": first, "last": last, "text": text}


def stop_line(pos: dict, rows: list[dict], entry_stop: float | None) -> dict:
    """{count, first, last, text}: how many times the rule stop moved, from the stop at entry to the last one."""
    moves = [r for r in rows if r.get("type") == "TRAIL_MOVED"]
    if not moves:
        return {"count": 0, "first": None, "last": None,
                "text": "The stop did not move." if entry_stop is not None else "No stop was recorded, so none moved."}
    first, last = moves[0], moves[-1]
    start = f"from {_num(entry_stop)} at entry " if entry_stop is not None else ""
    word = "once" if len(moves) == 1 else f"{len(moves)} times"
    lv = lambda r: _num(r["level"]) if r.get("level") is not None else "a new level"   # noqa: E731
    text = f"The stop moved {word}, {start}to {lv(first)}{_at(first)}" + (
        f", last to {lv(last)}{_at(last)}." if len(moves) > 1 else ".")
    return {"count": len(moves), "first": {"level": first.get("level"), "at": first.get("at")},
            "last": {"level": last.get("level"), "at": last.get("at")}, "text": text}


def exit_line(pos: dict, rows: list[dict], slip: dict | None) -> dict:
    """{kind, text}: why the trade ended, said once (a stop recorded twice is still one stop exit)."""
    hit = next((r for r in rows if r.get("type") in STOP_HIT_KINDS), None)
    if pos.get("close_kind") == "EXPIRY_SETTLEMENT":
        return {"kind": "EXPIRY", "text": "Held into expiry and settled."}
    if hit is None:
        return {"kind": "EXIT_ORDER", "text": "No stop was hit: the trade was closed by an exit order."}
    trailed = hit.get("type") == "TRAILING_STOP_HIT"
    level = f" {_num(hit['level'])}" if hit.get("level") is not None else ""
    text = f"{'Trailing stop' if trailed else 'Stop'}{level} was hit{_at(hit)}."
    if slip:
        text += f" The closing fill was past it by {slip['points']:.2f} points."
    return {"kind": "TRAILING_STOP" if trailed else "STOP", "text": text}


def story(pos: dict, rows: list[dict], entry_stop: float | None, slip: dict | None) -> dict:
    """The one block of every closed trade: targets, stop moves and the exit, each a plain sentence with its facts."""
    return {"targets": targets_line(pos, rows), "stop_moves": stop_line(pos, rows, entry_stop), "exit": exit_line(pos, rows, slip)}
