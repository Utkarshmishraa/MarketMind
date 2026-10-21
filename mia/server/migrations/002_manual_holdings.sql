-- Migration 002: user-managed Portfolio holdings, separate from the read-only Kite holdings snapshot.
CREATE TABLE IF NOT EXISTS manual_holdings (
    portfolio_id TEXT NOT NULL,
    id TEXT NOT NULL,
    position INTEGER NOT NULL,
    instrument TEXT NOT NULL,
    name TEXT,
    isin TEXT,
    qty REAL,
    avg_cost REAL,
    ltp REAL,
    invested REAL,
    cur_val REAL,
    pnl REAL,
    net_chg REAL,
    day_chg REAL,
    PRIMARY KEY (portfolio_id, id)
);

CREATE INDEX IF NOT EXISTS manual_holdings_order
    ON manual_holdings (portfolio_id, position, id);

CREATE TABLE IF NOT EXISTS manual_holdings_meta (
    portfolio_id TEXT PRIMARY KEY,
    updated_at TEXT,
    migrated_at TEXT
);
