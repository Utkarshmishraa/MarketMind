"""T-3825 / T-3828 (owner 17 Nov 2026, in session: "alert banner and act now are not matching ?"; the owner's MIDCPNIFTY
NOV 14375 CE bought 6.3% above its alert price while its card still said Act now): THE rule for what needs the owner
now, decided once here and read by every surface.

* An idea needs you now only while it can be taken: Ready, Ready again, Still ready, or Confirming again after its
  alert went out (T-3687: a sent alert re-checking one pass stays put, so the card does not flip). A sent idea that is
  no longer takeable leaves Act now at once and is shown as Missed with why ("Missed: premium ran 7.1% past the alert
  price 134.80 (chase limit 5%)"); not alerted and data unavailable wait in Watch with their own words.
* An idea whose contract you already hold is not Act now either: it says "You hold this: bought at X, N% above the
  alert price (chase limit 5%)", a fact about your own trade, built from the Tracker's served entry and the alert's
  price. Advisory only, never a block (D-006), like the re-entry advisory.
* An alert row (not about your own position) needs you while unseen and of the critical or action tier (the Desk's
  rule, ideas/desk_view.alert_row); a Strategy idea while unseen and takeable.

The Desk view (ideas/desk_view.py) places its rows by this rule, and the compact /monitor view=alerts answer carries
the same list (``needs_you``, ideas/ideas/read_views.alerts_view), so the shell's banner and alert counts and the Ideas
page's Act now group are one list. No alert rule, gate, threshold or what counts as Ready changes here: this decides
which list shows a card and its words. Pure: no I/O, no clock.
"""
from __future__ import annotations

from typing import Any

from ideas.alerts import lifecycle
from shared.contracts.numeric import finite_number as _num

ACT, WATCH = "act", "watch"
MISSED = "Missed"
HELD = "You hold this"
# a sent alert that cannot be taken now: never Act now (T-3825)
NOT_TAKEABLE = (lifecycle.NO_LONGER_TAKEABLE, lifecycle.NOT_CONFIRMED, lifecycle.DATA_UNAVAILABLE)


def held_positions(active: Any) -> dict[str, dict]:
    """Your open positions keyed by the idea they are linked to ("idea:<id>") and by contract ("ts:<TRADINGSYMBOL>"):
    an idea is held when either matches (live 17 Nov: the owner's MIDCPNIFTY fill was linked to the first episode's
    idea, while the card on screen was a later one on the same contract)."""
    out: dict[str, dict] = {}
    for row in active or []:
        if not isinstance(row, dict) or row.get("closing") or str(row.get("status") or "").upper() == "CLOSED":
            continue
        link = row.get("link") if isinstance(row.get("link"), dict) else {}
        if link.get("idea_id"):
            out[f"idea:{link['idea_id']}"] = row
        if row.get("tradingsymbol"):
            out[f"ts:{str(row['tradingsymbol']).upper()}"] = row
    return out


def _pay(item: dict) -> dict:
    return item.get("payload") if isinstance(item.get("payload"), dict) else {}


def held_of(item: dict, held: dict[str, dict] | None) -> dict | None:
    """The open position of this idea (by its idea id, else its contract), or None."""
    if not held:
        return None
    pay = _pay(item)
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    top = item.get("contract") if isinstance(item.get("contract"), dict) else {}
    ts = contract.get("tradingsymbol") or top.get("tradingsymbol")
    by_idea = held.get(f"idea:{pay['idea_id']}") if pay.get("idea_id") else None
    return by_idea or (held.get(f"ts:{str(ts).upper()}") if ts else None)


def _chase(item: dict) -> tuple[float | None, float | None]:
    """(how far the live price ran past the alert price in %, the one chase limit in %) from the risk gate's
    premium_chase check as served (risk.yaml entry.max_premium_chase_percent); None when not served."""
    gate = item.get("risk_gate") if isinstance(item.get("risk_gate"), dict) else {}
    check = next((c for c in gate.get("checks") or [] if isinstance(c, dict) and c.get("name") == "premium_chase"), {})
    return _num(check.get("value")), _num(check.get("limit"))


def _price(v: float) -> str:
    return f"{v:,.2f}"


def held_words(alert_price: Any, fill: Any, limit: Any = None) -> str:
    """'You hold this: bought at 143.28, 6.3% above the alert price (chase limit 5%)'. A fact about your own trade:
    advisory, never a block. Without both prices it says only that you hold it."""
    a, f, lim = _num(alert_price), _num(fill), _num(limit)
    if a is None or f is None or a <= 0:
        return f"{HELD}: bought at {_price(f)}" if f is not None else f"{HELD}."
    pct = (f - a) / a * 100
    where = "at the alert price" if abs(pct) < 0.05 else f"{abs(pct):.1f}% {'above' if pct > 0 else 'below'} the alert price"
    tail = f" (chase limit {lim:g}%)" if lim is not None and pct > 0 else ""
    return f"{HELD}: bought at {_price(f)}, {where}{tail}"


def _reason(life: dict) -> str:
    """The lifecycle's own reason for the change, without its 'Was ready at 10:02. No longer takeable since 10:08: '."""
    words = str(life.get("words") or "")
    return words.split(": ", 1)[1] if ": " in words else str(life.get("reason") or "")


def is_missed(item: dict, life: dict) -> bool:
    """A sent idea was missed: the price already ran past the chase limit (the risk gate's premium_chase check as
    served, or the lifecycle's own reason saying so). A spread or data reason is not a miss: it can come back."""
    pct, limit = _chase(item)
    if pct is not None and limit is not None and pct > limit:
        return True
    return _reason(life).lower().startswith(("premium already ran", "price already ran"))


def missed_words(item: dict, life: dict, alert_price: Any) -> str:
    """Why a sent idea was missed, short: 'Missed: price ran 7.1% past the alert price 134.80 (chase limit 5%)' when
    the chase check gives the figures, else 'Missed: ' and the lifecycle's own reason."""
    pct, limit = _chase(item)
    a = _num(alert_price)
    if pct is not None and pct > 0:
        at = f" {_price(a)}" if a is not None else ""
        tail = f" (chase limit {limit:g}%)" if limit is not None else ""
        return f"{MISSED}: price ran {pct:.1f}% past the alert price{at}{tail}"
    reason = _reason(life)
    return f"{MISSED}: {reason[:1].lower()}{reason[1:]}" if reason else MISSED


def settle(item: dict, status: str, band: str, why: str | None, life: dict, held: dict | None,
           alert_price: Any = None) -> tuple[str, str, str | None]:
    """The one placement of an idea card: (status, band, why) after the rule above. ``held`` = held_of(...)."""
    if held is not None:
        _, limit = _chase(item)
        return HELD, WATCH, held_words(alert_price, held.get("avg_price"), limit)
    state = life.get("state")
    if band == ACT and state in NOT_TAKEABLE and status != "Confirming again":
        if state == lifecycle.NO_LONGER_TAKEABLE and is_missed(item, life):
            return MISSED, WATCH, missed_words(item, life, alert_price)
        return status, WATCH, why
    return status, band, why


def needs_you(result: dict) -> dict:
    """The list of what needs you now from one /monitor build: {count, items: [{key, kind, idea_id, event_id, alert_id,
    label, at}]}, in the Desk's Act now order. The Desk view's Act now group is this list (ideas/desk_view.act_rows)."""
    from ideas import desk_view
    rows = desk_view.act_rows(result)
    items = [{"key": r["key"], "kind": r.get("kind"), "idea_id": r.get("idea_id"), "label": r.get("label"), "at": r.get("at"),
              "event_id": r["key"].split(":", 1)[1] if r["key"].startswith("idea:") else None,
              "alert_id": r["key"].split(":", 1)[1] if r["key"].startswith("alert:") else None} for r in rows]
    return {"count": len(items), "items": items}
