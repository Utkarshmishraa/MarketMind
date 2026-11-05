"""T-2512 (the T-391.3 gap): which MarketMind idea a personal leg came from, recorded on the leg.

The rule (one rule for new legs and for past legs; segment-generic: option buy or sell, futures, equity):
  * the idea was shown on the Desk (any live idea of the ideas service, ``GET /api/ideas/list``; T-2909: never-alerted
    ideas too, the Desk lists every idea since T-2877) and its shown time is its first alert event (IDEA / NEW_IDEA / ACTIVATED, not voided);
  * same contract: the idea's ``contract.tradingsymbol`` (option, future) or its ``symbol`` (a stock idea) equals the
    leg's tradingsymbol, and the exchanges agree when both are stated;
  * same side: the idea's side (BUY / SELL, the contract's side) equals the leg's side;
  * the leg's first fill (``opened_at``, else ``first_seen``) is at or after the shown time and at most the window
    (``config/tracker.yaml`` ``tracker.idea_match_window_minutes``, UNCALIBRATED) after it;
  * several such ideas: the closest earlier one (the latest shown time; equal times: the smallest idea id);
  * none: OWN_CALL. Never a guess: a leg with no entry time is OWN_CALL too.
The owner's own link on the trade (``personal_idea_link_events``, latest action) wins over the rule: LINK to an idea
that is in the ideas read = IDEA (basis USER_LINK); UNLINK = OWN_CALL (basis USER_UNLINK).

Recording: ``PersonalTracker.match_ideas`` runs every worker pass. It matches every leg that has no row in
``personal_idea_match`` (a new leg at its first pass after the fill; every past leg once, the backfill), one ideas read
per IST day needed. A day whose ideas could not be read writes nothing (the legs are retried after ``RETRY_SECONDS``),
so an unreachable ideas service never turns into "Own call". Written once per leg (INSERT OR IGNORE); a new link or
unlink by the owner deletes the leg's row so the next pass records it again. Labels only: nothing here approves, sizes,
blocks or places anything.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from shared.contracts.session_date import IST   # the one IST

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "tracker.yaml"
WINDOW_KEY = "idea_match_window_minutes"
ALERT_EVENTS = frozenset({"IDEA", "NEW_IDEA", "ACTIVATED"})
IDEA, OWN_CALL = "IDEA", "OWN_CALL"
RULE = "same contract and side, first fill within the window after the idea was shown; closest earlier idea"
PAGE = 500                 # the ideas list's largest page (GET /api/ideas/list limit le=500)
MAX_DAYS_PER_PASS = 5      # the backfill reads at most this many IST days per pass (one read each)
RETRY_SECONDS = 60         # a day whose ideas read failed is not asked again sooner


def load_window(path: Path | None = None) -> float:
    """``tracker.idea_match_window_minutes`` (the one value; registry alerts.personal_idea_match_window)."""
    from config_cache import load_yaml
    raw = ((load_yaml(path or CONFIG_PATH) or {}).get("tracker")) or {}
    value = float(raw[WINDOW_KEY])
    if value <= 0:
        raise ValueError(f"config/tracker.yaml tracker.{WINDOW_KEY} must be above 0, got {value}")
    return value


def _at(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _up(value: Any) -> str:
    return str(value or "").strip().upper()


def shown_at(idea: dict) -> datetime | None:
    """The idea's first alert time (IDEA / NEW_IDEA / ACTIVATED, voided events left out)."""
    times = [_at(e.get("at")) for e in idea.get("events") or []
             if isinstance(e, dict) and _up(e.get("type")) in ALERT_EVENTS and not e.get("void_reason")]
    times = [t for t in times if t is not None]
    return min(times) if times else None


def idea_contract(idea: dict) -> tuple[str, str]:
    """(tradingsymbol, exchange or "") the idea is traded on: the F&O contract, else the stock symbol."""
    contract = idea.get("contract") if isinstance(idea.get("contract"), dict) else {}
    symbol = contract.get("tradingsymbol") or idea.get("symbol")
    return _up(symbol), _up(contract.get("exchange"))


def entry_at(leg: dict) -> datetime | None:
    """The leg's first fill time (opened_at; first_seen for a leg recorded without one)."""
    return _at(leg.get("opened_at") or leg.get("first_seen"))


def match_leg(leg: dict, ideas: Iterable[dict], window_minutes: float) -> dict:
    """The rule (module docstring) for one leg. {"state": IDEA | OWN_CALL, "idea_id", "idea_type", "shown_at",
    "entry_at"}. Pure."""
    entered = entry_at(leg)
    out = {"state": OWN_CALL, "idea_id": None, "idea_type": None, "shown_at": None,
           "entry_at": entered.isoformat() if entered else None}
    symbol, exchange, side = _up(leg.get("tradingsymbol")), _up(leg.get("exchange")), _up(leg.get("side"))
    if entered is None or not symbol or not side:
        return out
    window = timedelta(minutes=float(window_minutes))
    best: tuple[datetime, str, dict] | None = None
    for idea in ideas:
        idea_id = str(idea.get("idea_id") or "")
        shown = shown_at(idea)
        key, idea_exchange = idea_contract(idea)
        if (not idea_id or shown is None or key != symbol or _up(idea.get("side")) != side   # an idea with no stated side never matches (no guess)
                or (exchange and idea_exchange and exchange != idea_exchange)
                or not shown <= entered <= shown + window):
            continue
        # the closest earlier idea: the latest shown time; equal times: the smallest id (stable)
        if best is None or shown > best[0] or (shown == best[0] and idea_id < best[1]):
            best = (shown, idea_id, idea)
    if best is not None:
        out.update(state=IDEA, idea_id=best[1], idea_type=best[2].get("family") or None, shown_at=best[0].isoformat())
    return out


def days_for(leg: dict, window_minutes: float) -> list[str]:
    """The IST days whose ideas can match this leg: the day of its first fill, and the day the window starts on."""
    entered = entry_at(leg)
    if entered is None:
        return []
    first = (entered - timedelta(minutes=float(window_minutes))).astimezone(IST).date()
    last = entered.astimezone(IST).date()
    return [(first + timedelta(days=n)).isoformat() for n in range((last - first).days + 1)]


# ── storage (the Tracker database, through TradeRepository.connect: WAL + busy_timeout) ───────────────────────────────

def unmatched(conn) -> list[dict]:
    """Every leg (open or closed) with no recorded match, with the owner's latest link action on it."""
    rows = conn.execute(
        "SELECT p.id, p.payload FROM personal_positions p LEFT JOIN personal_idea_match m ON m.position_id = p.id "
        "WHERE m.position_id IS NULL ORDER BY p.first_seen").fetchall()
    legs = []
    for row in rows:
        leg = json.loads(row["payload"])
        link = conn.execute("SELECT action, idea_id FROM personal_idea_link_events WHERE position_id=? "
                            "ORDER BY rowid DESC LIMIT 1", (row["id"],)).fetchone()
        leg["_user_link"] = {"action": link["action"], "idea_id": link["idea_id"]} if link else None
        legs.append(leg)
    return legs


def decide(leg: dict, ideas: list[dict], window_minutes: float) -> tuple[dict, str]:
    """(match, basis): the owner's link first (module docstring), else the rule."""
    link = leg.get("_user_link") or {}
    if link.get("action") == "UNLINK":
        entered = entry_at(leg)
        return ({"state": OWN_CALL, "idea_id": None, "idea_type": None, "shown_at": None,
                 "entry_at": entered.isoformat() if entered else None}, "USER_UNLINK")
    if link.get("action") == "LINK":
        idea = next((i for i in ideas if str(i.get("idea_id") or "") == str(link.get("idea_id"))), None)
        if idea is not None:
            entered, shown = entry_at(leg), shown_at(idea)
            return ({"state": IDEA, "idea_id": str(idea["idea_id"]), "idea_type": idea.get("family") or None,
                     "shown_at": shown.isoformat() if shown else None,
                     "entry_at": entered.isoformat() if entered else None}, "USER_LINK")
    return match_leg(leg, ideas, window_minutes), "RULE"


def record(conn, position_id: str, match: dict, basis: str, window_minutes: float, now: datetime) -> bool:
    cursor = conn.execute(
        "INSERT OR IGNORE INTO personal_idea_match (position_id, state, idea_id, idea_type, shown_at, entry_at, basis,"
        " window_minutes, matched_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (position_id, match["state"], match["idea_id"], match["idea_type"], match["shown_at"], match["entry_at"],
         basis, float(window_minutes), now.astimezone(timezone.utc).isoformat()))
    return cursor.rowcount == 1


def forget(conn, position_id: str) -> None:
    """The owner linked or unlinked the trade: its match is recorded again on the next pass."""
    conn.execute("DELETE FROM personal_idea_match WHERE position_id=?", (position_id,))


def matches_for(conn, position_ids: Iterable[str]) -> dict[str, dict]:
    """{position_id: {"state", "idea_id", "idea_type", "basis"}} of the recorded matches among these legs."""
    ids = sorted({str(i) for i in position_ids if i})
    out: dict[str, dict] = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        for row in conn.execute("SELECT position_id, state, idea_id, idea_type, basis FROM personal_idea_match "
                                f"WHERE position_id IN ({','.join('?' * len(chunk))})", chunk):
            out[row["position_id"]] = {"state": row["state"], "idea_id": row["idea_id"],
                                       "idea_type": row["idea_type"], "basis": row["basis"]}
    return out


# ── the ideas read (the ideas service's Desk list; read only) ─────────────────────────────────────────────────────────

async def shown_ideas(client, base: str, day: str, headers: dict | None = None) -> list[dict]:
    """Every live idea of one IST session (all pages), alerted or not (T-2909: the Desk shows every idea, T-2877).
    Raises on any failed read: a day is matched only from a complete list."""
    items: list[dict] = []
    offset = 0
    while True:
        response = await client.get(base + "/api/ideas/list", headers=headers or {}, params={
            "mode": "live", "session": day, "notified_only": "false", "events": "compact", "limit": PAGE,
            "offset": offset})
        response.raise_for_status()
        page = (response.json() or {}).get("items")
        if not isinstance(page, list):
            raise ValueError("ideas list without items")
        items.extend(i for i in page if isinstance(i, dict))
        if len(page) < PAGE:
            return items
        offset += PAGE

