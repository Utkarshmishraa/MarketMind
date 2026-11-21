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
  * T-3460: no idea on the leg's own contract: an option idea of the same series on a nearby strike
    (shared.contracts.nearby_strike: same underlying, type and expiry, at most ``tracker.nearby_strike_max_steps``
    steps away), same side and window, basis NEARBY_STRIKE with its label ("from the RADICO 4650 CE idea, other
    strike (4750)"), never the idea's entry price; the exact contract always wins over a nearby one;
  * none: OWN_CALL. Never a guess: a leg with no entry time is OWN_CALL too.
The owner's own link on the trade (``personal_idea_link_events``, latest action) wins over the rule: LINK to an idea
that is in the ideas read = IDEA (basis USER_LINK); UNLINK = OWN_CALL (basis USER_UNLINK). Next (T-2928, live 5 Nov:
MUTHOOTFIN 2850 CE linked by the ideas service at 14:28, 4 h 43 min after its alert, so outside the window) the ideas
service's own link of the idea to this leg (``approval.position_id`` with link state ENTERED / CLOSED: a Desk approval,
the automatic link on the exact contract, an adoption) = IDEA (basis IDEA_LINK), whatever the idea's state since (an
expired idea keeps it). Each IDEA match keeps the idea's entry price (``idea_entry``: the closed leg's chase check).

Recording: ``PersonalTracker.match_ideas`` runs every worker pass. It matches every leg that has no row in
``personal_idea_match`` (a new leg at its first pass after the fill; every past leg once, the backfill), one ideas read
per IST day needed. A day whose ideas could not be read writes nothing (the legs are retried after ``RETRY_SECONDS``),
so an unreachable ideas service never turns into "Own call". Written once per leg (INSERT OR IGNORE); a new link or
unlink by the owner deletes the leg's row so the next pass records it again. T-2928: a leg the rule called OWN_CALL
before it closed is matched once more after its close (the ideas service's link may come after the first pass), then
never again. Labels only: nothing here approves, sizes,
blocks or places anything.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from shared.contracts import nearby_strike
from shared.contracts.session_date import IST   # the one IST
from shared.observability.packed_read import packed_dicts

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "tracker.yaml"
WINDOW_KEY = "idea_match_window_minutes"
ALERT_EVENTS = frozenset({"IDEA", "NEW_IDEA", "ACTIVATED"})
IDEA, OWN_CALL = "IDEA", "OWN_CALL"
NEARBY = nearby_strike.NEARBY   # T-3460: the basis of a match on a nearby strike of the idea's option
LINKED_STATES = frozenset({"ENTERED", "CLOSED"})   # an ideas-service link that holds (or held) this leg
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


def idea_entry(idea: dict) -> float | None:
    """The idea's entry price (the ideas list's ``entry``), else None. Never a guess."""
    try:
        value = float(idea.get("entry"))
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _idea_match(idea: dict, entered: datetime | None) -> dict:
    shown = shown_at(idea)
    return {"state": IDEA, "idea_id": str(idea["idea_id"]), "idea_type": idea.get("family") or None,
            "shown_at": shown.isoformat() if shown else None, "entry_at": entered.isoformat() if entered else None,
            "idea_entry": idea_entry(idea), "nearby_label": None}


def linked_idea(leg: dict, ideas: Iterable[dict]) -> dict | None:
    """T-2928: the idea the ideas service linked to this leg (approval.position_id = the leg id, link ENTERED or
    CLOSED), else None."""
    leg_id = str(leg.get("id") or "")
    for idea in ideas:
        approval = idea.get("approval") if isinstance(idea.get("approval"), dict) else {}
        if (leg_id and idea.get("idea_id") and str(approval.get("position_id") or "") == leg_id
                and _up(approval.get("link_state")) in LINKED_STATES):
            return idea
    return None


def match_leg(leg: dict, ideas: Iterable[dict], window_minutes: float, nearby_rule: dict | None = None) -> dict:
    """The rule (module docstring) for one leg. {"state": IDEA | OWN_CALL, "idea_id", "idea_type", "shown_at",
    "entry_at", "idea_entry", "nearby_label"}. T-3460: with ``nearby_rule`` (shared.contracts.nearby_strike.load_rule)
    an option leg with no idea on its own contract matches an idea on a nearby strike of the same series (same side and
    window), with ``nearby_label`` set and no ``idea_entry`` (another strike's premium is never compared). Pure."""
    entered = entry_at(leg)
    out = {"state": OWN_CALL, "idea_id": None, "idea_type": None, "shown_at": None,
           "entry_at": entered.isoformat() if entered else None, "idea_entry": None, "nearby_label": None}
    symbol, exchange, side = _up(leg.get("tradingsymbol")), _up(leg.get("exchange")), _up(leg.get("side"))
    if entered is None or not symbol or not side:
        return out
    window = timedelta(minutes=float(window_minutes))
    best: tuple[tuple, str, dict, dict | None] | None = None
    for idea in ideas:
        idea_id = str(idea.get("idea_id") or "")
        shown = shown_at(idea)
        key, idea_exchange = idea_contract(idea)
        if (not idea_id or shown is None or _up(idea.get("side")) != side   # an idea with no stated side never matches (no guess)
                or (exchange and idea_exchange and exchange != idea_exchange)
                or not shown <= entered <= shown + window):
            continue
        near = None if key == symbol else nearby_strike.nearby(key, symbol, nearby_rule)
        if key != symbol and near is None:
            continue
        # the exact contract first; then the closest earlier idea (the latest shown time), the fewest strike steps, the
        # smallest id (stable)
        rank = (near is None, shown, -(near or {}).get("steps", 0))
        if best is None or rank > best[0] or (rank == best[0] and idea_id < best[1]):
            best = (rank, idea_id, idea, near)
    if best is not None:
        rank, idea_id, idea, near = best
        out.update(state=IDEA, idea_id=idea_id, idea_type=idea.get("family") or None, shown_at=rank[1].isoformat(),
                   idea_entry=None if near else idea_entry(idea), nearby_label=(near or {}).get("label"))
    return out


def days_for(leg: dict, window_minutes: float) -> list[str]:
    """The IST days whose ideas can match this leg: the day of its first fill, and the day the window starts on."""
    entered = entry_at(leg)
    if entered is None:
        return []
    first = (entered - timedelta(minutes=float(window_minutes))).astimezone(IST).date()
    last = entered.astimezone(IST).date()
    return [(first + timedelta(days=n)).isoformat() for n in range((last - first).days + 1)]


# â”€â”€ storage (the Tracker database, through TradeRepository.connect: WAL + busy_timeout) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def unmatched(conn) -> list[dict]:
    """Every leg (open or closed) with no recorded match, and (T-2928) every CLOSED leg the rule called OWN_CALL before
    it closed (``_recheck`` True: matched once more after the close), with the owner's latest link action on it."""
    rows = packed_dicts(conn,   # T-4303: one SQLite step, not a turn per leg
        "SELECT p.id, p.payload, m.position_id IS NOT NULL AS recheck FROM personal_positions p "
        "LEFT JOIN personal_idea_match m ON m.position_id = p.id "
        "WHERE m.position_id IS NULL OR (m.state = 'OWN_CALL' AND m.basis = 'RULE' AND p.status = 'CLOSED' "
        "AND p.closed_at IS NOT NULL AND m.matched_at < p.closed_at) ORDER BY p.first_seen")
    legs = []
    for row in rows:
        leg = json.loads(row["payload"])
        leg["_recheck"] = bool(row["recheck"])
        link = conn.execute("SELECT action, idea_id FROM personal_idea_link_events WHERE position_id=? "
                            "ORDER BY rowid DESC LIMIT 1", (row["id"],)).fetchone()
        leg["_user_link"] = {"action": link["action"], "idea_id": link["idea_id"]} if link else None
        legs.append(leg)
    return legs


def decide(leg: dict, ideas: list[dict], window_minutes: float, nearby_rule: dict | None = None) -> tuple[dict, str]:
    """(match, basis): the owner's link first (module docstring), else the rule (basis RULE, or NEARBY_STRIKE for a
    nearby-strike match, T-3460)."""
    link = leg.get("_user_link") or {}
    if link.get("action") == "UNLINK":
        entered = entry_at(leg)
        return ({"state": OWN_CALL, "idea_id": None, "idea_type": None, "shown_at": None,
                 "entry_at": entered.isoformat() if entered else None, "idea_entry": None, "nearby_label": None}, "USER_UNLINK")
    if link.get("action") == "LINK":
        idea = next((i for i in ideas if str(i.get("idea_id") or "") == str(link.get("idea_id"))), None)
        if idea is not None:
            return _idea_match(idea, entry_at(leg)), "USER_LINK"
    idea = linked_idea(leg, ideas)   # T-2928: the ideas service's own link of this leg (kept after the idea ended)
    if idea is not None:
        return _idea_match(idea, entry_at(leg)), "IDEA_LINK"
    found = match_leg(leg, ideas, window_minutes, nearby_rule)
    return found, NEARBY if found.get("nearby_label") else "RULE"


def record(conn, position_id: str, match: dict, basis: str, window_minutes: float, now: datetime,
           recheck: bool = False) -> bool:
    """Write the leg's match once (INSERT OR IGNORE); ``recheck`` (T-2928: the after-close match of an OWN_CALL leg)
    replaces the earlier OWN_CALL row, stamped now, so the leg is never re-checked again. True when a match is new."""
    cursor = conn.execute(
        f"INSERT OR {'REPLACE' if recheck else 'IGNORE'} INTO personal_idea_match (position_id, state, idea_id,"
        " idea_type, shown_at, entry_at, basis, window_minutes, matched_at, idea_entry, nearby_label)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (position_id, match["state"], match["idea_id"], match["idea_type"], match["shown_at"], match["entry_at"],
         basis, float(window_minutes), now.astimezone(timezone.utc).isoformat(), match.get("idea_entry"),
         match.get("nearby_label")))
    return cursor.rowcount == 1 and (not recheck or match["state"] == IDEA)


def forget(conn, position_id: str) -> None:
    """The owner linked or unlinked the trade: its match is recorded again on the next pass."""
    conn.execute("DELETE FROM personal_idea_match WHERE position_id=?", (position_id,))


def matches_for(conn, position_ids: Iterable[str]) -> dict[str, dict]:
    """{position_id: {"state", "idea_id", "idea_type", "basis", "idea_entry", "nearby_label"}} of the recorded matches
    among these legs."""
    ids = sorted({str(i) for i in position_ids if i})
    out: dict[str, dict] = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        for row in packed_dicts(conn, "SELECT position_id, state, idea_id, idea_type, basis, idea_entry, nearby_label FROM "
                                f"personal_idea_match WHERE position_id IN ({','.join('?' * len(chunk))})", chunk):
            out[row["position_id"]] = {"state": row["state"], "idea_id": row["idea_id"],
                                       "idea_type": row["idea_type"], "basis": row["basis"],
                                       "idea_entry": row["idea_entry"], "nearby_label": row["nearby_label"]}
    return out


# â”€â”€ the ideas read (the ideas service's Desk list; read only) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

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

