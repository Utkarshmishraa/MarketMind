"""T-349: one reward:risk measurement shared by the idea risk gate, the NIFTY RiskEngine and the approval card.

The basis comes from risk.yaml `entry.rr_basis` (t1 | t2 | blended; advisor decision of 6 Oct 2026). Pure functions,
no I/O. Unknown targets give status UNAVAILABLE, never a pass; a missing T2 falls back to the highest available
target and says so.

T-1522: this is the ONLY reward:risk formula in core. The card, picks, sizing, the personal-trade risk card, the alert
review, paper scores, the chase fact, the evidence stamp and the messages all call it (test_t1522_one_reward_risk fails
on a second copy). A figure that is T1 by definition (it is paired with a hit rate counted at T1) asks for basis "t1"
and says so in its field name. `side` (BUY | SELL) makes the measure directional: the stop must be on the loss side of
the entry (else no figure) and a target behind the entry is a negative R. Without it, distances only (the gate, whose
level directions are checked separately by INVALID_LEVELS).
"""
from __future__ import annotations

from shared.contracts.numeric import finite_number as _num

RR_BASES = ("t1", "t2", "blended")


def basis_of(entry_cfg) -> str:
    """The configured basis; a missing key keeps the old T1 behaviour. An unknown value is returned as-is (UNAVAILABLE)."""
    return str((entry_cfg or {}).get("rr_basis") or "t1").lower()


def side_sign(side) -> int | None:
    """+1 for a BUY (long) card, -1 for a SELL (short) one, None when the side is unknown."""
    return None if side is None else (-1 if str(side).upper() == "SELL" else 1)


def per_target(entry, stop, targets, side: str | None = None) -> list[float | None]:
    """R (rounded to 2 decimals) to each planned target by position; None where unknown. [] when the stop equals the
    entry or (with `side`) sits on the wrong side of it."""
    entry, stop, sign = _num(entry), _num(stop), side_sign(side)
    if entry is None or stop is None or entry == stop:
        return []
    risk = abs(entry - stop) if sign is None else sign * (entry - stop)
    if risk <= 0:
        return []
    out = []
    for t in (targets or []):
        t = _num(t)
        out.append(None if t is None else round((abs(t - entry) if sign is None else sign * (t - entry)) / risk, 2))
    return out


def measure(entry, stop, targets, basis: str, limit: float | None = None, side: str | None = None) -> dict:
    """{status: OK|UNAVAILABLE, value, used, rs, shown, note, reason}. `limit` only shapes the wording."""
    if basis not in RR_BASES:
        return {"status": "UNAVAILABLE", "value": None, "used": None, "rs": [], "shown": "", "note": "",
                "reason": f"entry.rr_basis {basis!r} is not one of {', '.join(RR_BASES)}"}
    rs = per_target(entry, stop, targets, side)
    avail = [(i, r) for i, r in enumerate(rs) if r is not None]
    base = {"rs": rs, "shown": ", ".join(f"T{i + 1} {r:.2f}" for i, r in avail)}
    if not avail:
        return {**base, "status": "UNAVAILABLE", "value": None, "used": None, "note": "", "reason": "no target on this event"}
    note = ""
    if basis == "t1":
        if rs[0] is None:
            return {**base, "status": "UNAVAILABLE", "value": None, "used": None, "note": "", "reason": "no first target on this event"}
        value, used = rs[0], "T1"
    elif basis == "t2":
        if len(rs) > 1 and rs[1] is not None:
            value, used = rs[1], "T2"
        else:
            i, value = max(avail, key=lambda x: x[1])
            used, note = f"T{i + 1}", f" (no T2: falls back to the highest available target, T{i + 1})"
    else:
        value, used = round(sum(r for _, r in avail) / len(avail), 2), "blended"
        note = f" (mean of {len(avail)} target{'s' if len(avail) > 1 else ''})"
    return {**base, "status": "OK", "value": value, "used": used, "note": note, "reason": ""}


def value(entry, stop, targets, basis: str, side: str | None = None) -> float | None:
    """The reward:risk figure alone (None when UNAVAILABLE)."""
    return measure(entry, stop, targets, basis, side=side)["value"]


def card_fields(entry, stop, targets, basis: str) -> dict:
    """The fields a card carries (the router's card, picks, the personal-trade risk card): reward_risk on `basis`, the
    target it used, and R to each of the first three targets."""
    m = measure(entry, stop, targets, basis)
    rs = (m["rs"] + [None] * 3)[:3]
    return {"rr_basis": basis, "reward_risk": m["value"], "rr_used": m["used"],
            "rr_t1": rs[0], "rr_t2": rs[1], "rr_t3": rs[2]}
