"""T-977 (ADR-16): the Tracker database's numbered schema migrations, tracked in PRAGMA user_version.

The Tracker's older tables are still made by ``CREATE TABLE IF NOT EXISTS`` in TradeRepository.initialize() and
PersonalTracker.initialize() (version 0 = "before migrations"). New tables arrive only through this list; the runner
(market_observability.sqlite_migrations) backs the database up with VACUUM INTO before the first pending migration,
applies each one in its own transaction and refuses a database newer than this code."""
from __future__ import annotations

from market_observability.sqlite_migrations import Migration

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
)
