"""Stored-row constants and the SQL schema of the idea store (tables, indexes, append-only triggers, the statuses and
event-detail keys the store writes). DTO role: shapes and names only, plus the one read of
core/config/idea_carry.json that fixes CARRY_ENDED at import (fails the start when it misses a terminal status)."""
from __future__ import annotations

import json
from pathlib import Path
from shared.contracts.idea_store_read import IDEA_TERMINAL_STATUS

DAILY_BAR_COLUMNS = ("session", "open", "high", "low", "close", "volume")

# T-229 (RC5): an IDEA_EXPIRED followed by a later ACTIVATED / NEW_IDEA of the same idea was stamped at a cut-off that
# had not arrived. Such events stay in the database (append-only evidence) with this void_reason; read models skip them.
PREMATURE_EXPIRY = "premature expiry (RC5)"
LINK_STATES = ("WAITING_ENTRY", "ENTERED", "SKIPPED", "LAPSED", "CLOSED")
# T-1338: AUTO_ALERT = linked automatically, never approved: the user's buy on the exact contract of an idea core alerted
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
# T-3022: the terminal statuses (CLOSED, EXPIRED, CANCELLED, WITHDRAWN) have one home beside the stored-row reader the
# backtest jobs use (shared.contracts.idea_store_read); T-361: a cancelled or withdrawn idea is terminal too.
CANCELLED, WITHDRAWN = "CANCELLED", "WITHDRAWN"
LATEST_SESSION = "latest"   # T-1723: /ideas?session=latest, the newest stored session up to today IST
# T-1760: the ONE list of statuses that end a carried idea, shared with the Desk (core/config/idea_carry.json); it must
# hold every stored terminal status (a list narrower than the Desk's sent rows the Desk then hid)
CARRY_ENDED = frozenset(json.loads((Path(__file__).resolve().parents[2] / "config" / "idea_carry.json")
                                   .read_text(encoding="utf-8"))["ended"])
if not IDEA_TERMINAL_STATUS <= CARRY_ENDED:   # a config edit that drops one refuses the start (never a silent narrower list)
    raise RuntimeError(f"core/config/idea_carry.json misses {sorted(IDEA_TERMINAL_STATUS - CARRY_ENDED)}")
WITHDRAWAL_EVENT = "IDEA_WITHDRAWN"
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
NOTICE_STAGES = frozenset({"APPROACHING", "SETUP_SEEN"})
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
