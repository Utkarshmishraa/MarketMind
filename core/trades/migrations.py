"""T-977 (ADR-16): the Tracker database's numbered schema migrations, tracked in PRAGMA user_version.

The Tracker's older tables are still made by ``CREATE TABLE IF NOT EXISTS`` in TradeRepository.initialize() and
PersonalTracker.initialize() (version 0 = "before migrations"). New tables arrive only through this list; the runner
(shared.observability.sqlite_migrations) backs the database up with VACUUM INTO before the first pending migration,
applies each one in its own transaction and refuses a database newer than this code."""
from __future__ import annotations

from shared.observability.sqlite_migrations import Migration
from trades.awareness import SCHEMA as AWARENESS_SCHEMA
from trades.day_score import SCHEMA as DAY_SCORE_SCHEMA
from trades.dry_run_book import SCHEMA as DRY_RUN_SCHEMA
from trades.keep_gains import migrate_day_by_account
from trades.strategies import SCHEMA as STRATEGY_SCHEMA, SCHEMA_V15 as STRATEGY_SCHEMA_V15
from trades.trade_advice import migrate_payload_advice

MIGRATIONS = (
    # The owner's own Kite orders (read-only copy of GET /orders and GET /orders/:id), one row per order and one row per
    # recorded state change. The order id is stored as Kite gives it (it joins the fills, which already carry it) and is
    # never logged. book_at_placement / day_liquidity are the quote-tape facts read from the Orchestrator (JSON).
    Migration(1, "broker orders and their state changes (T-977)", sql=(
        "CREATE TABLE IF NOT EXISTS broker_orders (order_id TEXT PRIMARY KEY, session TEXT NOT NULL, "
        "tradingsymbol TEXT NOT NULL, exchange TEXT, transaction_type TEXT, order_type TEXT, product TEXT, "
        "variety TEXT, validity TEXT, quantity REAL, filled_quantity REAL, price REAL, trigger_price REAL, "
        "average_price REAL, status TEXT NOT NULL, placed_at TEXT, exchange_placed_at TEXT, last_update_at TEXT, "
        "modified INTEGER, signature TEXT NOT NULL, history_at TEXT, book_at_placement TEXT, day_liquidity TEXT, "
        "first_seen TEXT NOT NULL, updated_at TEXT NOT NULL)",
        "CREATE INDEX IF NOT EXISTS idx_broker_orders_symbol ON broker_orders(session, tradingsymbol)",
        "CREATE TABLE IF NOT EXISTS broker_order_events (order_id TEXT NOT NULL, seq INTEGER NOT NULL, "
        "status TEXT NOT NULL, event TEXT NOT NULL, at TEXT, price REAL, trigger_price REAL, quantity REAL, "
        "filled_quantity REAL, average_price REAL, PRIMARY KEY (order_id, seq))",
    )),
    # T-494: the personal-trade tables (made by PersonalTracker's CREATE TABLE IF NOT EXISTS before migrations, so a
    # live file already has the first two and keeps its rows) plus the carry outcomes and the user's idea links. One
    # Tracker file has ONE user_version, so this is migration 2 of this list, never a second chain counting from 1.
    Migration(2, "personal trades, carry outcomes and idea links (T-494)", sql=(
        "CREATE TABLE IF NOT EXISTS personal_positions (id TEXT PRIMARY KEY, position_key TEXT NOT NULL, "
        "status TEXT NOT NULL, opened_at TEXT, first_seen TEXT NOT NULL, closed_at TEXT, updated_at TEXT NOT NULL, "
        "payload TEXT NOT NULL)",
        "CREATE INDEX IF NOT EXISTS idx_personal_open ON personal_positions(status, position_key)",
        "CREATE TABLE IF NOT EXISTS personal_events (event_id TEXT PRIMARY KEY, position_id TEXT NOT NULL, "
        "type TEXT NOT NULL, at TEXT NOT NULL, payload TEXT NOT NULL, delivered INTEGER NOT NULL DEFAULT 0)",
        "CREATE INDEX IF NOT EXISTS idx_personal_events ON personal_events(position_id, at)",
        "CREATE TABLE IF NOT EXISTS personal_carry_outcomes (position_id TEXT NOT NULL, session TEXT NOT NULL, "
        "facts_json TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY (position_id, session))",
        "CREATE TABLE IF NOT EXISTS personal_idea_link_events (event_id TEXT PRIMARY KEY, position_id TEXT NOT NULL, "
        "action TEXT NOT NULL CHECK (action IN ('LINK','UNLINK')), idea_id TEXT, recorded_at TEXT NOT NULL)",
        "CREATE INDEX IF NOT EXISTS idx_personal_idea_link_latest ON personal_idea_link_events(position_id, recorded_at)",
    )),
    # T-1185 slice 1: a trade's advisory levels (rule levels, levels at entry, trailed stop, trail state, your plan) in
    # their own versioned table, copied from every stored payload (the payloads stay as they are)
    Migration(3, "advisory trade levels apart from fill facts (T-1185)", apply=migrate_payload_advice),
    # T-2125: deliver_pending (every pass) read WHERE delivered=0 ORDER BY at by scanning and sorting every event;
    # a partial index holds only the undelivered rows. Index only, no data rewrite.
    Migration(4, "undelivered personal events index (T-2125)", sql=(
        "CREATE INDEX IF NOT EXISTS idx_personal_events_undelivered ON personal_events(at) WHERE delivered=0",
    )),
    # T-2130: today's leg records (PersonalTracker._records_today, every sync) read first_seen >= ? OR status='OPEN' OR
    # closed_at >= ?; with these two (and idx_personal_open) each term is an index search. Index only, no data rewrite;
    # applied under the same pre-migration backup as migration 4 (both undeployed on 29 Oct).
    Migration(5, "personal positions by first seen and close time (T-2130)", sql=(
        "CREATE INDEX IF NOT EXISTS idx_personal_first_seen ON personal_positions(first_seen)",
        "CREATE INDEX IF NOT EXISTS idx_personal_closed ON personal_positions(closed_at)",
    )),
    # T-2113 (live 29 Oct 03:20: "My day, net: Not available" off-market): the day net a session ended with, kept at
    # the read after its close, so the night, a weekend or a holiday shows that session's figure labelled "Closed"
    # instead of recomputing it from records a later read has already rolled over to the next calendar day
    Migration(6, "the day net each session closed with (T-2113)", sql=(
        "CREATE TABLE IF NOT EXISTS personal_day_net (session TEXT PRIMARY KEY, payload TEXT NOT NULL, "
        "kept_at TEXT NOT NULL)",
    )),
    # T-2512 (the T-391.3 gap): which idea each personal leg came from, one row per leg (personal_positions.id; that
    # table is rewritten with INSERT OR REPLACE on every save, so the match lives beside it). state IDEA = the Desk idea
    # shown on the same contract and side within the window before the leg's first fill (idea_id, idea_type = its
    # family); OWN_CALL = no such idea. A leg with no row is not checked yet. Written by trades.idea_match only.
    Migration(7, "idea each personal leg came from (T-2512)", sql=(
        "CREATE TABLE IF NOT EXISTS personal_idea_match (position_id TEXT PRIMARY KEY, "
        "state TEXT NOT NULL CHECK (state IN ('IDEA','OWN_CALL')), idea_id TEXT, idea_type TEXT, shown_at TEXT, "
        "entry_at TEXT, basis TEXT NOT NULL, window_minutes REAL, matched_at TEXT NOT NULL)",
    )),
    # T-993 (owner 17 Oct, T-981: gains peak around 10:40 and are given back): the day's best point, one row per session:
    # the running maximum of the served day net (best, best_at) written at each in-session worker pass, and at the read
    # after the close the close and the amount given back (best - close). Written by trades.keep_gains only. A new
    # table, no data rewrite: sessions before it have no row (their best is "not recorded").
    Migration(8, "the day's best point and amount given back per session (T-993)", sql=(
        "CREATE TABLE IF NOT EXISTS personal_day_best (session TEXT PRIMARY KEY, best REAL NOT NULL, "
        "best_at TEXT NOT NULL, close REAL, close_at TEXT, given_back REAL, updated_at TEXT NOT NULL)",
    )),
    # T-2928 / T-2929 (live 5 Nov, MUTHOOTFIN 2850 CE: linked to its idea by the ideas service at 14:28, closed 15:23 as
    # "personal trade, no alert linked"): the matched idea's entry price, so the closed leg's chase check is measured
    # against it. A new nullable column, no data rewrite: rows before it have no entry (the check says so).
    Migration(9, "the matched idea's entry price on each leg's idea match (T-2928)", sql=(
        "ALTER TABLE personal_idea_match ADD COLUMN idea_entry REAL",
    )),
    # Owner 7 Nov 2026 (trades/pullback_read.py): each pullback read's rule facts and what ai/ answered, one row per
    # position, level and candle. The panel reads only this, so it never waits on ai/. A new table, no data rewrite.
    Migration(10, "pullback reads of held positions (owner 7 Nov 2026)", sql=(
        "CREATE TABLE IF NOT EXISTS personal_pullback_reads (read_id TEXT PRIMARY KEY, position_id TEXT NOT NULL, "
        "session TEXT NOT NULL, timeframe TEXT NOT NULL, candle_at TEXT NOT NULL, at TEXT NOT NULL, facts TEXT NOT NULL, "
        "state TEXT NOT NULL, read TEXT, ai TEXT, reason TEXT, record_line TEXT)",
        "CREATE INDEX IF NOT EXISTS idx_pullback_reads_position ON personal_pullback_reads(position_id, at)",
    )),
    # T-3311 (owner 12 Nov 2026, a second Kite account): which Kite account each personal leg belongs to
    # (kite_limits.yaml `accounts`). Every row before it is the one account the machine has always read, so the column
    # defaults to 'primary' (shared.contracts.kite_session.PRIMARY_ACCOUNT); a second account's legs carry its id
    # (written by PersonalTracker._save from the leg's position key). A new column with a default, no data rewrite.
    Migration(11, "the Kite account of each personal leg (T-3311)", sql=(
        "ALTER TABLE personal_positions ADD COLUMN account_id TEXT NOT NULL DEFAULT 'primary'",
        "CREATE INDEX IF NOT EXISTS idx_personal_account ON personal_positions(account_id, status)",
    )),
    # T-3420 (owner 12 Nov 2026 23:00): the SHADOW GTT plan's events (trades/gtt_plan.py): what the system WOULD place,
    # modify or see triggered on each primary-account leg, with time and price. Shadow only: nothing is placed. One row
    # per event (event_id = position id + its index in the leg's plan). A new table, no data rewrite.
    Migration(12, "shadow GTT plan events (T-3420)", sql=(
        "CREATE TABLE IF NOT EXISTS gtt_shadow_events (event_id TEXT PRIMARY KEY, position_id TEXT NOT NULL, "
        "seq INTEGER NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('WOULD_PLACE','WOULD_MODIFY','WOULD_TRIGGER')), "
        "at TEXT NOT NULL, lot INTEGER, price REAL, trigger_price REAL, payload TEXT NOT NULL)",
        "CREATE INDEX IF NOT EXISTS idx_gtt_shadow_position ON gtt_shadow_events(position_id, seq)",
    )),
    # T-3432 (live 12 Nov 2026, two Kite accounts: History's best of one account against the close of the other): the
    # day's best point and the kept day net keyed by (account, session). One-account rows belong to 'primary'; a
    # two-account session's kept day net is split into each account's own figure and its mixed best row is dropped
    # (trades.keep_gains.migrate_day_by_account says why). Rebuilds two small tables under the runner's backup.
    Migration(13, "the day's best and kept day net per Kite account (T-3432)", apply=migrate_day_by_account),
    # T-3525 (owner 14 Nov 2026, multi-leg strategies Phase 0): one strategy parent, its legs and its events
    # (trades.strategies). A leg REFERENCES a personal_positions row, an idea or a paper row (no fill is copied) and is
    # in one strategy only (leg_key UNIQUE). Single legs are one-leg strategies derived on read, so no row is rewritten:
    # new tables only.
    Migration(14, "strategy parents, their legs and events (T-3525)", sql=STRATEGY_SCHEMA),
    # T-3527 (owner 14 Nov 2026, multi-leg strategies Phase 2): an idea's or paper strategy's legs keep their stated
    # quantity, entry price and underlying (three new columns, NULL for personal legs), and the events table is rebuilt
    # with its rows to allow DISSOLVED (the owner ungroups a strategy; SQLite cannot widen a CHECK in place).
    Migration(15, "stated legs and dissolved strategies (T-3527)", sql=STRATEGY_SCHEMA_V15),
    # T-3460 (13 Nov 2026: RADICO 4750 CE bought for the RADICO 4650 CE idea): a leg matched to an idea on a nearby strike
    # (basis NEARBY_STRIKE, shared.contracts.nearby_strike) keeps its plain label ("from the RADICO 4650 CE idea, other
    # strike (4750)"). A new nullable column, no data rewrite: rows before it are exact or own-call matches.
    Migration(16, "the nearby-strike label of a leg's idea match (T-3460)", sql=(
        "ALTER TABLE personal_idea_match ADD COLUMN nearby_label TEXT",
    )),
    # T-3976 (17 Nov 2026, two Kite accounts: only Account A's order book was recorded): which Kite account each recorded
    # order belongs to. Every row before it was read from the primary account, so the column defaults to 'primary'
    # (shared.contracts.kite_session.PRIMARY_ACCOUNT); the recorder now reads each account's book and writes its id.
    # A new column with a default and an index, no data rewrite.
    Migration(17, "the Kite account of each recorded order (T-3976)", sql=(
        "ALTER TABLE broker_orders ADD COLUMN account_id TEXT NOT NULL DEFAULT 'primary'",
        "CREATE INDEX IF NOT EXISTS idx_broker_orders_account ON broker_orders(account_id, session, tradingsymbol)",
    )),
    # T-3772 (Roadmap Phase 1, V-18): the carry check of each open position, built once a session at the carry time
    # (trades.carry_check): one row per (session, position) with the read as shown. A new table, no data rewrite.
    Migration(18, "the carry check of each open position (T-3772)", sql=(
        "CREATE TABLE IF NOT EXISTS carry_reads (session TEXT NOT NULL, position_id TEXT NOT NULL, "
        "account_id TEXT NOT NULL, built_at TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY (session, position_id))",
        "CREATE INDEX IF NOT EXISTS idx_carry_reads_position ON carry_reads(position_id, session)",
    )),
    # T-4130 (owner 19 Nov 2026 night, algo readiness): the dry-run order book (trades.dry_run_book): every Kite order
    # request MarketMind built and did NOT send, with its SIMULATED response, mode DRY_RUN (a CHECK allows no other),
    # one simulated order per idea and leg (unique index), append-only (triggers refuse UPDATE and DELETE). A new table.
    Migration(19, "dry-run order book: built, never sent (T-4130)", sql=DRY_RUN_SCHEMA),
    # T-3775 (Roadmap Phase 1, V-21): awareness snapshots (trades.awareness): what MarketMind showed at the moments of the
    # owner's own trades (entry, plan, add, exit) as JSON facts with a params hash, append-only (triggers refuse UPDATE and
    # DELETE), unique per (position, moment, discriminator). A new table, no data rewrite.
    Migration(20, "awareness snapshots of the owner's own trades (T-3775)", sql=AWARENESS_SCHEMA),
    # T-3769 (Roadmap Phase 3, V-15): the stored post-market review of each session and account (trades.day_score), one row
    # per (session, account, kind), the latest build wins (a cache of a deterministic reading). A new table, no data rewrite.
    Migration(21, "your day, scored: the stored post-market review (T-3769)", sql=DAY_SCORE_SCHEMA),
)
