"""T-494: numbered migrations for durable journal and alert evidence."""
from __future__ import annotations

from pathlib import Path

from shared.observability.sqlite_migrations import Migration, migrate


_MIGRATIONS = [Migration(1, "journal and alert history", sql=(
    """CREATE TABLE IF NOT EXISTS idea_alert_snapshots (
      event_id TEXT PRIMARY KEY, idea_id TEXT NOT NULL, mode TEXT NOT NULL, session TEXT, event_type TEXT,
      received_at TEXT, first_shown_at TEXT NOT NULL, idea_price REAL, bid REAL, ask REAL, ltp REAL, spread_pct REAL,
      quote_as_of TEXT, quote_source TEXT, quote_verdict TEXT, quote_missing_reason TEXT)""",
    "CREATE INDEX IF NOT EXISTS idea_alert_snapshots_idea ON idea_alert_snapshots(idea_id)",
    """CREATE TABLE IF NOT EXISTS idea_marks (
      idea_id TEXT NOT NULL, kind TEXT NOT NULL, mode TEXT NOT NULL, session TEXT NOT NULL, at TEXT NOT NULL,
      price REAL NOT NULL, bar_minutes INTEGER NOT NULL, recorded_at TEXT NOT NULL, PRIMARY KEY (idea_id, kind))""",
    """CREATE TABLE IF NOT EXISTS idea_process_journal (
      entry_id INTEGER PRIMARY KEY AUTOINCREMENT, idea_id TEXT NOT NULL, mode TEXT NOT NULL, recorded_at TEXT NOT NULL,
      followed_plan INTEGER, rule_broken TEXT, failure_code TEXT, note TEXT, mood TEXT)""",
    "CREATE INDEX IF NOT EXISTS idea_process_journal_idea ON idea_process_journal(idea_id, entry_id)",
    """CREATE TABLE IF NOT EXISTS alert_acks (
      id INTEGER PRIMARY KEY AUTOINCREMENT, alert_key TEXT NOT NULL, symbol TEXT NOT NULL DEFAULT '',
      kind TEXT NOT NULL DEFAULT '', action TEXT NOT NULL CHECK (action IN ('ACK','SNOOZE')), acked_at TEXT NOT NULL,
      snooze_until TEXT, by TEXT NOT NULL DEFAULT 'operator', source TEXT NOT NULL DEFAULT 'dashboard')""",
    "CREATE INDEX IF NOT EXISTS idx_alert_acks_key ON alert_acks(alert_key, id)",
    """CREATE TABLE IF NOT EXISTS alert_history (
      id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL UNIQUE, session TEXT NOT NULL, event_at TEXT,
      recorded_at TEXT NOT NULL, tier TEXT NOT NULL DEFAULT 'info', event_type TEXT NOT NULL DEFAULT '',
      category TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT '', symbol TEXT NOT NULL DEFAULT '',
      tradingsymbol TEXT NOT NULL DEFAULT '', name TEXT NOT NULL DEFAULT '', position_id TEXT NOT NULL DEFAULT '',
      idea_id TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '')""",
    "CREATE INDEX IF NOT EXISTS idx_alert_history_session ON alert_history(session, event_at)",
    """CREATE TABLE IF NOT EXISTS alert_history_marks (
      id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL,
      state TEXT NOT NULL CHECK (state IN ('SHOWN','COLLAPSED','CAPPED','ACKED','SNOOZED')),
      marked_at TEXT NOT NULL, source TEXT NOT NULL DEFAULT 'dashboard', UNIQUE (event_id, state))""",
    """CREATE TABLE IF NOT EXISTS ui_prefs (
      id INTEGER PRIMARY KEY AUTOINCREMENT, pref TEXT NOT NULL, value TEXT NOT NULL, set_at TEXT NOT NULL,
      source TEXT NOT NULL DEFAULT 'dashboard')""",
    "CREATE INDEX IF NOT EXISTS idx_ui_prefs_pref ON ui_prefs(pref, id)",
)), Migration(2, "one alert service (T-911)", sql=(
    # One row per alert: alert_id = sha256(kind|subject|IST session)[:24]; written only by ideas/alerts/service.py.
    """CREATE TABLE IF NOT EXISTS alerts (
      alert_id TEXT PRIMARY KEY, kind TEXT NOT NULL, subject TEXT NOT NULL, session TEXT NOT NULL,
      severity TEXT NOT NULL CHECK (severity IN ('critical','action','info')),
      state TEXT NOT NULL CHECK (state IN ('FIRING','ACKED','RESOLVED','EXPIRED')), fire_no INTEGER NOT NULL DEFAULT 1,
      first_fired_at TEXT NOT NULL, fired_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
      data_as_of TEXT, data_age_s REAL, data_source TEXT, expires_at TEXT NOT NULL, cooldown_s REAL NOT NULL,
      acked_at TEXT, acked_by TEXT, resolved_at TEXT, resolve_reason TEXT, producer TEXT NOT NULL, producer_ref TEXT,
      reports INTEGER NOT NULL DEFAULT 1, entry INTEGER NOT NULL DEFAULT 0, symbol TEXT, title TEXT, category TEXT,
      position_id TEXT, idea_id TEXT, tradingsymbol TEXT, detail_json TEXT NOT NULL DEFAULT '{}',
      test INTEGER NOT NULL DEFAULT 0)""",
    "CREATE INDEX IF NOT EXISTS alerts_open ON alerts(state, expires_at)",
    "CREATE INDEX IF NOT EXISTS alerts_session ON alerts(session, fired_at)",
    "CREATE INDEX IF NOT EXISTS alerts_subject ON alerts(subject, session)",
    # Append-only audit of every decision (fired, refreshed, suppressed, escalated, resolved, expired, acked).
    """CREATE TABLE IF NOT EXISTS alert_events (
      id INTEGER PRIMARY KEY AUTOINCREMENT, alert_id TEXT NOT NULL, at TEXT NOT NULL, action TEXT NOT NULL,
      producer TEXT, producer_ref TEXT, reason TEXT, severity TEXT, data_age_s REAL)""",
    "CREATE INDEX IF NOT EXISTS alert_events_alert ON alert_events(alert_id, id)",
    """CREATE TRIGGER IF NOT EXISTS alert_events_no_update BEFORE UPDATE ON alert_events
      BEGIN SELECT RAISE(ABORT, 'alert_events is append-only (T-911)'); END""",
    """CREATE TRIGGER IF NOT EXISTS alert_events_no_delete BEFORE DELETE ON alert_events
      BEGIN SELECT RAISE(ABORT, 'alert_events is append-only (T-911)'); END""",
    # Every producer report (its own evidence id) -> the alert it was folded into (NULL = not an alert).
    """CREATE TABLE IF NOT EXISTS alert_refs (
      producer_ref TEXT PRIMARY KEY, alert_id TEXT, decision TEXT NOT NULL, at TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS alert_refs_alert ON alert_refs(alert_id)",
)), Migration(3, "alert service backfill (T-911)", apply=lambda conn: _backfill_alerts(conn)),
    Migration(4, "idea links: automatic alert-match basis, approval time optional (T-1338)",
              apply=lambda conn: _links_auto_alert(conn)),
    # T-1579: each entry card's live quote and risk-gate verdict when it was first seen pending / held / refused
    # (journal.record_card_verdict, first write wins; bounded by journal.CHECKS_MAX / REASONS_MAX / TEXT_MAX)
    Migration(5, "entry-card quote and gate verdict at queue time (T-1579)", sql=(
        """CREATE TABLE IF NOT EXISTS idea_card_verdicts (
          event_id TEXT PRIMARY KEY, idea_id TEXT NOT NULL, mode TEXT NOT NULL, session TEXT, event_type TEXT,
          inbox_status TEXT, received_at TEXT, recorded_at TEXT NOT NULL, quote_verdict TEXT, bid REAL, ask REAL,
          ltp REAL, spread_pct REAL, volume_lots REAL, oi_lots REAL, quote_as_of TEXT, quote_age_s REAL,
          quote_source TEXT, quote_missing_reason TEXT, risk_verdict TEXT, risk_checks_json TEXT NOT NULL DEFAULT '[]',
          approval_state TEXT, approval_reasons_json TEXT NOT NULL DEFAULT '[]')""",
        "CREATE INDEX IF NOT EXISTS idea_card_verdicts_idea ON idea_card_verdicts(idea_id)",
        "CREATE INDEX IF NOT EXISTS idea_card_verdicts_session ON idea_card_verdicts(session, inbox_status)",
    )),
    # T-1038 (approve-to-track AT-4): how a tracked trade ended (monitor.close_kind); nullable, no CHECK change
    Migration(6, "idea links: close kind (T-1038)", apply=lambda conn: _links_close_kind(conn)),
    # T-2591: a trade's advice assessment (trade_attribution.evidence_state) in its own append-only record, one row per
    # change (ideas/ideas/trade_evidence_log.py); apart from the trade's facts, which the trades service keeps.
    # T-2130: the alerts-by-position index rides along (alerts/service.py _linked_ideas when a position closes).
    Migration(7, "trade advice assessment record (T-2591); alerts by position (T-2130)", sql=(
        """CREATE TABLE IF NOT EXISTS trade_evidence_log (
          id INTEGER PRIMARY KEY AUTOINCREMENT, position_id TEXT NOT NULL, at TEXT NOT NULL, state TEXT NOT NULL,
          reason TEXT, version TEXT, idea_id TEXT, association TEXT, checks_json TEXT NOT NULL DEFAULT '{}')""",
        "CREATE INDEX IF NOT EXISTS trade_evidence_log_position ON trade_evidence_log(position_id, id)",
        """CREATE TRIGGER IF NOT EXISTS trade_evidence_log_no_update BEFORE UPDATE ON trade_evidence_log
          BEGIN SELECT RAISE(ABORT, 'trade_evidence_log is append-only (T-2591)'); END""",
        """CREATE TRIGGER IF NOT EXISTS trade_evidence_log_no_delete BEFORE DELETE ON trade_evidence_log
          BEGIN SELECT RAISE(ABORT, 'trade_evidence_log is append-only (T-2591)'); END""",
        "CREATE INDEX IF NOT EXISTS alerts_position ON alerts(position_id)",
    )),
    # T-2040: per-condition near misses of the index staged watch rule (journal.record_near_miss): one append-only row
    # each time the condition that holds a side back changes in a session (previous-day level, hold, start / latest
    # time, VWAP), with the trace of staged.watch_near_miss. Recording only: nothing decides on it.
    Migration(8, "index near misses (T-2040)", sql=(
        """CREATE TABLE IF NOT EXISTS index_near_misses (
          id INTEGER PRIMARY KEY AUTOINCREMENT, mode TEXT NOT NULL, session TEXT NOT NULL, symbol TEXT NOT NULL,
          side TEXT NOT NULL CHECK (side IN ('CE','PE')), at TEXT NOT NULL, blocked_by TEXT, trace_json TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS index_near_misses_session ON index_near_misses(session, symbol, side, id)",
        """CREATE TRIGGER IF NOT EXISTS index_near_misses_no_update BEFORE UPDATE ON index_near_misses
          BEGIN SELECT RAISE(ABORT, 'index_near_misses is append-only (T-2040)'); END""",
    )),
    # T-3111: why an idea was quiet, stored when it changes (ideas/quiet_log.py). Recording only: nothing decides on it.
    Migration(9, "card verdicts, pass counts, first strike refusals (T-3111)", sql=(
        """CREATE TABLE IF NOT EXISTS card_verdict_log (
          id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT NOT NULL, idea_id TEXT NOT NULL, event_id TEXT, symbol TEXT,
          label TEXT, at TEXT NOT NULL, verdict TEXT NOT NULL, failing_check TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '')""",
        "CREATE INDEX IF NOT EXISTS card_verdict_log_session ON card_verdict_log(session, idea_id, id)",
        """CREATE TRIGGER IF NOT EXISTS card_verdict_log_no_update BEFORE UPDATE ON card_verdict_log
          BEGIN SELECT RAISE(ABORT, 'card_verdict_log is append-only (T-3111)'); END""",
        """CREATE TABLE IF NOT EXISTS desk_pass_counts (
          id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT NOT NULL, lane TEXT NOT NULL, at TEXT NOT NULL,
          counts_json TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS desk_pass_counts_session ON desk_pass_counts(session, lane, id)",
        """CREATE TABLE IF NOT EXISTS strike_first_refusals (
          session TEXT NOT NULL, side_key TEXT NOT NULL, first_at TEXT NOT NULL, record_json TEXT NOT NULL,
          PRIMARY KEY (session, side_key))""",
    )),
    # T-3266: the options alert lane's record (ideas/ideas/option_lane/record.py): one row per trigger decision (alerted,
    # refused by one of the four checks, a price read retried), with the quote it was judged on and the delay from the
    # candle close. Append-only.
    Migration(10, "options alert lane log (T-3266)", sql=(
        """CREATE TABLE IF NOT EXISTS option_lane_log (
          id INTEGER PRIMARY KEY AUTOINCREMENT, mode TEXT NOT NULL, session TEXT NOT NULL, trigger_id TEXT NOT NULL,
          state TEXT NOT NULL CHECK (state IN ('ALERTED','REFUSED','RETRY','MISSED','NO_CONTRACT','NO_LEVELS')),
          failed_check TEXT, words TEXT NOT NULL, source TEXT NOT NULL, family TEXT NOT NULL, symbol TEXT NOT NULL,
          side TEXT NOT NULL, level REAL, bar_close_at TEXT NOT NULL, fired_at TEXT NOT NULL, delay_s REAL NOT NULL,
          work_s REAL, tradingsymbol TEXT, quote_json TEXT NOT NULL DEFAULT '{}', levels_json TEXT NOT NULL DEFAULT '{}',
          idea_id TEXT, event_id TEXT)""",
        "CREATE INDEX IF NOT EXISTS option_lane_log_trigger ON option_lane_log(session, trigger_id, state)",
        "CREATE INDEX IF NOT EXISTS option_lane_log_idea ON option_lane_log(idea_id)",
        """CREATE TRIGGER IF NOT EXISTS option_lane_log_no_update BEFORE UPDATE ON option_lane_log
          BEGIN SELECT RAISE(ABORT, 'option_lane_log is append-only'); END""",
    )),
    # T-3503 (review 13 Nov 2026): a retried acknowledge (the same click sent twice: a network retry, a double tap) wrote
    # a second ACKED / SNOOZED row. The client's own reference of one click makes it one row: unique per
    # (alert_id, action, client_ref); rows without a reference (every producer event, older clients) are unchanged.
    Migration(11, "alert events: idempotency key of a client action (T-3503)", apply=lambda conn: _alert_events_client_ref(conn)),
    # T-3549 (owner 14 Nov 2026: never alert and then remove the alert): the lifecycle of an idea's "take it" alert
    # (ideas/alerts/lifecycle.py). alert_lifecycle is one row per idea and IST session (its current state, written only
    # by ideas/alerts/service.py); alert_updates is the append-only list of every change after the confirmation step
    # (READY sent, NO_LONGER_TAKEABLE, STILL_VALID, CLOSED, EXPIRED, NOT_CONFIRMED), each linked to its alert.
    Migration(12, "alert lifecycle and append-only updates (T-3549)", sql=(
        """CREATE TABLE IF NOT EXISTS alert_lifecycle (
          session TEXT NOT NULL, idea_id TEXT NOT NULL, state TEXT NOT NULL CHECK (state IN ('CONFIRMING','SETTING_UP',
          'READY','NO_LONGER_TAKEABLE','STILL_VALID','CLOSED','EXPIRED','NOT_CONFIRMED')), alert_kind TEXT NOT NULL,
          alert_id TEXT, held_ref TEXT, ok_since TEXT, passes INTEGER NOT NULL DEFAULT 0, sent_at TEXT, since TEXT,
          reason TEXT NOT NULL DEFAULT '', grp TEXT, label TEXT NOT NULL DEFAULT '', words TEXT NOT NULL DEFAULT '',
          updated_at TEXT NOT NULL, PRIMARY KEY (session, idea_id))""",
        "CREATE INDEX IF NOT EXISTS alert_lifecycle_alert ON alert_lifecycle(alert_id)",
        "CREATE INDEX IF NOT EXISTS alert_lifecycle_held ON alert_lifecycle(held_ref)",
        """CREATE TABLE IF NOT EXISTS alert_updates (
          id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT NOT NULL, idea_id TEXT NOT NULL, alert_id TEXT,
          at TEXT NOT NULL, state TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', grp TEXT, words TEXT NOT NULL,
          producer TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS alert_updates_idea ON alert_updates(session, idea_id, id)",
        "CREATE INDEX IF NOT EXISTS alert_updates_alert ON alert_updates(alert_id, id)",
        """CREATE TRIGGER IF NOT EXISTS alert_updates_no_update BEFORE UPDATE ON alert_updates
          BEGIN SELECT RAISE(ABORT, 'alert_updates is append-only (T-3549)'); END""",
        """CREATE TRIGGER IF NOT EXISTS alert_updates_no_delete BEFORE DELETE ON alert_updates
          BEGIN SELECT RAISE(ABORT, 'alert_updates is append-only (T-3549)'); END""",
    )),
    # T-3554: the lifecycle state DATA_UNAVAILABLE (a data failure is never worded as the setup failing), the episode
    # of an idea's READY in its session (a later qualifying setup is a new, linked READY alert) and the full message as
    # sent with each READY (alert_sent_messages: append-only, one row per sent alert, written only by the alert service)
    Migration(13, "alert lifecycle episodes, DATA_UNAVAILABLE and the sent message (T-3554)",
              apply=lambda conn: _lifecycle_episodes(conn)),
    # T-3611 step 5: each sent alert's news context (what the AI news store knew when it was sent, and later material
    # news), append-only, written only by ideas/alerts/news_context.py; information only, never a gate
    Migration(14, "alert news context (T-3611)", sql=(
        """CREATE TABLE IF NOT EXISTS alert_news_context (
          id INTEGER PRIMARY KEY AUTOINCREMENT, alert_id TEXT NOT NULL, session TEXT NOT NULL, idea_id TEXT NOT NULL,
          phase TEXT NOT NULL CHECK (phase IN ('AT_SEND','LATER')), read_for TEXT NOT NULL, read_at TEXT NOT NULL,
          label TEXT NOT NULL, labels_json TEXT NOT NULL, store_status TEXT NOT NULL, context_json TEXT NOT NULL,
          words TEXT NOT NULL DEFAULT '')""",
        "CREATE INDEX IF NOT EXISTS alert_news_context_alert ON alert_news_context(alert_id, id)",
        """CREATE TRIGGER IF NOT EXISTS alert_news_context_no_update BEFORE UPDATE ON alert_news_context
          BEGIN SELECT RAISE(ABORT, 'alert_news_context is append-only (T-3611)'); END""",
        """CREATE TRIGGER IF NOT EXISTS alert_news_context_no_delete BEFORE DELETE ON alert_news_context
          BEGIN SELECT RAISE(ABORT, 'alert_news_context is append-only (T-3611)'); END""",
    )),
    # T-3651: the fact log of the market-data second opinion: each sent alert's known-before-T facts (option chain, news
    # labels, similar-alert record), the model's score and, when the idea closes, its outcome. Append-only, written only by
    # ideas/alerts/second_opinion.py, after the alert is out; information only, never a gate
    Migration(15, "alert fact log (T-3651)", sql=(
        """CREATE TABLE IF NOT EXISTS alert_fact_log (
          id INTEGER PRIMARY KEY AUTOINCREMENT, alert_id TEXT NOT NULL, session TEXT NOT NULL, idea_id TEXT NOT NULL,
          phase TEXT NOT NULL CHECK (phase IN ('FACTS','SCORE','OUTCOME')),
          source TEXT NOT NULL CHECK (source IN ('LIVE','BACKFILL')), fired_at TEXT NOT NULL, written_at TEXT NOT NULL,
          body_json TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS alert_fact_log_alert ON alert_fact_log(alert_id, id)",
        "CREATE INDEX IF NOT EXISTS alert_fact_log_session ON alert_fact_log(session, phase)",
        """CREATE TRIGGER IF NOT EXISTS alert_fact_log_no_update BEFORE UPDATE ON alert_fact_log
          BEGIN SELECT RAISE(ABORT, 'alert_fact_log is append-only (T-3651)'); END""",
        """CREATE TRIGGER IF NOT EXISTS alert_fact_log_no_delete BEFORE DELETE ON alert_fact_log
          BEGIN SELECT RAISE(ABORT, 'alert_fact_log is append-only (T-3651)'); END""",
    )),
    # T-3741: each sent alert's order book at fire time and +10 / +30 / +60 s (best bid and ask, spread, and the cost of
    # walking the book for the lots the alert shows), one row per alert and moment. Append-only, written only by
    # ideas/alerts/book_tape.py off the alert path; information only, never a gate
    Migration(16, "per-alert book tape (T-3741)", sql=(
        """CREATE TABLE IF NOT EXISTS alert_book_tape (
          id INTEGER PRIMARY KEY AUTOINCREMENT, alert_id TEXT NOT NULL, session TEXT NOT NULL, idea_id TEXT NOT NULL,
          tradingsymbol TEXT NOT NULL, offset_s INTEGER NOT NULL, due_at TEXT NOT NULL, sampled_at TEXT NOT NULL,
          lag_s REAL, status TEXT NOT NULL CHECK (status IN ('OK','STALE','NO_QUOTE','MISSED','MARKET_CLOSED')),
          book_basis TEXT NOT NULL CHECK (book_basis IN ('DEPTH_5','TOP_ONLY','NONE')), quote_as_of TEXT,
          quote_age_s REAL, quote_source TEXT, bid REAL, ask REAL, mid REAL, spread REAL, spread_ticks REAL, tick REAL,
          lots INTEGER, lot_size REAL, quantity REAL, buy_json TEXT NOT NULL DEFAULT '{}',
          sell_json TEXT NOT NULL DEFAULT '{}', words TEXT NOT NULL DEFAULT '', UNIQUE (alert_id, offset_s))""",
        "CREATE INDEX IF NOT EXISTS alert_book_tape_session ON alert_book_tape(session, alert_id)",
        """CREATE TRIGGER IF NOT EXISTS alert_book_tape_no_update BEFORE UPDATE ON alert_book_tape
          BEGIN SELECT RAISE(ABORT, 'alert_book_tape is append-only (T-3741)'); END""",
        """CREATE TRIGGER IF NOT EXISTS alert_book_tape_no_delete BEFORE DELETE ON alert_book_tape
          BEGIN SELECT RAISE(ABORT, 'alert_book_tape is append-only (T-3741)'); END""",
    )),
]

_LIFECYCLE_V13 = """CREATE TABLE alert_lifecycle_v13 (
  session TEXT NOT NULL, idea_id TEXT NOT NULL, state TEXT NOT NULL CHECK (state IN ('CONFIRMING','SETTING_UP',
  'READY','NO_LONGER_TAKEABLE','DATA_UNAVAILABLE','STILL_VALID','CLOSED','EXPIRED','NOT_CONFIRMED')),
  alert_kind TEXT NOT NULL, alert_id TEXT, held_ref TEXT, ok_since TEXT, passes INTEGER NOT NULL DEFAULT 0, sent_at TEXT,
  since TEXT, reason TEXT NOT NULL DEFAULT '', grp TEXT, label TEXT NOT NULL DEFAULT '', words TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL, episode INTEGER NOT NULL DEFAULT 1, prev_alert_id TEXT, first_sent_at TEXT,
  PRIMARY KEY (session, idea_id))"""
_LIFECYCLE_V12_COLUMNS = ("session, idea_id, state, alert_kind, alert_id, held_ref, ok_since, passes, sent_at, since,"
                          " reason, grp, label, words, updated_at")


def _lifecycle_episodes(conn) -> None:
    """Rebuild alert_lifecycle with the new state and the episode columns (SQLite cannot change a CHECK in place; its
    rows are copied as they are, episode 1), add alert_updates.episode, and create alert_sent_messages."""
    conn.execute(_LIFECYCLE_V13)
    conn.execute(f"INSERT INTO alert_lifecycle_v13 ({_LIFECYCLE_V12_COLUMNS}) SELECT {_LIFECYCLE_V12_COLUMNS}"
                 " FROM alert_lifecycle")
    conn.execute("DROP TABLE alert_lifecycle")
    conn.execute("ALTER TABLE alert_lifecycle_v13 RENAME TO alert_lifecycle")
    conn.execute("CREATE INDEX IF NOT EXISTS alert_lifecycle_alert ON alert_lifecycle(alert_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS alert_lifecycle_held ON alert_lifecycle(held_ref)")
    if "episode" not in {r[1] for r in conn.execute("PRAGMA table_info(alert_updates)")}:
        conn.execute("ALTER TABLE alert_updates ADD COLUMN episode INTEGER NOT NULL DEFAULT 1")
    conn.execute("""CREATE TABLE IF NOT EXISTS alert_sent_messages (
      id INTEGER PRIMARY KEY AUTOINCREMENT, alert_id TEXT NOT NULL UNIQUE, session TEXT NOT NULL, idea_id TEXT NOT NULL,
      episode INTEGER NOT NULL DEFAULT 1, prev_alert_id TEXT, sent_at TEXT NOT NULL, kind TEXT NOT NULL,
      severity TEXT, title TEXT, message_json TEXT NOT NULL, evidence_json TEXT NOT NULL, producer TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS alert_sent_messages_idea ON alert_sent_messages(session, idea_id, id)")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS alert_sent_messages_no_update BEFORE UPDATE ON alert_sent_messages
      BEGIN SELECT RAISE(ABORT, 'alert_sent_messages is append-only (T-3554)'); END""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS alert_sent_messages_no_delete BEFORE DELETE ON alert_sent_messages
      BEGIN SELECT RAISE(ABORT, 'alert_sent_messages is append-only (T-3554)'); END""")


def _alert_events_client_ref(conn) -> None:
    """Add alert_events.client_ref and its partial unique index (a database without the table is left alone)."""
    columns = {r[1] for r in conn.execute("PRAGMA table_info(alert_events)")}
    if not columns:
        return
    if "client_ref" not in columns:
        conn.execute("ALTER TABLE alert_events ADD COLUMN client_ref TEXT")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS alert_events_client_once ON alert_events(alert_id, action, client_ref)"
                 " WHERE client_ref IS NOT NULL")


def _links_close_kind(conn) -> None:
    """Add idea_position_links.close_kind when the table exists without it (a new database gets it from _LINKS_TABLE)."""
    columns = {r[1] for r in conn.execute("PRAGMA table_info(idea_position_links)")}
    if columns and "close_kind" not in columns:
        conn.execute("ALTER TABLE idea_position_links ADD COLUMN close_kind TEXT")


def _backfill_alerts(conn) -> None:
    """T-911: the alert service reports the last 72 h of inbox rows (ideas/alerts/service.backfill_in)."""
    from ideas.alerts import service
    service.backfill_in(conn)


def _links_auto_alert(conn) -> None:
    """T-1338: rebuild idea_position_links with link_basis AUTO_ALERT allowed and approved_at nullable (an automatic
    link was never approved). Every row and column is copied as it is; a database without the table is left alone
    (IdeaStore.initialize creates it with the current schema)."""
    from ideas.ideas.store_schema import _LINKS_INDEXES, _LINKS_TABLE
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='idea_position_links'").fetchone()
    if row is None or "AUTO_ALERT" in (row[0] or ""):
        return
    old = [r[1] for r in conn.execute("PRAGMA table_info(idea_position_links)")]
    conn.execute(_LINKS_TABLE.replace("CREATE TABLE IF NOT EXISTS idea_position_links",
                                      "CREATE TABLE idea_position_links_t1338"))
    new = {r[1] for r in conn.execute("PRAGMA table_info(idea_position_links_t1338)")}
    missing = [c for c in old if c not in new]
    if missing:   # never drop data: a column this code does not know stops the migration (rolled back)
        raise RuntimeError(f"idea_position_links has columns this migration does not know: {missing}")
    columns = ", ".join(old)
    conn.execute(f"INSERT INTO idea_position_links_t1338 ({columns}) SELECT {columns} FROM idea_position_links")
    conn.execute("DROP TABLE idea_position_links")
    conn.execute("ALTER TABLE idea_position_links_t1338 RENAME TO idea_position_links")
    for statement in _LINKS_INDEXES:
        conn.execute(statement)


def ensure_persistence_schema(database_path: str | Path):
    """Create T-494 evidence tables with a backup and transactional user_version migration."""
    return migrate(database_path, _MIGRATIONS)
