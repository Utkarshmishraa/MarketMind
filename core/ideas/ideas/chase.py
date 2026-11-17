"""T-1337: the chase warning (live 22 Oct 2026: RADICO NOV 4200 PE bought at 134.00, 10.6% above core's 121.15 entry;
with core's stop 99.90 and T1 142.40 the reward:risk from 134 was about 0.25).

One pure fact, used in two places: the entry card (``plain_facts.plain_block``: the live buy price with its age against
the card's entry) and your own trade linked or matched to a core idea (``monitor_build.build_monitor`` active rows: your
average fill against the idea's entry). It says how far the price is past core's entry in rupees per unit and per lot,
as a share of the way from the entry to T1, and the reward:risk to T1 / T2 from that price with core's own stop.

A LABEL only (D-006: personal limits are advisory, never gates): nothing is blocked, held or changed. The amber tone uses
the gate's own thresholds (risk.yaml entry.max_premium_chase_percent and entry.min_risk_reward, passed in by the
caller), never a second copy. A quote older than the gate's quote age limit is never shown as a fresh number: the fact
is STALE ("price n s old") and no chase figure is worked out from it. No read, no network, no clock of its own."""
from __future__ import annotations

from ideas import reward_risk
from shared.contracts.numeric import finite_number as _num

ADVISORY = "Advisory - nothing is blocked"
PAST, NOT_PAST, STALE = "PAST_ENTRY", "NOT_PAST_ENTRY", "STALE"


def _rr(target, price: float, stop: float, side: str) -> float | None:
    """R from the price now to one target (negative once it is past it); T-1522: the one helper, directional."""
    return (reward_risk.per_target(price, stop, [target], side) or [None])[0]


def chase_fact(*, entry, stop, targets, price, lot, side: str = "BUY", basis: str, age_s=None,
               stale: bool | None = False, chase_limit_pct=None, min_rr=None) -> dict | None:
    """The chase fact, or None when there is nothing to compare (no entry or no price).

    ``basis``: what ``price`` is ("live buy price" / "your average fill"). ``lot``: units per lot (1 for a share).
    Returns {state, price, entry, moved, per_lot, pct, share_of_t1, t1, rr_t1, rr_t2, tone, basis, age_s, advisory}:
    ``moved`` rupees per unit past the entry (negative = short of it), ``per_lot`` = moved x lot, ``pct`` = moved /
    entry, ``share_of_t1`` = moved / (T1 - entry), as percentages; ``tone`` "act" (amber) when the chase limit is
    passed or the reward:risk to T1 from here is under the minimum, else "info"."""
    entry, price, stop, lot = _num(entry), _num(price), _num(stop), _num(lot)
    if entry is None or entry <= 0:
        return None
    age = _num(age_s)
    if stale:
        return {"state": STALE, "price": None, "entry": entry, "age_s": age, "basis": basis, "tone": "info",
                "advisory": ADVISORY}
    if price is None or price <= 0:
        return None
    sign = -1 if str(side or "BUY").upper() == "SELL" else 1
    clean = [_num(t) for t in targets or []]
    t1 = clean[0] if clean else None
    t2 = clean[1] if len(clean) > 1 else None
    moved = round((price - entry) * sign, 2)
    span = (t1 - entry) * sign if t1 is not None else None
    out = {"state": PAST if moved > 0 else NOT_PAST, "price": price, "entry": entry, "moved": moved,
           "per_lot": round(moved * lot, 2) if lot else None, "lot": lot,
           "pct": round(moved / entry * 100, 1),
           "share_of_t1": round(moved / span * 100) if span and span > 0 else None, "t1": t1,
           "rr_t1": _rr(t1, price, stop, side or "BUY") if stop is not None else None,
           "rr_t2": _rr(t2, price, stop, side or "BUY") if stop is not None else None,
           "stop": stop, "basis": basis, "age_s": age, "advisory": ADVISORY}
    limit, floor = _num(chase_limit_pct), _num(min_rr)
    warn = moved > 0 and ((limit is not None and out["pct"] > limit)
                          or (floor is not None and out["rr_t1"] is not None and out["rr_t1"] < floor))
    out["tone"] = "act" if warn else "info"
    return out


def compact(fact: dict | None) -> list | None:
    """The Desk list form (T-566 size budgets): [state, price, entry, moved, per_lot, pct, share_of_t1, rr_t1, rr_t2,
    tone, basis, age_s]."""
    if not fact:
        return None
    return [fact.get(k) for k in ("state", "price", "entry", "moved", "per_lot", "pct", "share_of_t1", "rr_t1",
                                  "rr_t2", "tone", "basis", "age_s")]
