"""T-993 (owner 17 Oct 2026; finding T-981 on his own trades: gains peak around 10:40 and are then given back, quick
re-entries lose, trades taken after a win do worse): the keep-the-gains facts of the trades service.

ADVISORY ONLY (D-006): every figure here is a fact about the owner's own trades. Nothing blocks, gates, sizes or
approves a trade, and nothing here is buy or sell advice.

* The day's best point: the running maximum of THE day net (``fills_basis.day_net`` as ``PersonalTracker._day_net``
  serves it; never computed a second time), recorded by the worker's in-session passes and by the read after the close,
  one row per session (``personal_day_best``, migration 8). The session comes from shared.session through the caller
  (``personal_trades.session_day``).
* ``kept_today``: the best point, the share of it still in hand now and the trades opened since it.
* ``reentry_record`` / ``after_exit``: his re-entries on the same underlying within the window after an exit (options,
  futures and equity alike), over the lookback, for the 5-minute after-exit card.
* ``advisories`` (T-2691, 2 Nov 2026: best +39,918 at 12:16, closed +11,839 after 10 more trades; 30-day re-entries
  within 5 min: 47, 14 won, net -21,692): the plain advisory lines Trades shows: the day net has given back more than
  ``giveback_advisory_pct`` of today's best point, and a leg opened within ``cooldown_after_loss_minutes`` (the owner's
  one cool-down preference, guardrails.yaml) after a losing exit on the same underlying. Words only, never a block.
* ``gave_back_sessions``: per session the best point, the close and the amount given back (best - close). Sessions
  before recording began keep their close (``personal_day_net``, T-2113) and say "best not recorded": the recorded
  fills give only the realised path, not the open P&L the day net includes, so a past best cannot be rebuilt honestly.

Time comes in as ``now`` (the caller's clock); this module reads no clock and no session rule of its own."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from trades.personal_rules import _iso, _num, _parse
from shared.contracts.session_date import IST

KEEP_BASIS = ("the day net every screen shows (each leg's P&L from its own entry, minus the charges paid today); the "
              "best point is its highest value seen by the trades service's passes in the session and at the read "
              "after the close")
REENTRY_BASIS = ("your stored legs: a re-entry is a leg opened within the window after another leg on the same "
                 "underlying was closed, on the same session day (options, futures and equity alike); won = closed with "
                 "a net above 0 after charges; open re-entries are not counted; legs with unknown P&L are left out and "
                 "counted")
GAVE_BACK_BASIS = ("per session: the best point recorded by the trades service, the day net it closed with, and "
                   "best minus close; sessions before recording began (31 Oct 2026) show their close only")
GAVE_BACK_SESSIONS_SHOWN = 10   # display: the Performance card's rows (owner brief, T-993 part 3)
ADVISORY_TAIL = "A fact about your own trades, not advice; nothing is blocked."   # T-2691 (D-006)


def underlying_of(rec: dict) -> str:
    """The underlying a leg trades: an option's or a future's `underlying`, else (equity) the symbol itself."""
    return str(rec.get("underlying") or rec.get("tradingsymbol") or "").strip().upper()


def _opened(rec: dict) -> datetime | None:
    return _parse(rec.get("opened_at")) or _parse(rec.get("first_seen"))


def _net(rec: dict) -> float | None:
    realised, costs = _num(rec.get("realised")), _num(rec.get("costs"))
    return None if realised is None or costs is None else realised - costs


# ── the recorded best point ───────────────────────────────────────────────────────────────────────────────────────
def best_row(conn, session: str) -> dict | None:
    row = conn.execute("SELECT session, best, best_at, close, close_at, given_back FROM personal_day_best "
                       "WHERE session=?", (session,)).fetchone()
    return dict(row) if row is not None else None


def record_best(conn, session: str, value: float, at: datetime, close: bool = False) -> dict:
    """Keep the running maximum of the session's day net. ``close`` (the read after the session's close): the value is
    also the session's close, and the amount given back is stored as best - close (the best is at least the close)."""
    now = _iso(at)
    row = best_row(conn, session)
    if row is None:
        conn.execute("INSERT INTO personal_day_best(session, best, best_at, updated_at) VALUES (?,?,?,?)",
                     (session, round(value, 2), now, now))
    elif value > float(row["best"]) + 1e-9:
        conn.execute("UPDATE personal_day_best SET best=?, best_at=?, updated_at=? WHERE session=?",
                     (round(value, 2), now, now, session))
    if close:
        best = float(best_row(conn, session)["best"])
        conn.execute("UPDATE personal_day_best SET close=?, close_at=?, given_back=?, updated_at=? WHERE session=?",
                     (round(value, 2), now, round(max(best, value) - value, 2), now, session))
    return best_row(conn, session)


# ── Kept today ────────────────────────────────────────────────────────────────────────────────────────────────────
def kept_today(row: dict | None, day_net: dict, legs: list[dict] | None) -> dict:
    """The "Kept today" facts of the session ``day_net`` is about: best point (rupees and when), the share of it still in
    hand now, how much is given back and the trades opened since the best point (a carried-in leg is not an entry;
    ``legs`` None = the stored legs are not readable, so that count is unknown).
    state OK | NO_GAIN (the day never went above zero) | NOT_RECORDED | UNKNOWN (no day net now)."""
    session = day_net.get("date")
    out = {"session": session, "state": "NOT_RECORDED", "best": None, "best_at": None, "now": _num(day_net.get("value")),
           "kept_pct": None, "given_back": None, "trades_since": None, "basis": KEEP_BASIS, "reason": None}
    if row is None:
        out["reason"] = (f"no best point recorded for the {session} session yet: recording starts at the first "
                         "in-session pass with a live day net")
        return out
    best, best_at = float(row["best"]), _parse(row["best_at"])
    value = out["now"]
    if value is not None and value > best:   # moved above the last recorded pass: the best is now
        best, best_at = value, _parse(day_net.get("as_of")) or best_at
    since = (sum(1 for leg in legs if not leg.get("carried") and (_opened(leg) or best_at) > best_at)
             if best_at and legs is not None else None)
    out.update(best=round(best, 2), best_at=_iso(best_at), trades_since=since)
    if value is None:
        out.update(state="UNKNOWN", reason=day_net.get("reason") or "the day net is not known now")
        return out
    out["given_back"] = round(best - value, 2)
    if best <= 0:
        out.update(state="NO_GAIN", reason="the day net has not been above zero today")
        return out
    out.update(state="OK", kept_pct=round(max(value, 0.0) / best * 100))
    return out


# ── re-entries and the after-exit card ────────────────────────────────────────────────────────────────────────────
def reentry_record(records_by_day: dict[str, list[dict]], today: date, window_minutes: float,
                   lookback_days: int) -> dict:
    """His own re-entry record over the last ``lookback_days`` calendar days up to ``today``: legs opened within
    ``window_minutes`` after another leg on the SAME underlying closed, on the same session day; how many won and their
    net after charges. A fact about his trades (D-006), never advice or a block."""
    window, floor = timedelta(minutes=window_minutes), (today - timedelta(days=lookback_days)).isoformat()
    n = won = unknown = 0
    net = 0.0
    for day, recs in records_by_day.items():
        if not floor <= day <= today.isoformat():
            continue
        exits: dict[str, list[datetime]] = {}
        for r in recs:
            at = _parse(r.get("closed_at")) if r.get("status") == "CLOSED" else None
            if at:
                exits.setdefault(underlying_of(r), []).append(at)
        for rec in recs:
            opened = _opened(rec)
            if opened is None or rec.get("status") != "CLOSED" \
                    or not any(timedelta(0) <= opened - at <= window for at in exits.get(underlying_of(rec), [])):
                continue
            leg_net = _net(rec)
            if leg_net is None:
                unknown += 1
                continue
            n, won, net = n + 1, won + (leg_net > 0), net + leg_net
    return {"window_minutes": window_minutes, "lookback_days": lookback_days, "reentries": n, "won": won,
            "net": round(net, 2) if n else None, "unknown": unknown, "basis": REENTRY_BASIS}


def after_exit(today_records: list[dict], now: datetime, window_minutes: float | None, record: dict | None) -> dict | None:
    """The after-exit card's facts: the last exit of today's legs, its underlying, until when the card shows
    (exit + window) and his re-entry record. None when nothing was closed today. The page shows the card while its own
    clock is before ``show_until``; ``active`` is the same answer at ``now``."""
    closed = [(at, r) for r in today_records if r.get("status") == "CLOSED" for at in [_parse(r.get("closed_at"))] if at]
    if not closed:
        return None
    at, rec = max(closed, key=lambda x: x[0])
    out = {"exit_at": _iso(at), "name": rec.get("display_name") or rec.get("tradingsymbol"),
           "underlying": underlying_of(rec) or None, "window_minutes": window_minutes, "show_until": None,
           "active": False, "record": record, "reason": None}
    if window_minutes is None:
        out["reason"] = "the after-exit window (guardrails.yaml after_exit_card_minutes) is not readable"
        return out
    until = at + timedelta(minutes=window_minutes)
    out.update(show_until=_iso(until), active=at <= now < until)
    return out


# ── T-2691: the advisory lines on Trades ─────────────────────────────────────────────────────────────────────────────
def _rupees(value: float) -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}Rs {abs(value):,.0f}"


def give_back_advisory(kept: dict, pct_limit: float | None) -> dict | None:
    """{kind, given_back_pct, limit_pct, text} when today's day net (realised + open, ``kept_today``) has given back MORE
    than ``pct_limit`` per cent of the day's best point; None otherwise, when the best is not above zero or no limit."""
    if pct_limit is None or kept.get("state") != "OK" or not kept.get("best") or kept["best"] <= 0:
        return None
    best, given = float(kept["best"]), float(kept.get("given_back") or 0.0)
    pct = given / best * 100
    if not pct > pct_limit:
        return None
    when = _parse(kept.get("best_at"))
    since = kept.get("trades_since")
    parts = [f"best {_rupees(best)}" + (f" at {when.astimezone(IST):%H:%M}" if when else ""),
             f"now {_rupees(float(kept['now']))}"] + ([f"{since} trade{'' if since == 1 else 's'} since"]
                                                       if isinstance(since, int) else [])
    return {"kind": "give_back", "given_back_pct": round(pct), "limit_pct": pct_limit,
            "text": (f"Advisory: today's P&L has given back {round(pct)}% of its best ({', '.join(parts)}; your "
                     f"give-back line is {pct_limit:g}%). {ADVISORY_TAIL}")}


def reentry_after_loss(today_legs: list[dict] | None, minutes: float | None) -> dict | None:
    """{kind, underlying, exit_at, opened_at, minutes, text} for the LATEST leg of today opened within ``minutes`` after
    a losing exit (net after charges below 0; the realised P&L when the charges are unknown) on the same underlying;
    None when there is none, no window or the legs are unreadable. The re-entry may still be open."""
    if not today_legs or minutes is None:
        return None
    losses: dict[str, list[datetime]] = {}
    for r in today_legs:
        at = _parse(r.get("closed_at")) if r.get("status") == "CLOSED" else None
        net = _net(r)
        net = _num(r.get("realised")) if net is None else net
        if at and net is not None and net < 0:
            losses.setdefault(underlying_of(r), []).append(at)
    window, hit = timedelta(minutes=minutes), None
    for rec in today_legs:
        opened = _opened(rec)
        if opened is None or rec.get("carried"):
            continue
        before = [at for at in losses.get(underlying_of(rec), []) if timedelta(0) <= opened - at <= window]
        if before and (hit is None or opened > hit[0]):
            hit = (opened, max(before), rec)
    if hit is None:
        return None
    opened, exit_at, rec = hit
    gap = int((opened - exit_at).total_seconds() // 60)
    name = underlying_of(rec) or rec.get("tradingsymbol") or "the same underlying"
    return {"kind": "reentry_after_loss", "underlying": name, "exit_at": _iso(exit_at), "opened_at": _iso(opened),
            "minutes": gap, "window_minutes": minutes,
            "text": (f"Advisory: you re-entered {name} {gap} min after a losing exit (exit {exit_at.astimezone(IST):%H:%M}, "
                     f"re-entry {opened.astimezone(IST):%H:%M}; your cool-down preference is {minutes:g} min). "
                     f"{ADVISORY_TAIL}")}


def advisories(kept: dict, today_legs: list[dict] | None, pct_limit: float | None,
               minutes: float | None) -> list[dict]:
    """T-2691: the advisory lines of today, give-back first. Never a gate (D-006)."""
    return [a for a in (give_back_advisory(kept, pct_limit), reentry_after_loss(today_legs, minutes)) if a]


# ── per-session gave-back record ──────────────────────────────────────────────────────────────────────────────────
def gave_back_sessions(conn, current_session: str | None, limit: int = GAVE_BACK_SESSIONS_SHOWN) -> dict:
    """The last ``limit`` sessions, newest first: date, best point, close, given back. A session still running (no close
    yet) is left out. Sessions kept before recording began (personal_day_net only) show the close and RECORDED False."""
    best = {r["session"]: dict(r) for r in conn.execute(
        "SELECT session, best, best_at, close, close_at, given_back FROM personal_day_best").fetchall()}
    kept = {}
    for r in conn.execute("SELECT session, payload FROM personal_day_net").fetchall():
        try:
            kept[r["session"]] = _num(json.loads(r["payload"]).get("value"))
        except ValueError:
            kept[r["session"]] = None
    rows = []
    for session in sorted(set(best) | set(kept), reverse=True):
        b = best.get(session)
        close = _num(b.get("close")) if b else None
        if close is None:
            close = kept.get(session)
        if session == current_session and (b is None or b.get("close") is None):
            continue
        peak = _num(b.get("best")) if b else None
        if peak is not None and close is not None:
            peak = max(peak, close)
        rows.append({"session": session, "best": peak, "best_at": b.get("best_at") if b else None, "close": close,
                     "given_back": round(peak - close, 2) if peak is not None and close is not None else None,
                     "recorded": peak is not None})
        if len(rows) >= limit:
            break
    return {"rows": rows, "basis": GAVE_BACK_BASIS}
