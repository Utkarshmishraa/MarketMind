"""T-3825 / T-3828 (owner 17 Nov 2026, in session: "alert banner and act now are not matching ?"; the owner's MIDCPNIFTY
NOV 14375 CE bought 6.3% above its alert price while its card still said Act now): THE rule for what needs the owner
now, decided once here and read by every surface.

Act now keeps every sent alert until its own exit (owner 16 Nov 2026 13:40, "Keep until exit", T-3687: stop, target,
invalidation, expiry or end of session), drawn in two labelled parts:

* Take now (TAKE): the idea can be taken now (Ready, Ready again, Still ready), or an alert row that needs you while
  unseen (critical or action tier, not about your own position; ideas/desk_view.alert_row), or a takeable Strategy
  idea. THIS is "needs you now": the banner, the header's one alert control and its panel's first view show it.
* Sent, still running (RUNNING): sent earlier, no new entry now: no longer takeable (its line says why, e.g. "Missed:
  price ran 7.1% past the alert price 134.80 (chase limit 5%)"), confirming again, data unavailable; and an idea
  whose contract you already hold: "You hold this: bought at X, N% above the alert price (chase limit 5%)", a fact
  about your own trade from the Tracker's served entry and the alert's price (advisory, never a block, D-006).

The Desk view (ideas/desk_view.py) places its rows by this rule, and the compact /monitor view=alerts answer carries
the Take now part (``needs_you``, ideas/ideas/read_views.alerts_view), so the shell's banner and alert count and the
Ideas page's Take now part are one list. No alert rule, gate, threshold or what counts as Ready changes here: this decides
which list shows a card and its words. Pure: no I/O, no clock.
"""
from __future__ import annotations

from typing import Any

from ideas.alerts import lifecycle
from shared.contracts.numeric import finite_number as _num

ACT, WATCH = "act", "watch"
MISSED = "Missed"
HELD = "You hold this"
# the two parts of Act now: takeable now (what needs you now) and sent earlier, still running until its own exit
TAKE, RUNNING = "take", "running"
PART_TITLES = {TAKE: "Take now", RUNNING: "Sent, still running"}
# the status words of an idea you can take now (desk_view.idea_state; lifecycle STATUS_WORD / READY_AGAIN)
TAKE_WORDS = ("Ready", lifecycle.READY_AGAIN, lifecycle.STATUS_WORD[lifecycle.STILL_VALID])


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
           alert_price: Any = None) -> tuple[str, str, str | None, str | None]:
    """The one placement of an idea card: (status, band, why, part) after the rule above. ``held`` = held_of(...).
    The band is the T-3687 placement unchanged (a sent alert stays in Act until its own exit); ``part`` splits Act now
    into TAKE (takeable now: needs you now) and RUNNING (sent earlier, no new entry now); None outside Act now."""
    if band != ACT:
        # a watch, not-sent or paper row on a contract you hold keeps its band and status (owner 16 Nov: a paper row is
        # never in Act now; owner 9 Nov: a held idea lives on Trades); the held fact is its line only
        if held is not None:
            _, limit = _chase(item)
            why = held_words(alert_price, held.get("avg_price"), limit)
        return status, band, why, None
    if held is not None:   # a sent alert on a contract you hold: it runs, no new entry
        _, limit = _chase(item)
        return HELD, ACT, held_words(alert_price, held.get("avg_price"), limit), RUNNING
    if status in TAKE_WORDS:
        return status, band, why, TAKE
    if life.get("state") == lifecycle.NO_LONGER_TAKEABLE and is_missed(item, life):
        why = missed_words(item, life, alert_price)   # the status word stays "No longer takeable" (T-3687)
    return status, band, why, RUNNING


def needs_you(result: dict) -> dict:
    """The list of what needs you now from one /monitor build: {count, items: [{key, kind, idea_id, event_id, alert_id,
    label, at}]}, in the Desk's order: the Desk view's Take now part, item for item (ideas/desk_view.act_rows)."""
    from ideas import desk_view
    rows = [r for r in desk_view.act_rows(result) if r.get("part") == TAKE]
    items = [{"key": r["key"], "kind": r.get("kind"), "idea_id": r.get("idea_id"), "label": r.get("label"), "at": r.get("at"),
              "event_id": r["key"].split(":", 1)[1] if r["key"].startswith("idea:") else None,
              "alert_id": r["key"].split(":", 1)[1] if r["key"].startswith("alert:") else None} for r in rows]
    return {"count": len(items), "items": items}
