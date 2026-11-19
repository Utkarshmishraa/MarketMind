"""T-993 (owner 17 Oct 2026; finding T-981 on his own trades: gains peak around 10:40 and are then given back, quick
re-entries lose, trades taken after a win do worse): the keep-the-gains facts of the trades service.

ADVISORY ONLY (D-006): every figure here is a fact about the owner's own trades. Nothing blocks, gates, sizes or
approves a trade, and nothing here is buy or sell advice.

* The day's best point: the running maximum of THE day net (``fills_basis.day_net`` as ``PersonalTracker._day_net``
  serves it; never computed a second time), recorded by the worker's in-session passes and by the read after the close,
  one row per Kite account and session (``personal_day_best``, migration 8; keyed by account since migration 13, T-3432:
  a session-only key let the best come from one account and the close from another). The session comes from
  shared.session through the caller (``personal_trades.session_day``); the account ids from
  shared.contracts.kite_session.
* ``kept_today``: the best point, the share of it still in hand now and the trades opened since it.
* ``reentry_record`` / ``after_exit``: his re-entries on the same underlying within the window after an exit (options,
  futures and equity alike), over the lookback, for the 5-minute after-exit card.
* ``advisories`` (T-2691, 2 Nov 2026: best +39,918 at 12:16, closed +11,839 after 10 more trades; 30-day re-entries
  within 5 min: 47, 14 won, net -21,692): the plain advisory lines Trades shows: the day net has given back more than
  ``giveback_advisory_pct`` of today's best point, and a leg opened within ``cooldown_after_loss_minutes`` (the owner's
  one cool-down preference, guardrails.yaml) after a losing exit on the same underlying. Words only, never a block.
* ``gave_back_sessions``: per session, for ONE account, the best point, the close and the amount given back (best - close). Sessions
  before recording began keep their close (``personal_day_net``, T-2113) and say "best not recorded": the recorded
  fills give only the realised path, not the open P&L the day net includes, so a past best cannot be rebuilt honestly.

Time comes in as ``now`` (the caller's clock); this module reads no clock and no session rule of its own."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from trades.personal_rules import _iso, _parse
from shared.contracts.numeric import parse_number
from shared.contracts.kite_session import PRIMARY_ACCOUNT
from shared.contracts.money import rupees
from shared.contracts.session_date import IST

KEEP_BASIS = ("the day net every screen shows (each leg's P&L from its own entry, minus the charges paid today); the "
              "best point is its highest value seen by the trades service's passes in the session and at the read "
              "after the close")
REENTRY_BASIS = ("your stored legs: a re-entry is a leg opened within the window after another leg on the same "
                 "underlying was closed, on the same session day (options, futures and equity alike); won = closed with "
                 "a net above 0 after charges; open re-entries are not counted; legs with unknown P&L are left out and "
                 "counted")
GAVE_BACK_BASIS = ("per session: the best point recorded by the trades service, the day net it closed with, and "
                   "best minus close; the close is the trades closed that day plus the positions still open from their "
                   "own entry, after charges; sessions before recording began (31 Oct 2026) show their close only")
GAVE_BACK_SESSIONS_SHOWN = 10   # display: the Performance card's rows (owner brief, T-993 part 3)
ADVISORY_TAIL = "A fact about your own trades, not advice; nothing is blocked."   # T-2691 (D-006)


def underlying_of(rec: dict) -> str:
    """The underlying a leg trades: an option's or a future's `underlying`, else (equity) the symbol itself."""
    return str(rec.get("underlying") or rec.get("tradingsymbol") or "").strip().upper()


def _opened(rec: dict) -> datetime | None:
    return _parse(rec.get("opened_at")) or _parse(rec.get("first_seen"))


def _net(rec: dict) -> float | None:
    realised, costs = parse_number(rec.get("realised")), parse_number(rec.get("costs"))
    return None if realised is None or costs is None else realised - costs


# ── the recorded best point ───────────────────────────────────────────────────────────────────────────────────────
def best_row(conn, session: str, *, account: str) -> dict | None:
    """The recorded best point of one Kite ``account`` on ``session`` (T-3432: never another account's)."""
    row = conn.execute("SELECT account, session, best, best_at, close, close_at, given_back FROM personal_day_best "
                       "WHERE account=? AND session=?", (account, session)).fetchone()
    return dict(row) if row is not None else None


def record_best(conn, session: str, value: float, at: datetime, close: bool = False, *, account: str) -> dict:
    """Keep the running maximum of one account's day net on the session. ``close`` (the read after the session's
    close): the value is also that account's close, and the amount given back is stored as best - close (the best is
    at least the close). ``value`` must be ``account``'s own day net (T-3432)."""
    now = _iso(at)
    row = best_row(conn, session, account=account)
    if row is None:
        conn.execute("INSERT INTO personal_day_best(account, session, best, best_at, updated_at) VALUES (?,?,?,?,?)",
                     (account, session, round(value, 2), now, now))
    elif value > float(row["best"]) + 1e-9:
        conn.execute("UPDATE personal_day_best SET best=?, best_at=?, updated_at=? WHERE account=? AND session=?",
                     (round(value, 2), now, now, account, session))
    if close:
        best = float(best_row(conn, session, account=account)["best"])
        conn.execute("UPDATE personal_day_best SET close=?, close_at=?, given_back=?, updated_at=? "
                     "WHERE account=? AND session=?",
                     (round(value, 2), now, round(max(best, value) - value, 2), now, account, session))
    return best_row(conn, session, account=account)


# ── Kept today ────────────────────────────────────────────────────────────────────────────────────────────────────
def kept_today(row: dict | None, day_net: dict, legs: list[dict] | None) -> dict:
    """The "Kept today" facts of the session ``day_net`` is about: best point (rupees and when), the share of it still in
    hand now, how much is given back and the trades opened since the best point (a carried-in leg is not an entry;
    ``legs`` None = the stored legs are not readable, so that count is unknown).
    state OK | NO_GAIN (the day never went above zero) | NOT_RECORDED | UNKNOWN (no day net now)."""
    session = day_net.get("date")
    out = {"session": session, "state": "NOT_RECORDED", "best": None, "best_at": None, "now": parse_number(day_net.get("value")),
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
def give_back_advisory(kept: dict, pct_limit: float | None, day_words: str | None = None) -> dict | None:
    """{kind, given_back_pct, limit_pct, text} when today's day net (realised + open, ``kept_today``) has given back MORE
    than ``pct_limit`` per cent of the day's best point; None otherwise, when the best is not above zero or no limit.
    T-4153: ``day_words`` ("Wed 18 Nov") when the session read is not today's (before the day's first read, a weekend):
    the line then names that day in the past tense, never "today"."""
    if pct_limit is None or kept.get("state") != "OK" or not kept.get("best") or kept["best"] <= 0:
        return None
    best, given = float(kept["best"]), float(kept.get("given_back") or 0.0)
    pct = given / best * 100
    if not pct > pct_limit:
        return None
    when = _parse(kept.get("best_at"))
    since = kept.get("trades_since")
    parts = [f"best {rupees(best)}" + (f" at {when.astimezone(IST):%H:%M}" if when else ""),
             f"{'ended' if day_words else 'now'} {rupees(float(kept['now']))}"] + (
                 [f"{since} trade{'' if since == 1 else 's'} since"] if isinstance(since, int) else [])
    lead = f"{day_words}'s P&L gave back" if day_words else "today's P&L has given back"
    return {"kind": "give_back", "given_back_pct": round(pct), "limit_pct": pct_limit,
            "text": (f"Advisory: {lead} {round(pct)}% of its best ({', '.join(parts)}; your "
                     f"give-back line is {pct_limit:g}%). {ADVISORY_TAIL}")}


def reentry_after_loss(today_legs: list[dict] | None, minutes: float | None,
                       day_words: str | None = None) -> dict | None:
    """{kind, underlying, exit_at, opened_at, minutes, text} for the LATEST leg of today opened within ``minutes`` after
    a losing exit (net after charges below 0; the realised P&L when the charges are unknown) on the same underlying;
    None when there is none, no window or the legs are unreadable. The re-entry may still be open."""
    if not today_legs or minutes is None:
        return None
    losses: dict[str, list[datetime]] = {}
    for r in today_legs:
        at = _parse(r.get("closed_at")) if r.get("status") == "CLOSED" else None
        net = _net(r)
        net = parse_number(r.get("realised")) if net is None else net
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
    # T-3935 (live 17 Nov: "5 min after a losing exit (exit 10:31, re-entry 10:37)"): the minutes said are the gap of
    # the two clock minutes shown beside them, never the floor of the seconds (10:31:50 -> 10:37:10 is 6 min on screen)
    gap = int((opened.replace(second=0, microsecond=0) - exit_at.replace(second=0, microsecond=0)).total_seconds() // 60)
    name = underlying_of(rec) or rec.get("tradingsymbol") or "the same underlying"
    return {"kind": "reentry_after_loss", "underlying": name, "exit_at": _iso(exit_at), "opened_at": _iso(opened),
            "minutes": gap, "window_minutes": minutes,
            "text": (f"Advisory: {f'on {day_words} ' if day_words else ''}you re-entered {name} {gap} min after a "
                     f"losing exit (exit {exit_at.astimezone(IST):%H:%M}, "
                     f"re-entry {opened.astimezone(IST):%H:%M}; your cool-down preference is {minutes:g} min). "
                     f"{ADVISORY_TAIL}")}


def advisories(kept: dict, today_legs: list[dict] | None, pct_limit: float | None,
               minutes: float | None, day_words: str | None = None) -> list[dict]:
    """T-2691: the advisory lines of the session read, give-back first. Never a gate (D-006). T-4153: ``day_words``
    names that session when it is not today's."""
    return [a for a in (give_back_advisory(kept, pct_limit, day_words),
                        reentry_after_loss(today_legs, minutes, day_words)) if a]


# ── per-session gave-back record ──────────────────────────────────────────────────────────────────────────────────
def gave_back_sessions(conn, current_session: str | None, account: str,
                       limit: int = GAVE_BACK_SESSIONS_SHOWN, closed_net_of=None) -> dict:
    """One Kite ``account``'s last ``limit`` sessions, newest first: date, best point, close, given back, all three
    that account's own (T-3432). A session still running (no close yet) is left out. Sessions kept before recording
    began (personal_day_net only) show the close and RECORDED False.
    ``closed_net_of(session)`` (T-3913 reopened, live 19 Nov: Account A's rows had no closed / open split): for a row
    whose kept figure does not carry the split (a tracked account's row kept before its row carried it), the net of
    that account's trades closed that session, from its stored legs; None = not known, the row then has no split."""
    best = {r["session"]: dict(r) for r in conn.execute(
        "SELECT session, best, best_at, close, close_at, given_back FROM personal_day_best WHERE account=?",
        (account,)).fetchall()}
    kept, parts = {}, {}
    for r in conn.execute("SELECT session, payload FROM personal_day_net WHERE account=?", (account,)).fetchall():
        try:
            payload = json.loads(r["payload"])
        except ValueError:
            payload = {}
        payload = payload if isinstance(payload, dict) else {}
        kept[r["session"]] = parse_number(payload.get("value"))
        parts[r["session"]] = close_parts(payload)
    rows = []
    for session in sorted(set(best) | set(kept), reverse=True):
        b = best.get(session)
        close = parse_number(b.get("close")) if b else None
        if close is None:
            close = kept.get(session)
        if session == current_session and (b is None or b.get("close") is None):
            continue
        peak = parse_number(b.get("best")) if b else None
        if peak is not None and close is not None:
            peak = max(peak, close)
        split = parts.get(session) or {}
        if close is not None and kept.get(session) is not None and abs(close - kept[session]) > 0.01:
            split = {}   # the kept split is of another figure than this close: not said
        elif close is not None and not split and closed_net_of is not None:
            closed = parse_number(closed_net_of(session))
            if closed is not None:
                split = {"closed_net": round(closed, 2), "open_from_entry": round(close - closed, 2)}
        rows.append({"session": session, "best": peak, "best_at": b.get("best_at") if b else None, "close": close,
                     "given_back": round(peak - close, 2) if peak is not None and close is not None else None,
                     "recorded": peak is not None,
                     # T-3913: what the close adds: the trades closed that day, and the open positions from their entry
                     "closed_net": split.get("closed_net"), "open_from_entry": split.get("open_from_entry")})
        if len(rows) >= limit:
            break
    return {"rows": rows, "account": account, "basis": GAVE_BACK_BASIS}


def close_parts(payload: dict) -> dict:
    """T-3913 (17 Nov 2026, Account B: close -1,80,584 on 13 Nov while that day's closed trades netted about +4,779): a
    kept day net (fills_basis.day_net, DAY_NET_V2) = the legs closed that day, net of their charges, PLUS the legs still
    open at its time, from their own entry, net of that day's charges on them. {closed_net, open_from_entry} from its own
    ``closed_gross`` / ``charges_closed`` / ``value``; {} when the kept figure does not carry them (a tracked account's row,
    an older payload): never guessed."""
    value = parse_number(payload.get("value"))
    gross, charges = parse_number(payload.get("closed_gross")), parse_number(payload.get("charges_closed"))
    if value is None or gross is None or charges is None:
        return {}
    closed = round(gross - charges, 2)
    return {"closed_net": closed, "open_from_entry": round(value - closed, 2)}


# ── T-3432: migration 13, the day's best and kept day net per Kite account ───────────────────────────────────────────
MIXED_SCOPES = ("ALL_ACCOUNTS", "BOOK")   # kept day-net shapes of a two-account machine (T-3313, T-3391)


def account_payload(book: dict, row: dict, session: str) -> dict:
    """One account's kept day net from its row beside a two-account headline (value, state, words), dated.
    T-3913 (reopened 19 Nov: Account A's Gave back rows had no closed / open split): the row's own ``closed_gross`` and
    ``charges_closed`` are kept with it (``close_parts`` reads them); a row that does not carry them keeps none."""
    parts = {k: parse_number(row.get(k)) for k in ("closed_gross", "charges_closed") if parse_number(row.get(k)) is not None}
    return {"date": session, "session": session, "account": row.get("account"), "value": parse_number(row.get("value")),
            "state": row.get("state"), "stale": row.get("stale"), "label": row.get("words"),
            "version": book.get("version"), "as_of": book.get("as_of"), **parts}


def _book_of(payload: dict, labels: dict[str, str]) -> str:
    """The account a kept day-net payload's headline belongs to: its ``scope_account`` (T-3432 on), else the book named
    by its ``scope_label`` (T-3391), else the primary account (every one-account payload)."""
    if payload.get("scope_account"):
        return str(payload["scope_account"])
    return labels.get(str(payload.get("scope_label") or ""), PRIMARY_ACCOUNT)


def migrate_day_by_account(conn) -> None:
    """Migration 13 (T-3432, live 12 Nov 2026: History showed best +75,002, close -80,707, gave back 1,55,708: the best
    of one account against the close of the other). ``personal_day_best`` and ``personal_day_net`` are keyed by
    (account, session). Rows of a one-account session belong to the primary account. A two-account session's kept day
    net is split into each account's own figure (T-3313 ``accounts`` rows, T-3391 book + ``tracked`` rows). Its best
    row is dropped: it was recorded from a headline that was a total of both accounts (T-3313) or that changed account
    during the day (T-3391 made a new book at 18:30), so it is no one account's best; those sessions read "best not
    recorded" beside each account's own close. The migration runner backs the file up before this runs."""
    from shared.contracts import kite_session
    labels = {a.label: a.id for a in kite_session.ACCOUNTS}
    conn.execute("CREATE TABLE personal_day_net_v13 (account TEXT NOT NULL, session TEXT NOT NULL, "
                 "payload TEXT NOT NULL, kept_at TEXT NOT NULL, PRIMARY KEY (account, session))")
    conn.execute("CREATE TABLE personal_day_best_v13 (account TEXT NOT NULL, session TEXT NOT NULL, best REAL NOT NULL, "
                 "best_at TEXT NOT NULL, close REAL, close_at TEXT, given_back REAL, updated_at TEXT NOT NULL, "
                 "PRIMARY KEY (account, session))")
    mixed: set[str] = set()
    for session, raw, kept_at in conn.execute("SELECT session, payload, kept_at FROM personal_day_net").fetchall():
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = {}
        scope = payload.get("scope") if isinstance(payload, dict) else None
        rows: list[tuple[str, str]] = []
        if scope == "ALL_ACCOUNTS":
            rows = [(str(a["account"]), json.dumps(account_payload(payload, a, session), sort_keys=True))
                    for a in payload.get("accounts") or [] if isinstance(a, dict) and a.get("account")]
        elif scope == "BOOK":
            rows = [(_book_of(payload, labels), raw)] + [
                (str(t["account"]), json.dumps(account_payload(payload, t, session), sort_keys=True))
                for t in payload.get("tracked") or [] if isinstance(t, dict) and t.get("account")]
        if scope in MIXED_SCOPES:
            mixed.add(session)
        for account, body in rows or [(PRIMARY_ACCOUNT, raw)]:
            conn.execute("INSERT OR REPLACE INTO personal_day_net_v13(account, session, payload, kept_at) "
                         "VALUES (?,?,?,?)", (account, session, body, kept_at))
    # a session with legs of a further account had both accounts' figures in its headline too
    mixed |= {r[0] for r in conn.execute(
        "SELECT substr(COALESCE(opened_at, first_seen),1,10) FROM personal_positions WHERE account_id<>? "
        "UNION SELECT substr(closed_at,1,10) FROM personal_positions WHERE account_id<>? AND closed_at IS NOT NULL",
        (PRIMARY_ACCOUNT, PRIMARY_ACCOUNT)).fetchall() if r[0]}
    conn.execute("INSERT INTO personal_day_best_v13 SELECT ?, session, best, best_at, close, close_at, given_back, "
                 "updated_at FROM personal_day_best", (PRIMARY_ACCOUNT,))
    conn.executemany("DELETE FROM personal_day_best_v13 WHERE session=?", [(x,) for x in sorted(mixed)])
    for table in ("personal_day_net", "personal_day_best"):
        conn.execute(f"DROP TABLE {table}")
        conn.execute(f"ALTER TABLE {table}_v13 RENAME TO {table}")
