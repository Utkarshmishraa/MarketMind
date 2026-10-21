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

-- T-154: tables the wealth services read and write but that no migration ever created (routes returned 500).
CREATE TABLE IF NOT EXISTS macro_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    captured_at  TEXT    NOT NULL,
    event_type   TEXT    NOT NULL,
    subtype      TEXT    NOT NULL DEFAULT '',
    value        REAL,
    value_text   TEXT,
    change_pct   REAL,
    note         TEXT
);

CREATE INDEX IF NOT EXISTS macro_events_latest ON macro_events(event_type, subtype, captured_at);

CREATE TABLE IF NOT EXISTS sentiment_events (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    captured_at         TEXT    NOT NULL,
    source              TEXT    NOT NULL DEFAULT '',
    headline            TEXT    NOT NULL DEFAULT '',
    sentiment_compound  REAL    NOT NULL DEFAULT 0.0,
    sentiment_label     TEXT    NOT NULL DEFAULT 'neutral',
    url                 TEXT
);

CREATE INDEX IF NOT EXISTS sentiment_events_time ON sentiment_events(captured_at);

CREATE TABLE IF NOT EXISTS market_regime_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    captured_at  TEXT    NOT NULL,
    regime       TEXT    NOT NULL,
    adx          REAL,
    atr_pct      REAL,
    nifty_close  REAL
);

CREATE INDEX IF NOT EXISTS market_regime_log_time ON market_regime_log(captured_at);

CREATE TABLE IF NOT EXISTS portfolio_optimisation_runs (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    run_time          TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    symbols_json      TEXT    NOT NULL,
    current_json      TEXT    NOT NULL,
    optimal_json      TEXT    NOT NULL,
    suggestions_json  TEXT    NOT NULL,
    sharpe_before     REAL,
    sharpe_after      REAL
);
