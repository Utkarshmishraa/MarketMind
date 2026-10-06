"""T-349: one reward:risk measurement shared by the idea risk gate, the NIFTY RiskEngine and the approval card.

The basis comes from risk.yaml `entry.rr_basis` (t1 | t2 | blended; advisor decision of 6 Oct 2026). Pure functions,
no I/O. Unknown targets give status UNAVAILABLE, never a pass; a missing T2 falls back to the highest available
target and says so.
"""
from __future__ import annotations

import math

RR_BASES = ("t1", "t2", "blended")


def _num(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def basis_of(entry_cfg) -> str:
    """The configured basis; a missing key keeps the old T1 behaviour. An unknown value is returned as-is (UNAVAILABLE)."""
    return str((entry_cfg or {}).get("rr_basis") or "t1").lower()


def per_target(entry, stop, targets) -> list[float | None]:
    """R (rounded to 2 decimals) to each planned target by position; None where unknown or the stop equals the entry."""
    entry, stop = _num(entry), _num(stop)
    if entry is None or stop is None or entry == stop:
        return []
    risk = abs(entry - stop)
    out = []
    for t in (targets or []):
        t = _num(t)
        out.append(None if t is None else round(abs(t - entry) / risk, 2))
    return out


def measure(entry, stop, targets, basis: str, limit: float | None = None) -> dict:
    """{status: OK|UNAVAILABLE, value, used, rs, shown, note, reason}. `limit` only shapes the wording."""
    if basis not in RR_BASES:
        return {"status": "UNAVAILABLE", "value": None, "used": None, "rs": [], "shown": "", "note": "",
                "reason": f"entry.rr_basis {basis!r} is not one of {', '.join(RR_BASES)}"}
    rs = per_target(entry, stop, targets)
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
