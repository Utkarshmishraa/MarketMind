-- Migration 001: wealth features — backtest runs, trades, strategy performance
-- Applied once by wealth_db.ensure_wealth_schema() on first import.

CREATE TABLE IF NOT EXISTS backtest_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    run_time      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    strategy_name TEXT    NOT NULL,
    start_date    TEXT    NOT NULL,
    end_date      TEXT    NOT NULL,
    symbol        TEXT    NOT NULL,
    config_json   TEXT    NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS backtest_runs_symbol ON backtest_runs(symbol);
CREATE INDEX IF NOT EXISTS backtest_runs_run_time ON backtest_runs(run_time DESC);

CREATE TABLE IF NOT EXISTS backtest_trades (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id             INTEGER NOT NULL REFERENCES backtest_runs(id) ON DELETE CASCADE,
    symbol             TEXT    NOT NULL,
    entry_date         TEXT    NOT NULL,
    exit_date          TEXT    NOT NULL,
    entry_price        REAL    NOT NULL,
    exit_price         REAL    NOT NULL,
    direction          TEXT    NOT NULL,
    signal_type        TEXT    NOT NULL,
    signal_confidence  REAL    NOT NULL DEFAULT 0.0,
    pnl                REAL    NOT NULL DEFAULT 0.0,
    pnl_pct            REAL    NOT NULL DEFAULT 0.0
);

CREATE INDEX IF NOT EXISTS backtest_trades_run_id ON backtest_trades(run_id);

CREATE TABLE IF NOT EXISTS strategy_performance (
    strategy_name  TEXT PRIMARY KEY,
    total_trades   INTEGER NOT NULL DEFAULT 0,
    winning_trades INTEGER NOT NULL DEFAULT 0,
    win_rate       REAL    NOT NULL DEFAULT 0.0,
    avg_win_pct    REAL    NOT NULL DEFAULT 0.0,
    avg_loss_pct   REAL    NOT NULL DEFAULT 0.0,
    avg_win_loss   REAL    NOT NULL DEFAULT 0.0,
    sharpe         REAL    NOT NULL DEFAULT 0.0,
    updated_at     TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE IF NOT EXISTS signal_feedback (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_id     INTEGER NOT NULL,
    symbol        TEXT    NOT NULL DEFAULT '',
    signal_type   TEXT    NOT NULL DEFAULT '',
    action_taken  TEXT    NOT NULL,
    outcome_pct   REAL,
    notes         TEXT    NOT NULL DEFAULT '',
    created_at    TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS signal_feedback_signal_type ON signal_feedback(signal_type, created_at);
