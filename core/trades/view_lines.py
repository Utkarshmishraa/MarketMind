"""The Trades view's short lines (owner 9 Nov 2026, Trades rebuild round 2: more information in fewer words): each
open position's GIFT NIFTY read, its keep-the-gains line and its latest alert (owner 10 Nov: the book's GIFT line is the header's). Each is a few figures and
one word, with its sentence for the ? only; every figure is the tracker's (the at-open estimate of market-data, the
verdict of personal_rules, the recorded events). Pure functions over the positions body; never advice to place an
order, never a block (D-006)."""
from __future__ import annotations

from typing import Any

from shared.contracts import kite_session
from shared.contracts.event_kinds import target_number
from shared.contracts.numeric import parse_number
from shared.contracts.session_date import IST
from trades import alert_actions
from trades.personal_rules import _parse

# the events that are an alert on your own trade (trades.personal_trades ALERT_CLASS and the pullback reads)
ALERT_TYPES = frozenset({"STOP_NEAR", "STOP_HIT", "TRAILING_STOP_HIT", "PLAN_EXIT_NEAR", "PLAN_EXIT_REACHED", "WATCH_LOST",
                         "MIA_STOP_REACHED", "STOP_PRICE_DOUBT", "PULLBACK_READ", "PULLBACK_HOLDING", "PULLBACK_FAILING",
                         "PULLBACK_UNCLEAR", "TARGETS_EXTENDED", "PLAN_RESTARTED", "POSITION_ADDED"})
LEAD = "Your position (personal trade)"



def gift_leg(item: dict) -> dict | None:
    """One leg's GIFT read in a word: with / against / no lean (the sentence for the ?)."""
    read = item.get("gift_read") or {}
    effect = read.get("effect")
    if not effect or effect == "NOT_AVAILABLE":
        return None
    return {"word": {"WITH": "with", "AGAINST": "against", "NO_LEAN": "no lean"}.get(effect, "read"), "help": read.get("words")}


def keep(item: dict) -> dict | None:
    """Keep the gains: the stop the rules would move to and what it locks (``verdict.advised_stop``), or that the stop
    in force already locks a gain, or to book part at the target reached. None when there is nothing to keep."""
    verdict = item.get("verdict") or {}
    entry, qty = parse_number(item.get("avg_price")), parse_number(item.get("quantity"))
    sign = -1 if str(item.get("side") or "").upper() == "SELL" else 1

    def locks(stop: float | None) -> float | None:
        return None if stop is None or entry is None or qty is None else round(sign * (stop - entry) * abs(qty), 2)
    advised = parse_number(verdict.get("advised_stop"))
    if advised is not None:
        return {"word": "trail", "stop": advised, "locks": locks(advised), "help": verdict.get("headline")}
    if verdict.get("action") == "BOOK":
        return {"word": "book part", "stop": None, "locks": None, "help": verdict.get("headline")}
    stop = parse_number((item.get("risk_now") or {}).get("stop"))
    held = locks(stop)
    ltp = parse_number(item.get("ltp"))
    # T-3874 (17 Nov 2026, NIFTY JAN 25000 PE at 290: "locked" stop 501.90, "+1,189.50 kept if it fills" on a -12,584
    # leg): a stop the price is already through (or the price is unknown) is no resting stop and keeps nothing
    if ltp is None or stop is None or sign * (ltp - stop) <= 0:
        return None
    if held is not None and held > 0:
        return {"word": "locked", "stop": stop, "locks": held, "help": "The stop in force is past your entry: this is kept if it fills."}
    return None


def day_notes(positions: dict) -> dict:
    """Owner 11 Nov 2026 (the old Trades lines, restored): the day's advisory lines (give-back from today's best,
    re-entry soon after a losing exit), the entries-today count against your advisory limit, what today's best has
    given back, and the after-exit facts (your re-entry record on the same underlying after your last exit). The
    tracker's day block (personal_views _keep_gains / entries_advisory); advisory only, never a block (D-006).
    T-3432: the top level is the main book's; ``by_account`` holds each Kite account's own notes (its own best, close
    and legs) for the T-3419 selector. The entries count is the book's day block, so only the book's notes carry it."""
    day = positions.get("day") if isinstance(positions.get("day"), dict) else {}
    entries = day.get("entries_advisory") if isinstance(day.get("entries_advisory"), dict) else {}
    out = {"state": "ok", **_account_notes(day, entries)}
    by = day.get("by_account")
    if isinstance(by, dict) and by:
        book = kite_session.book_account().id
        out["by_account"] = {a: {"state": "ok", **_account_notes(block if isinstance(block, dict) else {},
                                                                 entries if a == book else {})}
                             for a, block in by.items()}
    return out


def _account_notes(block: dict, entries: dict) -> dict:
    kept = block.get("kept_today") if isinstance(block.get("kept_today"), dict) else {}
    after = block.get("after_exit") if isinstance(block.get("after_exit"), dict) else None
    record = (after or {}).get("record") if isinstance((after or {}).get("record"), dict) else None
    return {"advisories": [a["text"] for a in block.get("keep_advisories") or [] if isinstance(a, dict) and a.get("text")],
            "advisories_for": block.get("advisories_for"),   # T-4268: "Thu 19 Nov" when the lines are about an earlier session
            "entries": entries.get("text") or entries.get("label"),
            "given_back": parse_number(kept.get("given_back")) if kept.get("state") == "OK" else None,
            "best": parse_number(kept.get("best")) if kept.get("state") == "OK" else None, "best_at": kept.get("best_at"),
            "after_exit": None if not after else {
                "name": after.get("name"), "underlying": after.get("underlying"), "exit_at": after.get("exit_at"),
                "show_until": after.get("show_until"),
                "reentries": (record or {}).get("reentries"), "won": (record or {}).get("won"), "net": parse_number((record or {}).get("net")),
                "window_minutes": (record or {}).get("window_minutes"), "lookback_days": (record or {}).get("lookback_days")}}


def quiet_targets(items: list[dict], day: str | None) -> list[dict]:
    """T-3922 (live 17 Nov: "Last alert Target 2 hit 11:17" on the row while 'Alerts on your trades' listed only Target
    1): the targets after the first are kept quiet on purpose (position_state.decide: one target alert a session, the
    rest are the state line), so they never reach the alert feed the card reads. They are listed here for the card:
    each target reached on session ``day`` whose event did not ring, newest first, with the position, the level and
    why it stayed quiet. Nothing rings because of this list. An event recorded before ``sounds`` was served (None) is
    left out: it cannot be told from one that rang."""
    rows = []
    for item in items or []:
        for e in item.get("events") or []:
            n = target_number(e.get("type")) if isinstance(e, dict) else None
            at = _parse(e.get("at")) if n is not None else None
            if n is None or e.get("sounds") is not False or at is None \
                    or (day and at.astimezone(IST).date().isoformat() != day):
                continue
            rows.append({"id": f"{item.get('id')}:{e.get('type')}", "position_id": item.get("id"),
                         "name": item.get("name") or item.get("tradingsymbol"), "symbol": item.get("tradingsymbol"),
                         "at": e.get("at"), "type": e.get("type"), "n": n, "level": parse_number(e.get("level")),
                         "price": parse_number(e.get("price")),
                         "why": "No sound: the first target of the day rang, the later ones are listed here.",
                         **({"account": item["account"]} if item.get("account") else {})})
    return sorted(rows, key=lambda r: (str(r["at"]), r["n"]), reverse=True)


def latest_alert(item: dict) -> dict | None:
    """The newest alert recorded on this position (stop near or hit, plan exit, pullback read, ...), its time and words."""
    events = [e for e in item.get("events") or [] if isinstance(e, dict) and e.get("type") in ALERT_TYPES
              or (isinstance(e, dict) and str(e.get("type") or "").startswith("TARGET_") and str(e.get("type")).endswith("_HIT"))]
    if not events:
        return None
    # T-4153: two targets reached in one pass carry the same time: the later recorded one (the higher target) is the
    # last alert, never the first of the pass
    _, e = max(enumerate(events), key=lambda p: (str(p[1].get("at") or ""), p[0]))
    words: Any = e.get("summary") or e.get("message") or ""
    if isinstance(words, str) and words.startswith(LEAD):
        words = words.split(". ", 1)[-1]
    # T-3972: the next action, from the plan the row's verdict holds (trades/alert_actions.py), said first on the page
    # T-4270 (live 20 Nov: 'Target 1 hit' beside a card whose Target was 6% away): a target alert names the level it was hit at,
    # so the row can say which target that was
    level = parse_number(e.get("level")) if target_number(e.get("type")) is not None else None
    return {"type": e.get("type"), "at": e.get("at"), "help": words or None,
            "action": alert_actions.action_line(e.get("type"), item.get("verdict")),
            **({"level": level} if level is not None else {})}
