"""Persistence for idea scans, ideas and immutable idea events (live or replay database)."""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from typing import Iterator

from shared.contracts.event_kinds import STOP_HIT_KINDS, closes_idea
from ideas import rule_version
from ideas.ideas.level_check import ENTRY_TYPES, levels_issue
from ideas.ideas.lifecycle import HOLD_UNTIL, STAGED_FAMILIES, Idea, IdeaEvent, event_id_for, instant_key, stable_id
from ideas.ideas.entries import late_words
from ideas.ideas.messages import (DERIVATION_KEY, IDEA_LINES_KEY, LATE_DETAIL_KEY, LEVELS_CORRECTED_EVENT, MISSED_DETAIL_KEY,
                                  NOT_OFFERED_EVENT, exit_plan_line, render)
from shared.contracts.money import rupee_price
from ideas.ideas import first_sight, my_strategies, paper_trials
from shared.contracts.kite_names import index_root
from ideas.ideas.series import IST, Bar
from ideas.inbox import ALERT_ONLY, HELD_BACKTEST, Inbox
from ideas.tomorrow_watchlist_read import ON_LIST_KEY, annotate_on_list
from ideas.sqlite_rows import SchemaCache, rows_at_once
from ideas import clock as clk

DAILY_BAR_COLUMNS = ("session", "open", "high", "low", "close", "volume")

# T-229 (RC5): an IDEA_EXPIRED followed by a later ACTIVATED / NEW_IDEA of the same idea was stamped at a cut-off that
# had not arrived. Such events stay in the database (append-only evidence) with this void_reason; read models skip them.
PREMATURE_EXPIRY = "premature expiry (RC5)"
LINK_STATES = ("WAITING_ENTRY", "ENTERED", "SKIPPED", "LAPSED", "CLOSED")
# T-1338: AUTO_ALERT = linked automatically, never approved: the user's buy on the exact contract of an idea MIA alerted
# today, after the alert (monitor.alert_matches). Such a link has no approval time (approved_at NULL).
AUTO_ALERT = "AUTO_ALERT"
_LINKS_TABLE = """
CREATE TABLE IF NOT EXISTS idea_position_links (
  link_id TEXT PRIMARY KEY, idea_id TEXT NOT NULL, inbox_event_id TEXT NOT NULL UNIQUE, category TEXT NOT NULL,
  segment TEXT NOT NULL, tradingsymbol TEXT, exchange TEXT, instrument_token INTEGER, underlying TEXT,
  session TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('WAITING_ENTRY','ENTERED','SKIPPED','LAPSED','CLOSED')),
  state_reason TEXT,
  link_basis TEXT CHECK (link_basis IN ('AUTO_SYMBOL','MANUAL','AUTO_ALERT') OR link_basis IS NULL),
  position_id TEXT UNIQUE,
  approved_at TEXT, lapse_at TEXT, entered_at TEXT, closed_at TEXT, updated_at TEXT NOT NULL,
  history_json TEXT NOT NULL DEFAULT '[]',
  close_kind TEXT
)"""
_LINKS_INDEXES = ("CREATE INDEX IF NOT EXISTS links_state ON idea_position_links(state, session)",
                  "CREATE INDEX IF NOT EXISTS links_idea ON idea_position_links(idea_id)")
_LINKS_SCHEMA = _LINKS_TABLE + ";\n" + ";\n".join(_LINKS_INDEXES) + ";\n"
# T-252 / WS-C evidence and lifecycle schema (idempotent; nothing here deletes or rewrites idea history).
_EVIDENCE_SCHEMA = """
CREATE TABLE IF NOT EXISTS idea_outcomes (
  idea_id TEXT PRIMARY KEY, mode TEXT, session TEXT, family TEXT, symbol TEXT, tradingsymbol TEXT,
  entry_bar_time TEXT, entry_detected_at TEXT, entry_latency_s REAL, entry_price REAL, initial_stop REAL,
  target_1 REAL, risk_points REAL, risk_per_lot REAL, reward_risk_t1 REAL, underlying_price REAL, regime_json TEXT,
  gates_json TEXT, first_outcome TEXT, first_outcome_bar_time TEXT, minutes_to_outcome REAL, mfe_r REAL, mae_r REAL,
  bars_used INTEGER, closed INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS idea_annotations (
  annotation_id INTEGER PRIMARY KEY AUTOINCREMENT, idea_id TEXT NOT NULL, kind TEXT NOT NULL, note TEXT,
  created_at TEXT NOT NULL, UNIQUE (idea_id, kind));
-- T-2125: outcomes(session) scanned and sorted every outcome
CREATE INDEX IF NOT EXISTS idea_outcomes_session ON idea_outcomes(session, entry_bar_time);
"""
# T-558 (review 9 Oct F5): how the idea actually ended, and the COUNTERFACTUAL "all out at T1" R (never a live result)
OUTCOME_EXIT_COLUMNS = (("exit_type", "TEXT"), ("exit_at", "TEXT"), ("exit_price", "REAL"), ("realised_r", "REAL"),
                        ("exit_reason", "TEXT"), ("counterfactual_t1_exit_r", "REAL"),
                        ("rule_version", "TEXT"))   # T-828: the family's rule version of the entry event
DOUBLE_LIFECYCLE = "DOUBLE_LIFECYCLE"
ENTRY_STAGE_TYPES = {"WATCHLIST", "IDEA", "NEW_IDEA", "ACTIVATED", "APPROACHING"}
IDEA_TERMINAL_STATUS = {"CLOSED", "EXPIRED"}   # one idea = one lifecycle (ADR-10 / FT-08): terminal ideas are frozen
# T-361 (H-002 / H-004): a pending idea cancelled before entry (underlying beyond its invalidation) and an idea withdrawn
# because later passes no longer derive its trigger from closed bars are terminal too.
CANCELLED, WITHDRAWN = "CANCELLED", "WITHDRAWN"
IDEA_TERMINAL_STATUS |= {CANCELLED, WITHDRAWN}
LATEST_SESSION = "latest"   # T-1723: /ideas?session=latest, the newest stored session up to today IST
# T-1760: the ONE list of statuses that end a carried idea, shared with the Desk (core/config/idea_carry.json); it must
# hold every stored terminal status (a list narrower than the Desk's sent rows the Desk then hid)
CARRY_ENDED = frozenset(json.loads((Path(__file__).resolve().parents[2] / "config" / "idea_carry.json")
                                   .read_text(encoding="utf-8"))["ended"])
if not IDEA_TERMINAL_STATUS <= CARRY_ENDED:   # a config edit that drops one refuses the start (never a silent narrower list)
    raise RuntimeError(f"core/config/idea_carry.json misses {sorted(IDEA_TERMINAL_STATUS - CARRY_ENDED)}")
WITHDRAWAL_EVENT = "IDEA_WITHDRAWN"
CONFLICT_REASON = "a later pass on closed bars derives a different entry for this setup (history conflict)"
ABSENT_REASON = "the trigger is no longer found on closed bars (the bar it came from did not close that way)"
CANCELLED_REASON = "the underlying closed beyond the idea's stop before the entry traded"
# T-1491 (owner 6 Nov 2026): an idea of an earlier session whose re-derivation disagreed keeps to its own stored levels
# (ideas/own_levels.py). This table names them with the rule version each opened under: the slow pass reads the open ones
# from here (bounded), and a re-derivation of a named idea never reaches its history again. Nothing else is rewritten.
_OWN_LEVELS_SCHEMA = """
CREATE TABLE IF NOT EXISTS idea_own_levels (
  idea_id TEXT PRIMARY KEY, mode TEXT NOT NULL, opened_rule_version TEXT NOT NULL, part TEXT NOT NULL,
  stored TEXT, derived TEXT, marked_at TEXT NOT NULL);
"""
OWN_LEVELS_KEY = "own_levels"   # event detail: this event was decided on the idea's stored levels
OWN_LEVELS_REASON = "decided on this idea's own stored levels; a later pass under newer rules derives it differently"
OWN_LEVELS_OPEN_MAX = 200   # T-1491: a bound on one pass's read; the live count is 16
# T-1491: a pre-entry notice stage of a staged idea; a re-derivation may drop or gain it (history_check ignores it)
NOTICE_STAGES = frozenset({"APPROACHING", first_sight.SETUP_SEEN})
# T-365 (P-001 / K-003 / K-004): provenance stamp columns on idea_events (additive) and the quarantine of events a live
# pass re-simulated for an earlier session. Quarantined ideas live in idea_quarantine (never deleted; the ideas row
# is left untouched); reads skip them unless include_quarantined.
PROVENANCE_COLUMNS = ("code_commit", "config_id", "data_source", "provenance")
QUARANTINE_MIGRATION = "t365_quarantine_replayed_into_live"
_QUARANTINE_SCHEMA = """
CREATE TABLE IF NOT EXISTS idea_quarantine (
  idea_id TEXT PRIMARY KEY, provenance TEXT NOT NULL, reason TEXT NOT NULL, marked_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS provenance_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL, rows INTEGER NOT NULL);
"""
# 8 Oct 2026 (F&O notifications "missing"): one row per new ENTRY event a pass stored, saying whether it reached the
# inbox and, if not, which notification rule kept it out (policy.py). Visibility for the desk, and (T-1315) the record of
# which idea alerted a contract first (IdeaStore._contract_owner). Rows exist from the first pass after this table was added.
_NOTIFY_LOG_SCHEMA = """
CREATE TABLE IF NOT EXISTS idea_notify_log (
  event_id TEXT PRIMARY KEY, idea_id TEXT NOT NULL, mode TEXT NOT NULL, session TEXT NOT NULL, type TEXT NOT NULL,
  segment TEXT NOT NULL, family TEXT, at TEXT NOT NULL, shown INTEGER NOT NULL, reason TEXT, cap INTEGER);
CREATE INDEX IF NOT EXISTS idea_notify_log_session ON idea_notify_log(mode, session);
CREATE TABLE IF NOT EXISTS contract_checks (
  tradingsymbol TEXT NOT NULL, instrument_token INTEGER NOT NULL, session TEXT NOT NULL, reason TEXT NOT NULL,
  checked_at TEXT NOT NULL, PRIMARY KEY (tradingsymbol, instrument_token, session));
"""
# T-1352 (live 22 Oct: the staged lane posted RADICO 4200 PE four times). T-3110 (owner 6 Nov 2026): the same trade from the
# same idea type stays one alert: a later idea of one family on the exact contract its family's live idea already alerted
# is never created; it is recorded here against that idea, once per derived idea id, and stays attached for the session.
# Another family, or another strike, is another idea: it gets its own row and says who agrees (``_live_entries``).
ATTACHED_REASON = "attached_to_live_idea"
_ATTACH_SCHEMA = """
CREATE TABLE IF NOT EXISTS idea_contract_attachments (
  idea_id TEXT NOT NULL, mode TEXT NOT NULL, session TEXT NOT NULL, owner_idea_id TEXT NOT NULL, family TEXT,
  symbol TEXT, label TEXT, first_type TEXT, first_at TEXT, last_type TEXT, last_at TEXT, events INTEGER NOT NULL,
  recorded_at TEXT NOT NULL, PRIMARY KEY (idea_id, mode));
CREATE INDEX IF NOT EXISTS idea_contract_attachments_owner ON idea_contract_attachments(owner_idea_id);
CREATE INDEX IF NOT EXISTS idea_contract_attachments_session ON idea_contract_attachments(mode, session);
"""
# T-1353 (live 22 Oct DRREDDY 1250 CE vs 1220 PE, INFY, LTM, MANKIND, COFORGE): the direction arbiter's record. One row per
# (newer idea, older opposite-direction idea live when the newer posted), with the rule in force and what it did
# (ideas/ideas/direction_arbiter.py). The label is always on; the rule (config direction_arbiter.rule) ships off.
_DIRECTION_SCHEMA = """
CREATE TABLE IF NOT EXISTS idea_direction_conflicts (
  idea_id TEXT NOT NULL, other_idea_id TEXT NOT NULL, mode TEXT NOT NULL, session TEXT NOT NULL, symbol TEXT,
  idea_side TEXT, idea_label TEXT, idea_at TEXT, other_side TEXT, other_label TEXT, other_since TEXT,
  other_status TEXT, rule TEXT NOT NULL, action TEXT NOT NULL, recorded_at TEXT NOT NULL,
  PRIMARY KEY (idea_id, other_idea_id, mode));
CREATE INDEX IF NOT EXISTS idea_direction_conflicts_other ON idea_direction_conflicts(other_idea_id, mode);
CREATE INDEX IF NOT EXISTS idea_direction_conflicts_session ON idea_direction_conflicts(mode, session, symbol);
"""
# T-1351 (live 22 Oct HDFCBANK 690 PE: stopped 10:37, a new idea 12:53 activated 13:26 with nothing saying so): a new
# entry on a contract (same underlying, side and CE / PE; same stock and side) whose earlier idea of the same session
# was stopped carries the fact, stamped once at detection in its entry evidence. A label only: nothing is suppressed
# (changes to alert rules are approve-first; a block is the owner's decision).
REENTRY_KEY = "reentry_after_stop"
# T-498 (audit K7): idea history is append-only in the database itself, not only by convention (as decision_evidence).
# A stored event's facts never change and a LIVE event is never deleted (replay rows stay clearable, clear_replay);
# INSERT OR REPLACE of a stored event is refused too (REPLACE deletes without firing delete triggers). The two
# annotation columns may be set once, from NULL (T-229 void_reason, T-365 provenance), and never rewritten.
IMMUTABLE_EVENT_COLUMNS = ("event_id", "idea_id", "mode", "type", "at", "price", "detail_json", "message", "bar_time",
                           "detected_at", "code_commit", "config_id", "data_source")
APPEND_ONLY_MESSAGE = "idea history is append-only (T-498)"
_APPEND_ONLY_SCHEMA = f"""
CREATE TRIGGER IF NOT EXISTS idea_events_no_update BEFORE UPDATE OF {", ".join(IMMUTABLE_EVENT_COLUMNS)} ON idea_events
  BEGIN SELECT RAISE(ABORT, '{APPEND_ONLY_MESSAGE}'); END;
CREATE TRIGGER IF NOT EXISTS idea_events_annotate_once BEFORE UPDATE OF void_reason, provenance ON idea_events
  WHEN (OLD.void_reason IS NOT NULL AND NEW.void_reason IS NOT OLD.void_reason)
    OR (OLD.provenance IS NOT NULL AND NEW.provenance IS NOT OLD.provenance)
  BEGIN SELECT RAISE(ABORT, '{APPEND_ONLY_MESSAGE}'); END;
CREATE TRIGGER IF NOT EXISTS idea_events_no_delete BEFORE DELETE ON idea_events WHEN OLD.mode = 'LIVE'
  BEGIN SELECT RAISE(ABORT, '{APPEND_ONLY_MESSAGE}'); END;
CREATE TRIGGER IF NOT EXISTS idea_events_no_replace BEFORE INSERT ON idea_events
  WHEN EXISTS (SELECT 1 FROM idea_events WHERE event_id = NEW.event_id)
  BEGIN SELECT RAISE(ABORT, '{APPEND_ONLY_MESSAGE}'); END;
"""
# T-828: the per-family rule version of each event (ideas/rule_version.py). Its own trigger (no rewrite of the
# T-498 one on existing databases): set at INSERT, never changed; rows stored before T-828 stay NULL (read "pre-T-828").
_RULE_VERSION_SCHEMA = f"""
CREATE TRIGGER IF NOT EXISTS idea_events_rule_version_fixed BEFORE UPDATE OF rule_version ON idea_events
  WHEN NEW.rule_version IS NOT OLD.rule_version
  BEGIN SELECT RAISE(ABORT, '{APPEND_ONLY_MESSAGE}'); END;
"""
# T-1729 (from T-1725: the early-end rules went live ~13:30 on 23 Oct and the first working pass at 14:07 stored the
# lapses of the 10:08 / 10:17 notices with bar times hours earlier): when a family's (rule_version, code_commit) first
# saved in this store, and on each new event of an already-stored idea that this version derived for a bar BEFORE it
# went live, while none of the idea's stored events came from it, the `rederived` record ({rule_version, code_commit,
# version_live_since, stored_by}). Set at INSERT, never changed; reviews and studies read it as an after-the-fact
# re-derivation, not a decision taken at that bar's time.
REDERIVED_COLUMN = "rederived"
_DERIVATION_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS idea_derivation_versions (
  family TEXT NOT NULL, rule_version TEXT NOT NULL, code_commit TEXT NOT NULL, first_saved_at TEXT NOT NULL,
  PRIMARY KEY (family, rule_version, code_commit));
CREATE TRIGGER IF NOT EXISTS idea_events_rederived_fixed BEFORE UPDATE OF {REDERIVED_COLUMN} ON idea_events
  WHEN NEW.{REDERIVED_COLUMN} IS NOT OLD.{REDERIVED_COLUMN}
  BEGIN SELECT RAISE(ABORT, '{APPEND_ONLY_MESSAGE}'); END;
"""


def rederived_mark(event_at: datetime, version: tuple[str, str], live_since: str | None,
                   stored_by: set[tuple[str, str]], bar_minutes: int = 1) -> dict | None:
    """T-1729: the `rederived` record of a new event of a stored idea, or None. ``version`` is the (rule_version,
    code_commit) deriving it, ``live_since`` that version's first save here, ``stored_by`` the versions of the idea's
    stored events, ``bar_minutes`` the length of the event's bar (``event_at`` is the bar's OPEN). Marked only when the
    version is new to this idea and the event's bar CLOSED before the version went live. Batch 2 review (24 Oct): the
    open time was compared, so a bar that closed after an in-session restart, decided live by the new version, was
    marked re-derived."""
    if not stored_by or version in stored_by or not live_since:
        return None
    if event_at + timedelta(minutes=bar_minutes) >= datetime.fromisoformat(live_since):
        return None
    return {"rule_version": version[0], "code_commit": version[1], "version_live_since": live_since,
            "stored_by": [{"rule_version": r, "code_commit": c} for r, c in sorted(stored_by)]}


# Event-detail keys dropped from non-first events in the compact list view (the full record stays one call away).
_COMPACT_DROP = {"backtest_gate", "backtest_hold", "evidence", "reasons", first_sight.POSTING_KEY}
_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
# T-2940 / T-2925 (5 Nov: the Desk list p95 745 ms, its build's `rows` step 300 ms alone off-market and 600 ms with
# events=full; the monitor reads today's ideas the same way): every compact read decoded every event of every idea
# (~5 MB of detail JSON for the Desk's 400 ideas) to drop most of it again, although an idea's events are append-only.
# Compact reads keep each idea's compact events with the stamp of its stored events (count, newest rowid, the void
# and provenance stamps that an UPDATE may set); an idea whose stamp moved is decoded again. Bounded (technical).
EVENTS_MEMO_MAX = 4000


def _compact(events: list[dict]) -> list[dict]:
    """The compact list view of one idea's events: no message except on the last event, no heavy detail keys after
    the first (new dicts; ``events`` is not changed)."""
    last, out = len(events) - 1, []
    for index, event in enumerate(events):
        item = {k: v for k, v in event.items() if k != "message" or index == last}
        if index:
            item["detail"] = {k: v for k, v in event["detail"].items() if k not in _COMPACT_DROP}
        out.append(item)
    return out


def _reentry_fact(events: list[dict]) -> dict | None:
    """T-1351: the re-entry fact stamped on the idea's first entry event (read from the full events)."""
    return next(((e["detail"].get("evidence") or {}).get(REENTRY_KEY) for e in events
                 if isinstance((e["detail"].get("evidence") or {}).get(REENTRY_KEY), dict)), None)


def second_lifecycle_start(events: list[tuple[str, str, bool]]) -> int | None:
    """Index of the first event that starts a second lifecycle in one idea's (type, event_id, final) sequence, else
    None. An entry stage (watchlist / idea / activation) after the position was entered or the idea ended is one."""
    entered = ended = False
    for index, (kind, _, final) in enumerate(events):
        if (entered or ended) and kind in ENTRY_STAGE_TYPES:
            return index
        if kind in ("ACTIVATED", "NEW_IDEA"):
            entered = True
        if closes_idea(kind, final) or kind in ("IDEA_EXPIRED", "IDEA_CANCELLED", WITHDRAWAL_EVENT):
            ended = True
    return None


def successor_id(idea_id: str) -> str:
    """T-361 (H-002): the id a re-derived idea takes once the stored idea with this id was withdrawn, so a withdrawn
    (phantom) idea can never block the genuine later setup that the stable id scheme maps to the same id."""
    return stable_id(idea_id, "after-withdrawal")


def rekey_idea(idea: Idea, new_id: str) -> Idea:
    """The same idea under ``new_id``: event ids are re-derived exactly as ``Idea.emit`` derives them
    (``lifecycle.event_id_for``), and the budget / silencing marks follow their events."""
    events: list[IdeaEvent] = []
    for index, event in enumerate(idea.events):
        events.append(IdeaEvent(event_id_for(new_id, idea.family, event.type, event.at, index, events), new_id,
                                event.type, event.at, event.price, event.detail))
    return _with_events(idea, new_id, events)


def adopt_stored_ids(idea: Idea, stored: list[tuple[str, str, str]]) -> Idea:
    """T-1491: ``idea`` with each event that is already stored (same stage name, same bar time, same occurrence of
    that pair) carrying the stored event id. ``stored``: the idea's stored (event_id, type, at) in rowid order.
    Migration: rows stored before T-1491 have positional ids, which stay as they are; an event of a staged idea
    that is not stored yet keeps its new key (idea id + stage name + bar time). Ids stored with the new key map onto
    themselves. Returns ``idea`` itself when nothing changes."""
    if not stored or idea.family not in STAGED_FAMILIES:
        return idea
    seen: dict[tuple[str, str], int] = {}
    by_key: dict[tuple[str, str, int], str] = {}
    for event_id, type_, at in stored:
        try:
            pair = (type_, instant_key(datetime.fromisoformat(str(at))))
        except (TypeError, ValueError):
            continue
        by_key[(*pair, seen.get(pair, 0))] = event_id
        seen[pair] = seen.get(pair, 0) + 1
    seen.clear()
    events, changed = [], False
    for event in idea.events:
        pair = (event.type, instant_key(event.at))
        stored_id = by_key.get((*pair, seen.get(pair, 0)))
        seen[pair] = seen.get(pair, 0) + 1
        if stored_id is not None and stored_id != event.event_id:
            event, changed = replace(event, event_id=stored_id), True
        events.append(event)
    return _with_events(idea, idea.idea_id, events) if changed else idea


def _with_events(idea: Idea, new_id: str, events: list[IdeaEvent]) -> Idea:
    """``idea`` under ``new_id`` with ``events`` (same order as ``idea.events``); the per-event marks follow."""
    mapping = {old.event_id: new.event_id for old, new in zip(idea.events, events)}
    fresh_idea = replace(idea, idea_id=new_id, events=events,
                         silent_events={mapping.get(e, e) for e in idea.silent_events},
                         annotations={mapping.get(k, k): v for k, v in idea.annotations.items()},
                         silent_reasons={mapping.get(k, k): v for k, v in idea.silent_reasons.items()})
    return fresh_idea


def card_levels(price, stop, targets) -> tuple:
    """T-2399: the levels an entry card states (entry price, stop, targets), in one comparable form (4 decimals)."""
    def num(value):
        return None if value is None else round(float(value), 4)
    return num(price), num(stop), tuple(num(t) for t in targets) if isinstance(targets, (list, tuple)) else None


def pass_levels(idea: Idea) -> dict[str, tuple]:
    """T-2399: {event_id: card_levels} of a derivation's entry events (IDEA / ACTIVATED / NEW_IDEA)."""
    return {e.event_id: card_levels(e.price, (e.detail or {}).get("stop"), (e.detail or {}).get("targets"))
            for e in idea.events if e.type in ENTRY_TYPES}


def _json(value) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False, default=str)


def ended_in_session(idea: dict, day: str) -> bool:
    """T-1752: True when an idea of an earlier session has an event on ``day`` or later (IST): it ended or changed in
    that session, so the session's carry list keeps it like the undated list did."""
    return any((_ist_day(e.get("at")) or "") >= day for e in idea.get("events") or [] if isinstance(e, dict))


def _ist_day(value) -> str | None:
    """IST calendar day (YYYY-MM-DD) of an ISO timestamp; a naive timestamp is taken as UTC; None when unparsable."""
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(IST).date().isoformat()


def with_display_name(idea: dict) -> dict:
    """T-936 (FT-47): a stored option idea written before ``contract_payload`` carried ``display_name`` (old replay
    rows: raw tradingsymbol plus an older-style label) reads with the name a new row gets: the same ``Contract.label``
    (Kite naming) built from the stored contract fields. Read-time only; the stored row is never rewritten."""
    contract = idea.get("contract")
    if not isinstance(contract, dict) or contract.get("display_name") or not contract.get("tradingsymbol"):
        return idea
    try:
        from ideas.ideas.options import Contract
        name = Contract(str(contract["tradingsymbol"]), int(contract.get("instrument_token") or 0),
                        str(contract["underlying"]), date.fromisoformat(str(contract["expiry"])[:10]),
                        float(contract["strike"]), str(contract["option_type"]),
                        int(contract.get("lot_size") or 0)).label
    except (KeyError, TypeError, ValueError):
        return idea   # not enough stored fields to name it: the Desk keeps its label / tradingsymbol fallback
    idea["contract"] = {**contract, "display_name": name}
    return idea


def idea_payload(idea: Idea) -> dict:
    data = asdict(idea)
    data.pop("events")
    data["silent_events"] = sorted(idea.silent_events)
    return data


MONITORING_WORDS = {None: "new", "WAITING_ENTRY": "approved", "ENTERED": "monitoring", "CLOSED": "closed",
                    "LAPSED": "expired", "SKIPPED": "skipped"}


def log_monitoring(idea_id, symbol, from_state, to_state, reason) -> None:
    """Spec 16: one INFO line per Desk monitoring state change of an approved idea (approved -> monitoring -> closed /
    expired); the stop / target outcome is the alert service's alert_fired line."""
    _log.info('desk_monitoring idea_id=%s symbol=%s from_state=%s to_state=%s reason="%s"', idea_id, symbol or "-",
              MONITORING_WORDS.get(from_state, from_state), MONITORING_WORDS.get(to_state, to_state),
              str(reason or "").replace('"', "'")[:80])


def _link_contract(item: dict, idea: dict | None) -> dict:
    """The one contract a link records for an inbox item: the F&O contract of an option idea (exchange NFO, segment FNO
    unless stated), or for a STOCK_IDEA (T-1037, approve-to-track AT-3) the cash symbol on NSE (segment STOCK, as
    inbox.segment_of)."""
    payload = item.get("payload") or {}
    contract = dict((idea or {}).get("contract") or payload.get("contract") or {})
    if item.get("category") == "STOCK_IDEA" and not contract.get("tradingsymbol"):
        symbol = (idea or {}).get("symbol") or payload.get("symbol")
        contract = {"tradingsymbol": symbol, "exchange": "NSE", "underlying": symbol, "segment": "STOCK"}
    contract["exchange"] = contract.get("exchange") or "NFO"
    contract["segment"] = item.get("segment") or contract.get("segment") or "FNO"
    contract["underlying"] = contract.get("underlying") or payload.get("symbol")
    return contract


def _no_quote(_tradingsymbol: str | None) -> None:
    return None


class IdeaStore:
    # T-586: the Orchestrator's SSE bus (ideas.events.attach); None = silent (replay stores, tests).
    change_bus = None

    def __init__(self, database_path: Path, mode: str) -> None:
        self.database_path, self.mode = Path(database_path), mode
        self._schema = SchemaCache()   # T-2300: tables / columns, re-read when the schema version moves
        # T-2940: idea_id -> (stamp of its stored events, compact events, re-entry fact); EVENTS_MEMO_MAX ideas
        self._events_memo: dict[str, tuple] = {}
        self._events_memo_lock = threading.Lock()
        self.inbox = Inbox(self.database_path, test=mode == "REPLAY")
        # T-229: () -> (catalogue rows | None, loaded_at | None) from the cached Kite instrument list (never a fetch).
        self.catalogue_source = None
        # T-3200: the alert filter's reads, set by the live service: tradingsymbol -> held quote body; (symbol, direction, at) -> the market facts. Unset: unknown, and an unknown fails its switch.
        self.alert_filter_quote = _no_quote
        self.alert_filter_market = None
        # T-365: where this store's bars come from (stamped on every new event); the live worker reads Kite historical
        self.data_source = "ZERODHA_HISTORICAL" if mode == "LIVE" else "REPLAY"
        self.last_save: dict = {"latencies": [], "terminal": 0, "conflicts": [], "behind": 0, "new_events": 0}

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        # T-2930: this thread's pooled connection (WAL set once when it opens), change hints published after the commit
        from ideas import events as change_events
        with change_events.announced_connection(self.database_path) as connection:
            yield connection

    def _note(self, conn: sqlite3.Connection, type_: str, ids, **extra) -> None:
        """T-586: queue a change hint; published after this connection commits (never on rollback)."""
        if self.change_bus is not None:
            from ideas import events as change_events
            change_events.note(conn, self.change_bus, type_, ids, **extra)

    def initialize(self) -> None:
        self.inbox.initialize()
        # T-494: make journal and alert evidence tables at startup, before any read route can touch them.
        from ideas.ideas.persistence_migrations import ensure_persistence_schema
        ensure_persistence_schema(self.database_path)
        with self.connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS idea_daily_bars (symbol TEXT NOT NULL, session TEXT NOT NULL,
                    open REAL, high REAL, low REAL, close REAL, volume REAL, PRIMARY KEY (symbol, session));
                CREATE TABLE IF NOT EXISTS idea_scans (scan_id TEXT PRIMARY KEY, created_at TEXT NOT NULL,
                    as_of TEXT NOT NULL, mode TEXT NOT NULL, config_version TEXT, payload_json TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS ideas (idea_id TEXT PRIMARY KEY, mode TEXT NOT NULL, kind TEXT, symbol TEXT,
                    side TEXT, family TEXT, horizon TEXT, status TEXT, opened_session TEXT, entry_at TEXT,
                    updated_at TEXT, payload_json TEXT NOT NULL);
                -- T-2125: the per-session reads (save-time sibling check, direction arbiter, /ideas?session, why
                -- quiet) scanned every idea; the newest-first /ideas page sorted every idea
                CREATE INDEX IF NOT EXISTS ideas_session_symbol ON ideas(opened_session, symbol);
                CREATE INDEX IF NOT EXISTS ideas_entry ON ideas(entry_at);
                CREATE TABLE IF NOT EXISTS idea_events (event_id TEXT PRIMARY KEY, idea_id TEXT NOT NULL,
                    mode TEXT NOT NULL, type TEXT NOT NULL, at TEXT NOT NULL, price REAL, detail_json TEXT NOT NULL,
                    message TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS idea_events_at ON idea_events(at);
                -- every per-idea read (WHERE idea_id [IN] ...) walked the whole append-only event log
                CREATE INDEX IF NOT EXISTS idea_events_idea ON idea_events(idea_id, at);
            """)
            conn.executescript(_LINKS_SCHEMA)
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(idea_events)")}
            if "void_reason" not in columns:
                conn.execute("ALTER TABLE idea_events ADD COLUMN void_reason TEXT")
            for name in ("bar_time", "detected_at"):   # T-252: when the market did it / when MIA saw it
                if name not in columns:
                    conn.execute(f"ALTER TABLE idea_events ADD COLUMN {name} TEXT")
            for name in PROVENANCE_COLUMNS:   # T-365: which code / config / data produced it; quarantine flag
                if name not in columns:
                    conn.execute(f"ALTER TABLE idea_events ADD COLUMN {name} TEXT")
            if "rule_version" not in columns:   # T-828
                conn.execute("ALTER TABLE idea_events ADD COLUMN rule_version TEXT")
            if REDERIVED_COLUMN not in columns:   # T-1729
                conn.execute(f"ALTER TABLE idea_events ADD COLUMN {REDERIVED_COLUMN} TEXT")
            conn.executescript(_APPEND_ONLY_SCHEMA)   # T-498: after the additive columns above exist
            conn.executescript(_RULE_VERSION_SCHEMA)
            conn.executescript(_DERIVATION_SCHEMA)
            conn.executescript(_OWN_LEVELS_SCHEMA)
            conn.executescript(_EVIDENCE_SCHEMA)
            have = {row["name"] for row in conn.execute("PRAGMA table_info(idea_outcomes)")}
            for name, kind in OUTCOME_EXIT_COLUMNS:   # T-558: actual exit + labelled T1-exit counterfactual
                if name not in have:
                    conn.execute(f"ALTER TABLE idea_outcomes ADD COLUMN {name} {kind}")
            conn.executescript(_QUARANTINE_SCHEMA)
            conn.executescript(_NOTIFY_LOG_SCHEMA)
            conn.executescript(_ATTACH_SCHEMA)
            conn.executescript(_DIRECTION_SCHEMA)   # T-1353
            self._void_premature_expiries(conn)
            self._annotate_double_lifecycles(conn)
            if self.mode == "LIVE":
                self._quarantine_replayed(conn)
        if self.mode == "LIVE":   # 8 Oct 2026: keep the last VALID contract check (contract_validity.set_memory)
            from ideas import contract_validity
            contract_validity.set_memory(self)
        if self.mode == "LIVE":   # T-229 migration 2 (D4): the pre-today pending backlog lapses by the sweep's rule
            from ideas.ideas.monitor import MonitoringConfigError, migrate_backlog
            try:
                migrate_backlog(self)
            except MonitoringConfigError as exc:   # fail closed: nothing lapses on rules that cannot be read
                _log.warning("t229_backlog_lapse_skipped reason=%s", exc)

    def _void_premature_expiries(self, conn: sqlite3.Connection) -> int:
        """T-229 migration 3 (idempotent): void every IDEA_EXPIRED that has an ACTIVATED / NEW_IDEA of the same idea
        recorded after it, and lapse its still-pending inbox row with the same reason. Nothing is deleted."""
        rows = conn.execute("""SELECT e.event_id FROM idea_events e WHERE e.type='IDEA_EXPIRED' AND e.void_reason IS NULL
                               AND EXISTS (SELECT 1 FROM idea_events l WHERE l.idea_id=e.idea_id
                                           AND l.type IN ('ACTIVATED','NEW_IDEA') AND l.rowid > e.rowid)""").fetchall()
        for row in rows:
            conn.execute("UPDATE idea_events SET void_reason=? WHERE event_id=?", (PREMATURE_EXPIRY, row["event_id"]))
            self.inbox.lapse(row["event_id"], PREMATURE_EXPIRY, by="T-229 migration", conn=conn)
        if rows:
            Inbox.mark_migration(conn, "t229_void_premature_expiry", len(rows))
            _log.warning("t229_void_premature_expiry voided=%d", len(rows))
        return len(rows)

    def _annotate_double_lifecycles(self, conn: sqlite3.Connection) -> int:
        """T-252 migration (idempotent, append-only, as T-229 did for premature expiries): flag every idea whose stored
        events carry a second lifecycle (FT-08). Nothing is deleted or changed; consumers that count outcomes by idea
        id read the annotation and use only the events before the one it names."""
        rows = conn.execute("""SELECT idea_id, event_id, type, detail_json FROM idea_events
                               WHERE void_reason IS NULL ORDER BY idea_id, at, rowid""").fetchall()
        flagged = 0
        sequence: list[tuple[str, str, bool]] = []
        current = None

        def finish() -> None:
            nonlocal flagged
            start = second_lifecycle_start(sequence) if current is not None else None
            if start is None:
                return
            kind, event_id, _ = sequence[start]
            note = f"second lifecycle starts at {kind} {event_id}; count outcomes from the events before it"
            cursor = conn.execute("INSERT OR IGNORE INTO idea_annotations (idea_id, kind, note, created_at)"
                                  " VALUES (?,?,?,?)", (current, DOUBLE_LIFECYCLE, note,
                                                        clk.now().isoformat()))
            flagged += cursor.rowcount

        for row in rows:
            if row["idea_id"] != current:
                finish()
                current, sequence = row["idea_id"], []
            final = False
            if row["type"].startswith("TARGET_"):
                try:
                    final = bool(json.loads(row["detail_json"]).get("final"))
                except ValueError:
                    final = False
            sequence.append((row["type"], row["event_id"], final))
        finish()
        if flagged:
            Inbox.mark_migration(conn, "t252_double_lifecycle", flagged)
            _log.warning("t252_double_lifecycle flagged=%d", flagged)
        return flagged

    def _quarantine_replayed(self, conn: sqlite3.Connection) -> int:
        """T-365 migration (one-time, idempotent; nothing is deleted): mark live-store events that were not observed
        on their own session day as ``REPLAYED_INTO_LIVE`` (K-003: a live pass re-simulated past sessions).

        An event is replayed when the day MIA saw it (``detected_at``, else the inbox ``received_at`` of its alert) is
        later than the IST day of its bar (``bar_time``, else ``at``); every IDEAS inbox row whose ``event_at`` day is
        before its ``received_at`` day is replayed too. An idea is quarantined when its first event is replayed, or
        when none of its events has any detection time and the idea was written (``updated_at``) after its session.
        A quarantined idea's events are all marked. Pending inbox rows of marked events are lapsed (reversible)."""
        if conn.execute("SELECT 1 FROM provenance_migrations WHERE name=?", (QUARANTINE_MIGRATION,)).fetchone():
            return 0
        received = {r["event_id"]: (r["event_at"], r["received_at"]) for r in conn.execute(
            "SELECT event_id, event_at, received_at FROM notification_inbox WHERE source='IDEAS'")}
        events = conn.execute("SELECT event_id, idea_id, at, bar_time, detected_at FROM idea_events"
                              " WHERE provenance IS NULL ORDER BY idea_id, rowid").fetchall()
        marked_events: set[str] = set()
        first: dict[str, str] = {}
        seen_any: set[str] = set()
        for e in events:
            first.setdefault(e["idea_id"], e["event_id"])
            seen = e["detected_at"] or (received.get(e["event_id"]) or (None, None))[1]
            if seen:
                seen_any.add(e["idea_id"])
            if seen and _ist_day(seen) and _ist_day(e["bar_time"] or e["at"]) and \
                    _ist_day(seen) > _ist_day(e["bar_time"] or e["at"]):
                marked_events.add(e["event_id"])
        quarantined = {idea for idea, event_id in first.items() if event_id in marked_events}
        for row in conn.execute("SELECT idea_id, opened_session, updated_at FROM ideas"):
            if row["idea_id"] in first and row["idea_id"] not in seen_any and row["updated_at"] and \
                    row["opened_session"] and (_ist_day(row["updated_at"]) or "") > row["opened_session"]:
                quarantined.add(row["idea_id"])
        marked_events |= {e["event_id"] for e in events if e["idea_id"] in quarantined}
        inbox_rows = {event_id for event_id, (event_at, received_at) in received.items()
                      if event_at and received_at and _ist_day(event_at) and _ist_day(received_at)
                      and _ist_day(event_at) < _ist_day(received_at)}
        inbox_rows |= marked_events & set(received)
        now = clk.now().isoformat()
        from shared.observability.provenance import REPLAYED_INTO_LIVE
        for event_id in sorted(marked_events):
            conn.execute("UPDATE idea_events SET provenance=? WHERE event_id=? AND provenance IS NULL",
                         (REPLAYED_INTO_LIVE, event_id))
        for idea_id in sorted(quarantined):
            conn.execute("INSERT OR IGNORE INTO idea_quarantine (idea_id, provenance, reason, marked_at)"
                         " VALUES (?,?,?,?)", (idea_id, REPLAYED_INTO_LIVE,
                                               "first seen after its session day (re-simulated by a live pass)", now))
        for event_id in sorted(inbox_rows):
            conn.execute("UPDATE notification_inbox SET provenance=? WHERE event_id=?", (REPLAYED_INTO_LIVE, event_id))
            self.inbox.lapse(event_id, "replayed into live: event seen after its session day (T-365)",
                             by="T-365 migration", conn=conn)
        count = len(marked_events) + len(inbox_rows - marked_events)
        conn.execute("INSERT OR IGNORE INTO provenance_migrations (name, applied_at, rows) VALUES (?,?,?)",
                     (QUARANTINE_MIGRATION, now, count))   # one-time marker (also when nothing was marked)
        if count:
            Inbox.mark_migration(conn, QUARANTINE_MIGRATION, count)
        if marked_events or inbox_rows:
            _log.warning("t365_quarantine events=%d ideas=%d inbox=%d", len(marked_events), len(quarantined),
                         len(inbox_rows))
        return len(marked_events)

    def quarantined_ids(self, conn: sqlite3.Connection | None = None) -> set[str]:
        """Idea ids marked REPLAYED_INTO_LIVE (T-365)."""
        if conn is None:
            with self.connect() as own:
                return self.quarantined_ids(own)
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='idea_quarantine'").fetchone():
            return set()
        return {r[0] for r in conn.execute("SELECT idea_id FROM idea_quarantine")}

    def upsert_daily_bars(self, symbol: str, bars: list[Bar]) -> None:
        with self.connect() as conn:
            conn.executemany("INSERT OR REPLACE INTO idea_daily_bars VALUES (?,?,?,?,?,?,?)",
                             [(symbol, b.session.isoformat(), b.open, b.high, b.low, b.close, b.volume) for b in bars])

    def replace_daily_bars(self, symbol: str, bars: list[Bar]) -> None:
        """T-498: swap a symbol's whole daily series in ONE transaction (after Kite re-adjusted its history for a
        corporate action). Readers see the old series or the new one, never a mix."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM idea_daily_bars WHERE symbol=?", (symbol,))
            conn.executemany("INSERT INTO idea_daily_bars VALUES (?,?,?,?,?,?,?)",
                             [(symbol, b.session.isoformat(), b.open, b.high, b.low, b.close, b.volume) for b in bars])

    def daily_bars(self, symbol: str) -> list[Bar]:
        # T-2671 / T-2672 (case file card_facts up to 3.1 s, watch 3.1 s in session; 4 Nov copy beside one busy
        # thread: NIFTY_50's 319 bars 1 ms alone -> 280 ms): one sqlite3 step for the whole series (sqlite_rows)
        with self.connect() as conn:
            rows = rows_at_once(conn, "idea_daily_bars", DAILY_BAR_COLUMNS, where="symbol=?", params=(symbol,),
                                order="session")
        return [Bar(datetime.combine(date.fromisoformat(r["session"]), datetime.min.time(), IST), r["open"], r["high"],
                    r["low"], r["close"], r["volume"]) for r in rows]

    def daily_bars_since(self, symbols: list[str], since: date) -> dict[str, list[Bar]]:
        """T-3098: several names' stored day candles from ``since`` on, one read ({symbol: bars in session order})."""
        out: dict[str, list[Bar]] = {}
        if not symbols:
            return out
        marks = ",".join("?" * len(symbols))
        with self.connect() as conn:
            rows = rows_at_once(conn, "idea_daily_bars", ("symbol", *DAILY_BAR_COLUMNS),
                                where=f"symbol IN ({marks}) AND session>=?", params=(*symbols, since.isoformat()),
                                order="symbol, session")
        for r in rows:
            out.setdefault(r["symbol"], []).append(
                Bar(datetime.combine(date.fromisoformat(r["session"]), datetime.min.time(), IST), r["open"], r["high"],
                    r["low"], r["close"], r["volume"]))
        return out

    def last_daily_session(self, symbol: str) -> date | None:
        with self.connect() as conn:
            row = conn.execute("SELECT MAX(session) AS s FROM idea_daily_bars WHERE symbol=?", (symbol,)).fetchone()
        return date.fromisoformat(row["s"]) if row and row["s"] else None

    def save_scan(self, scan: dict) -> None:
        with self.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO idea_scans VALUES (?,?,?,?,?,?)",
                         (scan["scan_id"], scan["created_at"], scan["as_of"], self.mode, scan.get("config_version"),
                          _json(scan)))

    def latest_scan(self) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT payload_json FROM idea_scans ORDER BY created_at DESC LIMIT 1").fetchone()
        return json.loads(row["payload_json"]) if row else None

    # Event types whose arrival is an entry decision: they carry the entry evidence stamp (T-252 / R-082 section 6).
    EVIDENCE_EVENT_TYPES = ("IDEA", "ACTIVATED", "NEW_IDEA")
    EARLY_NOTICE_TYPES = ("WATCHLIST", "APPROACHING", first_sight.SETUP_SEEN)   # T-2402: heads-ups before an entry (a late one = information)
    regime_source = None   # () -> JSON-able dict | None, wired by the Orchestrator (market regime at detection time)

    def _stored_state(self, conn: sqlite3.Connection, idea_ids: list[str]) -> dict[str, dict]:
        """{idea_id: {status, payload_json, event_ids}} for the ideas already stored (two queries per 500 ids)."""
        ids = sorted(set(idea_ids))
        state: dict[str, dict] = {}
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            marks = ",".join("?" * len(chunk))
            for row in conn.execute(f"SELECT idea_id, status, payload_json FROM ideas WHERE idea_id IN ({marks})",
                                    chunk):
                state[row["idea_id"]] = {"status": row["status"], "payload_json": row["payload_json"],
                                         "event_ids": [], "events": [], "notice_ids": set(), "versions": set(),
                                         "levels": {}}
            entry = ",".join("?" * len(ENTRY_TYPES))
            for row in conn.execute(
                    "SELECT idea_id, event_id, type, at, rule_version, code_commit, price,"
                    f" CASE WHEN type IN ({entry}) THEN json_extract(detail_json, '$.stop') END AS stop,"
                    f" CASE WHEN type IN ({entry}) THEN json_extract(detail_json, '$.targets') END AS targets"
                    f" FROM idea_events WHERE idea_id IN ({marks}) ORDER BY rowid", (*ENTRY_TYPES, *ENTRY_TYPES, *chunk)):
                if row["idea_id"] in state:
                    held = state[row["idea_id"]]
                    held["event_ids"].append(row["event_id"])
                    held["events"].append((row["event_id"], row["type"], row["at"]))
                    held["versions"].add((row["rule_version"] or rule_version.LEGACY, row["code_commit"] or "unknown"))
                    if row["type"] in NOTICE_STAGES:
                        held["notice_ids"].add(row["event_id"])
                    if row["type"] in ENTRY_TYPES:   # T-2399: the levels each entry card was sent with
                        targets = json.loads(row["targets"]) if row["targets"] else None
                        held["levels"][row["event_id"]] = card_levels(row["price"], row["stop"], targets)
        return state

    @staticmethod
    def _notice_ids(idea: Idea) -> set[str]:
        if idea.family not in STAGED_FAMILIES:
            return set()
        return {e.event_id for e in idea.events if e.type in NOTICE_STAGES}

    def adopt_stored(self, ideas: list[Idea]) -> list[Idea]:
        """T-1491: ``ideas`` with the staged ones carrying the ids their already-stored events were saved with
        (``adopt_stored_ids``), so the budget, silencing and the backtest gate see stored events as stored."""
        if not any(i.family in STAGED_FAMILIES for i in ideas):
            return list(ideas)
        with self.connect() as conn:
            stored = self._stored_state(conn, [i.idea_id for i in ideas if i.family in STAGED_FAMILIES])
        return [adopt_stored_ids(i, stored[i.idea_id]["events"]) if i.idea_id in stored else i for i in ideas]

    @staticmethod
    def history_check(prior: dict, event_ids: list[str], notices=frozenset(), levels: dict | None = None) -> str:
        """One idea = one lifecycle (ADR-10 / FT-08). A stored idea only ever grows by appended events.
        TERMINAL: it already ended, so it is frozen. CONFLICT: the pass derived a different history (a re-simulation
        that disagrees with what was recorded); the record stays as recorded. BEHIND: the pass has seen fewer events
        than are stored (no new information). OK: the pass extends the stored history.
        T-1491: a notice stage (NOTICE_STAGES: ``notices`` = the pass's notice event ids, ``prior['notice_ids']`` the
        stored ones) is left out of the comparison: a re-derivation that drops or gains the APPROACHING notice of a
        stored idea is the same lifecycle (the stored notice stays as recorded; a late one is never added).
        T-2399: ``levels`` = the pass's {event_id: card_levels} of its entry events. An entry event id names the stage
        and its bar time but not its price, so a re-run over a revised premium bar derived the SAME id with other
        levels and was accepted silently (live 30 Oct: ETERNAL 345 CE card buy above 14.75 stop 11.95 activated at
        9.00). Levels are part of the identity: a stored entry event re-derived with other levels, or a new entry
        event whose levels differ from the last entry card stored, is a CONFLICT - never an activation on levels the
        trader was not shown."""
        if prior["status"] in IDEA_TERMINAL_STATUS:
            return "TERMINAL"
        if IdeaStore.history_disagreement(prior, event_ids, notices, levels) is not None:
            return "CONFLICT"
        stored = [e for e in prior["event_ids"] if e not in prior.get("notice_ids", ())]
        return "BEHIND" if len([e for e in event_ids if e not in notices]) < len(stored) else "OK"

    @staticmethod
    def history_disagreement(prior: dict, event_ids: list[str], notices=frozenset(),
                             levels: dict | None = None) -> tuple[str, object, object] | None:
        """The rule of ``history_check``: what a pass disagrees with its stored history on, None when it does not.
        (part, stored, pass): "events" = the event ids at the first position that differs; "levels" = the card levels
        of the entry event that differs (T-2399). T-3046: the warning names this, so a conflict can be traced."""
        stored = [e for e in prior["event_ids"] if e not in prior.get("notice_ids", ())]
        event_ids = [e for e in event_ids if e not in notices]
        common = min(len(stored), len(event_ids))
        for had, derived in zip(stored[:common], event_ids[:common]):
            if had != derived:
                return "events", had, derived
        if levels:
            sent = prior.get("levels") or {}
            for e in event_ids[:common]:
                if sent.get(e) is not None and levels.get(e) is not None and sent[e] != levels[e]:
                    return "levels", sent[e], levels[e]
            card = next((sent[e] for e in reversed(stored) if e in sent), None)
            for e in event_ids[common:]:
                if card is not None and levels.get(e) is not None and levels[e] != card:
                    return "levels", card, levels[e]
        return None

    def _log_conflict(self, idea: Idea, prior: dict, event_ids: list[str]) -> None:
        """T-3046 (live 6 Nov: 16 ideas, stored_events=1 pass_events=1, nothing said which part differed or which idea it
        was): one warning per idea and disagreement with the idea, the part, both sides and each side's stage and bar
        time. A repeat of the same disagreement on a later pass is counted in ``last_save`` only."""
        found = self.history_disagreement(prior, event_ids, self._notice_ids(idea), pass_levels(idea))
        part, had, derived = found if found is not None else ("unknown", None, None)
        said = self.__dict__.setdefault("_conflicts_said", set())
        if (idea.idea_id, part, str(had), str(derived)) in said:
            return
        said.add((idea.idea_id, part, str(had), str(derived)))
        _log.warning("idea_history_conflict idea_id=%s symbol=%s family=%s session=%s stored_events=%d pass_events=%d"
                     " part=%s stored=%s pass=%s stored_stages=%s pass_stages=%s", idea.idea_id, idea.symbol,
                     idea.family, idea.opened_session.isoformat(), len(prior["event_ids"]), len(event_ids), part, had,
                     derived, ",".join(f"{kind}@{at}" for _, kind, at in prior.get("events") or []),
                     ",".join(f"{e.type}@{e.at.isoformat()}" for e in idea.events))

    def _keep_own_levels(self, conn: sqlite3.Connection, idea: Idea, prior: dict, event_ids: list[str], now: str) -> str:
        """T-1491: name an earlier-session idea that disagrees with its re-derivation; its later events come from its
        stored levels from now on. One line, once ever (the mark survives a restart): the disagreement is handled, so it
        is no warning and no history conflict. Returns the rule version it opened under (its first event's)."""
        found = self.history_disagreement(prior, event_ids, self._notice_ids(idea), pass_levels(idea))
        part, had, derived = found if found is not None else ("unknown", None, None)
        first = conn.execute("SELECT rule_version FROM idea_events WHERE idea_id=? ORDER BY rowid LIMIT 1",
                             (idea.idea_id,)).fetchone()
        opened = (first["rule_version"] if first else None) or rule_version.LEGACY
        conn.execute("INSERT OR IGNORE INTO idea_own_levels (idea_id, mode, opened_rule_version, part, stored, derived,"
                     " marked_at) VALUES (?,?,?,?,?,?,?)",
                     (idea.idea_id, self.mode, opened, part, str(had), str(derived), now))
        _log.info("idea_own_levels_kept idea_id=%s symbol=%s family=%s session=%s part=%s stored=%s pass=%s rule_version=%s",
                  idea.idea_id, idea.symbol, idea.family, idea.opened_session.isoformat(), part, had, derived, opened)
        return opened

    def family_holds(self, family: str, symbol: str) -> bool:
        """T-3165: this family still has an open idea on this symbol (a plan held overnight takes one position at a time)."""
        terminal = sorted(IDEA_TERMINAL_STATUS)
        with self.connect() as conn:
            return conn.execute(f"SELECT 1 FROM ideas WHERE family=? AND symbol=? AND status NOT IN ({','.join('?' * len(terminal))}) LIMIT 1",
                                (family, symbol, *terminal)).fetchone() is not None

    def own_levels_open(self, limit: int = OWN_LEVELS_OPEN_MAX, before: date | None = None) -> list[dict]:
        """T-1491: the stored ideas (full events) that keep to their own levels and have not ended, oldest mark first.
        T-3021: plus the open paper ideas of the signal engine (paper_trials.ENGINE_PAPER): no pass derives them, their
        stored levels are all they have, so this one walk gives them their stop, target and time exit.
        T-3221 ``before`` (the live slow pass's session): plus every open stock idea opened before it. The re-derivation
        reaches a stock idea only while its session is inside the equity sweep's window (15 sessions of a 21-day series)
        and only while today's rules derive the very same id; an idea it no longer derives (16 Oct HAL, KARURVYSYA,
        SGMART: ACTIVE for 15 sessions on a 10-session Flash limit) never got a stop, target or time exit. The walk is
        the one lifecycle on the stored levels, so an agreeing re-derivation adds the same event ids (history_check)."""
        terminal = sorted(IDEA_TERMINAL_STATUS)
        ended = ",".join("?" * len(terminal))
        engine = sorted(paper_trials.ENGINE_PAPER)   # T-3144: and the open My strategy ideas (below), the same way
        with self.connect() as conn:
            ids = [r["idea_id"] for r in conn.execute(
                "SELECT o.idea_id FROM idea_own_levels o JOIN ideas i ON i.idea_id=o.idea_id WHERE o.mode=? AND"
                f" i.status NOT IN ({ended}) ORDER BY o.marked_at, o.idea_id LIMIT ?",
                (self.mode, *terminal, limit))]
            ids += [r["idea_id"] for r in conn.execute(
                f"SELECT idea_id FROM ideas WHERE (family IN ({','.join('?' * len(engine))}) OR family LIKE ?)"
                f" AND status NOT IN ({ended}) ORDER BY idea_id LIMIT ?",
                (*engine, f"{my_strategies.FAMILY_PREFIX}%", *terminal, limit))
                if self.mode == "LIVE" and r["idea_id"] not in ids]
            # T-3266: every open idea of the options alert lane walks its own stored levels the same way
            ids += [r["idea_id"] for r in conn.execute(
                f"SELECT i.idea_id FROM ideas i WHERE i.mode=? AND i.status NOT IN ({ended}) AND i.idea_id IN"
                " (SELECT idea_id FROM option_lane_log WHERE idea_id IS NOT NULL) ORDER BY i.idea_id LIMIT ?",
                (self.mode, *terminal, limit)) if r["idea_id"] not in ids]
            if before is not None:
                ids += [r["idea_id"] for r in conn.execute(
                    f"SELECT idea_id FROM ideas WHERE mode=? AND kind='EQUITY' AND opened_session<? AND status NOT IN ({ended})"
                    " ORDER BY opened_session, idea_id LIMIT ?", (self.mode, before.isoformat(), *terminal, limit))
                    if r["idea_id"] not in ids]
        return self.ideas(limit=len(ids), idea_ids=ids, events="full") if ids else []

    def _on_tonights_list(self, idea: Idea) -> dict | None:
        """T-3216: the fact for ``idea`` when its share (a stock idea) or underlying (an option idea) is a pick of the
        evening list for its session (the paper-ledger file the jobs container writes, read only), else None. Read when
        the idea's first entry event is saved (one keyed row, a few new ideas a pass), so the list as it stands then,
        the morning rebuild (T-3190) included; an unreadable file is no fact, never a failed save."""
        from ideas import tomorrow_watchlist_read as watchlist
        from ideas.paper_ledger import PaperLedger, ledger_path
        day = idea.opened_session.isoformat()
        try:
            row = watchlist.read(PaperLedger(ledger_path(self.database_path)), day)
        except Exception as exc:  # noqa: BLE001 - a display fact: unreadable is no fact, never a failed save
            _log.warning("idea_on_list_unreadable session=%s error=%s", day, type(exc).__name__)
            row = None
        underlying = (idea.contract or {}).get("underlying") if isinstance(idea.contract, dict) else None
        return watchlist.on_list_fact(row["body"] if row else None, idea.symbol, underlying)

    def _entry_stamp(self, idea: Idea, event, gate_config) -> dict:
        """Regime and the risk-gate verdict as known when MIA detected the entry (never recomputed later)."""
        stamp: dict = {}
        try:
            regime = self.regime_source() if self.regime_source else None
        except Exception:
            regime = None
        stamp["regime"] = regime
        try:
            from ideas.ideas import risk_gate
            config = gate_config[0]
            subject = {"idea_id": idea.idea_id, "event_type": event.type, "kind": idea.kind, "entry": event.price,
                       "stop": event.detail.get("stop", idea.stop),
                       "targets": event.detail.get("targets", idea.targets), "contract": idea.contract,
                       "at": event.at.isoformat()}
            result = risk_gate.evaluate(subject, {}, config)
            checks = result.get("checks") or []
            stamp["risk_gate_at_entry"] = {
                "verdict": result.get("verdict"),
                "failed": [c["name"] for c in checks if c["status"] == "FAIL"],
                "unavailable": [c["name"] for c in checks if c["status"] == "UNAVAILABLE"],
                "note": "static checks only; quote-based checks need the fresh quote taken at approval"}
        except Exception:
            stamp["risk_gate_at_entry"] = {"verdict": "UNAVAILABLE", "note": "gate could not be evaluated"}
        return stamp

    def save_ideas(self, ideas: list[Idea], label: str | None = None, screen=None,
                   detected_at: datetime | None = None, live_session: date | None = None,
                   own_levels: frozenset[str] = frozenset(), quote_reads: dict | None = None) -> list[dict]:
        """Upsert ideas; append unseen events and route each to the approval inbox. Returns new inbox items.

        ``screen`` (``backtest_gate.Screen``): the T-225 gate routing the caller already used for the notification
        budget; computed here when absent. In advisory it only carries the verdicts (routing unchanged).
        ``detected_at``: the wall clock at which MIA saw these events (default now); every new event stores it next
        to its bar time. A stored idea only grows by appended events (``history_check``); ``self.last_save`` reports
        what the call did (new event latencies, frozen / conflicting ideas).
        ``live_session`` (T-365, K-003; passed by the live ideas pass): the session a live pass observes. An idea opened
        before it that is not already stored is never created by a live pass (past sessions belong to the replay
        store), and a new event of a stored idea whose bar is before it is stored as REPLAYED_INTO_LIVE, never routed
        to the inbox. Every new event carries code_commit / config_id / data_source (P-001 / P-002).
        ``own_levels`` (T-1491): the ids in ``ideas`` advanced on their own stored levels (ideas/own_levels.py): the
        only way a named idea (idea_own_levels) still grows. Their new events carry the rule version it opened under.
        ``quote_reads`` (T-3260, the live pass's filter_facts.entry_quotes): {tradingsymbol: (quote, why)} read before
        this save for the alert filter, used where the held quote is missing or too old."""
        from ideas.ideas.service import bar_minutes   # the one family -> bar length rule (service imports store)
        created: list[dict] = []
        triggered: list[tuple[dict, object]] = []  # live ideas whose entry triggered now, for AIAD analysis
        test = self.mode == "REPLAY"
        detected = detected_at or clk.now()
        now = detected.isoformat()
        self.last_save = {"latencies": [], "terminal": 0, "conflicts": [], "behind": 0, "new_events": 0}
        self._contract_refused: list[tuple[Idea, str]] = []
        ideas = self._contract_screen(self.adopt_stored(ideas))   # T-1491: stored events keep their stored ids
        if screen is None:   # T-225 verdicts (read-only, before the write transaction) and, in enforce, the holds
            screen = self.backtest_screen(ideas)
        gate, holds = screen.verdicts, screen.holds
        gate_config = [None]
        if not test:
            try:
                from ideas.ideas import risk_gate
                gate_config[0] = risk_gate.load_config()[0]
            except Exception as exc:  # noqa: BLE001 - T-3111: never silent: logged, and a monitoring alert (monitor.monitoring_causes)
                gate_config[0] = {}
                _log.warning("save_ideas_rules_unreadable rules=risk error=%s", type(exc).__name__)
                self.last_save.setdefault("rules_unreadable", []).append("risk settings")
        from ideas import rule_version
        from shared.observability import provenance
        prov = provenance.stamp(self.data_source)
        try:
            rule_versions = rule_version.versions()   # T-828: files only, before the write transaction (T-793)
        except Exception as exc:  # noqa: BLE001 - T-1890: every event is stamped UNVERSIONED:<family>, with the reason
            rule_versions = {}
            self.last_save["rule_versions_unavailable"] = f"{type(exc).__name__}: {exc}"
            _log.warning("t1890_rule_versions_unavailable reason=%s", self.last_save["rule_versions_unavailable"])
        from ideas.ideas import cash_short
        try:
            sell_ok = cash_short.sell_offered()   # T-871: read once, files only, before the transaction
        except Exception:  # noqa: BLE001 - unreadable config: fail closed (no SELL stock entry offered)
            sell_ok = False
        guard = live_session if (live_session is not None and not test) else None
        self.last_save["past_session_skipped"] = 0
        try:   # T-1222: the close line's net R after costs (config/costs.yaml), files only, before the transaction
            from ideas import risk_budget
            costs = risk_budget.load_costs()
        except Exception:  # noqa: BLE001 - unreadable: the close line says "not computed"
            costs = None
        from ideas.ideas import direction_arbiter, intraday_regime, market_now
        if test:
            arbiter, regime_cfg = dict(direction_arbiter.DEFAULTS), dict(intraday_regime.DEFAULTS)
            ready_cfg = None
        else:   # T-1353 / T-1354: files only, before the transaction; unreadable -> rules off, labels on
            try:
                from ideas.ideas.params import load_params
                params = load_params()
            except Exception as exc:  # noqa: BLE001 - T-3111: never silent: logged, and a monitoring alert (monitor.monitoring_causes)
                params = {}
                _log.warning("save_ideas_rules_unreadable rules=ideas error=%s", type(exc).__name__)
                self.last_save.setdefault("rules_unreadable", []).append("idea settings")
            arbiter, regime_cfg = direction_arbiter.settings(params), intraday_regime.settings(params)
            from ideas.ideas import card_readiness
            try:   # T-2690 / T-2692: the entry-age limit of a late card; unreadable -> no label
                ready_cfg = card_readiness.settings(params)
            except (KeyError, TypeError, ValueError):
                _log.warning("card_readiness_rules_unreadable", exc_info=True)
                ready_cfg = None
                self.last_save.setdefault("rules_unreadable", []).append("card readiness settings")
        filter_cfg, confidence_table, filter_tier = None, None, None
        if not test:   # T-3200: files only, before the transaction; unreadable: no filter, the alert says too few to say
            from ideas.alerts import alert_confidence, alert_filter as filter_rule, service as alert_service
            from ideas.paper_ledger import ledger_path
            alert_cfg = alert_service.inbox_tiers() or {}
            filter_cfg = alert_cfg.get("alert_filter")
            filter_tier = (filter_cfg or {}).get("rung") or alert_confidence.ALL_TIERS
            if alert_cfg.get("alert_confidence"):
                confidence_table = alert_confidence.read_table(ledger_path(self.database_path))
        self._arbiter_out_now: set[str] = set()   # T-1353: ids the arbiter withdrew in this call
        # T-1725: when an idea of this call ends (its last event); an older side that ended at or before the newer
        # side's post is not live at that post, whichever of the two this call writes first
        self._ended_now = {i.idea_id: i.events[-1].at for i in ideas if i.status in IDEA_TERMINAL_STATUS and i.events}
        with self.connect() as conn:
            try:
                provenance.record_in(conn, now=clk.now())   # the config behind config_id stays reconstructable from this database
            except Exception:  # noqa: BLE001 - evidence helper; never blocks saving
                _log.warning("t365_config_registry_failed", exc_info=True)
            live_since = {} if test else self._derivation_versions(conn, ideas, rule_versions, prov["code_commit"], now)
            for refused, state, why in self._contract_refused:   # alert-flow audit 9 Oct: a refused entry leaves a trace
                for event in refused.events:                     # (GET /monitor silenced), not only a log line
                    self._log_notify(conn, refused, event, {"reason": f"contract_{str(state).lower()}"})
                if refused.events and guard is not None and refused.opened_session >= guard:
                    row = self._not_offered(conn, refused, refused.events[0], "contract_refused",   # T-3110: it says why
                                            f"Contract refused: {why}")
                    if row is not None:
                        created.append(row)
            stored = self._stored_state(conn, [i.idea_id for i in ideas])
            back = self._withdrawn_back(conn, ideas)   # T-1339: the successor chains of today's withdrawn ideas
            kept_on_own = {r["idea_id"]: r["opened_rule_version"] for r in conn.execute(
                "SELECT idea_id, opened_rule_version FROM idea_own_levels WHERE mode=?", (self.mode,))}   # T-1491
            for idea in ideas:
                prior = stored.get(idea.idea_id)
                if idea.idea_id in kept_on_own and idea.idea_id not in own_levels:
                    self.last_save["own_levels_rederived"] = self.last_save.get("own_levels_rederived", 0) + 1
                    continue   # T-1491: its later events come from its stored levels, never from a re-derivation
                if guard is not None and prior is None and idea.opened_session < guard:
                    self.last_save["past_session_skipped"] += 1   # T-365: a live pass never creates past ideas
                    continue
                event_ids = [e.event_id for e in idea.events]
                replaced: list[str] = []
                if idea.family in STAGED_FAMILIES:
                    # T-361: a withdrawn idea never blocks the real one. T-1339: the one successor walk; ``replaced``
                    # names the withdrawn ids before this one in its chain, whether this call re-keys the idea or
                    # IdeasService._commit already did (resolve_successors), so a replaced setup is known as such.
                    idea, prior, replaced = self._chain(conn, idea, back, prior)
                    idea = adopt_stored_ids(idea, prior["events"]) if prior else idea   # T-1491 (a successor id)
                    event_ids = [e.event_id for e in idea.events]
                chained = bool(replaced)
                if idea.idea_id in self._arbiter_out_now:   # T-1353: withdrawn earlier in this call; frozen
                    self.last_save["terminal"] += 1
                    continue
                if prior is not None:
                    outcome = self.history_check(prior, event_ids, self._notice_ids(idea), pass_levels(idea))
                    if outcome == "TERMINAL":
                        self.last_save["terminal"] += 1
                        continue
                    if (outcome == "CONFLICT" and idea.family not in STAGED_FAMILIES and guard is not None
                            and idea.opened_session < guard and idea.idea_id not in own_levels):
                        kept_on_own[idea.idea_id] = self._keep_own_levels(conn, idea, prior, event_ids, now)   # T-1491
                        self.last_save.setdefault("own_levels_kept", []).append(idea.idea_id)
                        continue
                    if outcome == "CONFLICT":
                        self.last_save["conflicts"].append(idea.idea_id)
                        self._log_conflict(idea, prior, event_ids)
                        if idea.family not in STAGED_FAMILIES:
                            continue
                        if chained:
                            # T-1293 (live 22 Oct COFORGE26NOV2000CE: 5 ideas and their IDEA / ACTIVATED alerts in 15 min):
                            # two derivations of one setup (a live pass and a restart re-scan of closed bars) replaced
                            # each other on every pass. A setup is replaced once per history conflict; a later
                            # disagreement keeps the stored (already alerted) idea and is only counted and logged.
                            self.last_save.setdefault("conflicts_kept", []).append(idea.idea_id)
                            continue
                        if self._incomplete_derivation(conn, idea):
                            # T-1339 (live 22 Oct PRESTIGE x6): a pass without the time-of-day volume profile (empty bar
                            # cache after a restart) cannot decide the immediate "at" path, so its disagreement with a
                            # stored derivation that had the profile is unknown, never proof (as _vanished_triggers).
                            self.last_save.setdefault("conflicts_unknown", []).append(idea.idea_id)
                            _log.warning("idea_history_conflict_unknown idea_id=%s reason=no_volume_profile_this_pass"
                                         " kept=stored", idea.idea_id)
                            continue
                        # T-361 (H-002): the stored staged history is no longer derived from closed bars (e.g. an entry
                        # taken from a forming bar). Withdraw it with a recorded reason, lapse its pending inbox rows,
                        # and save this pass's derivation under the successor id so the genuine setup is not blocked.
                        self._withdraw(conn, idea.idea_id, CONFLICT_REASON, detected)
                        self.last_save.setdefault("withdrawn", []).append(idea.idea_id)
                        idea, prior, replaced = self._chain(conn, idea, back)
                        idea = adopt_stored_ids(idea, prior["events"]) if prior else idea
                        event_ids = [e.event_id for e in idea.events]
                        if prior is not None and self.history_check(prior, event_ids, self._notice_ids(idea),
                                                                    pass_levels(idea)) != "OK":
                            continue
                    if outcome == "BEHIND":
                        self.last_save["behind"] += 1
                        continue
                if (prior is None or first_sight.stored_without_contract(prior)) and not test:
                    holder = self._live_contract_holder(conn, idea, replaced, holds, guard is not None)
                    if holder is not None:   # T-1352: never a second live idea on the contract; recorded on the holder
                        self._attach(conn, idea, holder, now)
                        continue
                reentry = self._UNSET   # T-1351: looked up once per idea, only when it has a new entry event
                conflict = self._UNSET  # T-1353: the direction arbiter, once per idea, only on a new entry event
                agrees = self._UNSET    # T-3110: another live idea on this underlying and CE / PE, once per idea
                on_list = self._UNSET   # T-3216: the name is on its session's evening list, once per idea
                if filter_cfg is not None and idea.family not in paper_trials.FAMILIES:
                    # T-3200: quiet, never lost: notify false and its reason, then the one silent path below records and lists it
                    entry_event = next((e for e in idea.events if e.type in ENTRY_TYPES), None)
                    filter_rule.apply_in(conn, idea, entry_event, filter_cfg, self.mode, detected, self.alert_filter_quote, self.alert_filter_market, quote_reads)
                payload_json = _json(idea_payload(idea))
                if prior is None or prior["payload_json"] != payload_json or prior["status"] != idea.status:
                    conn.execute("INSERT OR REPLACE INTO ideas VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                                 (idea.idea_id, self.mode, idea.kind, idea.symbol, idea.side, idea.family,
                                  idea.horizon, idea.status, idea.opened_session.isoformat(),
                                  idea.entry_at.isoformat(), now, payload_json))
                known = set(prior["event_ids"]) if prior else set()
                if prior is not None and len(prior["notice_ids"]) < len(prior["event_ids"]):
                    # T-1491: a notice a re-derivation gains for an idea already past it is never added (late, and
                    # the stored lifecycle stays as recorded); it is skipped like a stored event
                    late = {e.event_id for e in idea.events if e.type in NOTICE_STAGES and e.event_id not in known}
                    if late:
                        self.last_save["late_notices"] = self.last_save.get("late_notices", 0) + len(late)
                        known |= late
                if prior is None:   # T-586 change hints (ids only; the desk re-reads /ideas, /monitor)
                    self._note(conn, "new_idea", [idea.idea_id], status=idea.status)
                elif prior["status"] != idea.status or any(e.event_id not in known for e in idea.events):
                    self._note(conn, "idea_state_changed", [idea.idea_id], status=idea.status)
                subject = idea.contract["label"] if idea.contract else idea.symbol
                prefix = f"[{label}] " if test and label else ""
                for event in idea.events:
                    if event.event_id in known:
                        continue
                    message = first_sight.plain_message(idea, event, test) or render(idea, event, test=test, costs=costs)
                    verdict = gate.get(event.event_id)
                    hold = holds.get(event.event_id)   # enforce only: held by the backtest gate
                    detail = {**event.detail, "backtest_gate": verdict} if verdict is not None else event.detail
                    if hold is not None:
                        detail = {**detail, "backtest_hold": hold}
                    regime_fact = None   # T-1354: the idea against the current intraday regime (entry events)
                    if not test and event.type in self.EVIDENCE_EVENT_TYPES:
                        if reentry is self._UNSET:
                            reentry = self._reentry_after_stop(conn, idea)
                        if conflict is self._UNSET:
                            routable = (idea.notify and event.event_id not in idea.silent_events and hold is None)
                            conflict = self._direction_conflict(conn, idea, event, arbiter, detected, now, routable)
                        stamp = self._entry_stamp(idea, event, gate_config)
                        # no previous-close fallback here: the gate verdict on this event names it (label_intraday),
                        # and the idea must read the same with the gate off or advisory (T-225 parity)
                        regime_fact = intraday_regime.assess(idea.kind, idea.side, idea.contract, stamp.get("regime"),
                                                             detected, regime_cfg)
                        detail = {**detail, "evidence": {**(detail.get("evidence") or {}), **stamp,
                                                         REENTRY_KEY: reentry,
                                                         direction_arbiter.CONFLICT_KEY: conflict,
                                                         intraday_regime.INTRADAY_KEY: regime_fact}}
                        if reentry is not None:   # T-1351: the trader sees it on the alert itself
                            message = f"{reentry['label']}\n{message}"
                        if on_list is self._UNSET:
                            on_list = self._on_tonights_list(idea)
                        if on_list is not None:   # T-3216: a plain fact on the alert and the idea; nothing reads it as a rule
                            detail = {**detail, ON_LIST_KEY: on_list}
                            message = f"{on_list['label']}\n{message}"
                        if conflict is not None:   # T-1353
                            message = f"{conflict['label']}\n{message}"
                        if regime_fact["alignment"] == intraday_regime.AGAINST:   # T-1354
                            message = f"{regime_fact['label']}\n{message}"
                    replayed = guard is not None and event.at.astimezone(IST).date() < guard
                    opened_under = kept_on_own.get(idea.idea_id) if idea.idea_id in own_levels else None   # T-1491
                    if opened_under is not None:
                        detail = {**detail, OWN_LEVELS_KEY: {"rule_version": opened_under, "reason": OWN_LEVELS_REASON}}
                    version = (opened_under or rule_versions.get(idea.family, f"UNVERSIONED:{idea.family}"),
                               str(prov["code_commit"] or "unknown"))
                    mark = None if test or prior is None or opened_under is not None else rederived_mark(
                        event.at, version, live_since.get(idea.family), prior.get("versions") or set(),
                        bar_minutes(idea.family, idea.kind))
                    if mark is not None:   # T-1729
                        self.last_save["rederived"] = self.last_save.get("rederived", 0) + 1
                    conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json,"
                                 " message, bar_time, detected_at, code_commit, config_id, data_source, provenance,"
                                 f" rule_version, {REDERIVED_COLUMN}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                 (event.event_id, idea.idea_id, self.mode, event.type, event.at.isoformat(), event.price,
                                  _json(detail), message, event.at.isoformat(), None if test else now,
                                  prov["code_commit"], prov["config_id"], prov["data_source"],
                                  provenance.REPLAYED_INTO_LIVE if replayed else None, version[0],
                                  _json(mark) if mark is not None else None))
                    self.last_save["new_events"] += 1
                    if replayed:   # T-365: stored as evidence of what the pass derived, never an entry or a sound
                        self.last_save["replayed_into_live"] = self.last_save.get("replayed_into_live", 0) + 1
                        row = self._not_offered(conn, idea, event, "replayed",   # T-3110: one info row per idea says so
                                                f"Replayed: this {event.type.replace('_', ' ').lower()} is from "
                                                f"{event.at.astimezone(IST):%d %b %H:%M} IST, seen only now",
                                                at=detected)
                        if row is not None:
                            created.append(row)
                        continue
                    if event.type == "IDEA_CANCELLED":   # T-361 (H-004): the pending entry stops being approvable now
                        for earlier in known | {e.event_id for e in idea.events if e is not event}:
                            self.inbox.lapse(earlier, f"idea cancelled: {CANCELLED_REASON}", by="idea cancellation",
                                             conn=conn)
                    if not test:
                        self.last_save["latencies"].append(
                            {"idea_id": idea.idea_id, "symbol": idea.symbol, "type": event.type,
                             "family": idea.family, "kind": idea.kind,
                             "bar_time": event.at.isoformat(), "detected_at": now,
                             "seconds": round((detected - event.at).total_seconds(), 1)})
                    # T-3110: a forward paper trial is stored and measured exactly as before (notify false, its reason in
                    # idea_notify_log) and also raises a labelled alert: information only, never approvable, never Ready
                    trial = idea.family in paper_trials.FAMILIES and not test
                    if not idea.notify or event.event_id in idea.silent_events:
                        why = idea.silent_reasons.get(event.event_id) or (
                            idea.silent_reasons.get("*") if not idea.notify else None) or {"reason": "unknown"}
                        self._log_notify(conn, idea, event, why)
                        if not trial:
                            continue
                    if event.type in ENTRY_TYPES and "stop" in event.detail and levels_issue(
                            idea.side, event.price, event.detail.get("stop"), event.detail.get("targets")):
                        # T-335: the event stays as evidence but an entry with incoherent levels never reaches the inbox
                        _log.warning("idea_levels_invalid idea_id=%s event=%s issue=%s", idea.idea_id, event.type,
                                     levels_issue(idea.side, event.price, event.detail.get("stop"),
                                                  event.detail.get("targets")))
                        self._log_notify(conn, idea, event, {"reason": "levels_invalid"})
                        row = None if test else self._not_offered(
                            conn, idea, event, "levels_invalid", "Levels do not check out: "
                            f"{levels_issue(idea.side, event.price, event.detail.get('stop'), event.detail.get('targets'))}")
                        if row is not None:   # T-3110: it says why, no sound
                            created.append(row)
                        continue
                    if (idea.kind == "EQUITY" and idea.side == "SELL" and event.type in ENTRY_TYPES
                            and not sell_ok):
                        # T-871: defence in depth: a cash-equity SELL entry is stored as evidence but never offered
                        self._log_notify(conn, idea, event, {"reason": "sell_not_offered"})
                        row = None if test else self._not_offered(
                            conn, idea, event, "sell_not_offered", "A cash-equity sell is not offered: stock ideas are "
                            "buy only (ideas.yaml equity.allow_sell)")
                        if row is not None:   # T-3110: it says why, no sound
                            created.append(row)
                        continue
                    late_entry = None
                    if event.type in ENTRY_TYPES and not test:
                        # T-1339: an entry found too long after its bar closed, or the entry of a successor whose replaced
                        # idea already reached the owner, is never an approvable entry. T-3110 (owner 6 Nov 2026): a late
                        # one still reaches the owner as an entry alert saying how late; its status stays information only
                        missed = (event.detail or {}).get(MISSED_DETAIL_KEY)
                        earlier = None if missed else self._shown_entry_idea(conn, replaced)
                        if not missed and not earlier and guard is not None and ready_cfg is not None:
                            # T-2692 root cause (live 2 Nov: CGPOWER 830 CE shown 34 min after its 12:20 bar): the pass
                            # labels only events it has not stored, so a history conflict's successor (same event ids,
                            # re-keyed above by _chain) skipped entries.label_late_entries. A live pass ages every
                            # entry reaching this point, whichever path derived it.
                            from ideas.ideas import card_readiness
                            if (why := card_readiness.missed(event.at, detected, ready_cfg)) is not None:
                                missed = {"message": late_words(card_readiness.lateness_minutes(event.at, detected),
                                                                event.price, None),
                                          "reason": why, "bar_time": event.at.isoformat(),
                                          "detected_at": detected.isoformat()}
                                event.detail[MISSED_DETAIL_KEY] = missed
                        if earlier:
                            notice = self._levels_corrected_notice(conn, idea, event, subject, earlier)
                            if notice is not None:
                                created.append(notice)
                            continue
                        if missed:
                            first = self._first_late_entry(conn, idea, event)
                            if not first:
                                continue
                            if idea.status in IDEA_TERMINAL_STATUS:
                                # T-2402 (live 2-4 Nov: UNIONBANK IDEA 11:10 + CANCELLED 11:11 both first seen at 14:32):
                                # nothing is left to act on, so it is no entry alert. T-3110: it still says what happened
                                self.last_save["missed_ended"] = self.last_save.get("missed_ended", 0) + 1
                                row = self._not_offered(conn, idea, event, "missed_ended",
                                                        f"{missed.get('message') or 'Late'} The idea had already ended "
                                                        f"({str(idea.status).replace('_', ' ').lower()})")
                                if row is not None:
                                    created.append(row)
                                continue
                            late_entry = missed
                    if not test and self._superseded_notice(idea, event, detected, ready_cfg):
                        continue   # T-2402: stored as evidence, never a heads-up for a stage already passed
                    if not trial and late_entry is None:   # (a trial and a late entry have their own reason in the log)
                        self._log_notify(conn, idea, event, None)
                        if not test and hold is None:
                            triggered.append((idea_payload(idea), event))
                    category = ("WATCHLIST" if event.type in ("WATCHLIST", first_sight.SETUP_SEEN) else
                                "OPTION_IDEA" if idea.kind == "OPTION" else "STOCK_IDEA")
                    note = f" · {idea.annotations[event.event_id]}" if event.event_id in idea.annotations else ""
                    if (event.detail or {}).get(first_sight.STRIKE_PENDING_KEY):   # finding 1: never a price to read
                        note = f" · no strike yet{note}"
                    if (event.detail or {}).get(LATE_DETAIL_KEY) or late_entry is not None:   # T-1249: labelled LATE, routed
                        note = f" · LATE{note}"
                    if late_entry is not None:   # T-3110: 'Late by N min. Entry was X, price now Y' leads the alert
                        message = f"{late_entry.get('message')}\n{message}"
                    if trial:
                        note = f" · {paper_trials.LABEL}{note}"
                        message = f"{paper_trials.LABEL}: measured on paper, not an entry to take.\n{message}"
                    late_notice = None
                    if event.type in self.EARLY_NOTICE_TYPES and not test and ready_cfg is not None:
                        # T-2402 (live 2 Nov: WATCHLIST / APPROACHING shown 44-178 min after their bar, replayed when a
                        # symbol was first worked): an early notice past the entry-age limit says so (LATE N min), never
                        # passing as a fresh heads-up; its routing is unchanged (a notice is never an entry)
                        from ideas.ideas import card_readiness
                        minutes = card_readiness.lateness_minutes(event.at, detected)
                        if minutes is not None and minutes > ready_cfg["max_age_s"] / 60:
                            late_notice = {"minutes": round(minutes, 1), "limit_minutes": ready_cfg["max_age_s"] / 60,
                                           "bar_time": event.at.isoformat(), "detected_at": detected.isoformat()}
                            note = f" · LATE {minutes:.0f} min{note}"
                    again = (reentry if event.type in self.EVIDENCE_EVENT_TYPES and reentry is not self._UNSET
                             else None)
                    if again is not None:   # T-1351
                        note = f" · RE-ENTRY after stop {again['stop_hhmm']}{note}"
                    clash = (conflict if event.type in self.EVIDENCE_EVENT_TYPES and conflict is not self._UNSET
                             else None)
                    if clash is not None:   # T-1353
                        note = f" · CONFLICT with {clash['other_word']}{note}"
                    if regime_fact is not None and regime_fact["alignment"] == intraday_regime.AGAINST:   # T-1354
                        note = f" · AGAINST MARKET{' (held)' if regime_fact['held'] else ''}{note}"
                    market = (event.detail or {}).get(market_now.KEY) if event.type in ENTRY_TYPES else None
                    if isinstance(market, dict) and market.get("held"):   # T-2689: against the market now / unknown (a line)
                        word = "AGAINST MARKET NOW" if market.get("alignment") == market_now.AGAINST else "MARKET UNKNOWN"
                        note = f" · {word}{note}"
                        message = f"{market.get('label')}\n{message}"
                    payload = {"idea_id": idea.idea_id, "event_type": event.type, "price": event.price,
                               "detail": event.detail, "mode": "TEST" if test else "ALERT", "kind": idea.kind,
                               "symbol": idea.symbol, "side": idea.side, "contract": idea.contract}
                    if isinstance(on_list, dict) and event.type in self.EVIDENCE_EVENT_TYPES:   # T-3216: the alert says it too
                        payload["detail"] = {**(event.detail or {}), ON_LIST_KEY: on_list}
                    if verdict is not None:   # advisory: stored and shown only; status/category/routing unchanged
                        payload["backtest_gate"] = verdict
                    if again is not None:
                        payload[REENTRY_KEY] = again
                    extra = {}
                    if event.type == "IDEA_CANCELLED":   # T-361: a cancellation notice is shown, never approvable
                        extra["status"] = ALERT_ONLY
                    if late_notice is not None:          # T-2402: a late early notice says how late, in its title too
                        payload["late_notice"] = late_notice
                    if hold is not None:      # enforce: recorded and listed as held, never pending
                        payload["backtest_hold"] = hold
                        extra["status"] = HELD_BACKTEST
                    if clash is not None:
                        payload[direction_arbiter.CONFLICT_KEY] = clash
                        if clash["holds_newer"] and event.type in ENTRY_TYPES and "status" not in extra:
                            extra["status"] = ALERT_ONLY   # T-1353 rule hold_newer (default off): information only
                    if regime_fact is not None:
                        payload[intraday_regime.INTRADAY_KEY] = regime_fact
                        if regime_fact["held"] and event.type in ENTRY_TYPES and "status" not in extra:
                            extra["status"] = ALERT_ONLY   # T-1354 rule hold_against: information only
                    # T-3110 (owner 6 Nov 2026; T-2689 asked for "marked", it was built as a hold): against the market now,
                    # or unknown, is a normal card with the line; desk_action keeps it from ever reading Ready
                    if trial or (late_entry is not None and "status" not in extra):
                        extra["status"] = ALERT_ONLY   # T-3110: stated on the alert, never a card to approve
                    lines = []
                    if idea.kind == "EQUITY" and event.type in ENTRY_TYPES and idea.score is not None:
                        lines.append(f"Setup score {idea.score:.1f} (weights UNCALIBRATED)")   # T-3110: shown, never a cut
                    if not test and event.type in ENTRY_TYPES and not trial:
                        if agrees is self._UNSET:
                            agrees = self._agreeing_line(conn, idea)
                        if agrees is not None:
                            lines.append(agrees)
                            note = f" · ANOTHER IDEA TYPE AGREES{note}"
                            message = f"{agrees}\n{message}"
                    # T-3144: every alert of a My strategy idea says the owner's plain line and the setup's name
                    if (mine_lines := my_strategies.alert_lines(idea.events[0].detail.get(my_strategies.DETAIL_KEY))):
                        lines = [*mine_lines, *lines]
                        event.detail.setdefault(my_strategies.DETAIL_KEY, idea.events[0].detail[my_strategies.DETAIL_KEY])
                        note = f" · MY STRATEGY: {idea.events[0].detail[my_strategies.DETAIL_KEY]['name']}{note}"
                        message = "\n".join([*mine_lines, message])
                    if confidence_table is not None and event.type in ENTRY_TYPES and idea.kind == "OPTION" and not trial:   # T-3200: a label only, on the alert and the card
                        said = alert_confidence.label(confidence_table, idea.family, filter_tier, index_root(idea.symbol) is not None, (idea.contract or {}).get("option_type"))
                        lines.append(said["line"])
                        event.detail.setdefault(alert_confidence.DETAIL_KEY, {**said, "tier": filter_tier})
                    if trial:
                        lines.append(paper_trials.LABEL)
                        payload["paper_trial"] = {"label": paper_trials.LABEL, "ticket": paper_trials.BY_FAMILY[idea.family].ticket}
                    if not test and not trial and event.type in ENTRY_TYPES and idea.kind == "OPTION" and idea.stop is not None:   # owner 7 Nov: levels are the plan; on the alert, the card and the message
                        exit_line = exit_plan_line(list(idea.targets or ()), float(idea.stop), idea.exit_state.get(HOLD_UNTIL))
                        lines.append(exit_line)
                        message = f"{message}\n{exit_line}"
                    if lines:
                        payload[IDEA_LINES_KEY] = lines
                    created.append(self.inbox.accept_in(
                        conn, event_id=event.event_id, source="REPLAY" if test else "IDEAS",
                        category=category,
                        title=f"{prefix}{event.type.replace('_', ' ')} · {subject}{note}", message=message,
                        payload=payload, symbol=idea.symbol, event_at=event.at.isoformat(), **extra))
        if triggered:
            from ideas import aiad_validation  # advisory only; never affects the idea or its alert
            for payload, event in triggered:
                aiad_validation.submit_idea(self, payload, event)
        return created

    def record_lane_idea(self, conn: sqlite3.Connection, idea: Idea, detected: datetime) -> bool:
        """T-3266: the options alert lane's idea and its opening event, inside the lane's own transaction (``conn``):
        no screen, no hold, no filter. Its later events (target, stop, exit) come from its stored levels (own_levels_open
        lists every idea the lane logged). False when the idea is already stored (the lane's duplicate rule)."""
        if conn.execute("SELECT 1 FROM ideas WHERE idea_id=?", (idea.idea_id,)).fetchone() is not None:
            return False
        from ideas import rule_version
        from shared.observability import provenance
        prov = provenance.stamp(self.data_source)
        try:
            version = rule_version.versions().get(idea.family, f"UNVERSIONED:{idea.family}")
        except Exception:  # noqa: BLE001 - T-1890: stamped UNVERSIONED with the family, never a failed write
            version = f"UNVERSIONED:{idea.family}"
        now = detected.isoformat()
        conn.execute("INSERT INTO ideas VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (idea.idea_id, self.mode, idea.kind, idea.symbol, idea.side, idea.family, idea.horizon, idea.status,
                      idea.opened_session.isoformat(), idea.entry_at.isoformat(), now, _json(idea_payload(idea))))
        for event in idea.events:
            conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message,"
                         " bar_time, detected_at, code_commit, config_id, data_source, rule_version)"
                         " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (event.event_id, idea.idea_id, self.mode, event.type, event.at.isoformat(), event.price,
                          _json(event.detail), str(event.detail.get("words") or event.type), event.at.isoformat(), now,
                          prov["code_commit"], prov["config_id"], prov["data_source"], version))
        self._note(conn, "new_idea", [idea.idea_id], status=idea.status)
        return True

    @staticmethod
    def _derivation_versions(conn: sqlite3.Connection, ideas: list[Idea], rule_versions: dict, code_commit,
                             now: str) -> dict[str, str]:
        """T-1729: {family: when its current (rule_version, code_commit) first saved in this store}, recording the
        version on its first save (``now``) for every family of this call."""
        commit = str(code_commit or "unknown")
        out: dict[str, str] = {}
        for family in sorted({i.family for i in ideas}):
            version = rule_versions.get(family, f"UNVERSIONED:{family}")
            conn.execute("INSERT OR IGNORE INTO idea_derivation_versions (family, rule_version, code_commit,"
                         " first_saved_at) VALUES (?,?,?,?)", (family, version, commit, now))
            row = conn.execute("SELECT first_saved_at FROM idea_derivation_versions WHERE family=? AND rule_version=?"
                               " AND code_commit=?", (family, version, commit)).fetchone()
            out[family] = row["first_saved_at"]
        return out

    def _log_notify(self, conn: sqlite3.Connection, idea: Idea, event, why: dict | None) -> None:
        """Record whether a new event reached the inbox (``why`` None) or which rule kept it out. ENTRY events go to
        idea_notify_log; a silenced follow-up (target, stop, exit, ...) is logged with its rule."""
        if event.type not in ENTRY_TYPES:
            if why is not None:
                _log.info("idea_followup_silenced idea_id=%s event_id=%s type=%s reason=%s owner=%s", idea.idea_id,
                          event.event_id, event.type, why.get("reason"), why.get("owner") or "-")
            return
        try:
            conn.execute("INSERT OR IGNORE INTO idea_notify_log (event_id, idea_id, mode, session, type, segment, family,"
                         " at, shown, reason, cap) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                         (event.event_id, idea.idea_id, self.mode, event.at.astimezone(IST).date().isoformat(),
                          event.type, "FNO" if idea.kind == "OPTION" else "STOCK", idea.family,
                          event.at.astimezone(IST).isoformat(), 0 if why else 1,
                          (why or {}).get("reason"), (why or {}).get("cap")))
        except sqlite3.Error:   # visibility aid only: never blocks saving an idea or routing its alert
            _log.warning("idea_notify_log_failed event_id=%s", event.event_id, exc_info=True)

    def _live_entries(self, conn: sqlite3.Connection, idea: Idea) -> list[dict]:
        """The stored live option ideas of this mode and session on this idea's underlying and CE / PE whose ENTRY reached
        the inbox (idea_notify_log, in save order), newest last, without the idea itself: {idea_id, status, family, side,
        at, contract, held}. Unreadable: []."""
        ended = sorted(IDEA_TERMINAL_STATUS)
        try:
            rows = conn.execute(
                "SELECT n.idea_id, n.at, i.status, i.family, i.side, i.payload_json, e.detail_json FROM idea_notify_log n"
                " JOIN ideas i ON i.idea_id = n.idea_id LEFT JOIN idea_events e ON e.event_id = n.event_id"
                f" WHERE n.mode=? AND n.session=? AND n.shown=1 AND i.symbol=? AND i.kind='OPTION'"
                f" AND n.type IN ({','.join('?' * len(ENTRY_TYPES))}) AND i.status NOT IN ({','.join('?' * len(ended))})"
                " ORDER BY n.rowid",
                (self.mode, idea.opened_session.isoformat(), idea.symbol, *ENTRY_TYPES, *ended)).fetchall()
        except sqlite3.Error:
            _log.warning("idea_live_entries_read_failed idea_id=%s", idea.idea_id, exc_info=True)
            return []
        option_type = (idea.contract or {}).get("option_type")
        out: list[dict] = []
        for row in rows:
            try:
                contract = json.loads(row["payload_json"] or "{}").get("contract") or {}
            except (TypeError, ValueError, AttributeError):
                continue
            if row["idea_id"] != idea.idea_id and contract.get("option_type") == option_type:
                out.append({"idea_id": row["idea_id"], "status": row["status"], "family": row["family"],
                            "side": row["side"], "at": row["at"], "contract": contract,
                            "held": '"backtest_hold"' in (row["detail_json"] or "")})
        return out

    def _live_contract_holder(self, conn: sqlite3.Connection, idea: Idea, replaced: list[str], holds: dict,
                              live_pass: bool) -> dict | None:
        """T-1352 / T-3110: the live idea of the same family on the exact contract of this new option idea, else None
        (create it). It holds the idea only when its ENTRY reached the inbox first; a held entry competes only with held
        ones. An idea attached once stays attached for the session. Only a live pass is judged (replay builders and
        fixtures save with no ``live_session``). The ids this idea replaces never hold it: they were withdrawn."""
        if idea.kind != "OPTION" or not isinstance(idea.contract, dict) or paper_trials.is_trial(idea.family):
            return None   # T-2960: a forward paper trial is its own measured rule: never attached
        try:
            known = conn.execute("SELECT owner_idea_id FROM idea_contract_attachments WHERE idea_id=? AND mode=?",
                                 (idea.idea_id, self.mode)).fetchone()
        except sqlite3.Error:   # unreadable: create the idea
            _log.warning("idea_contract_holder_read_failed idea_id=%s", idea.idea_id, exc_info=True)
            return None
        if known is not None:
            return {"idea_id": known["owner_idea_id"], "status": None}
        if not live_pass:
            return None
        held = any(e.event_id in holds for e in idea.events if e.type in ENTRY_TYPES)
        symbol = idea.contract.get("tradingsymbol")
        for row in self._live_entries(conn, idea):
            if (row["family"] == idea.family and row["idea_id"] not in replaced and row["held"] == held
                    and symbol and row["contract"].get("tradingsymbol") == symbol):
                return row
        return None

    def _agreeing_line(self, conn: sqlite3.Connection, idea: Idea) -> str | None:
        """T-3110 (owner 6 Nov 2026; evidence: 85 ideas this rule silenced, +0.146 R, no worse than those shown): the plain
        line of an option idea that another live idea already alerted on the same underlying and CE / PE, naming it. A
        label only: two ideas agreeing is said, never scored."""
        if idea.kind != "OPTION" or not isinstance(idea.contract, dict):
            return None
        from ideas.ideas.card_readiness import type_label
        others = [r for r in self._live_entries(conn, idea) if r["side"] == idea.side]
        if not others:
            return None
        first = others[0]
        name = first["contract"].get("label") or first["contract"].get("tradingsymbol") or idea.symbol
        more = f" and {len(others) - 1} more" if len(others) > 1 else ""
        return (f"Another idea type agrees: {type_label((first['family'], first['side'], 'OPTION'))} on {name}, "
                f"since {clk.ist_hhmm(datetime.fromisoformat(first['at']))}{more}")

    def _not_offered(self, conn: sqlite3.Connection, idea: Idea, event, reason: str, why: str,
                     at: datetime | None = None) -> dict | None:
        """T-3110 (owner 6 Nov 2026: data-safety drops no longer vanish): an event a data-safety rule keeps from being an
        entry (``reason``: levels_invalid, contract_refused, sell_not_offered, replayed, missed_ended) raises ONE info row
        per idea and reason, saying why: ALERT_ONLY, kind NOT_OFFERED (no tier names it, so INFO: no sound, no banner, and
        an old bar never rings), never approvable. ``at``: when it is reported, for an event of an earlier day. Returns
        the new inbox row, or None when this idea already said so."""
        event_id = stable_id(idea.idea_id, NOT_OFFERED_EVENT, reason)
        if conn.execute("SELECT 1 FROM notification_inbox WHERE event_id=?", (event_id,)).fetchone() is not None:
            return None
        subject = (idea.contract or {}).get("label") or idea.symbol
        when = (at or event.at).astimezone(IST)
        message = "\n".join([f"Not offered: {subject}", f"{why}.", "Information only: it cannot be acted on.",
                             f"{when:%d %b %Y %H:%M IST}"])
        payload = {"idea_id": idea.idea_id, "event_type": NOT_OFFERED_EVENT, "entry_event": event.type, "price": event.price,
                   "detail": {"reason": reason, "why": why, "bar_time": event.at.isoformat()}, "mode": "ALERT",
                   "kind": idea.kind, "symbol": idea.symbol, "side": idea.side, "contract": idea.contract}
        return self.inbox.accept_in(conn, event_id=event_id, source="IDEAS",
                                    category="OPTION_IDEA" if idea.kind == "OPTION" else "STOCK_IDEA",
                                    title=f"NOT OFFERED · {subject}", message=message, payload=payload,
                                    symbol=idea.symbol, event_at=when.isoformat(), status=ALERT_ONLY)

    def _attach(self, conn: sqlite3.Connection, idea: Idea, holder: dict, now: str) -> None:
        """T-1352: record ``idea`` (not created) against the idea that holds its contract; its entry events are logged
        in idea_notify_log with ATTACHED_REASON so GET /monitor ``silenced`` and why_quiet still see the lane fire."""
        owner = holder["idea_id"]
        first, last = (idea.events[0], idea.events[-1]) if idea.events else (None, None)
        label = (idea.contract or {}).get("label") or idea.symbol
        row = (idea.idea_id, self.mode, idea.opened_session.isoformat(), owner, idea.family, idea.symbol, label,
               first.type if first else None, first.at.isoformat() if first else None,
               last.type if last else None, last.at.isoformat() if last else None, len(idea.events), now)
        added = conn.execute("INSERT OR IGNORE INTO idea_contract_attachments (idea_id, mode, session, owner_idea_id,"
                             " family, symbol, label, first_type, first_at, last_type, last_at, events, recorded_at)"
                             " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", row).rowcount
        if not added:
            conn.execute("UPDATE idea_contract_attachments SET last_type=?, last_at=?, events=? WHERE idea_id=? AND mode=?"
                         " AND events < ?", (row[9], row[10], len(idea.events), idea.idea_id, self.mode,
                                             len(idea.events)))
        else:
            _log.info("idea_contract_attached idea_id=%s family=%s symbol=%s owner=%s owner_status=%s", idea.idea_id,
                      idea.family, label, owner, holder.get("status") or "-")
            self._note(conn, "idea_state_changed", [owner])
        self.last_save.setdefault("attached", []).append({"idea_id": idea.idea_id, "owner": owner})
        for event in idea.events:
            if event.type in ENTRY_TYPES:
                self._log_notify(conn, idea, event, {"reason": ATTACHED_REASON, "cap": None, "owner": owner})

    def attached_ids(self, session: date) -> set[str]:
        """T-1352: ids of the derived ideas attached to another idea's contract this session (never created). The
        ideas pass leaves them out of its budget and duplicate rule, so a never-created idea takes no slot."""
        with self.connect() as conn:
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='idea_contract_attachments'"
                            ).fetchone() is None:
                return set()
            return {r["idea_id"] for r in conn.execute(
                "SELECT idea_id FROM idea_contract_attachments WHERE mode=? AND session=?", (self.mode, session.isoformat()))}

    def open_ids_before(self, session: date) -> frozenset[str]:
        """T-3013: ids of the stored ideas opened before ``session`` that have not ended (status not in
        IDEA_TERMINAL_STATUS). Only these past-session ideas can still get a new event from a live save: any other
        past-session derivation is skipped (never stored, T-365) or frozen (TERMINAL, history_check). T-1491: an idea on
        its own stored levels is left out too: no derivation of it is saved, whichever pass makes one."""
        terminal = sorted(IDEA_TERMINAL_STATUS)
        with self.connect() as conn:
            return frozenset(r["idea_id"] for r in conn.execute(
                f"SELECT idea_id FROM ideas WHERE opened_session<? AND status NOT IN ({','.join('?' * len(terminal))})"
                " AND idea_id NOT IN (SELECT idea_id FROM idea_own_levels)", (session.isoformat(), *terminal)))

    def _reentry_after_stop(self, conn: sqlite3.Connection, idea: Idea) -> dict | None:
        """T-1351: the latest earlier idea of this session on the same contract (stock: symbol and side; option: the
        underlying, side and CE / PE) that ended at its stop before this idea's first event, as a plain fact with its
        result per lot (per share for a stock), else None. A label only; nothing is suppressed."""
        if not idea.events:
            return None
        since = idea.events[0].at
        option_type = (idea.contract or {}).get("option_type") if idea.kind == "OPTION" else None
        try:
            rows = conn.execute(
                f"SELECT idea_id, payload_json FROM ideas WHERE mode=? AND opened_session=? AND symbol=? AND kind=?"
                f" AND side=? AND idea_id<>? AND status IN ({','.join('?' * len(IDEA_TERMINAL_STATUS))})",
                (self.mode, idea.opened_session.isoformat(), idea.symbol, idea.kind, idea.side, idea.idea_id,
                 *sorted(IDEA_TERMINAL_STATUS))).fetchall()
            best = None
            for row in rows:
                payload = json.loads(row["payload_json"] or "{}")
                contract = payload.get("contract") or {}
                if option_type is not None and contract.get("option_type") != option_type:
                    continue
                events = conn.execute("SELECT type, at, price FROM idea_events WHERE idea_id=? AND void_reason IS NULL"
                                      " ORDER BY at, rowid", (row["idea_id"],)).fetchall()
                entry = next((e for e in events if e["type"] in ("ACTIVATED", "NEW_IDEA")), None)
                stop = next((e for e in events if e["type"] in STOP_HIT_KINDS), None)
                if entry is None or stop is None or stop["price"] is None or entry["price"] is None:
                    continue
                stop_at = datetime.fromisoformat(stop["at"])
                if stop_at > since or (best is not None and stop_at <= best[0]):
                    continue
                best = (stop_at, row["idea_id"], payload, entry, stop)
        except (sqlite3.Error, TypeError, ValueError):   # a label only: unreadable history never blocks saving
            _log.warning("idea_reentry_read_failed idea_id=%s", idea.idea_id, exc_info=True)
            return None
        if best is None:
            return None
        stop_at, first_id, payload, entry, stop = best
        sign = 1 if idea.side == "BUY" else -1
        lot = int((payload.get("contract") or {}).get("lot_size") or 0) if idea.kind == "OPTION" else 0
        points = round(sign * (float(stop["price"]) - float(entry["price"])), 2)
        rupees = round(points * lot, 2) if lot else None
        unit = "per lot" if lot else "per share"
        amount = rupee_price(abs(rupees if rupees is not None else points))
        result = f"{amount} {'loss' if points < 0 else 'gain'} {unit} on the first"
        hhmm = clk.ist_hhmm(stop_at)
        return {"idea_id": first_id, "family": payload.get("family"),
                "label_first": (payload.get("contract") or {}).get("label") or payload.get("symbol"),
                "stop_event": stop["type"], "stop_at": stop["at"], "stop_hhmm": hhmm, "entry": entry["price"],
                "exit": stop["price"], "points": points, "lot_size": lot or None, "rupees_per_lot": rupees,
                "label": f"RE-ENTRY after stop at {hhmm} ({result})"}

    _CONTRACT_WRITE_GAP_S = 300   # a VALID check is re-recorded at most every 5 minutes per contract

    def remember_valid_contract(self, symbol: str, token: int, session: date, reason: str) -> None:
        key, now = (symbol, int(token), session.isoformat()), clk.now()
        seen = self.__dict__.setdefault("_contract_written", {})
        if key in seen and (now - seen[key]).total_seconds() < self._CONTRACT_WRITE_GAP_S:
            return
        with self.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO contract_checks VALUES (?,?,?,?,?)", (*key, reason, now.isoformat()))
        seen[key] = now
        self.__dict__.get("_contract_read", {}).pop(key, None)   # T-262: the next read sees this write

    _CONTRACT_READ_TTL_S = 2.0   # T-262: one GET /monitor asks for the same contracts hundreds of times

    def last_valid_contract(self, symbol: str, token: int, session: date) -> dict | None:
        """The kept VALID check of today, or None. T-262: while the catalogue is not loaded, every contract check of one
        /monitor read lands here (600+ calls, a new SQLite connection each); answers are reused for 2 s per contract,
        and a write by this store replaces its own entry at once."""
        found = self.last_valid_contracts([(symbol, token)], session).get((symbol, int(token)))
        return dict(found) if found else None

    def last_valid_contracts(self, contracts, session: date) -> dict[tuple[str, int], dict | None]:
        """T-1680: last_valid_contract for many (symbol, token) pairs of one session in ONE SQLite read (the ideas list
        checked 400 contracts with a new connection each, ~130 ms a read). Same memo and answers as the single read:
        {(symbol, token): {reason, at, at_hhmm} | None}."""
        day, mark = session.isoformat(), clk.monotonic()
        memo = self.__dict__.setdefault("_contract_read", {})
        out: dict[tuple[str, int], dict | None] = {}
        missing: set[tuple[str, int]] = set()
        for symbol, token in contracts:
            pair = (symbol, int(token))
            hit = memo.get((*pair, day))
            if hit is not None and mark - hit[0] < self._CONTRACT_READ_TTL_S:
                out[pair] = hit[1]
            else:
                missing.add(pair)
        if missing:
            symbols = sorted({s for s, _ in missing})
            rows = []
            with self.connect() as conn:
                for start in range(0, len(symbols), 500):
                    chunk = symbols[start:start + 500]
                    rows += conn.execute("SELECT tradingsymbol, instrument_token, reason, checked_at FROM contract_checks"
                                         f" WHERE session=? AND tradingsymbol IN ({','.join('?' * len(chunk))})",
                                         (day, *chunk)).fetchall()
            kept = {(r["tradingsymbol"], int(r["instrument_token"])): r for r in rows}
            if len(memo) + len(missing) > 5000:
                memo.clear()
            for pair in missing:
                row = kept.get(pair)
                found = None if row is None else {"reason": row["reason"], "at": row["checked_at"],
                                                  "at_hhmm": clk.ist_hhmm(datetime.fromisoformat(row["checked_at"]))}
                memo[(*pair, day)] = (mark, found)
                out[pair] = found
        return {pair: (dict(found) if found else None) for pair, found in out.items()}

    def notify_summary(self, session: date) -> dict:
        """Today's entry ideas shown vs kept out of the inbox, by rule and segment (GET /monitor ``silenced``).
        Read-only; counts start with the first pass after idea_notify_log existed."""
        day = session.isoformat()
        with self.connect() as conn:
            rows = conn.execute("SELECT segment, shown, reason, cap, at FROM idea_notify_log WHERE mode=? AND session=?"
                                " ORDER BY at", (self.mode, day)).fetchall()
        out = {"session": day, "total": 0, "shown": 0, "by_reason": {}, "by_segment": {}}
        for row in rows:
            seg = out["by_segment"].setdefault(row["segment"], {"shown": 0, "silenced": 0, "by_reason": {},
                                                               "budget_cap": None, "budget_full_at": None})
            if row["shown"]:
                out["shown"] += 1
                seg["shown"] += 1
                continue
            reason = row["reason"] or "unknown"
            out["total"] += 1
            seg["silenced"] += 1
            out["by_reason"][reason] = out["by_reason"].get(reason, 0) + 1
            seg["by_reason"][reason] = seg["by_reason"].get(reason, 0) + 1
            if reason == "session_budget":
                seg["budget_cap"] = row["cap"] if row["cap"] is not None else seg["budget_cap"]
                seg["budget_full_at"] = seg["budget_full_at"] or row["at"]   # first event refused for the budget
        # alert-flow audit 9 Oct 2026: the kept-out entries themselves (newest first, bounded), each with its rule, so the
        # desk can list them for review instead of a bare count. Read-only.
        from ideas.alerts.alert_filter import reason_words
        out["reason_words"] = {r: reason_words(r) for r in out["by_reason"] if reason_words(r)}   # T-3200: the filter's reasons in plain words, one table
        out["items"] = []
        with self.connect() as conn:
            # T-1352: an idea attached to another's contract was never created: its name comes from the attachment
            kept = conn.execute("SELECT n.event_id, n.idea_id, n.type, n.segment, n.family, n.at, n.reason, n.cap,"
                                " COALESCE(i.symbol, a.symbol) AS symbol, i.payload_json, a.label AS attached_label,"
                                " a.owner_idea_id FROM idea_notify_log n LEFT JOIN ideas i ON i.idea_id = n.idea_id"
                                " LEFT JOIN idea_contract_attachments a ON a.idea_id = n.idea_id AND a.mode = n.mode"
                                " WHERE n.mode=? AND n.session=? AND n.shown=0 ORDER BY n.at DESC, n.event_id"
                                " LIMIT ?", (self.mode, day, self.KEPT_ITEMS_LIMIT)).fetchall()
        for row in kept:
            label = None
            try:
                label = ((json.loads(row["payload_json"]) if row["payload_json"] else {}).get("contract") or {}).get("label")
            except (TypeError, ValueError):
                label = None
            item = {"event_id": row["event_id"], "idea_id": row["idea_id"], "type": row["type"],
                    "segment": row["segment"], "family": row["family"], "at": row["at"],
                    "reason": row["reason"] or "unknown", "cap": row["cap"], "symbol": row["symbol"],
                    "label": label or row["attached_label"] or row["symbol"]}
            if row["owner_idea_id"]:
                item["owner"] = row["owner_idea_id"]
            out["items"].append(item)
        out["items_limit"] = self.KEPT_ITEMS_LIMIT
        return out

    KEPT_ITEMS_LIMIT = 50

    def _withdrawn_back(self, conn: sqlite3.Connection, ideas: list[Idea]) -> dict[str, str]:
        """T-1339: {successor id: the withdrawn id it replaces} over the WITHDRAWN staged ideas of the sessions of
        ``ideas`` (one query per call)."""
        sessions = sorted({i.opened_session.isoformat() for i in ideas if i.family in STAGED_FAMILIES})
        if not sessions:
            return {}
        families = sorted(STAGED_FAMILIES)
        rows = conn.execute(f"SELECT idea_id FROM ideas WHERE mode=? AND status=? AND family IN ({','.join('?' * len(families))})"
                            f" AND opened_session IN ({','.join('?' * len(sessions))})",
                            (self.mode, WITHDRAWN, *families, *sessions)).fetchall()
        return {successor_id(r["idea_id"]): r["idea_id"] for r in rows if not self._arbiter_withdrew(conn, r["idea_id"])}

    def _arbiter_withdrew(self, conn: sqlite3.Connection, idea_id: str) -> bool:
        """T-1353: the direction arbiter withdrew this idea (rule withdraw_older)."""
        from ideas.ideas.direction_arbiter import WITHDRAWN_OLDER
        if idea_id in getattr(self, "_arbiter_out_now", ()):
            return True
        try:
            return conn.execute("SELECT 1 FROM idea_direction_conflicts WHERE other_idea_id=? AND mode=? AND action=?"
                                " LIMIT 1", (idea_id, self.mode, WITHDRAWN_OLDER)).fetchone() is not None
        except sqlite3.Error:   # no table yet (older database before initialize): nothing was withdrawn by it
            return False

    def _direction_conflict(self, conn: sqlite3.Connection, idea: Idea, event, arbiter: dict, detected: datetime,
                            now: str, routable: bool) -> dict | None:
        """T-1353: the direction arbiter for one idea with a new entry event. The pair is found when the idea POSTS
        (IDEA / NEW_IDEA) while an opposite-direction idea on the same underlying is live the same session
        (direction_arbiter.LIVE_STATUSES), recorded once, and returned as a plain fact on every later entry event of
        the newer idea. The rule (``arbiter['rule']``, default off) acts only at the post of a routable entry:
        withdraw_older withdraws an older side still PENDING / APPROACHING (labelled; never an ACTIVE one);
        hold_newer shows the newer side's entries as information while the older side is live."""
        from ideas.ideas import direction_arbiter as da
        mine = da.direction(idea.kind, idea.side, idea.contract)
        if mine is None or paper_trials.is_trial(idea.family):   # T-2960: a paper trial takes no part in the arbiter
            return None
        rule = arbiter.get("rule", "off")
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT c.*, i.status AS live_status FROM idea_direction_conflicts c LEFT JOIN ideas i"
                " ON i.idea_id = c.other_idea_id WHERE c.idea_id=? AND c.mode=? ORDER BY c.other_since DESC",
                (idea.idea_id, self.mode))]
            if not rows and event.type in da.POST_TYPES:
                rows = self._record_conflicts(conn, idea, event, mine, rule, detected, now, routable)
        except (sqlite3.Error, TypeError, ValueError):   # a label only: unreadable history never blocks saving
            _log.warning("idea_direction_conflict_failed idea_id=%s", idea.idea_id, exc_info=True)
            return None
        if not rows:
            return None
        top = rows[0]
        status = top.get("live_status") or top.get("other_status")
        since = clk.ist_hhmm(datetime.fromisoformat(top["other_since"])) if top["other_since"] else None
        posted = clk.ist_hhmm(datetime.fromisoformat(top["idea_at"])) if top["idea_at"] else None
        holds_newer = top["action"] == da.HELD_NEWER and status in da.LIVE_STATUSES
        shown = top["action"] if top["action"] != da.HELD_NEWER or holds_newer else da.LABEL_ONLY
        return {"other_idea_id": top["other_idea_id"], "other_label": top["other_label"],
                "other_word": top["other_side"], "other_status": status, "other_since": top["other_since"],
                "idea_at": top["idea_at"], "pairs": len(rows), "rule": top["rule"], "action": top["action"],
                "holds_newer": holds_newer,
                "label": da.fact(top["idea_side"], top["other_side"], top["other_label"], since, posted, shown)}

    def live_ideas_today(self, session: date) -> list[dict]:
        """T-3093: today's live ideas, oldest first, for the exposure fact (direction_arbiter.exposure_of). Read only."""
        from ideas.ideas import direction_arbiter as da
        live = sorted(da.LIVE_STATUSES)
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT idea_id, kind, side, json_extract(payload_json, '$.contract.option_type') AS option_type FROM ideas"
                f" WHERE mode=? AND opened_session=? AND status IN ({','.join('?' * len(live))}) ORDER BY entry_at, idea_id",
                (self.mode, session.isoformat(), *live)).fetchall()
        return [dict(r) for r in rows]

    def my_signal_sides(self, session: date) -> dict[str, int]:
        """Today's My strategy signals by side, whatever became of them: a bought call long, a bought put short. Read only, a fact on the Desk."""
        with self.connect() as conn:
            rows = conn.execute("SELECT json_extract(payload_json, '$.contract.option_type') AS option_type, COUNT(*) AS n FROM ideas"
                                " WHERE mode=? AND opened_session=? AND family LIKE ? GROUP BY 1",
                                (self.mode, session.isoformat(), f"{my_strategies.FAMILY_PREFIX}%")).fetchall()
        found = {r["option_type"]: r["n"] for r in rows}
        return {"long": found.get("CE", 0), "short": found.get("PE", 0)}

    def _record_conflicts(self, conn: sqlite3.Connection, idea: Idea, event, mine: int, rule: str,
                          detected: datetime, now: str, routable: bool) -> list[dict]:
        """T-1353: record (once) every live opposite-direction idea on this idea's underlying when it posts, and apply
        the rule in force (default off: LABEL_ONLY)."""
        from ideas.ideas import direction_arbiter as da
        live = sorted(da.LIVE_STATUSES)
        found = conn.execute(
            f"SELECT idea_id, kind, side, status, family, payload_json FROM ideas WHERE mode=? AND opened_session=?"
            f" AND symbol=? AND idea_id<>? AND status IN ({','.join('?' * len(live))})",
            (self.mode, idea.opened_session.isoformat(), idea.symbol, idea.idea_id, *live)).fetchall()
        my_word = da.side_word(idea.kind, idea.contract, mine)
        my_label = (idea.contract or {}).get("label") or idea.symbol
        out = []
        for row in found:
            if paper_trials.is_trial(row["family"]):   # T-2960: a paper trial idea never holds or withdraws a card
                continue
            payload = json.loads(row["payload_json"] or "{}")
            other = da.direction(row["kind"], row["side"], payload.get("contract"))
            if other is None or other != -mine:
                continue
            ended = self._ended_now.get(row["idea_id"])
            if ended is not None and ended <= event.at:   # T-1725: lapsed before this post (same save, written later)
                continue
            first = conn.execute(f"SELECT MIN(at) AS at FROM idea_events WHERE idea_id=? AND void_reason IS NULL AND type"
                                 f" IN ({','.join('?' * len(da.SINCE_TYPES))})", (row["idea_id"], *da.SINCE_TYPES)).fetchone()
            since = first["at"] if first is not None else None
            action = da.LABEL_ONLY
            if routable and rule == "withdraw_older" and row["status"] in da.PENDING_STATUSES:
                if self._withdraw(conn, row["idea_id"], da.WITHDRAW_REASON, detected):
                    action = da.WITHDRAWN_OLDER
                    self._arbiter_out_now.add(row["idea_id"])
                    self.last_save.setdefault("arbiter_withdrawn", []).append(row["idea_id"])
            elif routable and rule == "hold_newer":
                action = da.HELD_NEWER
            rec = {"idea_id": idea.idea_id, "other_idea_id": row["idea_id"], "mode": self.mode,
                   "session": idea.opened_session.isoformat(), "symbol": idea.symbol, "idea_side": my_word,
                   "idea_label": my_label, "idea_at": event.at.isoformat(),
                   "other_side": da.side_word(row["kind"], payload.get("contract"), other),
                   "other_label": (payload.get("contract") or {}).get("label") or payload.get("symbol"),
                   "other_since": since, "other_status": row["status"], "rule": rule, "action": action,
                   "recorded_at": now}
            conn.execute(f"INSERT OR IGNORE INTO idea_direction_conflicts ({', '.join(rec)}) VALUES"
                         f" ({','.join('?' * len(rec))})", tuple(rec.values()))
            self._note(conn, "idea_state_changed", [row["idea_id"]])
            _log.info("idea_direction_conflict idea_id=%s other=%s symbol=%s rule=%s action=%s", idea.idea_id,
                      row["idea_id"], idea.symbol, rule, action)
            out.append({**rec, "live_status": WITHDRAWN if action == da.WITHDRAWN_OLDER else row["status"]})
        out.sort(key=lambda r: r["other_since"] or "", reverse=True)
        return out

    _UNSET = object()

    def _chain(self, conn: sqlite3.Connection, idea: Idea, back: dict[str, str],
               prior=_UNSET) -> tuple[Idea, dict | None, list[str]]:
        """T-1339: the one successor walk of a staged idea (T-361 / T-1293). Returns ``idea`` re-keyed past every
        WITHDRAWN id of its setup, the stored state of the id it lands on, and the withdrawn ids it replaces (oldest
        first; [] = not a successor). An idea that already carries a successor id (IdeasService._commit re-keys before
        budgeting through ``resolve_successors``) gets the same answer, so a setup is replaced at most once: the T-1293
        rule used to see such an idea as never replaced and withdrew it again on every disagreement (PRESTIGE x6)."""
        replaced: list[str] = []
        current = idea.idea_id
        while current in back and len(replaced) < 16:   # bounded: one successor per withdrawal of the same setup
            current = back[current]
            replaced.insert(0, current)
        if prior is self._UNSET:
            prior = self._stored_state(conn, [idea.idea_id]).get(idea.idea_id)
        for _ in range(8):
            if prior is None or prior["status"] != WITHDRAWN or self._arbiter_withdrew(conn, idea.idea_id):
                break   # T-1353: an idea the direction arbiter withdrew has no successor; it stays withdrawn
            replaced.append(idea.idea_id)
            idea = rekey_idea(idea, successor_id(idea.idea_id))
            prior = self._stored_state(conn, [idea.idea_id]).get(idea.idea_id)
        return idea, prior, replaced

    def resolve_successors(self, ideas: list[Idea]) -> list[Idea]:
        """T-1339: ``ideas`` with each staged one re-keyed past the withdrawn ids of its setup (``_chain``), so the
        notification budget and duplicate silencing decide on the id the idea is saved under."""
        if not any(i.family in STAGED_FAMILIES for i in ideas):
            return list(ideas)
        with self.connect() as conn:
            back = self._withdrawn_back(conn, ideas)
            return [self._chain(conn, i, back)[0] if i.family in STAGED_FAMILIES else i for i in ideas]

    @staticmethod
    def _profile_mark(details) -> str | None:
        for detail in details:
            mark = (detail.get(DERIVATION_KEY) or {}) if isinstance(detail, dict) else {}
            if isinstance(mark, dict) and mark.get("rvol_profile"):
                return mark["rvol_profile"]
        return None

    def _incomplete_derivation(self, conn: sqlite3.Connection, idea: Idea) -> bool:
        """T-1339: this pass derived ``idea`` without the volume profile and the stored idea of the same id was derived
        with it. A stored idea without the mark (stored before T-1339) or a pass with it keeps the T-361 rule."""
        if self._profile_mark(e.detail for e in idea.events) != "absent":
            return False
        details = []
        for row in conn.execute("SELECT detail_json FROM idea_events WHERE idea_id=? ORDER BY rowid", (idea.idea_id,)):
            try:
                details.append(json.loads(row["detail_json"] or "{}"))
            except ValueError:
                continue
        return self._profile_mark(details) == "present"

    def _shown_entry_idea(self, conn: sqlite3.Connection, replaced: list[str]) -> str | None:
        """T-1339: the newest of the ``replaced`` ideas whose ENTRY reached the owner (idea_notify_log shown), or None."""
        if not replaced:
            return None
        marks = ",".join("?" * len(replaced))
        rows = conn.execute(f"SELECT DISTINCT idea_id FROM idea_notify_log WHERE mode=? AND shown=1 AND idea_id IN ({marks})"
                            f" AND type IN ({','.join('?' * len(ENTRY_TYPES))})",
                            (self.mode, *replaced, *ENTRY_TYPES)).fetchall()
        shown = {r["idea_id"] for r in rows}
        return next((i for i in reversed(replaced) if i in shown), None)

    def _superseded_notice(self, idea: Idea, event, detected: datetime, ready_cfg: dict | None) -> bool:
        """T-2402 (live 2-4 Nov: 25 of 33 APPROACHING and 16 WATCHLIST notices 30-260 min after their bar, every one
        derived on the idea's FIRST save together with its later stage, e.g. ICICIGI APPROACHING 10:35 shown at 14:55
        with the 14:55 entry): an early notice (EARLY_NOTICE_TYPES) past the entry-age limit whose idea already holds a
        later stage in this same derivation is no longer a heads-up: the level it watched was crossed. It is stored
        as evidence (idea_events) and counted, never routed. A late notice that is still the idea's newest stage keeps
        the T-2402 LATE label. No limit readable (ready_cfg None): nothing is suppressed."""
        if event.type not in self.EARLY_NOTICE_TYPES or ready_cfg is None or event is idea.events[-1]:
            return False
        from ideas.ideas import card_readiness
        minutes = card_readiness.lateness_minutes(event.at, detected)
        if minutes is None or minutes <= ready_cfg["max_age_s"] / 60:
            return False
        later = idea.events[idea.events.index(event) + 1]
        self.last_save["late_notices_superseded"] = self.last_save.get("late_notices_superseded", 0) + 1
        _log.info("idea_late_notice_superseded idea_id=%s event=%s minutes=%.0f by=%s", idea.idea_id, event.type,
                  minutes, later.type)
        return True

    def _first_late_entry(self, conn: sqlite3.Connection, idea: Idea, event) -> bool:
        """T-1339: log this late entry with its rule; True when it is the idea's first (one alert per idea says so)."""
        posted = conn.execute("SELECT 1 FROM idea_notify_log WHERE mode=? AND idea_id=? AND reason='missed_entry' LIMIT 1",
                              (self.mode, idea.idea_id)).fetchone()
        self._log_notify(conn, idea, event, {"reason": "missed_entry", "cap": None})
        _log.warning("idea_entry_late idea_id=%s event=%s first=%s", idea.idea_id, event.type, posted is None)
        return posted is None

    def _levels_corrected_notice(self, conn: sqlite3.Connection, idea: Idea, event, subject: str,
                                 earlier: str) -> dict | None:
        """T-1339: the entry of the successor of the already shown ``earlier`` idea is logged with its rule; the first such
        entry of the idea posts ONE information row (ALERT_ONLY: alerts feed, never pending or approvable). Returns the
        new inbox row, or None."""
        reason = "levels_corrected"
        posted = conn.execute("SELECT 1 FROM idea_notify_log WHERE mode=? AND idea_id=? AND reason=? LIMIT 1",
                              (self.mode, idea.idea_id, reason)).fetchone()
        self._log_notify(conn, idea, event, {"reason": reason, "cap": None})
        _log.warning("idea_entry_not_offered idea_id=%s event=%s reason=%s earlier=%s", idea.idea_id, event.type,
                     reason, earlier)
        if posted is not None:
            return None
        when = event.at.astimezone(IST)
        stop, targets = event.detail.get("stop", idea.stop), event.detail.get("targets", idea.targets)
        message = "\n".join([
            f"Levels corrected: {subject}",
            f"This replaces the earlier idea {earlier}, withdrawn because a later pass on closed bars derived "
            "different levels for the same setup.",
            f"Corrected {event.type.replace('_', ' ').lower()} {when:%H:%M}: entry {rupee_price(event.price)}, stop {rupee_price(stop)}, "
            f"targets {', '.join(rupee_price(t) for t in targets or [])}.",
            "Information only: not a new entry. Do not act on the earlier entry alert.",
            f"{when:%d %b %Y %H:%M IST}"])
        payload = {"idea_id": idea.idea_id, "event_type": LEVELS_CORRECTED_EVENT, "entry_event": event.type,
                   "price": event.price, "detail": {"replaces": earlier, "entry_event": event.type, "stop": stop, "targets": targets},
                   "mode": "ALERT", "kind": idea.kind, "symbol": idea.symbol, "side": idea.side, "contract": idea.contract}
        return self.inbox.accept_in(conn, event_id=event.event_id, source="IDEAS",
                                    category="OPTION_IDEA" if idea.kind == "OPTION" else "STOCK_IDEA",
                                    title=f"LEVELS CORRECTED · {subject}", message=message, payload=payload,
                                    symbol=idea.symbol, event_at=when.isoformat(), status=ALERT_ONLY)

    def _withdraw(self, conn: sqlite3.Connection, idea_id: str, reason: str, at: datetime) -> bool:
        """Mark a stored non-terminal idea WITHDRAWN: append an IDEA_WITHDRAWN event with the reason (append-only
        evidence; nothing is deleted), lapse its still-pending inbox rows and post a not-approvable notice."""
        row = conn.execute("SELECT status, payload_json FROM ideas WHERE idea_id=?", (idea_id,)).fetchone()
        if row is None or row["status"] in IDEA_TERMINAL_STATUS:
            return False
        test = self.mode == "REPLAY"
        stamp = at.astimezone(IST).isoformat()   # 8 Oct: IST (+05:30) like every other event, never UTC (history read 07:21 for 12:51)
        payload = json.loads(row["payload_json"])
        payload["status"] = WITHDRAWN
        conn.execute("UPDATE ideas SET status=?, updated_at=?, payload_json=? WHERE idea_id=?",
                     (WITHDRAWN, stamp, _json(payload), idea_id))
        self._note(conn, "idea_state_changed", [idea_id], status=WITHDRAWN)
        stored = [r["event_id"] for r in conn.execute("SELECT event_id FROM idea_events WHERE idea_id=? ORDER BY rowid",
                                                      (idea_id,))]
        event_id = stable_id(idea_id, WITHDRAWAL_EVENT, len(stored))
        subject = (payload.get("contract") or {}).get("label") or payload.get("symbol")
        message = "\n".join([f"Alert withdrawn: {subject}", f"Reason: {reason}.",
                             "Do not act on the earlier entry alert for this idea; it is no longer a rule match.",
                             f"{at.astimezone(IST):%d %b %Y %H:%M IST}"])
        from ideas import rule_version
        from shared.observability import provenance
        prov = provenance.stamp(self.data_source)   # T-365
        family = payload.get("family")
        conn.execute("INSERT OR IGNORE INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message,"
                     " bar_time, detected_at, code_commit, config_id, data_source, rule_version)"
                     " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (event_id, idea_id, self.mode, WITHDRAWAL_EVENT, stamp, payload.get("entry") or 0.0,
                      _json({"reason": reason}), message, stamp, None if test else stamp, prov["code_commit"],
                      prov["config_id"], prov["data_source"], rule_version.rule_version(family)))   # files only (T-793)
        for earlier in stored:
            self.inbox.lapse(earlier, f"idea withdrawn: {reason}", by="idea withdrawal", conn=conn)
        # A visible notice (alerts feed), never approvable and never pending.
        self.inbox.accept_in(conn, event_id=event_id, source="REPLAY" if test else "IDEAS", category="OPTION_IDEA",
                             title=f"WITHDRAWN · {subject}", message=message,
                             payload={"idea_id": idea_id, "event_type": WITHDRAWAL_EVENT, "price": 0.0,
                                      "detail": {"reason": reason}, "mode": "TEST" if test else "ALERT",
                                      "kind": payload.get("kind"), "symbol": payload.get("symbol"),
                                      "side": payload.get("side"), "contract": payload.get("contract")},
                             symbol=payload.get("symbol"), event_at=stamp, status=ALERT_ONLY)
        _log.warning("idea_withdrawn idea_id=%s reason=%s", idea_id, reason)
        return True

    def withdraw_ideas(self, idea_ids, reason: str, at: datetime) -> list[str]:
        """Withdraw stored non-terminal ideas (T-361 H-002: their trigger is no longer found on closed bars)."""
        done = []
        with self.connect() as conn:
            for idea_id in sorted(set(idea_ids)):
                if self._withdraw(conn, idea_id, reason, at):
                    done.append(idea_id)
        return done

    def _contract_screen(self, ideas: list[Idea]) -> list[Idea]:
        """T-229: never create an idea on an EXPIRED or INVALID_CONTRACT contract. EXPIRED compares the contract
        expiry with the idea's own session (replay of past sessions is unaffected); INVALID_CONTRACT needs today's
        cached Kite list (live only). An idea already stored keeps updating, so its history is never cut short."""
        from ideas.contract_validity import NOT_LIVE, contract_check
        candidates = [i for i in ideas if i.contract]
        if not candidates:
            return ideas
        rows = None
        if self.mode == "LIVE" and self.catalogue_source is not None:
            try:
                rows, _ = self.catalogue_source()
            except Exception:
                rows = None
        ids = sorted({i.idea_id for i in candidates})
        stored: set[str] = set()
        with self.connect() as conn:
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                stored |= {r["idea_id"] for r in conn.execute(
                    f"SELECT idea_id FROM ideas WHERE idea_id IN ({','.join('?' * len(chunk))})"
                    " AND json_extract(payload_json, '$.contract') IS NOT NULL", chunk)}   # finding 1: no contract yet
        refused: set[str] = set()
        today = clk.now(IST).date()
        for idea in candidates:
            if idea.idea_id in stored:
                continue
            # the catalogue is today's list, so it only judges ideas of today's session
            day_rows = rows if rows is not None and idea.opened_session == today else None
            check = contract_check(idea.contract, day_rows, idea.opened_session)
            if check and (check["state"] in NOT_LIVE):
                refused.add(idea.idea_id)
                self.__dict__.setdefault("_contract_refused", []).append((idea, check["state"], check["reason"]))
                _log.warning("idea_contract_invalid idea_id=%s contract=%s state=%s reason=%s", idea.idea_id,
                             idea.contract.get("tradingsymbol"), check["state"], check["reason"])
        return [i for i in ideas if i.idea_id not in refused]

    # ── T-229 idea <-> position links (user bookkeeping; never an order) ──

    def create_link(self, item: dict, idea: dict | None, approved_at: str, lapse_at: str | None,
                    session: str) -> dict:
        """WAITING_ENTRY link for an approved inbox item. Idempotent per inbox event; an idea that already has an open
        (WAITING_ENTRY / ENTERED) link returns that link, so one idea never waits twice for the same contract."""
        payload = item.get("payload") or {}
        idea_id = payload.get("idea_id")
        contract = _link_contract(item, idea)
        link_id = sha256(item["event_id"].encode()).hexdigest()[:16]
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM idea_position_links WHERE inbox_event_id=?", (item["event_id"],)).fetchone()
            if row is None:
                row = conn.execute("SELECT * FROM idea_position_links WHERE idea_id=? AND state IN"
                                   " ('WAITING_ENTRY','ENTERED') ORDER BY approved_at LIMIT 1", (idea_id,)).fetchone()
            if row is not None:
                return self._link(row)
            history = [{"at": approved_at, "from": None, "to": "WAITING_ENTRY", "basis": None, "by": "person",
                        "note": f"approved inbox item {item['event_id']}"}]
            token = contract.get("instrument_token")
            conn.execute("INSERT INTO idea_position_links (link_id, idea_id, inbox_event_id, category, segment,"
                         " tradingsymbol, exchange, instrument_token, underlying, session, state, state_reason,"
                         " link_basis, position_id, approved_at, lapse_at, entered_at, closed_at, updated_at,"
                         " history_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (link_id, idea_id, item["event_id"], item["category"], contract["segment"],
                          contract.get("tradingsymbol"), contract["exchange"],
                          int(token) if token is not None else None,
                          contract["underlying"], session, "WAITING_ENTRY", "approved",
                          None, None, approved_at, lapse_at, None, None, approved_at, _json(history)))
            self._note(conn, "idea_state_changed", [idea_id], link_state="WAITING_ENTRY")
            log_monitoring(idea_id, contract.get("tradingsymbol"), None, "WAITING_ENTRY", "approved")
            return self._link(conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone())

    def insert_adopted_link(self, conn, item: dict, idea: dict, *, at: str, session: str,
                            position_id: str, reason: str) -> None:
        """Insert an after-entry link inside the approval transaction; never create an order."""
        payload = item.get("payload") or {}
        idea_id = payload.get("idea_id")
        contract = _link_contract(item, idea)
        if not idea_id or not contract.get("tradingsymbol") or not position_id:
            raise ValueError("Adoption needs an idea contract and open position")
        existing = conn.execute("SELECT link_id FROM idea_position_links WHERE position_id=? OR"
                                " (idea_id=? AND state IN ('WAITING_ENTRY','ENTERED')) LIMIT 1",
                                (position_id, idea_id)).fetchone()
        if existing is not None:
            raise ValueError("That position or idea is already linked")
        link_id = sha256(item["event_id"].encode()).hexdigest()[:16]
        history = [{"at": at, "from": None, "to": "ENTERED", "basis": "MANUAL", "by": "person",
                    "position_id": position_id, "note": reason[:300]}]
        token = contract.get("instrument_token")
        try:
            conn.execute("INSERT INTO idea_position_links (link_id, idea_id, inbox_event_id, category, segment,"
                         " tradingsymbol, exchange, instrument_token, underlying, session, state, state_reason,"
                         " link_basis, position_id, approved_at, lapse_at, entered_at, closed_at, updated_at,"
                         " history_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (link_id, idea_id, item["event_id"], item["category"], contract["segment"],
                          contract["tradingsymbol"], contract["exchange"],
                          int(token) if token is not None else None,
                          contract["underlying"], session, "ENTERED", reason[:300],
                          "MANUAL", position_id, at, None, at, None, at, _json(history)))
        except sqlite3.IntegrityError as exc:
            raise ValueError("That position or idea was linked by another request") from exc
        self._note(conn, "idea_state_changed", [idea_id], link_state="ENTERED")
        self._report_entry(conn, link_id)
        log_monitoring(idea_id, contract["tradingsymbol"], None, "ENTERED", "adopted after entry")

    def alerted_entry_cards(self, start_utc: str, end_utc: str, tradingsymbols: set[str]) -> list[dict]:
        """T-1338: the inbox entry cards MIA put up between ``start_utc`` and ``end_utc`` (received_at, UTC ISO) on these
        exact option contracts, oldest first. Rejected cards and replay rows quarantined into live are left out (the
        user said no / it was never a live alert). T-3110: so is a paper trial's labelled alert: a buy never links to a
        trial, so its ledger row stays as measured. Read-only."""
        if not tradingsymbols:
            return []
        symbols = sorted(tradingsymbols)
        with self.inbox.connect() as conn:
            visible = self.inbox._visible(conn, False)
            rows = conn.execute(
                "SELECT * FROM notification_inbox WHERE received_at >= ? AND received_at < ? AND status <> 'REJECTED'"
                " AND json_extract(payload_json, '$.paper_trial') IS NULL"
                f" AND json_extract(payload_json, '$.contract.tradingsymbol') IN ({','.join('?' * len(symbols))})"
                + (f" AND {visible}" if visible else "") + " ORDER BY received_at, rowid",
                (start_utc, end_utc, *symbols)).fetchall()
        return [self.inbox._row(row) for row in rows]

    def insert_alert_link(self, item: dict, idea: dict, *, position_id: str, at: str, session: str,
                          reason: str) -> dict | None:
        """T-1338: an ENTERED link made automatically (link_basis AUTO_ALERT) for the user's buy on the exact contract
        of an alerted idea; never an approval (approved_at stays NULL) and never an order. None when the card, the idea
        or the position already has a link (another writer won): nothing is overwritten."""
        payload = item.get("payload") or {}
        idea_id = payload.get("idea_id")
        contract = _link_contract(item, idea)
        if not idea_id or not contract.get("tradingsymbol") or not position_id:
            return None
        link_id = sha256(item["event_id"].encode()).hexdigest()[:16]
        history = [{"at": at, "from": None, "to": "ENTERED", "basis": AUTO_ALERT, "by": "auto-link (alert match)",
                    "position_id": position_id, "note": reason[:300]}]
        token = contract.get("instrument_token")
        with self.connect() as conn:
            if conn.execute("SELECT 1 FROM idea_position_links WHERE position_id=? OR idea_id=? OR inbox_event_id=?"
                            " LIMIT 1", (position_id, idea_id, item["event_id"])).fetchone() is not None:
                return None
            try:
                conn.execute("INSERT INTO idea_position_links (link_id, idea_id, inbox_event_id, category, segment,"
                             " tradingsymbol, exchange, instrument_token, underlying, session, state, state_reason,"
                             " link_basis, position_id, approved_at, lapse_at, entered_at, closed_at, updated_at,"
                             " history_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (link_id, idea_id, item["event_id"], item["category"], contract["segment"],
                              contract["tradingsymbol"], contract["exchange"],
                              int(token) if token is not None else None,
                              contract["underlying"], session, "ENTERED", reason[:300],
                              AUTO_ALERT, position_id, None, None, at, None, at, _json(history)))
            except sqlite3.IntegrityError:
                return None
            self._note(conn, "idea_state_changed", [idea_id], link_state="ENTERED")
            self._report_entry(conn, link_id)
            log_monitoring(idea_id, contract["tradingsymbol"], None, "ENTERED", "linked automatically (alert match)")
            return self._link(conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone())

    def link(self, link_id: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone()
        return self._link(row) if row else None

    def links(self, states: tuple[str, ...] | None = None, session: str | None = None,
              idea_ids: list[str] | None = None) -> list[dict]:
        where, params = [], []
        if states:
            where.append(f"state IN ({','.join('?' * len(states))})")
            params += list(states)
        if session:
            where.append("session=?")
            params.append(session)
        if idea_ids is not None:
            if not idea_ids:
                return []
            where.append(f"idea_id IN ({','.join('?' * len(idea_ids))})")
            params += list(idea_ids)
        with self.connect() as conn:   # T-2673: one sqlite3 step (sqlite_rows; 49 links 1 -> 130 ms beside a busy thread)
            rows = rows_at_once(conn, "idea_position_links", self._schema.names(conn, "idea_position_links"),
                                where=" AND ".join(where), params=params, order="approved_at, link_id")
        return [self._link(r) for r in rows]

    def transition_link(self, link_id: str, to: str, *, only_from: tuple[str, ...], reason: str, at: str,
                        basis: str | None = None, position_id: str | None = None, clear_position: bool = False,
                        by: str = "system", close_kind: str | None = None) -> dict:
        """One audited state change. Raises KeyError (unknown link) or ValueError (wrong state, or the position is
        already linked elsewhere). The history keeps every transition, including the position an unlink removed."""
        if to not in LINK_STATES:
            raise ValueError(f"Unknown link state {to}")
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone()
            if row is None:
                raise KeyError(link_id)
            if row["state"] not in only_from:
                raise ValueError(f"Link is {row['state']}")
            if position_id is not None:
                other = conn.execute("SELECT link_id FROM idea_position_links WHERE position_id=? AND link_id<>?",
                                     (position_id, link_id)).fetchone()
                if other is not None:
                    raise ValueError("That position is already linked to another idea")
            history = json.loads(row["history_json"] or "[]")
            history.append({"at": at, "from": row["state"], "to": to, "basis": basis, "note": reason[:300], "by": by,
                            "position_id": position_id if position_id is not None else row["position_id"]})
            keep = None if clear_position else (position_id if position_id is not None else row["position_id"])
            # T-412 (a): the SELECT above is not in a write transaction, so another writer (the user's skip / unlink on
            # the event loop, auto-link or the lapse sweep in a worker thread, another process) can change this row in
            # between. The UPDATE applies only if the row is still exactly what was read (same state and history), and
            # the position is still unlinked elsewhere; otherwise nothing is written and the caller gets ValueError,
            # so an auto-link can never overwrite the user's skip.
            moved = conn.execute(
                "UPDATE idea_position_links SET state=?, state_reason=?, link_basis=?, position_id=?,"
                " entered_at=?, closed_at=?, updated_at=?, history_json=?, close_kind=? WHERE link_id=? AND state=?"
                " AND history_json IS ? AND (? IS NULL OR NOT EXISTS (SELECT 1 FROM idea_position_links o"
                " WHERE o.position_id=? AND o.link_id<>?))",
                (to, reason[:300], None if clear_position else (basis or row["link_basis"]), keep,
                 at if to == "ENTERED" else (None if clear_position else row["entered_at"]),
                 at if to in ("CLOSED", "SKIPPED", "LAPSED") else (None if to == "ENTERED" else row["closed_at"]),
                 at, _json(history),
                 # T-1038: set when the link closes; a re-entry clears it
                 close_kind if to == "CLOSED" else (None if to == "ENTERED" else row["close_kind"]),
                 link_id, row["state"], row["history_json"], position_id, position_id, link_id)).rowcount
            if moved != 1:
                now = conn.execute("SELECT state FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone()
                if now is None:
                    raise KeyError(link_id)
                if now["state"] == row["state"] and position_id is not None:
                    raise ValueError("That position is already linked to another idea")
                raise ValueError(f"Link is {now['state']} (changed while this request ran)")
            self._note(conn, "idea_state_changed", [row["idea_id"]], link_state=to)
            if to == "ENTERED":
                self._report_entry(conn, link_id)
            log_monitoring(row["idea_id"], row["tradingsymbol"], row["state"], to, reason)
            return self._link(conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone())

    def _report_entry(self, conn: sqlite3.Connection, link_id: str) -> None:
        """T-1041 (AT-7): every move of a link to ENTERED (auto-link, alert match, "I took this", adoption) reports the
        ENTRY_DETECTED fact to the one alert service, in the same transaction as the link (as inbox rows do)."""
        from ideas.alerts import service as alert_service
        if self.mode != "LIVE" or not alert_service.has_tables(conn):
            return
        row = conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone()
        alert_service.report_entry_detected_in(conn, dict(row), bus=self.change_bus)

    def set_link_attribution(self, link_id: str, state: str, *, expected_position_id: str,
                             at: str, note: str = "") -> dict:
        """Explicit user classification; contract matching never calls this method.

        Reuse the existing append-only link audit history. No schema migration or
        change to the original idea/event evidence is needed.
        """
        if state not in {"UNCONFIRMED", "CONFIRMED_IDEA", "INDEPENDENT"}:
            raise ValueError("Unknown attribution state")
        note = note.strip()[:300]
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone()
            if row is None:
                raise KeyError(link_id)
            if (not row["position_id"] or row["position_id"] != expected_position_id
                    or row["state"] not in {"ENTERED", "CLOSED"}):
                raise ValueError("The linked position changed or is not entered")
            current = self._link(row)
            attribution = current["attribution"]
            if attribution.get("source") == "USER" and attribution["state"] == state and attribution.get("note") == note:
                return current
            history = current["history"]
            history.append({"type": "IDEA_ATTRIBUTION", "state": state, "at": at,
                            "position_id": expected_position_id, "note": note, "by": "person"})
            conn.execute("UPDATE idea_position_links SET history_json=?, updated_at=? WHERE link_id=?",
                         (_json(history), at, link_id))
            self._note(conn, "idea_state_changed", [row["idea_id"]], attribution=state)
            return self._link(conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone())

    @staticmethod
    def _link(row: sqlite3.Row) -> dict:
        item = dict(row)
        item["history"] = json.loads(item.pop("history_json") or "[]")
        attribution = {"state": "UNCONFIRMED", "source": "MATCH_ONLY", "at": None, "note": None}
        for event in item["history"]:
            # A fresh association starts unconfirmed even when it reuses a prior position ID.
            if event.get("to") in {"WAITING_ENTRY", "ENTERED"}:
                attribution = {"state": "UNCONFIRMED", "source": "MATCH_ONLY", "at": None, "note": None}
            if event.get("type") == "IDEA_ATTRIBUTION" and event.get("position_id") == item.get("position_id"):
                attribution = {"state": event["state"], "source": "USER", "at": event["at"], "note": event.get("note")}
        item["attribution"] = attribution
        # positions a person unlinked from this idea are never auto-linked to it again
        item["unlinked_positions"] = sorted({h["position_id"] for h in item["history"]
                                             if h.get("from") == "ENTERED" and h.get("to") == "WAITING_ENTRY"
                                             and h.get("position_id")})
        return item

    def backtest_screen(self, ideas: list[Idea]):
        """T-225: the gate's verdicts for the new entry events and, only when risk.yaml backtest_gate.mode is
        enforce or enforce_negative (T-1357), which new events are held (``backtest_gate.holds_for``). Read-only. In off / advisory the holds are
        empty, so saving and routing are exactly the Batch 2 path."""
        from ideas.ideas import backtest_gate
        verdicts = self._backtest_verdicts(ideas)
        try:
            settings = backtest_gate.load_settings()
        except Exception:
            # T-889: an unreadable risk.yaml fails CLOSED (enforce_mode's last known mode, or enforce if never read):
            # new entry events without an ELIGIBLE verdict are held, never released by a config read error
            settings = backtest_gate.fallback_settings() if backtest_gate.enforce_mode() else None
        if settings is None or not backtest_gate.enforce_mode(settings):
            return backtest_gate.Screen(False, verdicts)
        known, stored = self._stored_gate(ideas)
        holds, held = backtest_gate.holds_for(ideas, verdicts, stored, known, backtest_gate.gated_events(settings),
                                              str(settings["gate"].get("mode") or "enforce"))   # T-1357
        return backtest_gate.Screen(True, verdicts, holds, held)

    def _stored_gate(self, ideas: list[Idea]) -> tuple[set[str], dict[str, dict]]:
        """Saved event ids of these ideas and the verdicts frozen into their detail. A read failure returns nothing
        saved, so every entry event counts as new: its verdict (or EVALUATION_ERROR) then decides, never a pass."""
        known: set[str] = set()
        stored: dict[str, dict] = {}
        try:
            ids = sorted({i.idea_id for i in ideas})
            with self.connect() as conn:
                for start in range(0, len(ids), 500):
                    chunk = ids[start:start + 500]
                    for row in conn.execute("SELECT event_id, detail_json FROM idea_events WHERE idea_id IN "
                                            f"({','.join('?' * len(chunk))})", chunk):
                        known.add(row["event_id"])
                        gate = json.loads(row["detail_json"]).get("backtest_gate")
                        if isinstance(gate, dict):
                            stored[row["event_id"]] = gate
        except Exception:
            import logging
            logging.getLogger(__name__).warning("backtest_gate_stored_read_failed", exc_info=True)
            return set(), {}
        return known, stored

    def _backtest_verdicts(self, ideas: list[Idea]) -> dict[str, dict]:
        """T-225 Batch 2: backtest gate verdicts of the not-yet-stored entry events, computed once and frozen at
        accept time (``ideas.ideas.backtest_gate``). Read-only; any failure records no verdict and never
        changes what is saved or routed."""
        try:
            if not ideas:
                return {}
            ids = sorted({i.idea_id for i in ideas})
            known: set[str] = set()
            with self.connect() as conn:
                for start in range(0, len(ids), 500):
                    chunk = ids[start:start + 500]
                    known |= {r["event_id"] for r in conn.execute(
                        f"SELECT event_id FROM idea_events WHERE idea_id IN ({','.join('?' * len(chunk))})", chunk)}
            new = [(idea, event) for idea in ideas for event in idea.events if event.event_id not in known]
            if not new:
                return {}
            from ideas.ideas import backtest_gate
            verdicts = backtest_gate.verdicts_for(self, new)
            events = {event.event_id: (idea, event) for idea, event in new}
            for event_id, verdict in list(verdicts.items()):
                try:
                    _json(verdict)   # the inbox payload is strict JSON (allow_nan=False)
                except (TypeError, ValueError):
                    idea, event = events[event_id]
                    verdicts[event_id] = backtest_gate.error_verdict(
                        backtest_gate._idea_dict(idea), backtest_gate._event_dict(event), "verdict not serialisable",
                        verdict.get("mode") if isinstance(verdict, dict) else None)
            return verdicts
        except Exception:  # the gate must never break saving or routing ideas
            import logging
            logging.getLogger(__name__).warning("backtest_gate_skipped", exc_info=True)
            return {}

    def _notified_sql(self, conn: sqlite3.Connection, include_void: bool) -> str:
        """T-927: the /ideas?notified_only filter in SQL, so LIMIT / OFFSET count notified ideas (it was applied in
        Python to the newest 5000 ideas). Same rule as before: ``notify`` missing or truthy, and at least one of the
        returned (non-voided) events is not in ``silent_events``."""
        columns = set(self._schema.names(conn, "idea_events"))
        void = "" if include_void or "void_reason" not in columns else " AND e.void_reason IS NULL"
        kind = "json_type(ideas.payload_json, '$.notify')"
        value = "json_extract(ideas.payload_json, '$.notify')"
        return (f"({kind} IS NULL OR {kind} = 'true' OR ({kind} IN ('integer', 'real') AND {value} != 0)"
                f" OR ({kind} = 'text' AND {value} != '') OR ({kind} = 'array' AND json_array_length({value}) > 0)"
                f" OR ({kind} = 'object' AND {value} != '{{}}'))"
                f" AND EXISTS (SELECT 1 FROM idea_events e WHERE e.idea_id = ideas.idea_id{void}"
                " AND e.event_id NOT IN (SELECT value FROM json_each(CASE WHEN json_type(ideas.payload_json,"
                " '$.silent_events') = 'array' THEN json_extract(ideas.payload_json, '$.silent_events') ELSE '[]' END)))")

    def staged_approaching(self, session: str) -> dict[str, datetime | None]:
        """T-1430: {idea_id: time of its first APPROACHING event, or None} for every staged idea opened on ``session``
        (voided events included, as the history check counts them). The live pass re-derives a stored idea with the
        notice it was stored with (ideas/ideas/staged.find_approaching), so event ids never shift."""
        families = sorted(STAGED_FAMILIES)
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT i.idea_id, (SELECT MIN(e.at) FROM idea_events e WHERE e.idea_id = i.idea_id"
                " AND e.type = 'APPROACHING') AS approached FROM ideas i"
                f" WHERE i.opened_session = ? AND i.family IN ({','.join('?' * len(families))})",
                (session, *families)).fetchall()
        return {r["idea_id"]: datetime.fromisoformat(r["approached"]) if r["approached"] else None for r in rows}

    def _event_stamps(self, conn, idea_ids: list[str], voidable: bool, columns: set) -> dict[str, tuple]:
        """T-2940: {idea_id: stamp of its non-void stored events} in one step (no detail decoded): the count, the newest
        rowid (an append or a replace moves it) and the lengths of the columns an UPDATE may set later."""
        extra = [c for c in (*PROVENANCE_COLUMNS, REDERIVED_COLUMN) if c in columns]
        inner = (f"SELECT json_array(idea_id, count(*), max(rowid){''.join(f', total(length({c}))' for c in extra)})"
                 f" AS s FROM idea_events WHERE idea_id IN ({','.join('?' * len(idea_ids))})"
                 + (" AND void_reason IS NULL" if voidable else "") + " GROUP BY idea_id")
        # one sqlite3 step for the whole chunk (T-2300: a GIL hand-off per row made reads slow beside busy threads)
        found = json.loads(conn.execute(f"SELECT json_group_array(json(s)) FROM ({inner})", idea_ids).fetchone()[0])
        return {row[0]: tuple(row[1:]) for row in found}

    def _remember_events(self, idea_id: str, stamp, compact_events: list[dict], reentry) -> None:
        with self._events_memo_lock:
            self._events_memo.pop(idea_id, None)
            self._events_memo[idea_id] = (stamp, compact_events, reentry)
            while len(self._events_memo) > EVENTS_MEMO_MAX:   # the idea kept longest ago goes first
                self._events_memo.pop(next(iter(self._events_memo)))

    def ideas(self, status: str | None = None, limit: int = 200, session: str | None = None,
              include_void: bool = False, offset: int = 0, events: str = "full",
              idea_id: str | None = None, idea_ids: list[str] | None = None,
              include_quarantined: bool = False, notified_only: bool = False, carry_open: bool = False) -> list[dict]:
        """Newest first; `session` (IST trading date, YYYY-MM-DD) selects ideas opened on that day. Voided events
        (T-229) are skipped unless ``include_void`` (audit), which marks them with their void_reason.

        T-252 read path: events of all returned ideas come from one query per 500 ideas (was one per idea).
        ``events``: "full" (default, every field), "compact" (list view: no message, heavy detail keys only on the
        first event; roughly a third of the size), "none" (no events). ``offset`` paginates. Ideas carry
        ``lifecycle_flags`` (e.g. DOUBLE_LIFECYCLE) when the migration recorded any.
        T-365: ideas quarantined as REPLAYED_INTO_LIVE are left out unless ``include_quarantined`` (then they carry
        ``provenance``); events carry their code_commit / config_id / data_source / provenance when stored.
        T-1723: ``session`` may be ``latest`` (resolve_session: the newest session with stored ideas, up to today IST);
        ``carry_open`` adds the ideas of earlier sessions that have not ended (not CARRY_ENDED, T-1760), which a
        session's list still shows as carried, and those that ended in the session itself (T-1752)."""
        if events not in ("full", "compact", "none"):
            raise ValueError("events must be full, compact or none")
        where, params = [], []
        if status:
            where.append("status=?")
            params.append(status)
        if session == LATEST_SESSION:
            session = self.resolve_session(session)
            if session is None:
                return []
        if session and carry_open:
            ended = sorted(CARRY_ENDED)
            # T-1752: an earlier idea that ended IN this session stays (the Desk's Finished lane and today's decided
            # rows look it up by idea_id, as they did on the undated list); updated_at is an IST stamp
            where.append(f"(opened_session=? OR (opened_session<? AND (status NOT IN ({','.join('?' * len(ended))})"
                         " OR substr(updated_at, 1, 10)>=?)))")
            params += [session, session, *ended, session]
        elif session:
            where.append("opened_session=?")
            params.append(session)
        if idea_id:
            where.append("idea_id=?")
            params.append(idea_id)
        if idea_ids is not None:
            if not idea_ids:
                return []
            wanted = sorted(set(idea_ids))[:900]
            where.append(f"idea_id IN ({','.join('?' * len(wanted))})")
            params += wanted
        with self.connect() as conn:
            # T-2300: the rows come in ONE sqlite3 step each (ideas.sqlite_rows: a GIL hand-off per row made this read
            # 0.5-1 s in session); table / column facts from the schema cache, not a metadata scan per read
            tables = self._schema.tables(conn)
            quarantine = "idea_quarantine" in tables
            if quarantine and not include_quarantined:
                where.append("idea_id NOT IN (SELECT idea_id FROM idea_quarantine)")
            if notified_only:
                where.append(self._notified_sql(conn, include_void))
            rows = rows_at_once(conn, "ideas", ["payload_json"], where=" AND ".join(where),
                                order="entry_at DESC, idea_id", params=params, tail="LIMIT ? OFFSET ?",
                                tail_params=(limit, max(0, offset)))
            ideas = [with_display_name(json.loads(r["payload_json"])) for r in rows]
            if quarantine and include_quarantined and ideas:
                marked = self.quarantined_ids(conn)
                from shared.observability.provenance import REPLAYED_INTO_LIVE
                for idea in ideas:
                    if idea["idea_id"] in marked:
                        idea["provenance"] = REPLAYED_INTO_LIVE
            # SELECT-only readers (backtest tools) may open a database that was never migrated
            event_columns = self._schema.names(conn, "idea_events")
            columns = set(event_columns)
            voidable = "void_reason" in columns
            stamped = "detected_at" in columns
            by_id = {idea["idea_id"]: idea for idea in ideas}
            for idea in ideas:
                idea["events"] = []
            ids = sorted(by_id)
            # T-2940 / T-2925: compact reads (the Desk list, the monitor's today ideas) keep each idea's compact events
            memo_mode = events == "compact" and not include_void
            memo_hits: dict[str, tuple] = {}
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                marks = ",".join("?" * len(chunk))
                if events != "none":
                    fetch = chunk
                    if memo_mode:
                        stamps = self._event_stamps(conn, chunk, voidable, columns)
                        kept = {i: hit for i in chunk if (hit := self._events_memo.get(i)) is not None
                                and hit[0] == stamps.get(i)}   # taken now: another read may evict meanwhile
                        fetch = [i for i in chunk if i not in kept]
                    fetch_marks = ",".join("?" * len(fetch))
                    for e in (rows_at_once(conn, "idea_events", event_columns, order="idea_id, at, rowid", params=fetch,
                                           where=f"idea_id IN ({fetch_marks})"
                                           + ("" if include_void or not voidable else " AND void_reason IS NULL"))
                              if fetch else []):
                        item = {"event_id": e["event_id"], "type": e["type"], "at": e["at"], "price": e["price"],
                                "detail": json.loads(e["detail_json"]), "message": e["message"]}
                        if stamped:
                            item["bar_time"], item["detected_at"] = e["bar_time"] or e["at"], e["detected_at"]
                        if voidable and e["void_reason"]:
                            item["void_reason"] = e["void_reason"]
                        for name in PROVENANCE_COLUMNS:   # T-365 stamp (absent on rows written before it)
                            if name in columns and e[name] is not None:
                                item[name] = e[name]
                        if "rule_version" in columns:   # T-828; rows stored before it read as their own bucket
                            item["rule_version"] = e["rule_version"] or rule_version.LEGACY
                        if REDERIVED_COLUMN in columns and e[REDERIVED_COLUMN]:   # T-1729
                            item[REDERIVED_COLUMN] = json.loads(e[REDERIVED_COLUMN])
                        by_id[e["idea_id"]]["events"].append(item)
                    if memo_mode:
                        for idea_id in fetch:   # built now: kept compact with the stamp they were read at
                            full = by_id[idea_id]["events"]
                            kept[idea_id] = (stamps.get(idea_id), _compact(full), _reentry_fact(full))
                            self._remember_events(idea_id, *kept[idea_id])
                        for idea_id in chunk:   # a fresh copy for the caller (it may trim or pop keys)
                            memo_hits[idea_id] = hit = kept[idea_id]
                            by_id[idea_id]["events"] = [{**e, "detail": dict(e["detail"])} for e in hit[1]]
                if "idea_annotations" in tables:
                    for a in rows_at_once(conn, "idea_annotations", ["idea_id", "kind", "note", "created_at"],
                                          where=f"idea_id IN ({marks})", order="annotation_id", params=chunk):
                        by_id[a["idea_id"]].setdefault("lifecycle_flags", []).append(
                            {"kind": a["kind"], "note": a["note"], "created_at": a["created_at"]})
                if "idea_contract_attachments" in tables:   # T-1352: other lanes that fired on this idea's contract
                    for a in rows_at_once(conn, "idea_contract_attachments",
                                          self._schema.names(conn, "idea_contract_attachments"),
                                          where=f"owner_idea_id IN ({marks})", order="first_at, idea_id, rowid",
                                          params=chunk):
                        at = datetime.fromisoformat(a["first_at"]).astimezone(IST) if a["first_at"] else None
                        by_id[a["owner_idea_id"]].setdefault("attached", []).append(
                            {"idea_id": a["idea_id"], "family": a["family"], "label": a["label"],
                             "first_type": a["first_type"], "first_at": a["first_at"], "last_type": a["last_type"],
                             "last_at": a["last_at"],
                             "note": f"{a['family']} also fired on this contract"
                                     f"{f' at {at:%H:%M}' if at else ''}: recorded here, not a separate idea"})
                if "idea_direction_conflicts" in tables:   # T-1353: both sides of a direction conflict carry it
                    from ideas.ideas.direction_arbiter import older_fact
                    for c in rows_at_once(conn, "idea_direction_conflicts",
                                          self._schema.names(conn, "idea_direction_conflicts"),
                                          where=f"idea_id IN ({marks}) OR other_idea_id IN ({marks})",
                                          order="idea_at, rowid", params=chunk + chunk):
                        posted = datetime.fromisoformat(c["idea_at"]).astimezone(IST) if c["idea_at"] else None
                        base = {"rule": c["rule"], "action": c["action"], "session": c["session"]}
                        if c["idea_id"] in by_id:
                            by_id[c["idea_id"]].setdefault("direction_conflicts", []).append(
                                {**base, "role": "NEWER", "other_idea_id": c["other_idea_id"],
                                 "other_label": c["other_label"], "other_side": c["other_side"],
                                 "other_since": c["other_since"]})
                        if c["other_idea_id"] in by_id:
                            by_id[c["other_idea_id"]].setdefault("direction_conflicts", []).append(
                                {**base, "role": "OLDER", "other_idea_id": c["idea_id"], "other_label": c["idea_label"],
                                 "other_side": c["idea_side"], "other_since": c["idea_at"],
                                 "note": older_fact(dict(c), f"{posted:%H:%M}" if posted else None)})
        for idea in ideas:   # T-1351: the re-entry fact stamped on the idea's first entry event
            hit = memo_hits.get(idea["idea_id"])
            fact = hit[2] if hit is not None else _reentry_fact(idea.get("events") or [])
            if fact is not None:
                idea[REENTRY_KEY] = fact
            annotate_on_list(idea)   # T-3216: ``on_list``, the fact stamped on its entry event (kept by the compact view)
        if events == "compact":
            for idea in ideas:
                if idea["idea_id"] not in memo_hits:   # kept events are compact already
                    idea["events"] = _compact(idea["events"])
        elif events == "none":
            for idea in ideas:
                idea.pop("events", None)
        return ideas

    def resolve_session(self, session: str | None) -> str | None:
        """T-1723: ``latest`` -> the newest opened_session (YYYY-MM-DD) at or before today IST (None when no idea is
        stored); any other value is returned as given. The Desk's list follows the stored data, so a weekend or a
        morning before the first idea still reads the last session's ideas."""
        if session != LATEST_SESSION:
            return session
        with self.connect() as conn:
            row = conn.execute("SELECT MAX(opened_session) AS s FROM ideas WHERE opened_session<=?",
                               (clk.today().isoformat(),)).fetchone()
        return row["s"] if row and row["s"] else None

    def idea(self, idea_id: str, events: str = "full") -> dict | None:
        """One idea by id (indexed lookup; replaces scanning the newest N ideas)."""
        found = self.ideas(limit=1, idea_id=idea_id, events=events, include_quarantined=True)
        return found[0] if found else None

    def record_outcomes(self, rows: list[dict]) -> int:
        """Upsert derived outcome rows (``evidence.compute_outcome`` + the entry evidence stamped on the entry
        event). A closed row never changes again; the first outcome, once set, is kept."""
        written = 0
        now = clk.now().isoformat()
        with self.connect() as conn:
            for row in rows:
                prior = conn.execute("SELECT closed, first_outcome FROM idea_outcomes WHERE idea_id=?",
                                     (row["idea_id"],)).fetchone()
                if prior is not None and prior["closed"]:
                    continue
                if prior is not None and prior["first_outcome"] not in (None, "NONE") and row["first_outcome"] == "NONE":
                    continue
                conn.execute(
                    "INSERT OR REPLACE INTO idea_outcomes (idea_id, mode, session, family, symbol, tradingsymbol,"
                    " entry_bar_time, entry_detected_at, entry_latency_s, entry_price, initial_stop, target_1,"
                    " risk_points, risk_per_lot, reward_risk_t1, underlying_price, regime_json, gates_json,"
                    " first_outcome, first_outcome_bar_time, minutes_to_outcome, mfe_r, mae_r, bars_used, closed,"
                    " updated_at, exit_type, exit_at, exit_price, realised_r, exit_reason, counterfactual_t1_exit_r,"
                    " rule_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (row["idea_id"], self.mode, row.get("session"), row.get("family"), row.get("symbol"),
                     row.get("tradingsymbol"), row.get("entry_bar_time"), row.get("entry_detected_at"),
                     row.get("entry_latency_s"), row.get("entry_price"), row.get("initial_stop"), row.get("target_1"),
                     row.get("risk_points"), row.get("risk_per_lot"), row.get("reward_risk_t1"),
                     row.get("underlying_price"), _json(row.get("regime")), _json(row.get("gates")),
                     row.get("first_outcome"), row.get("first_outcome_bar_time"), row.get("minutes_to_outcome"),
                     row.get("mfe_r"), row.get("mae_r"), row.get("bars_used"), 1 if row.get("closed") else 0, now,
                     row.get("exit_type"), row.get("exit_at"), row.get("exit_price"), row.get("realised_r"),
                     row.get("exit_reason"), row.get("counterfactual_t1_exit_r"), row.get("rule_version")))
                written += 1
        return written

    def count_ideas(self, session: str, symbols, exclude_statuses=()) -> int:
        """T-2930: how many ideas opened on ``session`` have one of ``symbols`` (upper case) and a status not in
        ``exclude_statuses``, quarantined ideas left out as ``ideas()`` leaves them out: the indexed columns only. The
        Desk watch's 'no index idea today' line decoded every idea of the day (payload, annotations, attachments,
        conflicts: up to 1000 ideas) on each read only to count the index ones."""
        names, skip = sorted({str(s).upper() for s in symbols}), sorted(set(exclude_statuses))
        if not names:
            return 0
        sql = (f"SELECT count(*) FROM ideas WHERE opened_session=? AND upper(symbol) IN ({','.join('?' * len(names))})"
               + (f" AND coalesce(status, '') NOT IN ({','.join('?' * len(skip))})" if skip else ""))
        with self.connect() as conn:
            if "idea_quarantine" in self._schema.tables(conn):
                sql += " AND idea_id NOT IN (SELECT idea_id FROM idea_quarantine)"
            return int(conn.execute(sql, (session, *names, *skip)).fetchone()[0])

    def session_version(self, session: str) -> tuple:
        """T-2891 / T-2939: a stamp of everything stored about the ideas OPENED on ``session`` (their rows, events,
        outcomes, Tracker links, inbox cards, marks and process notes), from indexed reads only (no payload decoded).
        A settled session's read models (Day review, session outcomes) are kept on this stamp: the decisions
        database's own version (size, mtime, change-bus sequence) moves on every write of TODAY's session, so a past
        session's body was rebuilt (4.9 s in the session) although nothing of that session had changed."""
        ids = "SELECT idea_id FROM ideas WHERE opened_session=?"
        parts = [("ideas", "SELECT count(*), max(updated_at), max(status) FROM ideas WHERE opened_session=?"),
                 ("idea_events", f"SELECT count(*), max(rowid) FROM idea_events WHERE idea_id IN ({ids})"),
                 ("idea_outcomes", "SELECT count(*), max(updated_at) FROM idea_outcomes WHERE session=?"),
                 ("idea_position_links", f"SELECT count(*), max(updated_at) FROM idea_position_links"
                                         f" WHERE idea_id IN ({ids})"),
                 ("idea_marks", f"SELECT count(*), max(recorded_at) FROM idea_marks WHERE idea_id IN ({ids})"),
                 ("idea_process_journal", f"SELECT count(*), max(entry_id) FROM idea_process_journal"
                                          f" WHERE idea_id IN ({ids})"),
                 ("idea_alert_snapshots", f"SELECT count(*), max(first_shown_at) FROM idea_alert_snapshots"
                                          f" WHERE idea_id IN ({ids})")]
        from ideas.inbox import IDEA_ID_EXPR
        parts.append(("notification_inbox", f"SELECT count(*), max(decided_at), max(status),"
                                            f" sum(length(history_json)) FROM notification_inbox"
                                            f" WHERE {IDEA_ID_EXPR} IN ({ids})"))
        with self.connect() as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return (session, *(tuple(conn.execute(sql, (session,)).fetchone()) if name in tables else None
                               for name, sql in parts))

    def outcomes(self, session: str | None = None) -> list[dict]:
        with self.connect() as conn:
            sql = "SELECT * FROM idea_outcomes" + (" WHERE session=?" if session else "") + " ORDER BY entry_bar_time"
            return [dict(r) for r in conn.execute(sql, (session,) if session else ())]

    def idea_statuses(self, idea_ids) -> dict[str, str]:
        """{idea_id: stored status}: the status column only (T-2049: the held lane's per-build check, no event decode)."""
        ids = sorted({i for i in idea_ids if i})
        found: dict[str, str] = {}
        with self.connect() as conn:
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                found.update((row["idea_id"], row["status"]) for row in conn.execute(
                    f"SELECT idea_id, status FROM ideas WHERE idea_id IN ({','.join('?' * len(chunk))})", chunk))
        return found

    # T-2792: the idea events that move a live idea's stop (lifecycle.manage_exits / the T1 stop-to-cost rule)
    LEVEL_EVENT_TYPES = ("STOP_TRAILED", "STOP_TO_COST")

    def latest_signal_plan(self, tradingsymbol: str, side: str, open_statuses) -> dict | None:
        """T-2792 (owner 5 Nov 2026): the newest idea of this store's mode whose position is open (``open_statuses``,
        picks.OPEN_STATUSES) on this exact contract (the F&O ``contract.tradingsymbol``, else a stock idea's symbol)
        and side, quarantined replay rows left out. {idea_id, family, status, stop, targets, signal_at, levels_at};
        ``levels_at`` = its last stop move (STOP_TRAILED / STOP_TO_COST), else its entry. None when there is none or its
        levels are unusable (no positive stop, no target). Read-only."""
        symbol, side = str(tradingsymbol or "").strip().upper(), str(side or "").strip().upper()
        statuses = sorted({str(s) for s in open_statuses})
        if not symbol or side not in ("BUY", "SELL") or not statuses:
            return None
        with self.connect() as conn:
            quarantine = ("AND idea_id NOT IN (SELECT idea_id FROM idea_quarantine)"
                          if "idea_quarantine" in self._schema.tables(conn) else "")
            row = conn.execute(
                f"SELECT idea_id, status, entry_at, payload_json FROM ideas WHERE mode=? AND side=?"
                f" AND status IN ({','.join('?' * len(statuses))})"
                " AND (upper(json_extract(payload_json, '$.contract.tradingsymbol'))=?"
                "      OR (json_extract(payload_json, '$.contract') IS NULL AND upper(symbol)=?))"
                f" {quarantine} ORDER BY entry_at DESC, idea_id LIMIT 1",
                (self.mode, side, *statuses, symbol, symbol)).fetchone()
            if row is None:
                return None
            moved = conn.execute(
                f"SELECT MAX(at) AS at FROM idea_events WHERE idea_id=?"
                f" AND type IN ({','.join('?' * len(self.LEVEL_EVENT_TYPES))})"
                + (" AND void_reason IS NULL" if "void_reason" in self._schema.names(conn, "idea_events") else ""),
                (row["idea_id"], *self.LEVEL_EVENT_TYPES)).fetchone()
        payload = json.loads(row["payload_json"])

        def number(value):
            try:
                out = float(value)
            except (TypeError, ValueError):
                return None
            return out if out == out and out > 0 else None
        stop = number(payload.get("stop"))
        targets = [t for t in (number(v) for v in payload.get("targets") or []) if t is not None]
        if stop is None or not targets:
            return None
        return {"idea_id": row["idea_id"], "family": payload.get("family"), "status": row["status"], "stop": stop,
                "targets": targets, "signal_at": row["entry_at"],
                "levels_at": (moved["at"] if moved and moved["at"] else row["entry_at"])}

    def triggered_today(self, session) -> list[tuple[str, str, dict, bool | None]]:
        """T-2689: (kind, side, {"option_type"}, with_day) of every idea of ``session`` (a date) of this store's mode
        that triggered (a non-voided ACTIVATED / NEW_IDEA event), withdrawn ideas excluded: the book's direction count.
        T-2952: ``with_day`` = its latest such event's stamped "With the NIFTY day" check (market_now.with_day.ok; None
        when not stamped or unknown), the fact its card reads."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT i.kind, i.side, json_extract(i.payload_json, '$.contract.option_type') AS option_type,"
                " (SELECT json_extract(e.detail_json, '$.market_now.with_day.ok') FROM idea_events e"
                " WHERE e.idea_id = i.idea_id AND e.type IN ('ACTIVATED', 'NEW_IDEA') AND e.void_reason IS NULL"
                " ORDER BY e.at DESC, e.rowid DESC LIMIT 1) AS with_day FROM ideas i"
                " WHERE i.mode=? AND i.opened_session=? AND i.status != ? AND EXISTS (SELECT 1 FROM idea_events e"
                " WHERE e.idea_id = i.idea_id AND e.type IN ('ACTIVATED', 'NEW_IDEA') AND e.void_reason IS NULL)",
                (self.mode, str(session), WITHDRAWN)).fetchall()
        return [(r["kind"], r["side"], {"option_type": r["option_type"]},
                 None if r["with_day"] is None else bool(r["with_day"])) for r in rows]

    def ideas_by_id(self, idea_ids) -> dict[str, dict]:
        """{idea_id: idea} with non-voided events, for the T-229 lapse sweep and monitor (no session scan)."""
        ids = sorted({i for i in idea_ids if i})
        found: dict[str, dict] = {}
        with self.connect() as conn:   # T-2670: one sqlite3 step per query (sqlite_rows; every list read's readiness)
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                marks = ",".join("?" * len(chunk))
                for row in rows_at_once(conn, "ideas", ["payload_json"], where=f"idea_id IN ({marks})", params=chunk,
                                        order="idea_id"):
                    idea = with_display_name(json.loads(row["payload_json"]))
                    found[idea["idea_id"]] = idea
                for idea_id in chunk:
                    if idea_id in found:
                        found[idea_id]["events"] = []
                for e in rows_at_once(conn, "idea_events", ["event_id", "idea_id", "type", "at", "price"],
                                      where=f"idea_id IN ({marks}) AND void_reason IS NULL", params=chunk,
                                      order="at, rowid"):
                    if e["idea_id"] in found:
                        found[e["idea_id"]]["events"].append({"event_id": e["event_id"], "type": e["type"],
                                                              "at": e["at"], "price": e["price"]})
        return found


    def clear_replay(self, families: set[str], categories: set[str] = frozenset()) -> None:
        """Remove one replay's ideas (by family) with their events and inbox items; other replays are kept."""
        if self.mode != "REPLAY":
            raise ValueError("Only the replay database can be cleared")
        marks = ",".join("?" * len(families))
        ids = f"SELECT idea_id FROM ideas WHERE family IN ({marks})"
        with self.connect() as conn:
            conn.execute(f"DELETE FROM notification_inbox WHERE event_id IN "
                         f"(SELECT event_id FROM idea_events WHERE idea_id IN ({ids}))", tuple(families))
            conn.execute(f"DELETE FROM idea_outcomes WHERE idea_id IN ({ids})", tuple(families))
            conn.execute(f"DELETE FROM idea_annotations WHERE idea_id IN ({ids})", tuple(families))
            conn.execute(f"DELETE FROM idea_events WHERE idea_id IN ({ids})", tuple(families))
            conn.execute(f"DELETE FROM ideas WHERE family IN ({marks})", tuple(families))
            for category in categories:
                conn.execute("DELETE FROM notification_inbox WHERE category = ?", (category,))
