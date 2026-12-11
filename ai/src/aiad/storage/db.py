"""SQLite foundation (AI-001): data dir, connection factory, forward-only migrations.

Tables are added by the ticket that needs them; none are created speculatively.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

MIGRATIONS: list[tuple[int, str]] = [
    (1, "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"),
    (
        2,
        """CREATE TABLE capability_observations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            observed_at TEXT NOT NULL,
            model_id TEXT NOT NULL,
            model_digest TEXT,
            runtime_version TEXT,
            hardware_profile TEXT,
            task_category TEXT NOT NULL,
            num_ctx INTEGER,
            strategy TEXT,
            outcome TEXT NOT NULL,          -- pass | fail | completed | error
            validator TEXT,                 -- null when output was not validated
            failure_type TEXT,
            latency_seconds REAL,
            tokens_per_second REAL,
            prompt_tokens INTEGER,
            completion_tokens INTEGER,
            observed_vram_fraction REAL     -- size_vram/size from /api/ps after the run
        )""",
    ),
    # 20-29 reserved for Claude (see docs/handoffs/CODEX_HANDOFF_001.md); Codex uses 10-19.
    (
        20,
        """CREATE TABLE observation_reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            observation_id INTEGER NOT NULL REFERENCES capability_observations(id),
            reviewed_at TEXT NOT NULL,
            reviewer TEXT NOT NULL,
            decision TEXT NOT NULL CHECK (decision IN ('pass', 'fail')),
            note TEXT
        )""",
    ),
    (
        21,
        """CREATE TABLE category_signoffs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            signed_at TEXT NOT NULL,
            model_key TEXT NOT NULL,        -- model digest when known, else the model id
            task_category TEXT NOT NULL,
            signed_by TEXT NOT NULL,
            note TEXT,
            revoked_at TEXT
        )""",
    ),
    (22, "ALTER TABLE capability_observations ADD COLUMN peak_vram_bytes INTEGER"),
    (23, "ALTER TABLE capability_observations ADD COLUMN peak_gpu_util_percent REAL"),
    # fast = thinking off, think = deeper reasoning; a different capability, so it is recorded.
    (24, "ALTER TABLE capability_observations ADD COLUMN mode TEXT"),
    (
        25,
        """CREATE TABLE api_clients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            token_hash TEXT NOT NULL UNIQUE,   -- SHA-256 of the token; the token itself is never stored
            scopes TEXT NOT NULL,
            created_at TEXT NOT NULL,
            last_used_at TEXT,
            revoked_at TEXT
        )""",
    ),
    (
        26,
        """CREATE TABLE reference_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_uid TEXT NOT NULL UNIQUE,    -- hash of the content, so a repeat is recognised and not stored twice
            source TEXT NOT NULL,
            external_id TEXT,
            symbol TEXT,
            kind TEXT,
            horizon TEXT,
            session TEXT,                      -- trading date, YYYY-MM-DD
            event TEXT,
            alert_at TEXT,                     -- timezone-aware ISO time when known, else NULL
            published_json TEXT NOT NULL DEFAULT '{}',
            provenance TEXT NOT NULL,
            status TEXT NOT NULL,              -- TRANSCRIBED or PENDING_TRANSCRIPTION
            image_sha256 TEXT,
            image_path TEXT,                   -- where the archived screenshot lives, if archived
            received_at TEXT NOT NULL
        )""",
    ),
    (27, "CREATE INDEX reference_alerts_session ON reference_alerts(session)"),
    (
        28,
        """CREATE TABLE reference_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session TEXT NOT NULL,
            created_at TEXT NOT NULL,
            status TEXT NOT NULL,
            report_json TEXT NOT NULL
        )""",
    ),
    (
        29,
        """CREATE TABLE intelligence_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            finished_at TEXT,
            client TEXT NOT NULL,
            request_id TEXT NOT NULL,
            capability TEXT NOT NULL,
            priority TEXT NOT NULL,
            status TEXT NOT NULL,
            model TEXT,
            location TEXT,
            seconds REAL,
            context_json TEXT NOT NULL,
            result_json TEXT
        )""",
    ),
    (30, "CREATE INDEX intelligence_requests_created ON intelligence_requests(created_at)"),
    # T-128 application registry metadata: comma-separated tags; capabilities NULL = every capability (as before).
    (31, "ALTER TABLE api_clients ADD COLUMN tags TEXT NOT NULL DEFAULT ''"),
    (32, "ALTER TABLE api_clients ADD COLUMN capabilities TEXT"),
    (33, "ALTER TABLE api_clients ADD COLUMN description TEXT"),
    # T-2450 Ask MarketMind: the conversation history, append-only (a row is never updated); kept on this machine because
    # an answer can name the owner's own positions (never in browser storage)
    (
        34,
        """CREATE TABLE ask_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            client TEXT NOT NULL,
            symbol TEXT,
            question TEXT NOT NULL,
            answer TEXT NOT NULL,              -- only the sentences that passed the checks (withheld text is never kept)
            withheld TEXT,
            provider TEXT,
            model TEXT
        )""",
    ),
    (35, "CREATE INDEX ask_messages_conversation ON ask_messages(conversation_id, id)"),
    # Owner 7 Nov 2026: every pullback read with its facts, who answered and what happened next (pullback_store); the
    # record it builds says whether the reads work, so nothing here is deleted by a retention job.
    (
        36,
        """CREATE TABLE pullback_reads (
            read_id TEXT PRIMARY KEY,          -- one per position, level and candle
            position_id TEXT NOT NULL,
            tradingsymbol TEXT,
            underlying TEXT,
            timeframe TEXT NOT NULL,
            candle_at TEXT NOT NULL,
            trigger_at TEXT NOT NULL,
            facts_json TEXT NOT NULL,
            state TEXT NOT NULL,               -- PENDING, READY, REJECTED, NOT_AVAILABLE
            read TEXT,
            confidence TEXT,
            why_json TEXT,
            add_json TEXT,
            provider TEXT,
            model TEXT,
            seconds REAL,
            reason TEXT,
            limit_seconds REAL NOT NULL,
            created_at TEXT NOT NULL,
            answered_at TEXT,
            outcome_json TEXT,
            scored_at TEXT
        )""",
    ),
    (37, "CREATE INDEX pullback_reads_position ON pullback_reads(position_id, trigger_at)"),
    # T-3623: each prompt version's scores on the fixed test set, and whether it replaced the version in use
    (
        38,
        """CREATE TABLE pullback_prompt_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            version TEXT NOT NULL,
            prompt_sha TEXT NOT NULL,
            testset_sha TEXT,
            model TEXT,
            scored_at TEXT NOT NULL,
            scores_json TEXT NOT NULL,
            decision TEXT NOT NULL,
            why TEXT
        )""",
    ),
    # T-3716: every AI read leaves one row with how it ended, and what happened next where it makes a claim (read_ledger).
    # No question or answer text; never deleted by a retention job (it is the record that says whether the AI works).
    (
        39,
        """CREATE TABLE ai_reads (
            read_id TEXT PRIMARY KEY,
            feature TEXT NOT NULL,             -- ask, ...
            subject TEXT,
            provider TEXT,                     -- the provider asked
            model TEXT,
            shown_by TEXT NOT NULL,            -- ai | code: who wrote the sentences that were shown
            issued_at TEXT NOT NULL,
            status TEXT NOT NULL,              -- answered | withheld | failed (the AI's own answer)
            reason TEXT,
            sentences INTEGER NOT NULL,        -- the AI's own sentences that passed
            claim_json TEXT,                   -- what the read says will happen, when it can be scored
            outcome_json TEXT,                 -- what happened next, written once
            scored_at TEXT
        )""",
    ),
    (40, "CREATE INDEX ai_reads_feature ON ai_reads(feature, issued_at)"),
]


def default_data_dir() -> Path:
    override = os.environ.get("AI_DATA_DIR")
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME")
    return Path(base) / "AIAD" if base else Path.home() / ".local" / "share" / "AIAD"


def connect(path: Path, *, any_thread: bool = False) -> sqlite3.Connection:
    """``any_thread``: one connection used step by step from worker threads, never at the same time (T-2458: a
    streamed answer runs each step of its generator in a worker thread)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5.0, check_same_thread=not any_thread)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    try:
        conn.execute("PRAGMA journal_mode = WAL")
    except sqlite3.DatabaseError:
        pass  # some filesystems reject WAL; keep default journaling
    return conn


def migrate(conn: sqlite3.Connection) -> int:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY)")
    done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    for version, sql in MIGRATIONS:
        if version in done:
            continue
        with conn:
            conn.execute(sql)
            conn.execute("INSERT INTO schema_migrations(version) VALUES (?)", (version,))
    return max(r[0] for r in conn.execute("SELECT version FROM schema_migrations"))


def connect_db(path: str, timeout: float = 3.0) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=timeout)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn
