"""T-911: the ONE alert service: the only creator of alerts (R-109 one source, R-110 one component per job).

Producers report facts (``report_in``); this module alone decides whether an alert exists, writes the ``alerts`` /
``alert_events`` / ``alert_refs`` rows (numbered migrations 2-3 in ideas/ideas/persistence_migrations.py), keeps
the acknowledgements per alert id, expires alerts after their TTL and publishes ``alert_raised`` / ``alert_acked``.
ideas/tests/test_t911_alert_service.py fails when any other module writes those tables or emits those events.

* id: ``alert_id(kind, subject, IST session)``; a repeat refreshes the alert (``reports`` + 1, ``last_seen_at``).
* freshness: ``data_as_of`` / ``data_age_s`` (age of the data when the alert fired) / ``data_source``; ``expires_at``
  from the kind's TTL (config/alerts.yaml service); an expired alert is history, never open.
* cooldown per kind: after an alert ended, the same alert is SUPPRESSED (recorded, never shown) until the cooldown
  passed; a rise in severity (ESCALATED) and any CRITICAL fact fire regardless.
* acks per alert id (append-only ``alert_acks`` rows keyed by the alert id; an old event-id key is mapped to its alert).

Presentation and bookkeeping only: nothing here approves, sizes, sends or places an order. Every SQLite connection is
the caller's (``Repository.connect()`` / ``Inbox.connect()`` / the migration pool: WAL + busy_timeout).
"""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Iterable

from ideas.alerts import config as service_config, never_alerted, signal_groups
from ideas.alerts.model import (DISMISSED, DUPLICATE, ESCALATE, FIRE, NOOP, NOT_ALERT, NOTIFYING, OPEN_STATES,
                                       RANK, REFIRE, REFRESH, RESOLVE, SUPPRESS, Fact, alert_key, data_age, decide,
                                       effective_state, expires_at, legacy_alert_ids, parse_time, shown_kind, split_key,
                                       IST)
from ideas import clock as clk
from ideas.sqlite_rows import rows_at_once
from shared.contracts.event_kinds import tier_kind
from shared.observability.packed_read import packed_dicts, packed_tuples

_log = logging.getLogger(__name__)
COLUMNS = ("alert_id", "kind", "subject", "session", "severity", "state", "fire_no", "first_fired_at", "fired_at",
           "last_seen_at", "data_as_of", "data_age_s", "data_source", "expires_at", "cooldown_s", "acked_at",
           "acked_by", "resolved_at", "resolve_reason", "producer", "producer_ref", "reports", "entry", "symbol",
           "title", "category", "position_id", "idea_id", "tradingsymbol", "detail_json", "test")
_cfg_cache: dict = {}
_tiers_cache: dict = {}


def _now() -> datetime:
    return clk.now()


def _iso(at: datetime | None) -> str | None:
    return at.astimezone(timezone.utc).isoformat() if at else None


def _json(value) -> str:
    return json.dumps(value or {}, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str)


def _dicts(conn: sqlite3.Connection, sql: str, args=()) -> list[dict]:
    """The rows of ``sql`` as dicts, fetched in ONE SQLite step (T-4303: every row fetched one by one waits for an interpreter
    turn beside busy threads, 5 ms each; 483 alert rows took 8.5 s beside three, packed 43 ms: shared.observability.packed_read)."""
    return packed_dicts(conn, sql, args)


def _tuples(conn: sqlite3.Connection, sql: str, args=()) -> list[tuple]:
    """The same for a read that wants plain tuples."""
    return packed_tuples(conn, sql, args)


def load_config() -> dict:
    """config/alerts.yaml service block (re-read at most every 30 s); an invalid block is logged once per reason."""
    stamp = _now().timestamp()
    if _cfg_cache.get("at", 0) + 30 > stamp:
        return _cfg_cache["cfg"]
    cfg = service_config.load()
    if cfg["error"] and cfg["error"] != (_cfg_cache.get("cfg") or {}).get("error"):
        _log.warning("alert_service_config_invalid error=%s (no cooldown, critical TTL for all)", cfg["error"])
    _cfg_cache.update(at=stamp, cfg=cfg)
    return cfg


def _session_close(day):
    """The IST session close of ``day`` from the session schedule (ideas/ideas/monitor.close_on); None if unknown."""
    try:
        from ideas.ideas.monitor import IST, close_on, load_monitoring
        return datetime.combine(day, close_on(load_monitoring(), day), tzinfo=IST)
    except Exception:  # noqa: BLE001 - unknown close: model.expires_at uses its own bound
        return None


def has_tables(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alerts'").fetchone() is not None


def get(conn: sqlite3.Connection, alert_id: str) -> dict | None:
    rows = _dicts(conn, f"SELECT {','.join(COLUMNS)} FROM alerts WHERE alert_id=?", (alert_id,))
    return rows[0] if rows else None


def _event(conn, alert_id, at, action, fact: Fact | None = None, reason=None, severity=None, data_age_s=None,
           client_ref: str | None = None) -> bool:
    """Append one row. With ``client_ref`` (T-3503: one client click) a second row of the same (alert, action, ref) is
    not written (unique index of migration 11); returns False then."""
    values = (alert_id, _iso(at), action, fact.producer if fact else None,
              (fact.producer_ref or None) if fact else None, (reason or "")[:300] or None, severity, data_age_s)
    if client_ref is None:
        conn.execute("INSERT INTO alert_events (alert_id, at, action, producer, producer_ref, reason, severity, data_age_s)"
                     " VALUES (?,?,?,?,?,?,?,?)", values)
        return True
    cur = conn.execute("INSERT OR IGNORE INTO alert_events (alert_id, at, action, producer, producer_ref, reason, severity,"
                       " data_age_s, client_ref) VALUES (?,?,?,?,?,?,?,?,?)", (*values, client_ref))
    return cur.rowcount == 1


def _ref(conn, fact: Fact, decision: str, at: datetime, aid: str | None = None) -> None:
    if fact.producer_ref:
        conn.execute("INSERT OR IGNORE INTO alert_refs (producer_ref, alert_id, decision, at) VALUES (?,?,?,?)",
                     (fact.producer_ref, aid or fact.alert_id, decision, _iso(at)))


def announce(bus, type_: str, ids: list[str], **extra) -> None:
    """Publish an alert change hint after the caller's write committed (a connection without the T-586 flush, e.g.
    ``Repository.connect()``). A lost hint is covered by polling."""
    if bus is None:
        return
    try:
        bus.change(type_, [i for i in ids if i], **extra)
    except Exception:  # noqa: BLE001 - the write has committed
        _log.warning("alert_change_hint_failed type=%s", type_, exc_info=True)


def _notify(conn, bus, type_: str, ids: list[str], **extra) -> None:
    if bus is None:
        return
    from ideas import events as change_events
    change_events.note(conn, bus, type_, ids, **extra)


def report_in(conn: sqlite3.Connection, fact: Fact, now: datetime | None = None, bus=None,
              cfg: dict | None = None) -> dict:
    """Record one producer fact inside the caller's transaction and return ``{alert_id, alert_key, decision, reason,
    state}``. Idempotent per ``producer_ref``: the same report again returns DUPLICATE with the same alert."""
    now = now or _now()
    cfg = cfg or load_config()
    aid = fact.alert_id
    if fact.producer_ref:
        seen = conn.execute("SELECT alert_id, decision FROM alert_refs WHERE producer_ref=?",
                            (fact.producer_ref,)).fetchone()
        if seen is not None:
            row = get(conn, seen[0])
            return {"alert_id": seen[0], "alert_key": alert_key(seen[0], row["fire_no"]) if row else seen[0],
                    "decision": DUPLICATE, "reason": f"already {seen[1]}",
                    "state": effective_state(row, now) if row else None}
    existing = get(conn, aid)
    if existing is None:   # code review 23 Oct #9: a family member stored under its pre-IDENTITY_KIND id (same session)
        for old in legacy_alert_ids(fact.kind, fact.subject, fact.session):
            row = get(conn, old) if old != aid else None
            if row is not None:
                aid, existing = old, row
                break
    decision, reason = decide(existing, fact, now, cfg)
    fired = now
    if decision in NOTIFYING:
        as_of = fact.data_as_of
        common = dict(severity=fact.severity, fired_at=_iso(fired), last_seen_at=_iso(fired), data_as_of=_iso(as_of),
                      data_age_s=data_age(fired, as_of), data_source=fact.data_source,
                      expires_at=_iso(expires_at(fact.kind, fact.severity, fired, cfg, _session_close)),
                      cooldown_s=service_config.cooldown_for(fact.kind, cfg), producer=fact.producer,
                      producer_ref=fact.producer_ref or None, entry=int(fact.entry), symbol=fact.symbol,
                      title=fact.title, category=fact.category, position_id=fact.position_id, idea_id=fact.idea_id,
                      tradingsymbol=fact.tradingsymbol, detail_json=_json(fact.detail), test=int(fact.test))
        if existing is None:
            conn.execute(f"INSERT INTO alerts ({','.join(COLUMNS)}) VALUES ({','.join('?' * len(COLUMNS))})",
                         tuple({**common, "alert_id": aid, "kind": fact.kind, "subject": fact.subject,
                                "session": fact.session, "state": "FIRING", "fire_no": 1,
                                "first_fired_at": _iso(fired), "acked_at": None, "acked_by": None,
                                "resolved_at": None, "resolve_reason": None, "reports": 1}[c] for c in COLUMNS))
        else:
            sets = {**common, "state": "FIRING", "fire_no": int(existing["fire_no"]) + 1, "acked_at": None,
                    "acked_by": None, "resolved_at": None, "resolve_reason": None,
                    "reports": int(existing["reports"]) + 1}
            kind = shown_kind(existing.get("kind"), fact.kind)
            if kind != str(fact.kind).upper():   # a less specific family member: keep the stored kind's own text
                sets.update(title=existing.get("title"), detail_json=existing.get("detail_json"))
            sets["kind"] = kind
            conn.execute(f"UPDATE alerts SET {','.join(f'{k}=?' for k in sets)} WHERE alert_id=?",
                         (*sets.values(), aid))
        _event(conn, aid, now, decision, fact, reason, fact.severity, common["data_age_s"])
        # T-2921: an extended target hit (T4+) resolves what T1-T3 resolve (the next target approaching)
        for lower in cfg["supersedes"].get(fact.kind) or cfg["supersedes"].get(tier_kind(fact.kind), ()):
            if fact.severity == "info" and lower in (*ENTRY_KINDS, READY_TO_TAKE):
                continue   # T-3549: a silent (INFO) close never takes an entry alert away (_resolve_idea_entries)
            from ideas.alerts.model import alert_id as make_id
            other = get(conn, make_id(lower, fact.subject, fact.session))
            if other and other["alert_id"] != aid and effective_state(other, now) in OPEN_STATES:
                _resolve(conn, other["alert_id"], now, "SUPERSEDED", f"by {fact.kind}")
        _notify(conn, bus, "alert_raised", [aid], kind=fact.kind)
        _log.info("alert_fired kind=%s subject=%s severity=%s decision=%s producer=%s alert_id=%s", fact.kind,
                  fact.subject, fact.severity, decision, fact.producer, aid)   # spec 16: one line per firing
    elif decision == REFRESH:
        stretch = expires_at(fact.kind, existing["severity"], now, cfg, _session_close)
        keep = max(parse_time(existing["expires_at"]) or now, stretch) if existing["state"] in OPEN_STATES else stretch
        # T-2006 / T-2002 (RECURRING duplicates, live 26 Oct): the firing keeps its FIRST evidence ref. It is the alert's
        # event_id in every reader (read(), the feed's service-only rows, alert_history's one row per event_id), so a
        # repeat (the idea copy of a linked position's TARGET_1_HIT, a liquidity re-check every minute) is one firing,
        # one history row; every repeat's own ref is still in alert_refs and alert_events.
        conn.execute("UPDATE alerts SET last_seen_at=?, reports=reports+1, producer=?, producer_ref=COALESCE(producer_ref, ?),"
                     " expires_at=? WHERE alert_id=?",
                     (_iso(now), fact.producer, fact.producer_ref or None, _iso(keep), aid))
        kind = shown_kind(existing.get("kind"), fact.kind)
        if kind != str(existing.get("kind") or "").upper():   # the more specific stop (trailing) names the alert
            conn.execute("UPDATE alerts SET kind=?, title=COALESCE(?, title), detail_json=? WHERE alert_id=?",
                         (kind, fact.title, _json(fact.detail), aid))
        if fact.producer_ref:   # a repeat with its own evidence is in the audit trail; a bare re-check is not
            _event(conn, aid, now, REFRESH, fact, reason, fact.severity)
    elif decision == RESOLVE:
        _resolve(conn, aid, now, reason, fact.producer)
    elif decision == SUPPRESS:
        if existing is not None:
            _event(conn, aid, now, decision, fact, reason, fact.severity, data_age(now, fact.data_as_of))
        # T-3807 (live 17 Nov: "reason dismissed:, ... subject pos:254044909946, alert id ..." every pass): the console
        # line names the instrument and the whole reason; the ids stay in the record (shared.observability keeps them
        # off the owner line) and its repeat on the next pass is counted, not printed again
        _log.info("alert_not_raised kind=%s on=%s reason=%s alert_id=%s ref=%s", fact.kind,
                  fact.tradingsymbol or fact.symbol or "a position", reason, aid, fact.producer_ref or "-")
    _resolve_idea_entries(conn, fact, now, cfg, decision)
    if fact.kind in POSITION_CLOSED_KINDS and fact.position_id:   # T-2037: the trade is over, so are its alerts
        resolve_position_closed(conn, str(fact.position_id), now, fact.producer)
    _ref(conn, fact, decision, now, aid)
    row = get(conn, aid)
    return {"alert_id": aid, "alert_key": alert_key(aid, row["fire_no"]) if row else aid, "decision": decision,
            "reason": reason, "state": effective_state(row, now) if row else None}


# T-1315 (live 22 Oct: 31 entry alerts of withdrawn / cancelled / stopped ideas still FIRING, 17 of them COFORGE, until
# their 15:40 TTL): the events after which an idea's entry alert is history. The rule is config/alerts.yaml
# service.supersedes (a row naming IDEA / NEW_IDEA / ACTIVATED); these defaults apply while the file names no entry kind.
ENTRY_KINDS = ("IDEA", "NEW_IDEA", "ACTIVATED")
ENTRY_CLOSED_BY = ("IDEA_WITHDRAWN", "IDEA_CANCELLED", "SIGNAL_INVALIDATED", "IDEA_EXPIRED", "STOP_HIT", "TRAILING_STOP_HIT",
                   "TARGET_HIT", "TARGET_1_HIT", "TARGET_2_HIT", "TARGET_3_HIT", "TIME_EXIT", "EXPIRY_EXIT")


def entry_closers(cfg: dict) -> dict[str, tuple[str, ...]]:
    """kind -> the entry kinds it resolves: the alerts.yaml supersedes rows that name an entry kind, else the defaults."""
    named = {k: tuple(x for x in v if x in ENTRY_KINDS) for k, v in (cfg.get("supersedes") or {}).items()
             if k not in ENTRY_KINDS}   # T-3092: ACTIVATED replacing its IDEA row in the rail closes no idea
    return {k: v for k, v in named.items() if v} or {k: ENTRY_KINDS for k in ENTRY_CLOSED_BY}


def _resolve_idea_entries(conn: sqlite3.Connection, fact: Fact, now: datetime, cfg: dict, decision: str = NOOP) -> None:
    """A withdrawal, cancellation, stop, target or exit of an idea ends that idea's entry alerts, whatever the closing
    fact's own decision (fired, refreshed, in cooldown) and subject (a linked trade's ``pos:``).
    T-3549 (owner 14 Nov 2026: an alert is never removed after the user was told): the end is first an UPDATE of the
    idea ("Was ready at 10:02. Ended 10:40: the stop was hit", alert_updates, the lifecycle track CLOSED). The entry
    alert then moves to history (SUPERSEDED) only when the closing fact itself reached the user as a new alert of
    this idea (fired, re-fired or escalated above INFO); after a silent close (a withdrawal or expiry note, a closer in
    its cooldown) the entry alert stays in the open list, showing that update, until its TTL or the user's dismissal."""
    closers = entry_closers(cfg)
    kinds = closers.get(fact.kind) or closers.get(tier_kind(fact.kind))
    if not kinds or not fact.idea_id or fact.entry:
        return
    close_track(conn, str(fact.idea_id), fact.session, now, ended_words(fact.kind), producer=fact.producer)
    if decision not in NOTIFYING or fact.severity == "info":
        return
    kinds = (*kinds, READY_TO_TAKE)   # T-3092: "Ready, verified" is in the feed now; it ends with its idea
    rows = _dicts(conn, f"SELECT alert_id, state, expires_at FROM alerts WHERE idea_id=? AND kind IN"
                               f" ({','.join('?' * len(kinds))}) AND state IN ('FIRING','ACKED')", (fact.idea_id, *kinds))
    for row in rows:
        if effective_state(row, now) in OPEN_STATES:
            _resolve(conn, row["alert_id"], now, "SUPERSEDED", f"by {fact.kind}")


# T-2037 (owner 26 Oct: alerts piled up after a position closed; only the Desk checks resolved on close): the Tracker's
# close event of a personal position. Its report resolves EVERY open alert of that position (its own close notice
# included: the close is in the Desk's closed list and in history) and the open alerts of the idea linked to it that
# are not about another position.
POSITION_CLOSED_KINDS = ("PERSONAL_CLOSED",)
POSITION_CLOSED = "POSITION_CLOSED"


def _linked_ideas(conn: sqlite3.Connection, position_id: str) -> list[str]:
    """The ideas linked to this position (any link state: the link may be CLOSED by now) and the ideas its alerts name."""
    ideas = {str(r[0]) for r in conn.execute("SELECT DISTINCT idea_id FROM alerts WHERE position_id=? AND idea_id IS NOT"
                                             " NULL", (position_id,))}
    try:
        ideas |= {str(r[0]) for r in conn.execute("SELECT DISTINCT idea_id FROM idea_position_links WHERE position_id=?"
                                                  " AND idea_id IS NOT NULL", (position_id,))}
    except sqlite3.Error:   # no links table (a store without the link schema): only the alerts' own idea ids
        pass
    return sorted(ideas)


def resolve_position_closed(conn: sqlite3.Connection, position_id: str, now: datetime, by: str | None) -> list[str]:
    """T-2037: every open alert of a closed position becomes history (RESOLVED, POSITION_CLOSED): its ``position_id``
    or ``pos:`` subject, and its linked ideas' open alerts unless they are about another position. Returns the ids."""
    ideas = _linked_ideas(conn, position_id)
    clause, values = "position_id=? OR subject=?", [position_id, f"pos:{position_id}"]
    if ideas:
        clause += f" OR (idea_id IN ({','.join('?' * len(ideas))}) AND (position_id IS NULL OR position_id=?))"
        values += [*ideas, position_id]
    rows = _dicts(conn, f"SELECT alert_id, state, expires_at FROM alerts WHERE state IN ('FIRING','ACKED') AND"
                               f" ({clause})", values)
    done = [r["alert_id"] for r in rows if effective_state(r, now) in OPEN_STATES]
    for aid in done:
        _resolve(conn, aid, now, POSITION_CLOSED, by)
    if done:
        _log.info("alerts_cleared_on_close position_id=%s alerts=%d by=%s", position_id, len(done), by or "-")
    return done


def not_alert_in(conn: sqlite3.Connection, producer_ref: str, now: datetime | None = None) -> None:
    """Record that a reported row is not an alert (an index plan, a watchlist note, a held item, a retired type)."""
    conn.execute("INSERT OR IGNORE INTO alert_refs (producer_ref, alert_id, decision, at) VALUES (?,?,?,?)",
                 (producer_ref, None, NOT_ALERT, _iso(now or _now())))


def _resolve(conn, aid: str, now: datetime, reason: str, by: str | None) -> None:
    conn.execute("UPDATE alerts SET state='RESOLVED', resolved_at=?, resolve_reason=? WHERE alert_id=? AND"
                 " state IN ('FIRING','ACKED')", (_iso(now), reason, aid))
    _event(conn, aid, now, RESOLVE, None, f"{reason}{f' ({by})' if by else ''}")


def expire_due(conn: sqlite3.Connection, now: datetime | None = None) -> int:
    """Open alerts past their TTL become EXPIRED (history). Idempotent; returns how many expired."""
    now = now or _now()
    due = [r[0] for r in _tuples(conn, "SELECT alert_id FROM alerts WHERE state IN ('FIRING','ACKED') AND expires_at <= ?",
                                 (_iso(now),))]
    for aid in due:
        conn.execute("UPDATE alerts SET state='EXPIRED' WHERE alert_id=? AND state IN ('FIRING','ACKED')", (aid,))
        _event(conn, aid, now, "EXPIRED", None, "ttl")
    return len(due)


BACKFILL_HOURS = 72   # the critical TTL: older inbox rows are history only (they would be EXPIRED at once)


def backfill_in(conn: sqlite3.Connection, now: datetime | None = None, hours: float = BACKFILL_HOURS) -> int:
    """Migration 3: report the last ``hours`` of inbox rows (in arrival order, the arrival time as the clock), carry
    over acknowledgements given under the old per-event keys, then expire what is past its TTL. A database without an
    inbox (a journal-only store) has nothing to backfill. Returns the rows reported."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='notification_inbox'").fetchone() is None:
        return 0
    now = now or _now()
    acfg = inbox_tiers()
    reported = 0
    for item in _dicts(conn, "SELECT * FROM notification_inbox WHERE received_at >= ? ORDER BY received_at, rowid",
                       (_iso(now - timedelta(hours=hours)),)):
        try:
            item["payload"] = json.loads(item.pop("payload_json", None) or "{}")
        except ValueError:
            continue
        item["test"] = bool(item.get("test"))
        at = parse_time(item.get("received_at")) or now
        report_inbox_row(conn, item, at, None, acfg)
        reported += 1
    acks = _tuples(conn, "SELECT r.alert_id, MAX(a.acked_at) FROM alert_acks a JOIN alert_refs r ON r.producer_ref ="
                   " a.alert_key WHERE a.action='ACK' AND r.alert_id IS NOT NULL GROUP BY r.alert_id")
    for aid, acked_at in acks:
        conn.execute("UPDATE alerts SET state=CASE WHEN state='FIRING' THEN 'ACKED' ELSE state END, acked_at=?,"
                     " acked_by='T-911 migration' WHERE alert_id=? AND fire_no=1", (acked_at, aid))
    expire_due(conn, now)
    return reported


def inbox_tiers() -> dict | None:
    """ideas.alert_budget's validated tiers (None when alerts.yaml is invalid: every fact is then critical),
    re-read at most every 30 s."""
    stamp = _now().timestamp()
    if _tiers_cache.get("at", 0) + 30 > stamp:
        return _tiers_cache["cfg"]
    try:
        from ideas import alert_budget
        cfg = alert_budget.load_config()
    except Exception as exc:  # noqa: BLE001 - invalid tiers never hide an alert
        _log.warning("alert_service_tiers_invalid error=%s (every alert is critical)", type(exc).__name__)
        cfg = None
    _tiers_cache.update(at=stamp, cfg=cfg)
    return cfg


def report_inbox_row(conn: sqlite3.Connection, item: dict, now: datetime | None = None, bus=None,
                     acfg: dict | None | bool = False) -> dict | None:
    """The inbox hands every new row here (ideas/inbox.Inbox.accept_in): the row is a producer's fact; the
    service decides whether it is an alert. Returns the report result (None when it is not an alert)."""
    from ideas.alerts import facts
    if not has_tables(conn):
        return None
    tiers = inbox_tiers() if acfg is False else acfg
    fact = facts.from_inbox(item, tiers, now or _now())
    if fact is None:
        not_alert_in(conn, item["event_id"], now)
        return None
    if (held := _hold_for_confirmation(conn, item, fact, now or _now())) is not None:
        return held
    return _report_row_fact(conn, fact, tiers, now, bus)


def _report_row_fact(conn: sqlite3.Connection, fact: Fact, tiers: dict | None, now: datetime | None, bus) -> dict:
    fact = tracked_idea(conn, linked_trade(conn, grouped(conn, fact, now or _now(), (tiers or {}).get("signal_groups"))))
    return report_in(conn, never_alerted.note(conn, fact), now, bus)   # T-4012: a stop of an idea never alerted says so


def grouped(conn: sqlite3.Connection, fact: Fact, now: datetime, cfg: dict | None) -> Fact:
    """The fact with its stock and side's group (signal_groups); the first alert of the group lists a new setup, in place: no firing, no
    acknowledgement cleared, one audit row."""
    fact, grown = signal_groups.stamp_in(conn, fact, cfg)
    if grown is not None:
        lead, detail, name = grown
        conn.execute("UPDATE alerts SET detail_json=?, last_seen_at=? WHERE alert_id=?", (_json(detail), _iso(now), lead))
        _event(conn, lead, now, signal_groups.JOINED, fact, name)
    return fact


def tracked_idea(conn: sqlite3.Connection, fact: Fact) -> Fact:
    """AT-8 (T-1042): an unheld idea's STOP_HIT is ACTION only while the trader tracks the idea (a WAITING_ENTRY or
    ENTERED link: alert_budget.TRACKED_LINK_STATES); facts.from_inbox tiers it INFO without that knowledge, so it is
    raised here when such a link exists. Same rule as alert_budget.tier_of for the feed and the history."""
    from dataclasses import replace

    from ideas import alert_budget
    if fact.severity != "info" or not fact.idea_id or fact.entry:
        return fact
    try:
        acfg = inbox_tiers()
    except Exception:  # noqa: BLE001 - no tier config: nothing to raise
        return fact
    from ideas.alerts.facts import SIGNAL_INVALIDATED
    if not acfg or fact.category not in acfg["idea_categories"] or (
            fact.kind not in acfg["idea_action_events"] and fact.kind != SIGNAL_INVALIDATED):
        return fact   # T-1187: an approved idea's invalidation is ACTION like its stop (do not buy it now)
    states = sorted(alert_budget.TRACKED_LINK_STATES)
    try:
        row = conn.execute(f"SELECT 1 FROM idea_position_links WHERE idea_id=? AND state IN ({','.join('?' * len(states))}) LIMIT 1",
                           (fact.idea_id, *states)).fetchone()
    except sqlite3.Error:   # no links table: nothing is tracked
        return fact
    return replace(fact, severity="action") if row else fact


def linked_trade(conn: sqlite3.Connection, fact: Fact) -> Fact:
    """AT-2 (T-1005): an idea the trader approved and bought is one trade with its position. An idea fact is re-keyed to
    the ENTERED position it is linked to, so the idea's STOP_HIT and the Tracker's STOP_HIT for that trade are one alert
    (same kind, same subject, same session = same alert_id; the second report refreshes it). Unlinked ideas keep their
    own subject. The links table lives in the same database (ideas/ideas/store.py)."""
    if not fact.subject.startswith("idea:"):
        return fact
    try:
        row = conn.execute("SELECT position_id FROM idea_position_links WHERE idea_id=? AND state='ENTERED' "
                           "AND position_id IS NOT NULL ORDER BY entered_at DESC LIMIT 1", (fact.subject[5:],)).fetchone()
    except sqlite3.Error:   # no links table (a store without the link schema): the idea keeps its own subject
        return fact
    if not row or not row[0]:
        return fact
    from dataclasses import replace
    return replace(fact, subject=f"pos:{row[0]}", position_id=fact.position_id or str(row[0]))


# ── keys and acknowledgements ───────────────────────────────────────────────────────────────────────────────────────

def resolve_keys(conn: sqlite3.Connection, keys: Iterable[str]) -> dict[str, str]:
    """key -> alert_id for keys that name an alert: its id, its ``alert_key`` (``id#n``) or a producer ref (the old
    per-event key the desk / shell sent before T-911). Unknown keys are left out."""
    wanted = {str(k): split_key(str(k)) for k in keys if str(k or "").strip()}
    out: dict[str, str] = {}
    if not wanted or not has_tables(conn):   # a bookkeeping-only database (no alert service tables): no alert
        return out
    ids = sorted(set(wanted.values()))
    for start in range(0, len(ids), 400):
        chunk = ids[start:start + 400]
        marks = ",".join("?" * len(chunk))
        # one sqlite3 step per read (T-2673: the day's history resolves every row's key on each read)
        direct = set(json.loads(conn.execute(f"SELECT json_group_array(alert_id) FROM alerts WHERE alert_id IN ({marks})",
                                             chunk).fetchone()[0]))
        refs = dict(json.loads(conn.execute(f"SELECT json_group_array(json_array(producer_ref, alert_id)) FROM alert_refs"
                                            f" WHERE alert_id IS NOT NULL AND producer_ref IN ({marks})", chunk).fetchone()[0]))
        for key, base in wanted.items():
            if base in direct:
                out[key] = base
            elif base in refs:
                out[key] = refs[base]
    return out


CLIENT_REF_MAX = 120   # T-3503: the client's reference of one click (a UUID is 36)


def record_ack(conn: sqlite3.Connection, key: str, action: str, *, symbol: str = "", kind: str = "", by: str = "operator",
               source: str = "dashboard", until: datetime | None = None, now: datetime | None = None,
               bus=None, client_ref: str | None = None) -> dict:
    """The one writer of acknowledgements and snoozes (append-only ``alert_acks`` row, plus the alert's state and an
    ``alert_events`` row when the key names an alert). The row is keyed by the alert id when there is one.

    T-3503: ``client_ref`` is the client's own reference of one click. A retry of the same click on the same alert
    (same action and reference) writes nothing and answers ``replayed`` true: one event, one ack row."""
    now = now or _now()
    ref = (str(client_ref).strip()[:CLIENT_REF_MAX] or None) if client_ref is not None else None
    aid = resolve_keys(conn, [key]).get(key) if has_tables(conn) else None
    current = current_keys(conn, [aid]).get(aid) if aid else None
    row = {"alert_key": current or key, "symbol": symbol, "kind": kind, "action": action, "acked_at": _iso(now),
           "snooze_until": _iso(until), "by": by, "source": source if not current or current == key else f"{source} (key {key[:60]})"}
    event = "ACKED" if action == "ACK" else "SNOOZED"
    if aid and ref and not _event(conn, aid, now, event, None, f"{by} via {source}", client_ref=ref):
        return {**row, "alert_id": aid, "key": key, "replayed": True}
    conn.execute("INSERT INTO alert_acks (alert_key, symbol, kind, action, acked_at, snooze_until, by, source) "
                 "VALUES (:alert_key, :symbol, :kind, :action, :acked_at, :snooze_until, :by, :source)", row)
    if aid:
        if action == "ACK":
            conn.execute("UPDATE alerts SET state=CASE WHEN state='FIRING' THEN 'ACKED' ELSE state END, acked_at=?,"
                         " acked_by=? WHERE alert_id=?", (_iso(now), by, aid))
        if not ref:   # with a reference the event row is already written above
            _event(conn, aid, now, event, None, f"{by} via {source}")
    _notify(conn, bus, "alert_acked", [current or key] + ([key] if current and current != key else []), action=action)
    return {**row, "alert_id": aid, "key": key}


def dismiss(conn: sqlite3.Connection, keys: Iterable[str], *, by: str = "operator", source: str = "dashboard",
            now: datetime | None = None) -> dict:
    """T-2037: the user clears alerts from the live list. Each open alert becomes history (stored RESOLVED with
    resolve_reason DISMISSED, ``resolved_at`` = when, ``acked_by`` = who, plus a DISMISSED ``alert_events`` row); never a
    delete. A CRITICAL alert about a position (open, or the close would have resolved it) is acknowledged instead: it
    is never dismissed. Returns ``{dismissed, acked, skipped}`` (alert keys; skipped = unknown or no longer open).
    The same (kind, subject) then stays quiet for the session (model.decide: a dismissed alert never re-fires)."""
    now = now or _now()
    keys = [str(k) for k in keys if str(k or "").strip()]
    mapping = resolve_keys(conn, keys)
    out = {"dismissed": [], "acked": [], "skipped": [k for k in keys if k not in mapping]}
    # the one alert of a stock and side: clearing it clears the signals folded under it; each stays in history and in Ideas
    for member in signal_groups.members_of(conn, set(mapping.values())):
        keys.append(member)
        mapping[member] = member
    rows, _ = _rows_and_refs(conn, set(mapping.values()))
    done: set[str] = set()
    for key in keys:
        aid = mapping.get(key)
        row = rows.get(aid) if aid else None
        if row is None or aid in done:
            continue
        done.add(aid)
        if effective_state(row, now) not in OPEN_STATES:
            out["skipped"].append(key)
        elif row["severity"] == "critical" and row.get("position_id"):
            record_ack(conn, key, "ACK", symbol=row.get("symbol") or "", kind=row["kind"], by=by,
                       source=f"{source} (clear all: critical on an open position is acknowledged, never dismissed)",
                       now=now)
            out["acked"].append(key)
        else:
            conn.execute("UPDATE alerts SET state='RESOLVED', resolved_at=?, resolve_reason=?, acked_at=COALESCE(acked_at, ?),"
                         " acked_by=? WHERE alert_id=? AND state IN ('FIRING','ACKED')",
                         (_iso(now), DISMISSED, _iso(now), by, aid))
            _event(conn, aid, now, DISMISSED, None, f"{by} via {source}")
            out["dismissed"].append(key)
    if out["dismissed"]:
        _log.info("alerts_dismissed count=%d acked_instead=%d source=%s", len(out["dismissed"]), len(out["acked"]),
                  "_".join((source or "-").split()))
    return out


def current_keys(conn: sqlite3.Connection, ids: Iterable[str]) -> dict[str, str]:
    """alert id -> its current ``alert_key`` (``id`` for the first firing, ``id#n`` after a re-fire)."""
    rows, _ = _rows_and_refs(conn, {i for i in ids if i}) if has_tables(conn) else ({}, {})
    return {aid: alert_key(aid, row["fire_no"]) for aid, row in rows.items()}


# T-3102 (owner 6 Nov 2026, scope: Chrome on the desktop): what became of an alert's Chrome notification, in the alert's own
# append-only log. Written by the tab that owns sound and read back on System. No row at all = no owner tab handled it.
NOTIFY_SHOWN, NOTIFY_CLICKED, NOTIFY_NOT_SHOWN = "NOTIFY_SHOWN", "NOTIFY_CLICKED", "NOTIFY_NOT_SHOWN"
DELIVERY_ACTIONS = (NOTIFY_SHOWN, NOTIFY_CLICKED, NOTIFY_NOT_SHOWN)
BLOCKED_REASON = "blocked by Chrome"   # the reason web/components/alerts-global/chrome-notify.js records when Chrome denies the site


def record_delivery(conn: sqlite3.Connection, key: str, action: str, reason: str = "", now: datetime | None = None) -> bool:
    """One row per firing and action (a second tab, or a repeat after a reload, adds nothing). False: the key names no
    alert of the service (a browser-only check)."""
    if action not in DELIVERY_ACTIONS:
        raise ValueError(f"unknown delivery action {action!r}")
    now = now or _now()
    aid = resolve_keys(conn, [key]).get(key) if has_tables(conn) else None
    row = get(conn, aid) if aid else None
    if row is None:
        return False
    done = conn.execute("SELECT 1 FROM alert_events WHERE alert_id=? AND action=? AND at>=? LIMIT 1",
                        (aid, action, row["fired_at"])).fetchone()
    if done is None:
        _event(conn, aid, now, action, None, reason)
    return True


def _delivery_of(conn: sqlite3.Connection, row: dict) -> dict:
    """One firing's chain, from its log rows since it fired: shown, clicked (or why not shown), then Seen."""
    events = {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT action, MIN(at), MIN(reason) FROM alert_events WHERE alert_id=? AND at>=? AND action IN (?,?,?) GROUP BY action",
        (row["alert_id"], row["fired_at"], *DELIVERY_ACTIONS))}
    return {"alert_id": row["alert_id"], "kind": row["kind"], "symbol": row["symbol"], "severity": row["severity"],
            "fired_at": row["fired_at"], "shown_at": events.get(NOTIFY_SHOWN, (None,))[0],
            "in_group": events.get(NOTIFY_SHOWN, (None, None))[1] == "grouped",
            "clicked_at": events.get(NOTIFY_CLICKED, (None,))[0],
            "not_shown": events.get(NOTIFY_NOT_SHOWN, (None, None))[1], "seen_at": row["acked_at"]}


def delivery_read(conn: sqlite3.Connection, session: str, key: str | None = None) -> dict:
    """GET /api/ideas/alerts/delivery: one alert's chain when ``key`` names it, the session's last chain and its counts.
    Counts: the critical and action firings of the session; ``no_record`` = no tab of the owner handled the firing."""
    rows = _dicts(conn, "SELECT alert_id, kind, symbol, severity, fired_at, acked_at FROM alerts WHERE session=? AND"
                               " severity IN ('critical','action') AND test=0 ORDER BY fired_at DESC", (session,))
    chains = [_delivery_of(conn, r) for r in rows]
    handled = [c for c in chains if c["shown_at"] or c["not_shown"]]
    aid = resolve_keys(conn, [key]).get(key) if key and has_tables(conn) else None
    one = _dicts(conn, "SELECT alert_id, kind, symbol, severity, fired_at, acked_at FROM alerts WHERE alert_id=?", (aid,)) if aid else []
    return {"alert": _delivery_of(conn, one[0]) if one else None, "last": handled[0] if handled else None,
            "today": {"alerts": len(chains), "shown": sum(1 for c in chains if c["shown_at"]),
                      "clicked": sum(1 for c in chains if c["clicked_at"]),
                      "not_shown": sum(1 for c in chains if c["not_shown"] and not c["shown_at"]),
                      # T-3896: a browser Chrome blocked is counted even when another tab showed the firing (it was
                      # missed there); the owner sees how many firings found a blocked browser
                      "blocked": sum(1 for c in chains if c["not_shown"] == BLOCKED_REASON),
                      "seen": sum(1 for c in chains if c["shown_at"] and c["seen_at"]),
                      "no_record": len(chains) - len(handled)}}


def is_critical_alert(conn: sqlite3.Connection, key: str) -> bool:
    aid = resolve_keys(conn, [key]).get(key) if has_tables(conn) else None
    row = get(conn, aid) if aid else None
    return bool(row and row["severity"] == "critical")


def key_names(conn: sqlite3.Connection, keys: Iterable[str]) -> dict[str, set[str]]:
    """key -> every ack key that means the same alert (the key, the alert id, its ``id#n`` keys and producer refs)."""
    keys = [str(k) for k in keys]
    mapping = resolve_keys(conn, keys) if has_tables(conn) else {}
    return _names_of(keys, mapping, *_rows_and_refs(conn, set(mapping.values())))


def _names_of(keys: list[str], mapping: dict[str, str], rows: dict[str, dict],
              refs: dict[str, set[str]]) -> dict[str, set[str]]:
    """key_names over keys already resolved (``mapping``) and their alert rows and refs already read."""
    out: dict[str, set[str]] = {}
    for key in keys:
        aid = mapping.get(key)
        names = {key}
        if aid:
            fire_no = int((rows.get(aid) or {}).get("fire_no") or 1)
            names |= {aid, *(alert_key(aid, n) for n in range(2, fire_no + 1)), *refs.get(aid, ())}
        out[key] = names
    return out


def _rows_and_refs(conn: sqlite3.Connection, ids) -> tuple[dict[str, dict], dict[str, set[str]]]:
    """Alert rows and producer refs of these alert ids, in batched reads."""
    ids = sorted(ids)
    rows: dict[str, dict] = {}
    refs: dict[str, set[str]] = {}
    for start in range(0, len(ids), 400):
        chunk = ids[start:start + 400]
        marks = ",".join("?" * len(chunk))
        rows.update({r["alert_id"]: r for r in _dicts(conn,
            f"SELECT {','.join(COLUMNS)} FROM alerts WHERE alert_id IN ({marks})", chunk)})
        for ref, aid in _tuples(conn, f"SELECT producer_ref, alert_id FROM alert_refs WHERE alert_id IN ({marks})", chunk):
            refs.setdefault(aid, set()).add(ref)
    return rows, refs


def ack_state(conn: sqlite3.Connection, keys: list[str], ack_rows: list[dict]) -> dict[str, dict]:
    """Per requested key: the alert it names and whether the CURRENT firing is acknowledged (an ACK before a later
    re-fire does not count) from every ack row of the alert (its id, its keys and its old event-id keys)."""
    if not has_tables(conn):
        return {}
    # DB audit 17 Nov 2026: the keys are resolved and their alert rows read ONCE (was: resolve_keys three times and
    # the rows twice, through key_names)
    mapping = resolve_keys(conn, keys)
    alert_rows, refs = _rows_and_refs(conn, set(mapping.values()))
    all_names = _names_of(list(mapping), mapping, alert_rows, refs)
    out = {}
    for key, aid in mapping.items():
        row = alert_rows.get(aid)
        names = all_names[key]
        # an ACK before a re-fire does not cover the new firing (the first firing: any ACK of the alert counts)
        fired = row["fired_at"] if row and int(row["fire_no"] or 1) > 1 else ""
        acks = [r for r in ack_rows if r["alert_key"] in names]
        acked = [r for r in acks if r["action"] == "ACK" and (r["acked_at"] or "") >= (fired or "")]
        snoozes = [r for r in acks if r["action"] == "SNOOZE" and r.get("snooze_until")]
        out[key] = {"alert_id": aid, "acked": bool(acked), "acked_at": acked[-1]["acked_at"] if acked else None,
                    "snooze_until": snoozes[-1]["snooze_until"] if snoozes else None,
                    "severity": row["severity"] if row else None}
    return out


def ack_rows_for(conn: sqlite3.Connection, keys: Iterable[str]) -> list[dict]:
    """Every alert_acks row of these keys and of the alerts they name (old event-id keys included), oldest first."""
    keys = [str(k) for k in keys if str(k or "")]
    names = sorted(set().union(*key_names(conn, keys).values())) if keys else []
    rows: list[dict] = []
    for start in range(0, len(names), 400):
        chunk = names[start:start + 400]
        rows += _dicts(conn, f"SELECT * FROM alert_acks WHERE alert_key IN ({','.join('?' * len(chunk))})", chunk)
    return sorted(rows, key=lambda r: r["id"])


# ── the one read API ────────────────────────────────────────────────────────────────────────────────────────────────

def view(row: dict, now: datetime) -> dict:
    """One alert as every reader sees it (Desk, the web app's global alerts, ai). ``event_id`` = the latest
    producer's evidence row (the field older readers key on)."""
    state = effective_state(row, now)
    fired = parse_time(row["fired_at"])
    out = {k: row[k] for k in COLUMNS if k not in ("detail_json", "entry", "test")}
    out.update(state=state, alert_key=alert_key(row["alert_id"], row["fire_no"]), event_id=row["producer_ref"],
               event_type=row["kind"], tier=row["severity"], entry=bool(row["entry"]), test=bool(row["test"]),
               acked=bool(row["acked_at"]),   # cleared on every re-fire
               open=state in OPEN_STATES, detail=json.loads(row["detail_json"] or "{}"),
               age_s=round((now - fired).total_seconds(), 1) if fired else None,
               data_time_known=row["data_as_of"] is not None)
    if state == DISMISSED:   # T-2037: history keeps who cleared it and when
        out.update(dismissed_at=row["resolved_at"], dismissed_by=row["acked_by"])
    return out


def read(conn: sqlite3.Connection, *, open_only: bool = True, day: str | None = None, ids: Iterable[str] | None = None,
         refs: Iterable[str] | None = None, now: datetime | None = None, limit: int = 500) -> list[dict]:
    """Alerts, newest firing first. ``open_only`` = FIRING / ACKED and not past expiry (every unacknowledged CRITICAL
    within its TTL, with no feed-size cap); ``day`` = one IST session (history: every state); ``ids`` / ``refs`` = by
    alert id / alert key or by producer ref."""
    now = now or _now()
    if not has_tables(conn):
        return []
    clauses, values = [], []
    if ids is not None or refs is not None:
        mapping = resolve_keys(conn, list(ids or []) + list(refs or []))
        wanted = sorted(set(mapping.values()))
        if not wanted:
            return []
        clauses.append(f"alert_id IN ({','.join('?' * len(wanted))})")
        values += wanted
    if open_only:
        clauses.append("state IN ('FIRING','ACKED') AND expires_at > ?")
        values.append(_iso(now))
    if day:
        clauses.append("session=?")
        values.append(day)
    # T-2673 (alerts/history 0.55-1.3 s in session: a day's ~400 alerts 9 ms alone -> 1.3 s beside one busy thread on
    # the 4 Nov copy, one GIL hand-off per row): the rows come in one sqlite3 step (ideas.sqlite_rows)
    rows = rows_at_once(conn, "alerts", COLUMNS, where=" AND ".join(clauses), params=values,
                        order="fired_at DESC, alert_id", tail="LIMIT ?", tail_params=(max(1, min(int(limit), 5000)),))
    out = [view(r, now) for r in rows]
    # T-3549: an idea alert carries its idea's lifecycle (state and its one plain line: "Was ready at 10:02. No longer
    # takeable since 10:08: ..."), so every reader shows the update on the alert itself
    states = lifecycle_of(conn, [(a["session"], a["idea_id"]) for a in out if a.get("idea_id")])
    # T-3554: an earlier episode's alert keeps its own last update; the track speaks for its current episode's alert
    earlier = [a["alert_id"] for a in out if (t := states.get((a["session"], str(a.get("idea_id") or "")))) is not None
               and int(t.get("episode") or 1) > 1 and t.get("alert_id") != a["alert_id"]]
    own = _last_updates(conn, earlier) if earlier else {}
    for a in out:
        if (got := states.get((a["session"], str(a.get("idea_id") or "")))) is not None:
            a["lifecycle"] = own.get(a["alert_id"]) or got
    # T-3611 step 5: a sent alert carries its news context (a labelled warning beside it, never its state)
    from ideas.alerts import news_context
    news = news_context.views(conn, [a["alert_id"] for a in out if a.get("lifecycle")])
    for a in out:
        if a["alert_id"] in news:
            a["news"] = news[a["alert_id"]]
    if ids is not None or refs is not None:   # T-3554: one alert's own view carries the message as it was sent
        sent = {m["alert_id"]: m for m in sent_messages(conn, alert_ids=[a["alert_id"] for a in out])}
        for a in out:
            if a["alert_id"] in sent:
                a["sent_message"] = sent[a["alert_id"]]
    return out


def open_ids(conn: sqlite3.Connection, now: datetime | None = None, limit: int = 5000) -> list[str]:
    """The alert ids ``read(open_only=True)`` returns, in its order, with no row decoded. T-2931 / T-3276 (acks read
    0.62-0.72 s at the close and at night while it answers in ~25 ms otherwise): the acks read took every open alert's
    whole row (detail JSON decoded, every field shaped) only for its id, and since 6 Nov every idea notifies, so the
    open feed is largest exactly when the close's writers share the process."""
    if not has_tables(conn):
        return []
    rows = conn.execute("SELECT alert_id FROM alerts WHERE state IN ('FIRING','ACKED') AND expires_at > ? "
                        "ORDER BY fired_at DESC, alert_id LIMIT ?", (_iso(now or _now()), max(1, min(int(limit), 5000))))
    return [r[0] for r in rows]


TERMINAL_EVENTS = {RESOLVE: "RESOLVED", "EXPIRED": "EXPIRED"}


def firing_states(conn: sqlite3.Connection, day: str, now: datetime | None = None) -> dict[str, dict]:
    """T-2695: the state and tier of every firing of ``day``'s alerts, keyed like the history rows (the firing's
    producer ref, and its alert key ``id`` / ``id#n``). The current firing reads as ``read`` shows it (effective state:
    a due alert is EXPIRED, a dismissed one DISMISSED); an earlier firing of a re-fired alert reads as how it ended
    before the next firing (RESOLVED / DISMISSED / EXPIRED from its audit events), else the alert's current state.
    The one state source for the day's alert list and the alert history."""
    now = now or _now()
    out: dict[str, dict] = {}
    refired: dict[str, dict] = {}
    for a in read(conn, open_only=False, day=day, now=now, limit=5000):
        cur = {"status": a["state"], "tier": a["tier"]}
        for key in (a.get("event_id"), a.get("alert_key")):
            if key:
                out[key] = cur
        if int(a.get("fire_no") or 1) > 1:
            refired[a["alert_id"]] = a
    ids = sorted(refired)
    for start in range(0, len(ids), 400):
        chunk = ids[start:start + 400]
        events = _tuples(conn, f"SELECT alert_id, action, producer_ref, reason, severity FROM alert_events WHERE alert_id"
                         f" IN ({','.join('?' * len(chunk))}) ORDER BY id", chunk)
        firings: dict[str, list[dict]] = {}
        for aid, action, ref, reason, severity in events:
            seq = firings.setdefault(aid, [])
            if action in NOTIFYING and not str(reason or "").startswith(HELD_RAISE):   # a raise is not a firing
                seq.append({"ref": ref, "tier": severity, "status": None})
            elif action in TERMINAL_EVENTS and seq and seq[-1]["status"] is None:
                seq[-1]["status"] = DISMISSED if str(reason or "").startswith(DISMISSED) else TERMINAL_EVENTS[action]
        for aid, seq in firings.items():
            current = refired[aid]
            numbered = len(seq) == int(current["fire_no"])   # an alert key names a firing only when none is missing
            for n, firing in enumerate(seq[:-1], start=1):
                state = {"status": firing["status"] or current["state"], "tier": firing["tier"] or current["tier"]}
                for key in (firing["ref"], alert_key(aid, n) if numbered else None):
                    if key and key not in out:
                        out[key] = state
    return out


def by_refs(conn: sqlite3.Connection, refs: Iterable[str], now: datetime | None = None) -> dict[str, dict | None]:
    """producer ref -> the decision for it: ``{"decision", "alert": view | None}`` (refs never reported are left out)."""
    refs = sorted({str(r) for r in refs if r})
    if not refs or not has_tables(conn):
        return {}
    now = now or _now()
    found: dict[str, dict | None] = {}
    for start in range(0, len(refs), 400):
        chunk = refs[start:start + 400]
        pairs = _tuples(conn, f"SELECT producer_ref, alert_id, decision FROM alert_refs WHERE producer_ref IN"
                        f" ({','.join('?' * len(chunk))})", chunk)
        ids = sorted({p[1] for p in pairs if p[1]})
        rows = {}
        if ids:
            rows = {r["alert_id"]: view(r, now) for r in _dicts(conn,
                f"SELECT {','.join(COLUMNS)} FROM alerts WHERE alert_id IN ({','.join('?' * len(ids))})", ids)}
        for ref, aid, decision in pairs:
            found[ref] = {"decision": decision, "alert": rows.get(aid) if aid else None}
    return found


def preview(conn: sqlite3.Connection, fact: Fact, now: datetime | None = None, cfg: dict | None = None) -> dict | None:
    """What reporting ``fact`` now would show, without writing (the GET path; the worker pass writes). None = no
    alert would be shown (suppressed by cooldown, watch-only, cleared)."""
    now = now or _now()
    cfg = cfg or load_config()
    existing = get(conn, fact.alert_id) if has_tables(conn) else None
    decision, reason = decide(existing, fact, now, cfg)
    if decision == REFRESH:
        return view(existing, now)
    if decision not in NOTIFYING:
        return None
    fire_no = int(existing["fire_no"]) + 1 if existing else 1
    synthetic = {c: None for c in COLUMNS}
    synthetic.update(alert_id=fact.alert_id, kind=fact.kind, subject=fact.subject, session=fact.session,
                     severity=fact.severity, state="FIRING", fire_no=fire_no, first_fired_at=_iso(now),
                     fired_at=_iso(now), last_seen_at=_iso(now), data_as_of=_iso(fact.data_as_of),
                     data_age_s=data_age(now, fact.data_as_of), data_source=fact.data_source,
                     expires_at=_iso(expires_at(fact.kind, fact.severity, now, cfg, _session_close)),
                     cooldown_s=service_config.cooldown_for(fact.kind, cfg), producer=fact.producer, reports=1,
                     entry=int(fact.entry), symbol=fact.symbol, title=fact.title, category=fact.category,
                     position_id=fact.position_id, idea_id=fact.idea_id, tradingsymbol=fact.tradingsymbol,
                     detail_json=_json(fact.detail), test=int(fact.test))
    return {**view(synthetic, now), "pending_write": True, "reason": reason}


# ── the Desk checks (server side) ───────────────────────────────────────────────────────────────────────────────────

def _open_desk_checks(conn: sqlite3.Connection, now: datetime) -> frozenset[str]:
    """T-1248: the ids of the Desk-check alerts open now (the hysteresis input of facts.derived)."""
    from ideas.alerts.facts import DESK_CHECK
    rows = _dicts(conn, f"SELECT {','.join(COLUMNS)} FROM alerts WHERE producer=? AND state IN ('FIRING','ACKED')",
                               (DESK_CHECK,))
    return frozenset(r["alert_id"] for r in rows if effective_state(r, now) in OPEN_STATES)


def _stops_told(conn: sqlite3.Connection, now: datetime) -> dict[str, float]:
    """T-3201: {position key: the stop its last stop warning named this session}, from the Desk check's own alert."""
    session = now.astimezone(IST).date().isoformat()
    out: dict[str, float] = {}
    for position_id, detail_json in conn.execute("SELECT position_id, detail_json FROM alerts WHERE session=? AND kind='STOP_APPROACHING' AND position_id IS NOT NULL ORDER BY fired_at", (session,)):
        try:
            stop = (json.loads(detail_json or "{}") or {}).get("stop")
        except (TypeError, ValueError):
            continue
        if isinstance(stop, (int, float)):
            out[str(position_id)] = float(stop)
    return out


def report_derived_in(conn: sqlite3.Connection, active: list[dict] | None, now: datetime | None = None, bus=None) -> dict:
    """Worker pass: report every Desk check that holds now, and clear each open Desk-check alert whose condition no
    longer holds (or whose position is gone). Returns decision counts.
    T-1471: the resolve reason says why it ended: POSITION_CLOSED when its position is no longer open (absent from
    ``active`` or closing), CONDITION_CLEARED only when the position is still open and the check no longer holds.
    ``active`` None = the positions could not be read: nothing is reported or cleared (the condition is unknown; the
    open alert ends at its TTL and MONITORING_FAILED says why), never a fake "closed" or "cleared"."""
    from ideas.alerts.facts import DESK_CHECK, derived
    if active is None:
        return {}
    now = now or _now()
    cfg = load_config()
    counts: dict[str, int] = {}
    current = derived(active, now, cfg, _open_desk_checks(conn, now), _stops_told(conn, now))   # T-1248: open checks clear with a buffer
    live = set()
    for fact in current:
        bucket = int(now.timestamp() // 60)   # one evidence ref per minute per alert (bounded audit rows)
        fact = Fact(**{**fact.__dict__, "producer_ref": f"desk:{fact.alert_id}:{bucket}"})
        live.add(fact.alert_id)
        out = report_in(conn, fact, now, bus, cfg)
        counts[out["decision"]] = counts.get(out["decision"], 0) + 1
    still_open = {str(r.get("position_id") or r.get("key") or "") for r in active if not r.get("closing")}
    for row in _dicts(conn, f"SELECT {','.join(COLUMNS)} FROM alerts WHERE producer=? AND state IN"
                                   f" ('FIRING','ACKED')", (DESK_CHECK,)):
        if row["alert_id"] not in live:
            reason = "CONDITION_CLEARED" if row.get("position_id") in still_open else "POSITION_CLOSED"
            _resolve(conn, row["alert_id"], now, reason, DESK_CHECK)
            counts[RESOLVE] = counts.get(RESOLVE, 0) + 1
    for position_id in _absent_positions(conn, still_open, now, cfg):   # T-2037: the positions read no longer holds it
        counts[RESOLVE] = counts.get(RESOLVE, 0) + len(resolve_position_closed(conn, position_id, now, "POSITIONS_READ"))
    raised = held_contracts_in(conn, active, now, bus, cfg)
    if raised:
        counts[ESCALATE] = counts.get(ESCALATE, 0) + raised
    return counts


HELD_RAISE = "held contract"   # T-2958: the reason of a stored severity raise (an ESCALATED event, not a new firing)


def held_contracts_in(conn: sqlite3.Connection, active: list[dict], now: datetime, bus=None,
                      cfg: dict | None = None) -> int:
    """T-2958: the stored alert says what the Desk feed says. An idea's exit / stop alert is recorded when its inbox row
    arrives, without the positions (facts.from_inbox tiers it INFO); the worker pass that reads the positions
    (``active``) applies the one held-contract rule (alert_budget.mark_held_contracts, T-2927) to the open alerts and
    raises the stored severity (and its TTL) to the feed's tier, with an ESCALATE event, so the alert record, its
    history and the Desk agree. Never lowers a severity. Returns how many alerts were raised."""
    acfg = inbox_tiers()
    if not acfg:
        return 0
    from ideas import alert_budget
    rows = _dicts(conn, f"SELECT {','.join(COLUMNS)} FROM alerts WHERE state IN ('FIRING','ACKED') AND"
                               " expires_at > ? AND severity != 'critical' AND idea_id IS NOT NULL AND idea_id != ''"
                               " AND (position_id IS NULL OR position_id = '')", (_iso(now),))
    if not rows:
        return 0
    views = [{"alert_id": r["alert_id"], "idea_id": r["idea_id"], "tradingsymbol": r["tradingsymbol"],
              "event_type": r["kind"], "category": r["category"]} for r in rows]
    if not alert_budget.mark_held_contracts(views, active, acfg):
        return 0
    cfg = cfg or load_config()
    by_id = {r["alert_id"]: r for r in rows}
    raised = 0
    for v in views:
        if not v.get("held_contract"):
            continue
        row, tier = by_id[v["alert_id"]], str(alert_budget.tier_of(v, acfg)).lower()
        if RANK.get(tier, 0) <= RANK.get(row["severity"], 0):
            continue
        fired = parse_time(row["fired_at"]) or now
        keep = max(parse_time(row["expires_at"]) or now, expires_at(row["kind"], tier, fired, cfg, _session_close))
        conn.execute("UPDATE alerts SET severity=?, position_id=?, expires_at=? WHERE alert_id=?",
                     (tier, v["position_id"], _iso(keep), row["alert_id"]))
        _event(conn, row["alert_id"], now, ESCALATE, None, f"{HELD_RAISE} (position {v['position_id']})", tier)
        _notify(conn, bus, "alert_raised", [row["alert_id"]], kind=row["kind"])
        raised += 1
    return raised


def _absent_positions(conn: sqlite3.Connection, still_open: set[str], now: datetime, cfg: dict) -> list[str]:
    """T-2037: positions with an open alert that the Tracker's positions read (the worker pass's ``active``) no longer
    holds open, counting only alerts that fired ``alert_clear.absent_grace_seconds`` ago or earlier (an alert of a
    position opened after the read is never cleared by it). Unset grace: none (only the close event clears)."""
    grace = cfg.get("close_absent_grace_s")
    if not grace:
        return []
    rows = conn.execute("SELECT DISTINCT position_id FROM alerts WHERE state IN ('FIRING','ACKED') AND position_id IS NOT"
                        " NULL AND position_id != '' AND fired_at <= ?",
                        (_iso(now - timedelta(seconds=grace)),)).fetchall()
    return sorted(str(r[0]) for r in rows if str(r[0]) not in still_open)


def _known_liquidity(conn: sqlite3.Connection, rows: list[dict], open_ids, subjects: list[dict] | None) -> dict:
    """T-2002: {position subject: the thin read the user was already told}: the last firing of this session's
    LIQUIDITY_WORSENED that is no longer open, else the THIN quote its linked idea was shown with (the buy's
    ENTRY_AGAINST_EVIDENCE said it, T-2001). liquidity_watch re-opens such a leg only on a material step."""
    from ideas.alerts.facts import LIQUIDITY_WORSENED
    out: dict[str, dict] = {}
    for row in sorted(rows, key=lambda r: str(r.get("fired_at") or "")):
        if row["kind"] == LIQUIDITY_WORSENED and row["alert_id"] not in open_ids and row["subject"].startswith("pos:"):
            try:
                out[row["subject"]] = json.loads(row.get("detail_json") or "{}") or {}
            except (TypeError, ValueError):
                continue
    legs = {s["subject"][4:] for s in subjects or [] if str(s.get("subject") or "").startswith("pos:")
            and s["subject"] not in out}
    if not legs or not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='idea_alert_snapshots'").fetchone():
        return out
    marks = ",".join("?" * len(legs))
    try:
        for pos, spread in conn.execute(
                f"SELECT l.position_id, s.spread_pct FROM idea_position_links l JOIN idea_alert_snapshots s ON"
                f" s.idea_id=l.idea_id AND s.quote_verdict='THIN' WHERE l.state='ENTERED' AND l.position_id IN ({marks})"
                f" ORDER BY s.first_shown_at DESC", tuple(legs)):
            out[f"pos:{pos}"] = {"spread_pct": spread, "bid": None, "reasons": None, "basis": "THIN_WHEN_SHOWN"}
    except sqlite3.Error:   # no links table: nothing was said at the entry
        pass
    return out


def report_liquidity_in(conn: sqlite3.Connection, subjects: list[dict] | None, now: datetime | None = None,
                        bus=None) -> dict:
    """T-1335 worker pass: the liquidity watch (alerts.facts.liquidity_watch) of the Desk checks. Unlike the price
    checks of report_derived_in, an open LIQUIDITY_WORSENED is NOT resolved because this pass did not report it: it
    clears only on a fresh read past the hysteresis margin (or when its position is no longer watched), and a read that
    is not fresh holds it with the reason and age.
    Returns decision counts."""
    from ideas.alerts.facts import LIQUIDITY_KINDS, LIQUIDITY_WATCH, LIQUIDITY_WORSENED, liquidity_watch
    now = now or _now()
    cfg = load_config()
    session = now.astimezone(IST).date().isoformat()
    rows = _dicts(conn, f"SELECT {','.join(COLUMNS)} FROM alerts WHERE producer=? AND session=?",
                               (LIQUIDITY_WATCH, session))
    open_ids = frozenset(r["alert_id"] for r in rows if effective_state(r, now) in OPEN_STATES)
    facts_now, clears = liquidity_watch(subjects, now, cfg, open_ids, _known_liquidity(conn, rows, open_ids, subjects))
    counts: dict[str, int] = {}
    bucket = int(now.timestamp() // 60)   # one evidence ref per minute per alert (bounded audit rows)
    for aid in clears:
        _resolve(conn, aid, now, "CONDITION_CLEARED", LIQUIDITY_WATCH)
        counts[RESOLVE] = counts.get(RESOLVE, 0) + 1
    for fact in facts_now:
        fact = Fact(**{**fact.__dict__, "producer_ref": f"liq:{fact.alert_id}:{bucket}"})
        out = report_in(conn, fact, now, bus, cfg)
        if out["decision"] in (REFRESH, DUPLICATE):   # an open alert shows what the latest read said (or why none)
            conn.execute("UPDATE alerts SET detail_json=? WHERE alert_id=?", (_json(fact.detail), fact.alert_id))
        counts[out["decision"]] = counts.get(out["decision"], 0) + 1
    watched = {s.get("subject") for s in subjects or []}
    for row in rows:   # a position that is no longer open is not watched: its open WORSENED is history
        if (row["kind"] == LIQUIDITY_WORSENED and row["alert_id"] in open_ids and row["subject"] not in watched
                and row["alert_id"] not in clears):
            _resolve(conn, row["alert_id"], now, "SUBJECT_GONE", LIQUIDITY_WATCH)
            counts[RESOLVE] = counts.get(RESOLVE, 0) + 1
    assert all(f.kind in LIQUIDITY_KINDS for f in facts_now)
    return counts


MONITOR, MONITOR_SUBJECT, MONITORING_FAILED = "MONITOR", "monitor:desk", "MONITORING_FAILED"


def report_monitoring_in(conn: sqlite3.Connection, causes: list[str], now: datetime | None = None, bus=None,
                         detail: dict | None = None) -> dict:
    """T-1187 (spec 7.6 "monitoring failure"): the Desk monitor could not watch approved trades on this pass (the pass
    failed, positions unreadable while approved trades are open, or every approved trade's price is stale). One alert
    per IST session (``monitor:desk``): repeats refresh it, a healthy pass (no causes) resolves it. In-app only."""
    now = now or _now()
    if causes:
        bucket = int(now.timestamp() // 60)   # one evidence ref per minute (bounded audit rows)
        fact = Fact(kind=MONITORING_FAILED, subject=MONITOR_SUBJECT, severity="action", producer=MONITOR,
                    producer_ref=f"monitor:{bucket}", at=now, title="Ideas monitoring failed",
                    detail={"causes": sorted(causes), **(detail or {})})
    else:
        fact = Fact(kind=MONITORING_FAILED, subject=MONITOR_SUBJECT, severity="action", producer=MONITOR,
                    producer_ref="", at=now, status="cleared")
    out = report_in(conn, fact, now, bus)   # a firing is logged there (alert_fired)
    if out["decision"] == RESOLVE:
        _log.info("monitoring_recovered alert_id=%s", out["alert_id"])
    return out


def restage(conn: sqlite3.Connection, aid: str, title: str, detail: dict, now: datetime, *, renotify: bool = False,
            bus=None) -> bool:
    """T-2126: an OPEN alert's title and detail follow its incident's new stage ("restarted 18:02" -> "restart failed")
    without a second alert. ``renotify``: the new stage needs the user again (the acknowledgement is cleared and the
    firing number rises, so every device alerts once more). False when the alert is not open."""
    row = get(conn, aid)
    if row is None or effective_state(row, now) not in OPEN_STATES:
        return False
    if renotify:
        conn.execute("UPDATE alerts SET title=?, detail_json=?, state='FIRING', fire_no=fire_no+1, fired_at=?,"
                     " last_seen_at=?, acked_at=NULL, acked_by=NULL WHERE alert_id=?",
                     (title, _json(detail), _iso(now), _iso(now), aid))
        _event(conn, aid, now, REFIRE, None, f"stage {detail.get('stage')}", row["severity"])
        _notify(conn, bus, "alert_raised", [aid], kind=row["kind"])
    else:
        conn.execute("UPDATE alerts SET title=?, detail_json=?, last_seen_at=? WHERE alert_id=?",
                     (title, _json(detail), _iso(now), aid))
    return True


LINKS, ENTRY_DETECTED, ENTRY_AGAINST_EVIDENCE = "LINKS", "ENTRY_DETECTED", "ENTRY_AGAINST_EVIDENCE"


def _held_hold(conn: sqlite3.Connection, idea_id: str | None) -> dict | None:
    """The backtest HOLD of this idea, or None when its backtest check never said HOLD. First the hold record
    (payload.backtest_hold) of its newest HELD_BACKTEST inbox row; else (T-2945, live 5 Nov: MUTHOOTFIN 2850 CE bought
    with an advisory HOLD and no warning) the newest inbox row whose frozen verdict (payload.backtest_gate) is HOLD in
    any mode (advisory / shadow: nothing was held, ``advisory`` True). Fails CLOSED: an unreadable inbox counts as held
    (the warning names the read). Advisory only: this words a warning, it never blocks anything."""
    if not idea_id:
        return None
    try:
        from ideas.inbox import IDEA_ID_EXPR   # T-2377 (T-2133): the indexed expression, not a raw json_extract
        rows = conn.execute(f"SELECT payload_json, status FROM notification_inbox WHERE {IDEA_ID_EXPR}=?"
                            " ORDER BY status = 'HELD_BACKTEST' DESC, received_at DESC LIMIT 50", (idea_id,)).fetchall()
    except sqlite3.Error:
        return {"code": "UNREADABLE", "reason": "the backtest hold could not be read"}
    payloads = []
    for payload_json, status in rows:
        try:
            payload = json.loads(payload_json) or {}
        except (TypeError, ValueError):
            payload = {}
        payloads.append((status, payload if isinstance(payload, dict) else {}))
    for status, payload in payloads:
        if status == "HELD_BACKTEST":
            hold = payload.get("backtest_hold")
            return hold if isinstance(hold, dict) and hold else {"code": "HELD_BACKTEST",
                                                                  "reason": "held by the backtest check"}
    from shared.contracts.backtest_verdict import HOLD, hold_figures
    for _status, payload in payloads:
        verdict = payload.get("backtest_gate")
        if isinstance(verdict, dict) and verdict.get("verdict") == HOLD:
            return {"code": verdict.get("code"), "reason": verdict.get("reason"), "mode": verdict.get("mode"),
                    "figures": hold_figures(verdict), "advisory": True}
    return None


def _thin_quote(conn: sqlite3.Connection, idea_id: str | None) -> dict | None:
    """The idea's first shown quote when it was THIN (idea_alert_snapshots.quote_verdict, ideas/journal.py)."""
    if not idea_id or not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='idea_alert_snapshots'").fetchone():
        return None
    row = conn.execute("SELECT spread_pct, quote_as_of FROM idea_alert_snapshots WHERE idea_id=? AND quote_verdict='THIN'"
                       " ORDER BY first_shown_at LIMIT 1", (idea_id,)).fetchone()
    return {"spread_pct": row[0], "as_of": row[1]} if row else None


def advisory_hold_line(hold: dict) -> str:
    """T-2945: an advisory HOLD's backtest line in plain words: the negative expectancy figure when there is one, else
    the verdict's own reason (a missing figure is left out, never invented)."""
    from ideas.ideas.backtest_gate import lost_money_line
    figures = hold.get("figures") if isinstance(hold.get("figures"), dict) else {}
    if (lost := lost_money_line(figures)) is not None:
        return lost.replace("lost money", "lost money in the backtest", 1)
    return str(hold.get("reason") or hold.get("code") or "no reason recorded")


def entry_warnings(conn: sqlite3.Connection, idea_id: str | None) -> tuple[list[str], dict]:
    """T-2001 (P0, owner 26 Oct: the user must not lose money because of us): the plain-words warnings for a buy of
    this idea (held by the backtest gate; thin contract when the idea was shown), and their evidence."""
    from ideas.ideas.backtest_gate import hold_plain_line
    lines, evidence = [], {}
    hold = _held_hold(conn, idea_id)
    if hold is not None and hold.get("advisory"):   # T-2945: the check said HOLD but (advisory mode) held nothing
        lines.append(f"the backtest check said HOLD for this idea ({advisory_hold_line(hold)}); nothing was blocked")
        evidence["backtest_hold"] = {k: hold.get(k) for k in ("code", "reason", "figures", "mode", "advisory")
                                     if hold.get(k) is not None}
    elif hold is not None:
        lines.append(f"you bought into an idea the backtest holds ({hold_plain_line(hold)})")
        evidence["backtest_hold"] = {k: hold.get(k) for k in ("code", "reason", "figures") if hold.get(k) is not None}
    thin = _thin_quote(conn, idea_id)
    if thin is not None:
        spread = thin.get("spread_pct")
        lines.append("this contract was thin when the idea was shown"
                     + (f" (bid-ask spread {float(spread):.2f}%)" if isinstance(spread, (int, float)) else "")
                     + ": exits may be costly")
        evidence["thin_at_show"] = thin
    return lines, evidence


def report_entry_detected_in(conn: sqlite3.Connection, link: dict, now: datetime | None = None, bus=None) -> dict:
    """T-1041 (approve-to-track AT-7): a position was linked to a core idea (auto-link on the exact contract, the
    alert-match link, or the user's "I took this" / adoption). One quiet ACTION alert per entry of the link (subject
    ``link:<link_id>``; alerts.yaml action tier: visible, no sound). It reports a fact and changes no other alert.
    T-2001: a buy of an idea the backtest gate held, or whose contract was thin when shown, is instead ONE CRITICAL
    ENTRY_AGAINST_EVIDENCE alert (same subject) whose title says why in plain words."""
    now = now or _now()
    symbol = link.get("tradingsymbol")
    warnings, evidence = entry_warnings(conn, link.get("idea_id"))
    kind, severity = (ENTRY_AGAINST_EVIDENCE, "critical") if warnings else (ENTRY_DETECTED, "action")
    title = (f"Your buy of {symbol}: " + "; ".join(warnings) + ". The Tracker follows it with the idea's plan"
             if warnings else f"Entry found: your buy of {symbol} is now tracked with the idea's plan")
    fact = Fact(kind=kind, subject=f"link:{link['link_id']}", severity=severity, producer=LINKS,
                producer_ref=f"link:{link['link_id']}:entered:{link.get('entered_at')}", at=now, title=title,
                category=link.get("category"), position_id=link.get("position_id"), idea_id=link.get("idea_id"),
                tradingsymbol=symbol, symbol=link.get("underlying"),
                detail={"link_id": link["link_id"], "basis": link.get("link_basis"), **evidence})
    return report_in(conn, fact, now, bus)


PLAN_EXIT_OVERDUE = "PLAN_EXIT_OVERDUE"
OWN_PLAN = "OWN_PLAN"   # T-1906: the producer of an own trade's overdue re-fire (the owner's plan, no link)
_PLAN_END_WORDS = {"PLAN_STOP": "the stop was reached", "PLAN_TIME": "the plan exit time passed",
                   "PLAN_TARGET": "the last target was reached"}


def report_plan_exit_overdue_in(conn: sqlite3.Connection, link: dict, plan_end: str, ended_at: datetime,
                                now: datetime | None = None, bus=None) -> dict | None:
    """T-1040 (approve-to-track AT-6): a tracked trade (an ENTERED link whose position is still open) held
    ``service.plan_exit_overdue_minutes`` after its plan ended (stop, plan exit time / expiry, last target) re-fires ONE
    CRITICAL alert (UX table: "one re-fire, then silence"). Once per link: the producer ref names the link only, so a
    later pass (or session) is a DUPLICATE. None while the minutes have not passed. A position with no link never gets
    here, and no other alert changes (no supersede pair names this kind). T-1906: ``link`` without a ``link_id`` is
    an own trade carrying the owner's own plan (subject ``pos:<position_id>``, producer OWN_PLAN), once per position."""
    now = now or _now()
    cfg = load_config()
    minutes = (now - ended_at).total_seconds() / 60
    if minutes < cfg["overdue_minutes"]:
        return None
    symbol = link.get("tradingsymbol")
    link_id = link.get("link_id")
    subject = f"link:{link_id}" if link_id else f"pos:{link['position_id']}"
    fact = Fact(kind=PLAN_EXIT_OVERDUE, subject=subject, severity="critical", producer=LINKS if link_id else OWN_PLAN,
                producer_ref=f"{subject}:plan_exit_overdue", at=now,
                title=f"Still holding {symbol}: {_PLAN_END_WORDS.get(plan_end, 'the plan ended')} "
                      f"{int(minutes)} min ago, your plan says exit",
                category=link.get("category"), position_id=link.get("position_id"), idea_id=link.get("idea_id"),
                tradingsymbol=symbol, symbol=link.get("underlying"),
                detail={"link_id": link_id, "plan_basis": "APPROVED_PLAN" if link_id else "USER_PLAN",
                        "plan_end": plan_end, "plan_end_at": _iso(ended_at), "minutes_after": int(minutes)})
    return report_in(conn, fact, now, bus, cfg)


READY_TO_TAKE = "READY_TO_TAKE"   # T-2111: ideas/ideas/desk_action.py (its producer DESK_ACTION)
LANE_KEY = "option_lane"   # ideas.ideas.option_lane.record.PAYLOAD_KEY (that module loads the lane; this one stays light)


def ready_alerts(conn: sqlite3.Connection, session: str) -> dict[str, dict]:
    """T-2111: {idea_id: {at, alert_key}} of the session's READY_TO_TAKE alerts (when each idea first became TAKE on
    the Desk). Read only, so the GET build can show "Ready since" without writing."""
    rows = _dicts(conn, "SELECT idea_id, first_fired_at, alert_id, fire_no FROM alerts WHERE kind=? AND session=?",
                               (READY_TO_TAKE, session))
    return {str(r["idea_id"]): {"at": r["first_fired_at"], "alert_key": alert_key(r["alert_id"], r["fire_no"])}
            for r in rows if r.get("idea_id")}


# ── T-3549: the lifecycle of an idea's "take it" alert (ideas/alerts/lifecycle.py is the rule; this is its one writer) ──

LIFECYCLE = "LIFECYCLE"   # the producer of the updates the Desk pass writes
_TRACK_COLUMNS = ("session", "idea_id", "state", "alert_kind", "alert_id", "held_ref", "ok_since", "passes", "sent_at",
                  "since", "reason", "grp", "label", "words", "updated_at", "episode", "prev_alert_id", "first_sent_at")
_lcfg_cache: dict = {}
# the plain words of the fact that ended an idea (the CLOSED update); any other kind is named in lower-case words
ENDED_WORDS = {"STOP_HIT": "the stop was hit", "TRAILING_STOP_HIT": "the trailing stop was hit",
               "TARGET_HIT": "its target was reached", "TIME_EXIT": "the plan's exit time came",
               "EXPIRY_EXIT": "exit before the contract expiry", "IDEA_WITHDRAWN": "the idea was withdrawn",
               "IDEA_CANCELLED": "the idea was cancelled", "SIGNAL_INVALIDATED": "the setup broke before its entry",
               "IDEA_EXPIRED": "the idea expired"}


def ended_words(kind: str) -> str:
    k = str(kind or "").upper()
    if k in ENDED_WORDS:
        return ENDED_WORDS[k]
    from shared.contracts.event_kinds import target_number
    n = target_number(k)
    return f"target {n} was reached" if n is not None else k.lower().replace("_", " ")


def lifecycle_config() -> dict:
    """config/alerts.yaml ``lifecycle`` (re-read at most every 30 s); an invalid block is logged once per reason and the
    committed values apply (the confirmation step fails closed: never a weaker rule)."""
    from ideas.alerts import lifecycle
    stamp = _now().timestamp()
    if _lcfg_cache.get("at", 0) + 30 > stamp:
        return _lcfg_cache["cfg"]
    cfg = lifecycle.load()
    if cfg["error"] and cfg["error"] != (_lcfg_cache.get("cfg") or {}).get("error"):
        _log.warning("alert_lifecycle_config_invalid error=%s (committed values used)", cfg["error"])
    _lcfg_cache.update(at=stamp, cfg=cfg)
    return cfg


def has_lifecycle(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alert_lifecycle'").fetchone() is not None


def _track_of(row: dict) -> dict:
    out = {k: row[k] for k in _TRACK_COLUMNS if k != "grp"}
    out["group"] = row.get("grp")
    return out


def tracks(conn: sqlite3.Connection, session: str, idea_ids: Iterable[str] | None = None) -> dict[str, dict]:
    """{idea_id: track} of one IST session (every idea, or ``idea_ids``). Read only."""
    if not has_lifecycle(conn):
        return {}
    if idea_ids is None:
        rows = _dicts(conn, f"SELECT {','.join(_TRACK_COLUMNS)} FROM alert_lifecycle WHERE session=?", (session,))
    else:
        ids, rows = sorted({str(i) for i in idea_ids if i}), []
        for start in range(0, len(ids), 400):
            chunk = ids[start:start + 400]
            rows += _dicts(conn, f"SELECT {','.join(_TRACK_COLUMNS)} FROM alert_lifecycle WHERE session=? AND"
                                        f" idea_id IN ({','.join('?' * len(chunk))})", (session, *chunk))
    return {str(r["idea_id"]): _track_of(r) for r in rows}


def updates(conn: sqlite3.Connection, session: str, idea_id: str) -> list[dict]:
    """Every update of one idea's alerts in one session (every episode), oldest first (append-only history)."""
    if not has_lifecycle(conn):
        return []
    return _dicts(conn, "SELECT alert_id, at, state, reason, grp AS 'group', words, producer, episode"
                               " FROM alert_updates WHERE session=? AND idea_id=? ORDER BY id", (session, idea_id))


def _last_updates(conn: sqlite3.Connection, alert_ids: Iterable[str]) -> dict[str, dict]:
    """{alert_id: its newest update} (an earlier episode's alert keeps its own last state, T-3554)."""
    ids, out = sorted({str(a) for a in alert_ids if a}), {}
    for start in range(0, len(ids), 400):
        chunk = ids[start:start + 400]
        for r in _dicts(conn, f"SELECT alert_id, at, state, words FROM alert_updates WHERE alert_id IN"
                                     f" ({','.join('?' * len(chunk))}) AND state NOT IN ({','.join('?' * len(NOTES))})"
                                     f" ORDER BY id", (*chunk, *NOTES)):
            out[str(r["alert_id"])] = {"state": r["state"], "words": r["words"], "since": r["at"]}
    return out


def has_sent_messages(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alert_sent_messages'").fetchone() is not None


def sent_messages(conn: sqlite3.Connection, *, alert_ids: Iterable[str] | None = None, session: str | None = None,
                  idea_id: str | None = None) -> list[dict]:
    """T-3554: the full message of each READY as it was sent (its words and its evidence), oldest first. Read only."""
    if not has_sent_messages(conn):
        return []
    clauses, values = [], []
    if alert_ids is not None:
        ids = sorted({str(a) for a in alert_ids if a})
        if not ids:
            return []
        clauses.append(f"alert_id IN ({','.join('?' * len(ids))})")
        values += ids
    if session:
        clauses.append("session=?")
        values.append(session)
    if idea_id:
        clauses.append("idea_id=?")
        values.append(idea_id)
    rows = _dicts(conn, "SELECT alert_id, session, idea_id, episode, prev_alert_id, sent_at, kind, severity, title,"
                               " message_json, evidence_json, producer FROM alert_sent_messages"
                               + (f" WHERE {' AND '.join(clauses)}" if clauses else "") + " ORDER BY id", values)
    for r in rows:
        r["message"] = json.loads(r.pop("message_json") or "{}")
        r["evidence"] = json.loads(r.pop("evidence_json") or "{}")
    return rows


def _write_sent_message(conn: sqlite3.Connection, track: dict, evidence: dict, now: datetime) -> None:
    """T-3554: the READY alert exactly as it went out (the stored alert row's kind, severity, title and detail at the
    moment of sending) with its evidence, once per alert (the first write wins; the table refuses UPDATE / DELETE)."""
    row = get(conn, track["alert_id"])
    if row is None or not has_sent_messages(conn):
        return
    message = {"kind": row["kind"], "title": row["title"], "symbol": row["symbol"], "tradingsymbol": row["tradingsymbol"],
               "detail": json.loads(row.get("detail_json") or "{}"), "fired_at": row["fired_at"],
               "expires_at": row["expires_at"], "words": track.get("words")}
    evidence = {**evidence, "valid_until": evidence.get("valid_until") or row["expires_at"],
                "valid_until_basis": evidence.get("valid_until_basis") or "alert expiry"}
    conn.execute("INSERT OR IGNORE INTO alert_sent_messages (alert_id, session, idea_id, episode, prev_alert_id, sent_at,"
                 " kind, severity, title, message_json, evidence_json, producer) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 (track["alert_id"], track["session"], track["idea_id"], int(track.get("episode") or 1),
                  track.get("prev_alert_id"), _iso(now), row["kind"], row["severity"], row["title"],
                  _json(message), _json(evidence), LIFECYCLE))


def _save_track(conn: sqlite3.Connection, track: dict, now: datetime) -> None:
    values = {**{k: track.get(k) for k in _TRACK_COLUMNS if k not in ("grp", "updated_at")},
              "grp": track.get("group"), "updated_at": _iso(now), "passes": int(track.get("passes") or 0),
              "episode": int(track.get("episode") or 1),
              "reason": str(track.get("reason") or "")[:300], "label": str(track.get("label") or "")[:200],
              "words": str(track.get("words") or "")[:300]}
    cols = list(values)
    conn.execute(f"INSERT INTO alert_lifecycle ({','.join(cols)}) VALUES ({','.join('?' * len(cols))}) ON CONFLICT"
                 f" (session, idea_id) DO UPDATE SET {','.join(f'{c}=excluded.{c}' for c in cols if c not in ('session', 'idea_id'))}",
                 tuple(values[c] for c in cols))


# T-3594: an update row that is a NOTE on a sent alert, never its lifecycle state (the alert's own last state skips it)
FIRST_BAR_CORRECTED = "FIRST_BAR_CORRECTED"
NEWS_UPDATE = "NEWS_UPDATE"   # T-3611 step 5: later material news on a sent alert (ideas/alerts/news_context.py), a NOTE
NOTES = (FIRST_BAR_CORRECTED, NEWS_UPDATE)


def _num(x: float) -> str:
    return f"{x:,.2f}"


def first_bar_words(block: dict | None, sent_at: str | None) -> str | None:
    """The correction note of one sent alert, or None: Kite's settled first candle (a GET /bars first_bar block,
    shared.contracts.engine_bars.first_bar_block) moved the first bar's high or low AFTER the alert was sent. The
    alert is never changed (T-3549 / T-3554): the note says old -> new and that the alert keeps the levels it was sent with."""
    if not block or block.get("state") != "SETTLED" or not block.get("moved") or block.get("at") is None:
        return None
    sent = parse_time(sent_at) if sent_at else None
    if sent is None or sent >= block["at"]:
        return None
    changes = "; ".join(f"{name} {_num(old)} -> {_num(new)}" for name, (old, new) in block["moved"].items())
    from ideas.clock import ist_hhmm
    return (f"First bar corrected at {ist_hhmm(block['at'])}, after this alert was sent: Kite's settled first candle"
            f" moved the first-bar {changes}. This alert keeps the levels it was sent with.")


def first_bar_notes(conn: sqlite3.Connection, session: str, now: datetime,
                    blocks: dict[str, dict] | None = None) -> int:
    """T-3594: every alert of ``session`` sent before its stock's first bar was corrected gets ONE append-only update
    (FIRST_BAR_CORRECTED) naming the old and the new first-bar high / low. ``blocks``: {symbol: first_bar block}
    (default: what the signal engine's GET /bars last said, ideas.bar_source.first_bars). Returns the notes written."""
    if blocks is None:
        from ideas import bar_source
        blocks = bar_source.first_bars(date.fromisoformat(session))
    moved = {s.upper(): b for s, b in blocks.items() if b.get("state") == "SETTLED" and b.get("moved") and b.get("at")}
    if not moved or not has_lifecycle(conn) or not has_sent_messages(conn):
        return 0
    latest = _iso(max(b["at"] for b in moved.values()))
    rows = conn.execute("SELECT m.alert_id, m.idea_id, m.episode, m.sent_at, json_extract(m.message_json, '$.symbol')"
                        " FROM alert_sent_messages m WHERE m.session=? AND m.sent_at < ? AND NOT EXISTS (SELECT 1 FROM"
                        " alert_updates u WHERE u.alert_id=m.alert_id AND u.state=?) ORDER BY m.id",
                        (session, latest, FIRST_BAR_CORRECTED)).fetchall()
    written = 0
    for alert_id, idea_id, episode, sent_at, symbol in rows:
        words = first_bar_words(moved.get(str(symbol or "").upper()), sent_at)
        if words is None:
            continue
        track = {"session": session, "idea_id": idea_id, "alert_id": alert_id, "episode": episode}
        _write_update(conn, track, {"state": FIRST_BAR_CORRECTED, "at": _iso(now), "reason": "first bar corrected",
                                    "group": None, "words": words}, LIFECYCLE)
        written += 1
    return written


def _write_update(conn: sqlite3.Connection, track: dict, move: dict, producer: str) -> None:
    conn.execute("INSERT INTO alert_updates (session, idea_id, alert_id, at, state, reason, grp, words, producer, episode)"
                 " VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (track["session"], track["idea_id"], track.get("alert_id"), move["at"], move["state"],
                  str(move.get("reason") or "")[:300], move.get("group"), str(move["words"])[:300], producer,
                  int(track.get("episode") or 1)))
    if track.get("alert_id"):   # the alert's own audit trail names the update too (no state change: never deleted)
        _event(conn, track["alert_id"], parse_time(move["at"]) or _now(), f"UPDATE_{move['state']}", None, move["words"])
    _log.info("alert_lifecycle idea_id=%s state=%s alert_id=%s reason=%s", track["idea_id"], move["state"],
              track.get("alert_id") or "-", move.get("reason") or "-")


def _hold_for_confirmation(conn: sqlite3.Connection, item: dict, fact: Fact, now: datetime) -> dict | None:
    """An options lane entry row written with ``confirm_first`` (option_lane/record.py, live store, lifecycle
    confirm_lane) is not sent at intake: its NEW_IDEA waits as a CONFIRMING track until the Desk pass confirms it
    (lifecycle_in). Nothing is written to the alerts: no sound, nothing to take back. None = report it now.
    T-3701: the lane wakes its two confirming Desk passes itself (option_lane/live.LiveLane.confirm_soon)."""
    lane = (item.get("payload") or {}).get(LANE_KEY)
    if not (isinstance(lane, dict) and lane.get("confirm_first") and fact.entry and fact.idea_id and not fact.test
            and has_lifecycle(conn)):
        return None
    from ideas.alerts import lifecycle
    session = fact.session
    track = tracks(conn, session, [fact.idea_id]).get(str(fact.idea_id))
    if track is None:
        track = lifecycle.new_track(lifecycle.Observation(str(fact.idea_id), False, label=str(fact.title or "")),
                                    session, fact.kind)
        track.update(held_ref=item["event_id"], words="Confirming: waiting for the Ideas re-check")
        _save_track(conn, track, now)
    return {"alert_id": None, "alert_key": None, "decision": lifecycle.CONFIRMING, "reason": "held for confirmation",
            "state": None}


def _adopt(conn: sqlite3.Connection, row: dict, session: str) -> dict | None:
    """A track for an idea whose READY alert already went out this session without one (sent before this rule, or an
    options lane alert sent at intake): READY since its first firing, so a later failure is an update, never silence."""
    from ideas.alerts import lifecycle
    from ideas.ideas.desk_row_kinds import _pay
    pay = _pay(row)
    idea_id, lane = str(pay.get("idea_id")), isinstance(pay.get(LANE_KEY), dict)
    hit = None
    if lane and row.get("event_id"):
        found = by_refs(conn, [row["event_id"]]).get(row["event_id"]) or {}
        alert = found.get("alert")
        if alert is not None:
            hit = {"alert_id": alert["alert_id"], "at": alert["first_fired_at"], "kind": alert["kind"]}
    else:
        got = conn.execute("SELECT alert_id, first_fired_at FROM alerts WHERE kind=? AND session=? AND idea_id=?",
                           (READY_TO_TAKE, session, idea_id)).fetchone()
        if got is not None:
            hit = {"alert_id": got[0], "at": got[1], "kind": READY_TO_TAKE}
    if hit is None:
        return None
    track = lifecycle.new_track(lifecycle.Observation(idea_id, True), session, hit["kind"])
    track.update(state=lifecycle.READY, alert_id=hit["alert_id"], sent_at=hit["at"], since=hit["at"], group="take")
    track["words"] = lifecycle.words(lifecycle.READY, track, parse_time(hit["at"]) or _now())
    return track


def _send(conn: sqlite3.Connection, row: dict, track: dict, now: datetime, bus) -> str | None:
    """The one moment a confirmed idea sounds. A held options lane NEW_IDEA is reported now (from its own inbox row,
    stated Ready); any other idea's READY_TO_TAKE (desk_action.fact_of). Returns the alert id (None: not sent)."""
    from dataclasses import replace

    from ideas.alerts import facts, lifecycle
    from ideas.ideas.desk_action import READY_WORDS, fact_of
    if track.get("held_ref"):
        item = _inbox_row(conn, track["held_ref"])
        tiers = inbox_tiers()
        fact = facts.from_inbox(item, tiers, now) if item is not None else None
        if fact is None:
            return None
        verification = {**(fact.detail.get("verification") or {}), "ready": True, "text": READY_WORDS}
        fact = replace(fact, detail={**fact.detail, "verification": verification, "lifecycle": lifecycle.READY,
                                     "confirmed_at": _iso(now)})
        out = _report_row_fact(conn, fact, tiers, now, bus)
    else:   # T-3554: a later episode is its own new alert, linked to the previous one (fact_of)
        out = report_in(conn, fact_of(row, now, track), now, bus, load_config())
    return out.get("alert_id") if out.get("decision") in (*NOTIFYING, REFRESH, DUPLICATE) else None


AGREES = "Another rule agrees"   # T-4054: the words of a second idea's READY folded into its contract's running alert


def contract_alert(conn: sqlite3.Connection, session: str, row: dict, before: dict | None) -> dict | None:
    """T-4054 (owner 17 Nov 2026: "Buy SAGILITY NOV 45 CE- multiple such alerts"; live 17 Nov: READY_TO_TAKE ADANIGREEN
    NOV 1420 CE nine times, each a new alert and a new sound): one contract = one alert. {alert_id, kind, own} of the
    alert this session already sent for the row's contract and side that has not reached its own exit (owner 16 Nov "Keep
    until exit": a track still READY, STILL_VALID, NO_LONGER_TAKEABLE or DATA_UNAVAILABLE), else None. ``own``: it is this
    idea's own earlier episode. A READY that finds one is an update on that alert, never a new alert or sound."""
    from ideas.alerts import lifecycle
    from ideas.ideas.desk_row_kinds import contract_key
    if before and before.get("alert_id") and before.get("state") in lifecycle.SENT:
        got = get(conn, before["alert_id"])
        if got is not None:
            return {"alert_id": got["alert_id"], "kind": got["kind"], "own": True}
    key = contract_key(row)
    if key is None:
        return None
    symbol, side = key.rsplit(":", 1)
    marks = ",".join("?" * len(lifecycle.SENT))
    rows = conn.execute(f"SELECT a.alert_id, a.kind, a.category FROM alert_lifecycle t JOIN alerts a ON"
                        f" a.alert_id=t.alert_id WHERE t.session=? AND t.state IN ({marks}) AND UPPER(a.tradingsymbol)=?"
                        f" ORDER BY t.sent_at, t.idea_id", (session, *lifecycle.SENT, symbol)).fetchall()
    for alert_id, kind, category in rows:
        if ("SELL" if category == "OPTION_SELL_IDEA" else "BUY") == side:
            return {"alert_id": alert_id, "kind": kind, "own": False}
    return None


def _inbox_row(conn: sqlite3.Connection, event_id: str) -> dict | None:
    try:
        rows = _dicts(conn, "SELECT * FROM notification_inbox WHERE event_id=?", (event_id,))
    except sqlite3.Error:
        return None
    if not rows:
        return None
    item = rows[0]
    try:
        item["payload"] = json.loads(item.pop("payload_json", None) or "{}")
    except ValueError:
        return None
    item["test"] = bool(item.get("test"))
    return item


def _absent(conn: sqlite3.Connection, track: dict) -> tuple[str | None, str | None]:
    """(ended words, expired words) of an idea with a live track and no Desk queue row this pass, from its newest inbox
    row: approved / rejected is CLOSED, lapsed is EXPIRED; still pending (a row left out of this build) or unknown is
    neither (the track waits: nothing is said on a guess)."""
    try:
        from ideas.inbox import IDEA_ID_EXPR   # the indexed expression (inbox_idea)
        got = conn.execute(f"SELECT status, decision_note FROM notification_inbox WHERE {IDEA_ID_EXPR}=?"
                           f" ORDER BY received_at DESC, rowid DESC LIMIT 1", (track["idea_id"],)).fetchone()
    except sqlite3.Error:
        return None, None
    if got is None:
        return None, None
    status, note = str(got[0] or ""), str(got[1] or "")
    if status == "APPROVED":
        return "you approved it", None
    if status == "REJECTED":
        return "you skipped it", None
    if status == "LAPSED":
        return None, note.removeprefix("lapsed: ") or "its entry window passed"
    return None, None


def _spread_of(row: dict) -> tuple[float | None, float | None, bool]:
    """T-3702: (this pass's live spread %, its limit %, True when the quote is THIN for the spread alone) of a Desk row's
    judged quote (liquidity.build_quote); (None, None, False) when it has none."""
    q = row.get("liquidity") if isinstance(row.get("liquidity"), dict) else {}
    lim = q.get("limits") if isinstance(q.get("limits"), dict) else {}
    try:
        spread = float(q["spread_pct"]) if q.get("spread_pct") is not None else None
        top = float(lim["max_spread_pct"]) if lim.get("max_spread_pct") is not None else None
    except (TypeError, ValueError):
        return None, None, False
    reasons = [str(r) for r in q.get("reasons") or []]
    only = (q.get("verdict") == "THIN" and spread is not None and top is not None and spread > top
            and bool(reasons) and all(r.startswith("spread ") for r in reasons))
    return spread, top, only


def lifecycle_in(conn: sqlite3.Connection, seen: list[tuple[dict, str | None]], now: datetime | None = None, bus=None,
                 cfg: dict | None = None) -> dict:
    """The Desk worker pass (LIVE): every stamped queue row with an idea (``seen``: desk_action.stamp's (row, why group)
    pairs) is one observation of the lifecycle rule; a confirmed idea sounds once (``_send``), and every later change is an update row. An idea with a
    live track and no row this pass ends as its inbox row says (``_absent``). Returns counts by transition."""
    from ideas.alerts import lifecycle
    from ideas.ideas.desk_action import TAKE, data_fault, sent_evidence
    from ideas.ideas.desk_row_kinds import _pay
    now = now or _now()
    cfg = cfg or lifecycle_config()
    session = now.astimezone(IST).date().isoformat()
    counts: dict[str, int] = {}
    if not has_lifecycle(conn):
        return counts
    rows: dict[str, tuple[dict, str | None]] = {}
    for row, group in seen:
        pay = _pay(row)
        if pay.get("idea_id") and not row.get("test") and not row.get("already_approved"):
            rows.setdefault(str(pay["idea_id"]), (row, group))
    known = tracks(conn, session)
    for idea_id, (row, group) in rows.items():
        track = known.get(idea_id) or _adopt(conn, row, session)
        lane = isinstance(_pay(row).get(LANE_KEY), dict)
        kind = (track or {}).get("alert_kind") or (str(_pay(row).get("event_type") or "NEW_IDEA") if lane else READY_TO_TAKE)
        if lane and track is None:   # a lane alert is sent at intake or held there; the Desk never starts a second one
            continue
        contract = _pay(row).get("contract") if isinstance(_pay(row).get("contract"), dict) else {}
        take = row.get("desk_action") == TAKE
        spread, spread_max, spread_only = _spread_of(row)
        why = str(row.get("why_take") if take else row.get("watch_reason") or "")
        if not take and group == "liquidity" and spread_only:   # T-3702: the spread alone failed (hysteresis)
            group, why = lifecycle.SPREAD, f"spread {spread:g}%"
        obs = lifecycle.Observation(idea_id, take, why, "take" if take else str(group or "watch"),
                                    label=str(contract.get("display_name") or contract.get("tradingsymbol") or row.get("symbol") or ""),
                                    data=not take and data_fault(row, group), spread=spread, spread_max=spread_max)
        before = dict(track) if track is not None else None
        track, moves = lifecycle.step(track, obs, now, cfg, session, kind)
        for move in moves:
            if move["send"] and (keep := contract_alert(conn, session, row, before)) is not None:
                # T-4054: the contract already has its running alert: this READY is an update on it, no new alert, no sound
                track.update(alert_id=keep["alert_id"], alert_kind=keep["kind"])
                if not keep["own"]:
                    track["words"] = f"{AGREES} on this contract, verified at {lifecycle.hhmm(now)}"
                _write_update(conn, track, {**move, "send": False, "words": track["words"]}, LIFECYCLE)
                counts[move["state"]] = counts.get(move["state"], 0) + 1
                counts["JOINED_CONTRACT"] = counts.get("JOINED_CONTRACT", 0) + 1
                continue
            if move["send"]:
                aid = _send(conn, row, track, now, bus)
                if aid is None:   # not sent (the fact could not be built): stay as before, try on the next pass
                    _log.warning("alert_send_failed idea_id=%s kind=%s held_ref=%s", idea_id, kind,
                                 (track or {}).get("held_ref"))   # review A F-19: named, and counted by the monitor
                    track = before
                    counts["SEND_FAILED"] = counts.get("SEND_FAILED", 0) + 1
                    break
                track["alert_id"] = aid
                track["alert_kind"] = (get(conn, aid) or {}).get("kind") or track.get("alert_kind")
                _write_update(conn, track, move, LIFECYCLE)
                _write_sent_message(conn, track, sent_evidence(row, track, now, cfg), now)   # T-3554: as sent
                counts[move["state"]] = counts.get(move["state"], 0) + 1
                continue
            _write_update(conn, track, move, LIFECYCLE)
            counts[move["state"]] = counts.get(move["state"], 0) + 1
        if track is not None and track != before:
            _save_track(conn, track, now)
    for idea_id, track in known.items():
        if idea_id in rows or track["state"] in lifecycle.TERMINAL:
            continue
        ended, expired = _absent(conn, track)
        if not ended and not expired:
            continue
        track, moves = lifecycle.step(track, lifecycle.Observation(idea_id, False, ended=ended, expired=expired), now,
                                      cfg, session, track["alert_kind"])
        for move in moves:
            _write_update(conn, track, move, LIFECYCLE)
            counts[move["state"]] = counts.get(move["state"], 0) + 1
        _save_track(conn, track, now)
    if (noted := first_bar_notes(conn, session, now)):   # T-3594: a corrected first bar is a note, never a change
        counts[FIRST_BAR_CORRECTED] = noted
    return counts


def close_track(conn: sqlite3.Connection, idea_id: str, session: str, now: datetime, words: str,
                producer: str = LIFECYCLE) -> None:
    """The idea ended (a closing fact of _resolve_idea_entries): its track, sent or not, ends with one update. An idea
    with no track (it never passed the Desk's rule) still gets the update, so its intake alert says it ended."""
    from ideas.alerts import lifecycle
    if not has_lifecycle(conn):
        return
    track = tracks(conn, session, [idea_id]).get(idea_id)
    if track is not None and track["state"] in lifecycle.TERMINAL:
        return
    if track is None:
        track = lifecycle.new_track(lifecycle.Observation(idea_id, False), session, READY_TO_TAKE)
        move = {"state": lifecycle.CLOSED, "at": now.isoformat(), "reason": words, "group": "ended", "send": False,
                "words": lifecycle.words(lifecycle.CLOSED, track, now, words)}
        track.update(state=lifecycle.CLOSED, since=now.isoformat(), reason=words, group="ended", words=move["words"])
        moves = [move]
    else:
        track, moves = lifecycle.step(track, lifecycle.Observation(idea_id, False, ended=words), now,
                                      lifecycle_config(), session, track["alert_kind"])
    for move in moves:
        _write_update(conn, track, move, producer or LIFECYCLE)
    _save_track(conn, track, now)


def lifecycle_of(conn: sqlite3.Connection, pairs: Iterable[tuple[str, str]]) -> dict[tuple[str, str], dict]:
    """{(session, idea_id): {state, words, since, sent_at}} for the alert readers (read-only)."""
    out: dict[tuple[str, str], dict] = {}
    by_session: dict[str, set[str]] = {}
    for session, idea_id in pairs:
        if session and idea_id:
            by_session.setdefault(str(session), set()).add(str(idea_id))
    if not by_session or not has_lifecycle(conn):
        return out
    for session, ids in by_session.items():
        for idea_id, t in tracks(conn, session, ids).items():
            out[(session, idea_id)] = {"state": t["state"], "words": t["words"], "since": t["since"],
                                       "sent_at": t["sent_at"], "alert_id": t["alert_id"],
                                       "episode": int(t.get("episode") or 1), "first_sent_at": t.get("first_sent_at")}
    return out


def derived_view(conn: sqlite3.Connection, active: list[dict] | None, now: datetime | None = None) -> list[dict]:
    """GET path: the Desk-check alerts that hold now, with the ids, acknowledgement and cooldown the service gives
    them (nothing written)."""
    from ideas.alerts.facts import derived
    now = now or _now()
    cfg = load_config()
    out = []
    for fact in derived(active, now, cfg, _open_desk_checks(conn, now)):
        shown = preview(conn, fact, now, cfg)
        if shown is not None:
            shown["detail"] = {**(shown.get("detail") or {}), **fact.detail}
            out.append(shown)
    return out


__all__ = ["report_in", "not_alert_in", "expire_due", "record_ack", "dismiss", "resolve_position_closed", "ack_state", "ack_rows_for", "read", "by_refs",
           "preview", "report_derived_in", "report_monitoring_in", "report_plan_exit_overdue_in", "lifecycle_in", "close_track", "tracks", "updates", "sent_messages", "ready_alerts", "restage", "derived_view", "resolve_keys", "is_critical_alert", "view", "get",
           "DUPLICATE", "FIRE", "REFIRE", "ESCALATE", "REFRESH", "SUPPRESS", "RESOLVE", "NOOP"]
