"""T-2771: Tomorrow's watchlist, the READ side (the premarket plan's source and view: Morning brief, Desk line before
the open, Dashboard). Kept apart from the job (ideas/tomorrow_watchlist.py: ranking, evidence, fired record, CLI) so the
ideas service's request path loads only these reads, never the backtest or outcome-record builders. Read only: a GET
never writes; RESEARCH, advisory only."""
from __future__ import annotations

import json
import logging
from datetime import date, datetime
from typing import Mapping

import shared.session
from ideas.clock import IST

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

LABEL = "RESEARCH"
ADVISORY = ("Research list from closing prices: what to watch next session and why. Advisory only: not an alert, an "
            "idea or an order.")


def _row(r) -> dict:
    r = dict(r)
    return {"body": json.loads(r["body_json"]), "fired": json.loads(r["fired_json"]) if r.get("fired_json") else None,
            "tracked_at": r.get("tracked_at")}


def _has_table(conn) -> bool:
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tomorrow_watchlist'").fetchone())


def read(ledger, target: str | None = None, *, before: str | None = None) -> dict | None:
    """The list for ``target`` (default: the newest; ``before``: the newest whose session is earlier). Read only."""
    if not ledger.exists():
        return None
    with ledger.read() as conn:
        if not _has_table(conn):
            return None
        if target:
            row = conn.execute("SELECT * FROM tomorrow_watchlist WHERE target_session=?", (target,)).fetchone()
        elif before:
            row = conn.execute("SELECT * FROM tomorrow_watchlist WHERE target_session<? ORDER BY target_session DESC "
                               "LIMIT 1", (before,)).fetchone()
        else:
            row = conn.execute("SELECT * FROM tomorrow_watchlist ORDER BY target_session DESC LIMIT 1").fetchone()
    return _row(row) if row else None


# ── read view (the premarket plan: Morning brief, Desk card, Dashboard) ──────────────────────────────────────────────
def _day_words(iso: str) -> str:
    return date.fromisoformat(iso).strftime("%a %d %b")


def view(row: dict | None, previous: dict | None, gift: Mapping | None, now: datetime) -> dict:
    """The read shape. ``desk_visible`` only before the list's session opens (shared.session: 09:15 on a regular
    day); in and after that session it is the day's list, said so. ``gift``: market-data's estimate (attached only
    when it is for the list's session)."""
    now = now.astimezone(IST)
    prev = None
    if previous and previous.get("fired"):
        f = previous["fired"]
        prev = {"session": previous["body"].get("target_session"), "text": f"Last watchlist "
                f"({_day_words(previous['body']['target_session'])}): {f.get('text')}", **{k: f.get(k) for k in (
                    "count", "fired", "won", "lost", "net_rupees_1_lot")}}
    base = {"label": LABEL, "advisory": ADVISORY, "previous": prev, "decision_support_only": True}
    if not row:
        return {**base, "state": "NONE", "desk_visible": False, "picks": [], "count": 0, "target_session": None,
                "title": "Tomorrow's watchlist", "text": "Tomorrow's watchlist: not built yet (it is made after the close)"}
    body = row["body"]
    target = date.fromisoformat(body["target_session"])
    try:
        opens = shared.session.session_open_at(target)
    except Exception:  # noqa: BLE001 - an unreadable calendar: never shown as upcoming (fail closed)
        opens = None
    picks = [dict(p) for p in body.get("picks") or []]
    n = len(picks)
    upcoming = opens is not None and now < opens
    title = "Tomorrow's watchlist" if upcoming \
        else "Today's watchlist (picked at the last close)" if target == now.date() else "Last watchlist"
    tail = " for today" if upcoming and target == now.date() else ""
    out = {**base, "state": "UPCOMING" if upcoming else "PAST", "desk_visible": upcoming, "title": title,
           "text": f"{title}: {n} pick{'' if n == 1 else 's'}{tail}", "count": n, "picks": picks,
           "target_session": body["target_session"], "built_from": body.get("built_from"), "built_at": body.get("built_at"),
           "notes": body.get("notes") or [], "fired": row.get("fired"), "gap": None}
    if gift and gift.get("status") == "OK" and gift.get("target_session") == body["target_session"] \
            and isinstance(gift.get("implied_gap_pct"), (int, float)):
        gap = float(gift["implied_gap_pct"])
        out["gap"] = {"implied_gap_pct": gap, "line": gift.get("line") or None, "as_of": gift.get("gift_at"),
                      "label": gift.get("label") or "RESEARCH"}
        for p in picks:
            first = (p.get("types") or [{}])[0]
            up = "above" in str(first.get("words") or "")
            if gap and (gap > 0) == up:
                p["gap_note"] = (f"GIFT NIFTY points to a {'higher' if gap > 0 else 'lower'} open "
                                 f"({gap:+.2f}%): the level may be reached at the open")
    return out


def read_rows(trading_db) -> dict:
    """GET-path read (the premarket plan's source): {row, previous} = the newest list and the record of the last list
    that ran (the newest itself once tracked, else the one before); {error} when unreadable. Never raises."""
    from ideas.paper_ledger import PaperLedger, ledger_path
    try:
        ledger = PaperLedger(ledger_path(trading_db))
        row = read(ledger)
        previous = row if row and row.get("fired") else read(ledger, before=row["body"]["target_session"]) if row else None
        return {"row": row, "previous": previous}
    except Exception as exc:  # noqa: BLE001 - display input: unreadable is said, never an empty list
        _log.warning("tomorrow_watchlist_unreadable error=%s", type(exc).__name__)
        return {"error": type(exc).__name__}


def view_of(rows: Mapping | None, gift: Mapping | None, now: datetime) -> dict:
    """``view`` of a ``read_rows`` answer; a failed or missing read is said, never an empty list."""
    if not isinstance(rows, Mapping) or rows.get("error"):
        why = (rows or {}).get("error") if isinstance(rows, Mapping) else "no answer"
        return {"label": LABEL, "state": "UNAVAILABLE", "desk_visible": False, "picks": [], "count": 0,
                "previous": None, "title": "Tomorrow's watchlist",
                "text": f"Tomorrow's watchlist: could not be read ({why})"}
    return view(rows.get("row"), rows.get("previous"), gift, now)
