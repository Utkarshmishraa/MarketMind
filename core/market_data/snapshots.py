"""Kite intraday snapshot recorder (T-164).

Every minute while the NSE session is OPEN, the option chains (ATM±20, both legs) and indices are stored in
SQLite, so a session's OI and price history survives for the post-market review, accuracy checks and the
history-based Insight analytics (OI timeline, PCR trend, buildup, price-vs-OI). Read-only towards trading: it
reads Kite through the same cached InsightData object the API uses and writes only its own database.
"""
from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
import threading
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import shared.session
from market_data import record_budget
from market_data.chain import RECORD_EVERY, STRIKES_EACH_SIDE, InsightData, chain_symbols, market_session
from market_data.domain.chain_view import kite_time
from market_data.final_chains import prepare_final_chains
from market_data.options import IST
from shared.observability.incidents import IncidentLog
from shared.observability.packed_read import packed_rows
from shared.observability.sqlite_pool import pooled_connection

log = logging.getLogger(__name__)
# T-3662 (owner 16 Nov 2026: every index's option data, no index restricted): by default EVERY index whose chain
# market-data builds (chain.chain_symbols: instruments.yaml rows naming an F&O root, NSE and BSE); INSIGHT_SNAPSHOT_SYMBOLS
# (registry data.snapshot_symbols) narrows it on one machine only. The Kite budget is checked each pass (recording_plan).
SYMBOLS = (tuple(s.strip().upper() for s in os.getenv("INSIGHT_SNAPSHOT_SYMBOLS", "").split(",") if s.strip())
           or chain_symbols())


def recording_plan(symbols: tuple[str, ...]) -> record_budget.RecordPlan:
    """T-3662: the recorder's Kite budget for ``symbols`` against kite_limits.yaml's targets (kite_limiter.interval,
    with any machine override), in Kite /quote batches of kite.QUOTE_BATCH; rotates instead of dropping when the full
    set does not fit (record_budget)."""
    import kite_limiter
    from market_data.kite import QUOTE_BATCH
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    return record_budget.plan(tuple(symbols), 1.0 / kite_limiter.interval("quote"),
                              1.0 / kite_limiter.interval("historical"), QUOTE_BATCH, STRIKES_EACH_SIDE,
                              index_list=len(INDEX_SPOT_NAMES))

SCHEMA = """
CREATE TABLE IF NOT EXISTS chain_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    captured_at TEXT NOT NULL,            -- IST, minute the snapshot belongs to
    quote_time TEXT,                      -- latest exchange timestamp in the quotes
    symbol TEXT NOT NULL, expiry TEXT NOT NULL, source TEXT NOT NULL,
    spot REAL, atm REAL, pcr REAL, pcr_atm_5 REAL, max_pain REAL,
    total_ce_oi INTEGER, total_pe_oi INTEGER,
    UNIQUE(symbol, captured_at, expiry)
);
CREATE TABLE IF NOT EXISTS chain_rows (
    snapshot_id INTEGER NOT NULL REFERENCES chain_snapshots(id) ON DELETE CASCADE,
    strike REAL NOT NULL, side TEXT NOT NULL,
    ltp REAL, bid REAL, ask REAL, oi INTEGER, oi_change INTEGER, volume REAL, iv REAL,
    PRIMARY KEY (snapshot_id, strike, side)
);
CREATE TABLE IF NOT EXISTS index_snapshots (
    captured_at TEXT NOT NULL, symbol TEXT NOT NULL, last REAL, change REAL, percent_change REAL,
    source TEXT NOT NULL, PRIMARY KEY (symbol, captured_at)
);
-- T-2424: a session minute the Recorder did not capture (market-data restarted, a pass skipped, every chain failed) is
-- stored as a labelled gap, never a silent hole and never a filled bar. A minute later recorded from a real source
-- is no longer a gap (gaps() leaves out every minute that has a snapshot).
-- T-3028: each pruned session's ATM IV per symbol (the value ATM_IV_SQL gives for that day), kept when the session's
-- snapshots leave the store after 5 trading days, so the option guide's IV history never shrinks to the hot window.
CREATE TABLE IF NOT EXISTS atm_iv_daily (
    symbol TEXT NOT NULL, day TEXT NOT NULL, iv REAL NOT NULL, PRIMARY KEY (symbol, day)
);
CREATE TABLE IF NOT EXISTS snapshot_gaps (
    captured_at TEXT PRIMARY KEY,         -- IST, the minute that was not captured
    reason TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS chain_snapshots_day ON chain_snapshots(symbol, captured_at);
-- T-2130: the day counts of every symbol (day_counts, summary, prune) range over captured_at without a symbol
CREATE INDEX IF NOT EXISTS index_snapshots_captured ON index_snapshots(captured_at);
"""
# T-1415: the option guide's ATM-IV history (SnapshotStore.atm_iv_history: ATM_IV_SQL) finds each day's last snapshot
# with a correlated MAX(captured_at) per (symbol, substr(captured_at, 1, 10)); without this index every snapshot row
# re-scanned the symbol's whole history (318-442 ms per symbol on the 22 Oct copy, 1 ms with it). Created after the
# expiry-key migration, which rebuilds chain_snapshots and would otherwise drop it with the old table.
DAY_INDEX = ("CREATE INDEX IF NOT EXISTS chain_snapshots_symbol_day "
             "ON chain_snapshots(symbol, substr(captured_at, 1, 10), captured_at)")
# T-2982 (moved from ideas/option_guide.py, which opened this file directly and had no mount for it in Docker): each
# session's last snapshot ATM IV. Keep the substr expression exactly as in DAY_INDEX, or SQLite stops using the index.
ATM_IV_SQL = ("SELECT substr(s.captured_at,1,10) AS day, AVG(r.iv) FROM chain_snapshots s "
              "JOIN chain_rows r ON r.snapshot_id = s.id AND r.strike = s.atm "
              "WHERE s.symbol = ? AND substr(s.captured_at,1,10) < ? AND r.iv IS NOT NULL AND r.iv > 0 "
              "AND s.captured_at = (SELECT MAX(x.captured_at) FROM chain_snapshots x "
              "WHERE x.symbol = s.symbol AND substr(x.captured_at,1,10) = substr(s.captured_at,1,10)) "
              "GROUP BY day ORDER BY day")
# T-2130: the all-symbol day reads (day_counts, summary, prune) need captured_at first; made after the migration too.
CAPTURED_INDEX = "CREATE INDEX IF NOT EXISTS chain_snapshots_captured ON chain_snapshots(captured_at)"


# T-2130 / T-2377: day_range lives in shared.contracts.session_date (shared with the replay tools, which may not
# import market_data); re-bound here for this module's readers.
from shared.contracts.session_date import day_range  # noqa: E402


def _days_clause(column: str, days: list[str]) -> tuple[str, list[str]]:
    """``(column in day 1 OR ...)`` inside the envelope [first lo, last hi), so the planner can range the index."""
    bounds = [day_range(d) for d in days]
    terms = " OR ".join(f"({column} >= ? AND {column} < ?)" for _ in bounds)
    args = [v for pair in bounds for v in pair]
    return (f"{column} >= ? AND {column} < ? AND ({terms})",
            [min(lo for lo, _ in bounds), max(hi for _, hi in bounds), *args])


def keep_days() -> int:
    """T-3028 (owner 6 Nov 2026: raw data stays 5 TRADING days in the live stores, older days only in the compressed
    archive on D: and the verified external copy): the sessions before today kept in this store (shared.session counts
    them: weekends and holidays never shorten the window). 0 = keep every day. Was a calendar-day count, default 0.
    The default 5 is the registry row data.snapshot_days (INSIGHT_SNAPSHOT_DAYS, decided by the owner)."""
    try:
        return max(0, int(os.getenv("INSIGHT_SNAPSHOT_DAYS", "5")))
    except ValueError:
        return 5   # an unreadable setting keeps the owner's window, never "delete everything" or "keep forever"


# T-2191 / T-2202 (live 29 Oct: confluence p95 1.8 s, atm-signals p95 4.4 s in session): every signal model computation
# (signals.compute, once per chain build per symbol and strike range: every ~30 s since T-1954) re-read and re-built the
# option series of the warm-up days (warmup_days, two earlier sessions) from SQLite although those rows cannot change:
# two thirds of the rows of every computation by the close (synthetic 3-day store: chain_rows 54 of 106 ms per compute).
# One day's read (headers, or rows of one expiry and strike range) is now held in memory keyed on that day's snapshot
# version (count, newest id: it changes with every recorded, restored or pruned snapshot of the day, read in the same
# transaction as the rows), so an unchanged day is never read twice; a changed day is read again. Technical bound, no
# trading value: at most this many held option-leg rows (least recently used day reads leave first).
# T-4043 (live 17 Nov: market-data 550 of 640 MB, +151 MB in the session): one held option-leg row weighs ~627 bytes
# (measured with tracemalloc on Python 3.11, a full synthetic 41-strike day), so the old 200,000-row bound let this one
# cache reach ~125 MB beside the candle cache's ~106 MB, more than the container leaves them. UNCALIBRATED technical
# bound (~63 MB at the measured weight), no trading value: four indices' warm-up and today reads at show 2 (~45,000
# rows at the close) plus one wider confluence read stay held, so nothing is read twice in normal use.
DAY_READ_MAX_ROWS = 100_000
# T-4043: the strike range of a "rows" read follows the ATM, so as the spot moved through the session each new
# range of an EARLIER day (whose version never changes) was held beside every older one until the row bound pushed it
# out: the day's same legs kept again and again, the cache's in-session growth. At most this many strike ranges of one
# (symbol, day, expiry) are held, least recently used first; an evicted range is read again from SQLite unchanged.
# UNCALIBRATED technical bound, no trading value (the ATM's current range, its neighbours, and a wider confluence read).
DAY_READ_RANGES_KEPT = 4
# T-4043: a thread that finds a day read of the same key in flight waits this long for it (then reads for itself).
# UNCALIBRATED technical bound, no trading value (a day read is ~0.1 s alone).
DAY_FLIGHT_WAIT_S = 30.0


def _file_ident(path: Path) -> tuple[int, int] | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_dev, st.st_ino)


class SnapshotStore:
    def __init__(self, path: Path, clock=None):
        self.path = path
        self._clock = clock or (lambda: datetime.now(IST))   # T-4043: the IST day of the first eviction line
        self._day_reads: OrderedDict[tuple, tuple[tuple, object, int]] = OrderedDict()   # key -> (version, value, rows)
        self._day_rows = 0
        self.pressure_rows: int | None = None   # T-4043: the governor's lower cap while memory is short
        self._evicted_logged: str | None = None   # T-4043: the IST day the bound's first eviction was logged
        self._day_lock = threading.Lock()   # compute runs in worker threads
        self._flights: dict[tuple, threading.Event] = {}   # T-4043: the keys being read now (one reader each)
        self.day_read_counts = {"hits": 0, "reads": 0, "extends": 0}
        self._schema_lock = threading.Lock()
        self._schema_ident: tuple[int, int] | None = None   # (st_dev, st_ino) of the file the schema was made on
        self.schema_runs = 0
        self.last_prune: dict | None = None   # T-3028: what the last prune removed and kept (with the reasons)

    def memory_entries(self) -> dict[str, int]:
        """T-4076: the held day-read rows, in the unit of DAY_READ_MAX_ROWS (memory_budget)."""
        return {"snapshot_day_rows": self._day_rows}

    def _day_cap(self) -> int:
        """The rows the day reads may hold now: DAY_READ_MAX_ROWS, or the lower cap the memory governor set under pressure."""
        return DAY_READ_MAX_ROWS if self.pressure_rows is None else min(DAY_READ_MAX_ROWS, self.pressure_rows)

    def shed_day_reads(self, keep: float) -> int:
        """T-4043: the memory governor's relief (market_data.memory_budget.relieve): the held day reads are cut to ``keep``
        (0-1) of the rows held now, least recently used first, AND the cap drops to that size until ``relax_day_reads``:
        the minute's readers would otherwise read the same days back at once (the hot set is read every minute). A read
        the cap cannot hold is answered whole from the store, as before T-4145. Returns the rows released."""
        with self._day_lock:
            before = self._day_rows
            self.pressure_rows = max(1, int(before * keep))
            while self._day_rows > self.pressure_rows and self._day_reads:
                self._day_rows -= self._day_reads.popitem(last=False)[1][2]
            return before - self._day_rows

    def relax_day_reads(self) -> None:
        """The memory pressure is over: the day reads may hold DAY_READ_MAX_ROWS again."""
        self.pressure_rows = None

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """This thread's pooled connection to the store (shared.observability.sqlite_pool: WAL, synchronous=NORMAL,
        busy_timeout 30 s, foreign keys ON for the ON DELETE CASCADE of chain_rows); commit on success, roll back on an
        error. Rows are plain tuples. T-2441 (30 Oct 12:00 IST: the hourly safety copy read a torn snapshots.db): every
        operation used to open its own sqlite3 connection, re-run the schema work and leave the connection to the
        garbage collector, so the -wal/-shm files came and went with each one (SQLite deletes them when the LAST
        connection closes, https://sqlite.org/wal.html) and a reader on the read-only mount found none. The pooled
        connections live as long as their threads, so the WAL stays while market-data runs; the schema work runs once
        per database file (_ensure_schema)."""
        self._ensure_schema()
        with pooled_connection(self.path, busy_ms=30000, foreign_keys=True) as conn:
            conn.row_factory = None     # the pool hands out sqlite3.Row; this store's readers unpack plain tuples
            yield conn

    def _ensure_schema(self) -> None:
        """Create / migrate the schema once per database file: again only when the file is new or was replaced (a
        different inode), never on every operation."""
        with self._schema_lock:
            ident = _file_ident(self.path)
            if ident is not None and ident == self._schema_ident:
                return
            # Existing installations use UNIQUE(symbol, captured_at). FK checks stay off for the short table rebuild
            # (_migrate_expiry_key); every later checkout of the pooled connection turns them back on.
            with pooled_connection(self.path, busy_ms=30000, foreign_keys=False) as conn:
                conn.executescript(SCHEMA)
                self._migrate_expiry_key(conn)
                conn.execute(DAY_INDEX)
                conn.execute(CAPTURED_INDEX)
                # Additive upgrade; serialize concurrent first connections and preserve legacy rows as unknown rather
                # than reconstructing quote identities.
                columns = {row[1] for row in conn.execute("PRAGMA table_info(chain_rows)")}
                additions = (("tradingsymbol", "TEXT"), ("instrument_token", "INTEGER"),
                             ("quote_time", "TEXT"), ("iv_source", "TEXT"))
                if any(name not in columns for name, _ in additions):
                    conn.execute("BEGIN IMMEDIATE")
                    columns = {row[1] for row in conn.execute("PRAGMA table_info(chain_rows)")}
                    for name, kind in additions:
                        if name not in columns:
                            conn.execute(f"ALTER TABLE chain_rows ADD COLUMN {name} {kind}")
                    conn.commit()
            self._schema_ident = _file_ident(self.path)
            self.schema_runs += 1

    @staticmethod
    def _migrate_expiry_key(conn: sqlite3.Connection) -> None:
        """Upgrade the old one-expiry-per-minute key while preserving snapshot IDs and child rows."""
        unique_keys = []
        for _, name, unique, *_ in conn.execute("PRAGMA index_list(chain_snapshots)"):
            if unique:
                unique_keys.append(tuple(row[2] for row in conn.execute(f'PRAGMA index_info("{name}")')))
        if ("symbol", "captured_at", "expiry") in unique_keys:
            return
        if ("symbol", "captured_at") not in unique_keys:
            raise sqlite3.DatabaseError("unrecognized chain_snapshots uniqueness key")

        conn.executescript("""
            BEGIN IMMEDIATE;
            DROP INDEX IF EXISTS chain_snapshots_day;
            ALTER TABLE chain_rows RENAME TO chain_rows_old_key;
            ALTER TABLE chain_snapshots RENAME TO chain_snapshots_old_key;
            CREATE TABLE chain_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                captured_at TEXT NOT NULL,
                quote_time TEXT,
                symbol TEXT NOT NULL,
                expiry TEXT NOT NULL,
                source TEXT NOT NULL,
                spot REAL,
                atm REAL,
                pcr REAL,
                pcr_atm_5 REAL,
                max_pain REAL,
                total_ce_oi INTEGER,
                total_pe_oi INTEGER,
                UNIQUE(symbol, captured_at, expiry)
            );
            INSERT INTO chain_snapshots SELECT * FROM chain_snapshots_old_key;
            CREATE TABLE chain_rows (
                snapshot_id INTEGER NOT NULL REFERENCES chain_snapshots(id) ON DELETE CASCADE,
                strike REAL NOT NULL,
                side TEXT NOT NULL,
                ltp REAL,
                bid REAL,
                ask REAL,
                oi INTEGER,
                oi_change INTEGER,
                volume REAL,
                iv REAL,
                PRIMARY KEY(snapshot_id, strike, side)
            );
            INSERT INTO chain_rows SELECT * FROM chain_rows_old_key;
            DROP TABLE chain_rows_old_key;
            DROP TABLE chain_snapshots_old_key;
            CREATE INDEX chain_snapshots_day ON chain_snapshots(symbol, captured_at);
            COMMIT;
        """)

    def save_chain(self, minute: datetime, chain: dict) -> bool:
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO chain_snapshots (captured_at, quote_time, symbol, expiry, source, spot, atm, pcr, "
                "pcr_atm_5, max_pain, total_ce_oi, total_pe_oi) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (minute.isoformat(), chain.get("timestamp"), chain["symbol"], chain["expiry"], chain["source"],
                 chain.get("spot_price"), chain.get("atm_strike"), chain.get("pcr"), chain.get("pcr_atm_5"),
                 chain.get("max_pain"), chain.get("total_ce_oi"), chain.get("total_pe_oi")))
            if not cur.rowcount:
                return False                              # this minute is already recorded
            sid = cur.lastrowid
            conn.executemany(
                "INSERT INTO chain_rows (snapshot_id,strike,side,ltp,bid,ask,oi,oi_change,volume,iv,"
                "tradingsymbol,instrument_token,quote_time,iv_source) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [(sid, row["strikePrice"], side, row[side]["lastPrice"], row[side]["bidprice"], row[side]["askPrice"],
                  row[side]["openInterest"], row[side]["changeinOpenInterest"], row[side]["totalTradedVolume"],
                  row[side]["impliedVolatility"], row[side].get("tradingsymbol"), row[side].get("instrument_token"),
                  self._quote_time(row[side].get("timestamp")), row[side].get("iv_source"))
                 for row in chain.get("strikes", []) for side in ("CE", "PE")])
        return True

    @staticmethod
    def _quote_time(value):
        stamp = kite_time(value)
        return stamp.astimezone(timezone.utc).isoformat() if stamp else None

    def save_indices(self, minute: datetime, indices: dict) -> None:
        with self.connect() as conn:
            conn.executemany(
                "INSERT OR IGNORE INTO index_snapshots VALUES (?,?,?,?,?,?)",
                [(minute.isoformat(), i["symbol"], i.get("last"), i.get("change"), i.get("percent_change"),
                  indices.get("source", "KITE")) for i in indices.get("indices", [])])

    def record_gaps(self, minutes: list[datetime], reason: str) -> int:
        """T-2424: store these session minutes as labelled gaps (a minute already a gap keeps its first reason)."""
        if not minutes:
            return 0
        with self.connect() as conn:
            cur = conn.executemany("INSERT OR IGNORE INTO snapshot_gaps (captured_at, reason) VALUES (?,?)",
                                   [(m.isoformat(), reason) for m in minutes])
        return cur.rowcount

    def gaps(self, day: str) -> list[dict]:
        """T-2424: the day's labelled gaps, oldest first: [{"time": "HH:MM", "timestamp", "reason"}]. A minute that has
        a recorded snapshot (a later backfill from a real source) is not a gap any more and is left out."""
        lo, hi = day_range(day)
        with self.connect() as conn:
            rows = packed_rows(conn,   # T-4303: every read below fetches its rows in ONE SQLite step (shared.observability.packed_read)
                "SELECT g.captured_at, g.reason FROM snapshot_gaps g WHERE g.captured_at >= ? AND g.captured_at < ? "
                "AND NOT EXISTS (SELECT 1 FROM chain_snapshots s WHERE s.captured_at = g.captured_at) "
                "AND NOT EXISTS (SELECT 1 FROM index_snapshots i WHERE i.captured_at = g.captured_at) "
                "ORDER BY g.captured_at", (lo, hi), 2)
        return [{"time": at[11:16], "timestamp": at, "reason": reason} for at, reason in rows]

    def last_recorded(self, day: str) -> datetime | None:
        """T-2424: the newest minute of the day with a snapshot (chain or index), None when nothing is recorded."""
        lo, hi = day_range(day)
        with self.connect() as conn:
            row = conn.execute(
                "SELECT MAX(at) FROM (SELECT MAX(captured_at) AS at FROM chain_snapshots WHERE captured_at >= ? AND captured_at < ? "
                "UNION ALL SELECT MAX(captured_at) FROM index_snapshots WHERE captured_at >= ? AND captured_at < ?)",
                (lo, hi, lo, hi)).fetchone()
        return datetime.fromisoformat(row[0]) if row and row[0] else None

    def previous_chain_oi(self, symbol: str, before_day: str, expiry: str | None = None) -> dict | None:
        """Last recorded chain ΔOI per strike from the latest session before ``before_day``."""
        where_expiry = " AND expiry = ?" if expiry else ""
        args: list = [symbol.upper(), f"{before_day}T00:00:00"]
        if expiry:
            args.append(expiry)
        with self.connect() as conn:
            header = conn.execute(
                "SELECT id, substr(captured_at, 1, 10), captured_at, atm FROM chain_snapshots "
                # T-1287: recorded chains are labelled KITE_LIVE / KITE_CLOSED (never plain 'KITE'), so the old filter
                # matched nothing; a KITE_STALE chain is not a session baseline.
                "WHERE symbol = ? AND captured_at < ? AND source IN ('KITE_LIVE', 'KITE_CLOSED', 'KITE')" + where_expiry +
                " ORDER BY captured_at DESC LIMIT 1", args).fetchone()
            if not header:
                return None
            sid, day, captured_at, atm = header
            rows = packed_rows(conn,
                "SELECT strike, side, oi, oi_change FROM chain_rows WHERE snapshot_id = ? ORDER BY strike, side", (sid,), 4)
        strikes: dict[float, dict] = {}
        for strike, side, oi, oi_change in rows:
            row = strikes.setdefault(strike, {"strike": strike})
            prefix = "ce" if side == "CE" else "pe"
            row[f"{prefix}_oi"] = oi
            row[f"{prefix}_oi_chg"] = oi_change
        return {"date": day, "timestamp": captured_at, "expiry": None if not expiry else expiry,
                "atm_strike": atm,
                "strike_comparison": list(strikes.values())}

    def prune(self, now: datetime, outbox: Path | str | None = None) -> int:
        """T-3028: delete every session older than the hot window (``keep_days`` trading sessions before today, counted
        by shared.session). With INSIGHT_ARCHIVE_REQUIRED on (default) a day is deleted only when BOTH copies verify:
        the market-data archive on D: (T-183, ``market_data.archive.prune_blocker``: checksums and at least as many
        snapshots as stored) and the day's Kite archive with its external-drive receipt (``shared.contracts.
        archive_copy``, owner 6 Nov: "data on D drive only to be deleted once a copy is done on external drive").
        Every other old day is kept and its reason logged (``insight_snapshot_prune_kept``). A pruned day's ATM IV
        per symbol moves to ``atm_iv_daily`` first, so the IV history stays whole."""
        from market_data import archive   # lazy: archive imports this module
        from shared.contracts.archive_copy import external_copy_blocker

        keep = keep_days()
        if keep == 0:   # kept forever
            self.last_prune = {"removed": [], "kept": {}, "deleted_snapshots": 0, "cutoff": None}
            return 0
        today = now.astimezone(IST).date() if now.tzinfo else now.date()
        cutoff = shared.session.oldest_kept_session(today, keep).isoformat()   # days before it may leave
        required = archive.archive_required()
        deleted, pruned, kept = 0, [], {}
        lo_cut = day_range(cutoff)[0]
        with self.connect() as conn:
            days = [d for (d,) in conn.execute(
                "SELECT DISTINCT substr(captured_at, 1, 10) FROM chain_snapshots WHERE captured_at < ? UNION "
                "SELECT DISTINCT substr(captured_at, 1, 10) FROM index_snapshots WHERE captured_at < ? ORDER BY 1",
                (lo_cut, lo_cut))]
        for day in days:
            # the external-drive rule always applies; INSIGHT_ARCHIVE_REQUIRED off skips only the market-data archive
            counts = self.day_counts(day)
            reason = (archive.prune_blocker(self, day) if required else None) or external_copy_blocker(
                day, {"oi_chain": sum(counts["chain_snapshots"].values()),
                      "index_snapshots": counts["index_snapshots"]}, outbox)
            if reason:
                kept[day] = reason
                continue
            lo, hi = day_range(day)
            with self.connect() as conn:
                conn.execute("INSERT OR REPLACE INTO atm_iv_daily (symbol, day, iv) "
                             "SELECT s.symbol, ?, AVG(r.iv) FROM chain_snapshots s "
                             "JOIN chain_rows r ON r.snapshot_id = s.id AND r.strike = s.atm "
                             "WHERE s.captured_at >= ? AND s.captured_at < ? AND r.iv IS NOT NULL AND r.iv > 0 "
                             "AND s.captured_at = (SELECT MAX(x.captured_at) FROM chain_snapshots x "
                             "WHERE x.symbol = s.symbol AND x.captured_at >= ? AND x.captured_at < ?) GROUP BY s.symbol",
                             (day, lo, hi, lo, hi))
                n = conn.execute("DELETE FROM chain_snapshots WHERE captured_at >= ? AND captured_at < ?", (lo, hi)).rowcount
                conn.execute("DELETE FROM index_snapshots WHERE captured_at >= ? AND captured_at < ?", (lo, hi))
            deleted += n
            pruned.append(day)
        if days:
            fields = {"cutoff": cutoff, "keep_sessions": keep, "archive_required": required, "pruned_days": pruned,
                      "deleted_snapshots": deleted, "kept_days": kept}
            log.info("snapshot prune: pruned %s, kept %s", pruned, kept,
                     extra={"log_event": "insight_snapshot_prune", "log_fields": fields})
            if kept:
                log.warning("snapshot prune kept %d day(s) older than %d sessions: %s", len(kept), keep,
                            "; ".join(f"{d}: {r}" for d, r in kept.items()),
                            extra={"log_event": "insight_snapshot_prune_kept", "log_fields": {"kept_days": kept}})
        self.last_prune = {"removed": pruned, "kept": kept, "deleted_snapshots": deleted, "cutoff": cutoff}
        return deleted

    def day_counts(self, day: str) -> dict:
        """Row counts for one IST day: snapshots and rows per symbol, index rows."""
        bounds = day_range(day)
        with self.connect() as conn:
            snaps = conn.execute("SELECT symbol, COUNT(*) FROM chain_snapshots WHERE captured_at >= ? AND captured_at < ?"
                                 " GROUP BY symbol", bounds).fetchall()
            # the day's snapshots first (CROSS JOIN keeps that order; +symbol stops the planner walking the whole
            # (symbol, captured_at) index to skip the GROUP BY sort), then each one's rows by primary key
            rows = conn.execute("SELECT s.symbol, COUNT(*) FROM chain_snapshots s CROSS JOIN chain_rows r ON s.id = r.snapshot_id "
                                "WHERE s.captured_at >= ? AND s.captured_at < ? GROUP BY +s.symbol", bounds).fetchall()
            idx = conn.execute("SELECT COUNT(*) FROM index_snapshots WHERE captured_at >= ? AND captured_at < ?",
                               bounds).fetchone()[0]
        return {"chain_snapshots": dict(snaps), "chain_rows": dict(rows), "index_snapshots": idx}

    def timeline(self, symbol: str, day: str, expiry: str | None = None) -> list[dict]:
        """Per-minute OI totals for one IST day and ONE expiry, in the remote Insight `timeline` shape.

        The recorder stores the two nearest expiries every minute (T-599). Before 23 Oct this read every snapshot of the
        day, so each minute had a front-expiry and a next-expiry point: the Options OI timeline zigzagged between the two
        totals (drawn as a flat block with spikes). `expiry` is the chain the page shows; without it the day's front
        (earliest recorded) expiry is used, like the other default analytics. T-2187 (live 29 Oct: OI analytics p95
        2.0 s in session): every OI-analytics read summed the day's chain rows again (by the close ~30 000 rows per
        read, several reads a minute per open page); the answer is now held while the day is unchanged (_day_read:
        read again after each recorded minute). The returned list is shared: callers never change it.

        T-3982 (live 17 Nov 2026: the line jumped 15-150 % whenever the nearest strike moved): each point summed the
        snapshot's header totals, i.e. the recorded window of ATM +-20 strikes, which moves with the price, so a strike
        entering or leaving the window looked like positions opening or closing. Now every point sums ONE fixed strike
        set for the day (the inner half of the day's first snapshot's recorded window around its nearest strike), and
        puts vs calls is that set's ratio; a minute whose snapshot lacks any strike of the set has
        no totals (not drawn). Each point names the set (sum_low / sum_high / sum_strikes)."""
        symbol = symbol.upper()

        def sql(strikes: tuple, newer: str = "") -> str:
            inside = f"r.strike IN ({','.join('?' * len(strikes))})"
            return ("SELECT s.captured_at, s.spot, "
                    f"SUM(CASE WHEN r.side='CE' AND {inside} THEN r.oi END), SUM(CASE WHEN r.side='PE' AND {inside} THEN r.oi END), "
                    f"COUNT(DISTINCT CASE WHEN {inside} THEN r.strike END), "
                    f"SUM(CASE WHEN r.side='CE' AND {inside} THEN r.oi_change END), "
                    f"SUM(CASE WHEN r.side='PE' AND {inside} THEN r.oi_change END) "
                    "FROM chain_snapshots s LEFT JOIN chain_rows r ON r.snapshot_id = s.id "
                    f"WHERE s.symbol = ? AND s.captured_at >= ? AND s.captured_at < ? AND s.expiry = ?{newer} "
                    "GROUP BY s.id ORDER BY s.captured_at")

        def fixed_strikes(conn, lo, hi, chosen) -> tuple:
            first = conn.execute("SELECT id, atm FROM chain_snapshots WHERE symbol = ? AND captured_at >= ? AND captured_at < ?"
                                 " AND expiry = ? ORDER BY captured_at, id LIMIT 1", (symbol, lo, hi, str(chosen))).fetchone()
            if not first:
                return ()
            ks = sorted(k for (k,) in packed_rows(conn, "SELECT DISTINCT strike FROM chain_rows WHERE snapshot_id = ?", (first[0],), 1))
            if len(ks) < 2 or first[1] is None:
                return tuple(ks)
            # the inner half of the first snapshot's own recorded window (ATM +-20 recorded -> +-10 summed), so the price can
            # move half a window before a strike of the set leaves the recording; derived from the data, no tuning value
            step = min(b - a for a, b in zip(ks, ks[1:]))
            each_side = min(sum(1 for k in ks if k < first[1]), sum(1 for k in ks if k > first[1])) // 2
            if each_side == 0:                              # a window too small to halve: its own strikes, all of them
                return tuple(ks)
            return tuple(k for k in ks if abs(k - first[1]) <= each_side * step + 1e-9)

        def run(conn, strikes, chosen, args, newer=""):
            if not strikes:
                return []
            rows = packed_rows(conn, sql(strikes, newer), (*(strikes * 5), *args), 7)
            span = {"sum_low": strikes[0], "sum_high": strikes[-1], "sum_strikes": len(strikes)}
            out = []
            for at, spot, ce, pe, seen, ce_chg, pe_chg in rows:
                if seen != len(strikes):                    # a strike of the set was not recorded this minute
                    ce = pe = ce_chg = pe_chg = None
                out.append({"time": at[11:16], "timestamp": at, "expiry": str(chosen), "spot": spot, "ce_oi": ce,
                            "pe_oi": pe, "ce_oi_chg": ce_chg, "pe_oi_chg": pe_chg,
                            "diff_oi": (ce - pe) if ce is not None and pe is not None else None,
                            "pcr": round(pe / ce, 3) if ce and pe is not None else None, **span})
            return out

        def read(conn, day):
            lo, hi = day_range(day)
            chosen = expiry
            if chosen is None:
                row = conn.execute("SELECT MIN(expiry) FROM chain_snapshots WHERE symbol = ? AND captured_at >= ?"
                                   " AND captured_at < ?", (symbol, lo, hi)).fetchone()
                chosen = row[0] if row else None
            if chosen is None:
                return [], 0
            out = run(conn, fixed_strikes(conn, lo, hi, chosen), chosen, (symbol, lo, hi, str(chosen)))
            return out, len(out)

        def extend(conn, day, held_version, held, version, _held_rows):
            """T-2995 (oi/analytics BANKNIFTY p95 3.7 s in session): the day's version changes every recorded minute, so
            the first read of each minute summed the WHOLE day's chain rows again (by the close tens of thousands of
            rows, more for the wider BANKNIFTY chain). When the only change since the held timeline is new snapshots
            recorded after its last point (ids above the held version's newest, none earlier in the day, nothing
            removed), only those snapshots are summed and appended; anything else is a full read."""
            if expiry is None or not held or held_version[1] is None:
                return None
            lo, hi = day_range(day)
            added, first_at = conn.execute(
                "SELECT count(*), min(captured_at) FROM chain_snapshots WHERE symbol = ? AND captured_at >= ? "
                "AND captured_at < ? AND id > ?", (symbol, lo, hi, held_version[1])).fetchone()
            if not added or held_version[0] + added != version[0] or first_at < held[-1]["timestamp"]:
                return None
            more = run(conn, fixed_strikes(conn, lo, hi, expiry), expiry, (symbol, lo, hi, str(expiry), held_version[1]),
                       newer=" AND s.id > ?")
            out = held + more
            return out, len(out)
        with self.connect() as conn:
            return self._day_read(conn, ("timeline", symbol, day, expiry), symbol, day, read, extend)

    # ── read paths for the computed analytics (market_data.signals) ─────────────────────────────────────────
    def recorded_days(self, symbol: str, limit: int = 5) -> list[str]:
        """Most recent IST days that have chain snapshots for the symbol, newest first."""
        with self.connect() as conn:
            return [d for (d,) in conn.execute(
                "SELECT DISTINCT substr(captured_at, 1, 10) FROM chain_snapshots WHERE symbol = ? ORDER BY 1 DESC LIMIT ?",
                (symbol.upper(), limit))]

    def chain_versions(self, symbols) -> dict[str, tuple]:
        """{symbol: (newest snapshot id, snapshot count)}: changes whenever a snapshot of the symbol is recorded or pruned
        (T-1660: the signal model cache's key). T-1973: every symbol of a read in ONE query on one connection (the
        atm-signals read asks four; one connection each cost more than the read itself)."""
        wanted = [str(s).upper() for s in symbols]
        out = {s: (None, 0) for s in wanted}
        if not wanted:
            return out
        marks = ",".join("?" for _ in wanted)
        with self.connect() as conn:
            for symbol, newest, count in conn.execute(
                    f"SELECT symbol, max(id), count(*) FROM chain_snapshots WHERE symbol IN ({marks}) GROUP BY symbol",
                    wanted):
                out[symbol] = (newest, count)
        return out

    def chain_headers(self, symbol: str, days: list[str]) -> list[dict]:
        """Snapshot headers (no rows) for the given IST days, oldest first (each day's read held while that day is
        unchanged: _day_read)."""
        if not days:
            return []
        symbol = symbol.upper()

        def read(conn, day):
            rows = packed_rows(conn,
                "SELECT id, captured_at, spot, atm, expiry, source FROM chain_snapshots "
                "WHERE symbol = ? AND captured_at >= ? AND captured_at < ? ORDER BY captured_at, id",
                (symbol, *day_range(day)), 6)
            out = [{"id": i, "at": at, "spot": spot, "atm": atm, "expiry": exp, "source": src}
                   for i, at, spot, atm, exp, src in rows]
            return out, len(out)
        with self.connect() as conn:
            return [h for day in sorted(set(days)) for h in self._day_read(conn, ("headers", symbol, day), symbol, day, read)]

    def chain_rows(self, symbol: str, ids: list[int] | None = None, days: list[str] | None = None,
                   expiry: str | None = None, strikes: tuple[float, float] | None = None,
                   *, prices_only: bool = False) -> dict[int, dict]:
        """{snapshot_id: {strike: {"CE": {...}, "PE": {...}}}} for explicit snapshot ids or whole days, optionally one
        expiry and a strike range (inclusive). A read of whole days (no ids) is held per day while that day is unchanged
        (_day_read); the returned rows are shared: callers read them, never change them.
        With prices_only each leg holds only ltp, for readers that build price bars."""
        symbol = symbol.upper()
        if ids is None and days:
            def legs_of(part: dict) -> int:
                return sum(len(sides) for legs in part.values() for sides in legs.values())

            def read(conn, day):
                part = self._select_rows(conn, symbol, None, [day], expiry, strikes, prices_only=prices_only)
                return part, legs_of(part)

            def extend(conn, day, held_version, held, version, held_rows):
                """T-4145 (19 Nov 2026: Option chain history reads of all 9 indexes 2-5 s in session): the day's
                version changes every recorded minute, so the first read of each minute per symbol read EVERY option
                row of the day again (by the close ~30,000 rows per index and expiry: the build-up timeline and
                strikes, price vs positions, the positions trend and the signal model's own range). When the only
                change since the held rows is snapshots recorded after them (ids above the held version's newest,
                nothing removed, restored or replaced: the count says so), only those snapshots' rows are read and
                added in a NEW dict (the held one is shared with its readers and never changed); anything else is a
                full read."""
                if held_version[1] is None:
                    return None
                added = conn.execute(
                    "SELECT count(*) FROM chain_snapshots WHERE symbol = ? AND captured_at >= ? AND captured_at < ? "
                    "AND id > ?", (symbol, *day_range(day), held_version[1])).fetchone()[0]
                if not added or held_version[0] + added != version[0]:
                    return None
                more = self._select_rows(conn, symbol, None, [day], expiry, strikes, after=held_version[1], prices_only=prices_only)
                return {**held, **more}, held_rows + legs_of(more)
            out: dict[int, dict] = {}
            with self.connect() as conn:
                for day in sorted(set(days)):
                    out.update(self._day_read(conn, ("prices" if prices_only else "rows", symbol, day, expiry, strikes), symbol, day, read, extend))
            return out
        with self.connect() as conn:
            return self._select_rows(conn, symbol, ids, days, expiry, strikes, prices_only=prices_only)

    def chain_totals(self, symbol: str, day: str, expiry: str, strikes: tuple[float, float] | None = None) -> dict[int, dict]:
        """{snapshot_id: {"ce_oi", "pe_oi", "ce_vol", "pe_vol"}} of one day and expiry, the legs' totals summed by SQLite
        (optionally only strikes in the inclusive range): what the positions trend needs, without building a dict of
        every option row of the day (T-4145 follow-up: ~30,000 rows per index by the close). A snapshot whose call or put
        open interest is all empty is left out, as history_api._totals did. Held per day while unchanged and brought
        up to a newer version from the new snapshots alone (like chain_rows); the returned dict is shared: never change it."""
        symbol = symbol.upper()

        def sums(conn, after: int | None) -> dict[int, dict]:
            where, args = ["s.symbol = ?", "s.expiry = ?", "r.side IN ('CE', 'PE')"], [symbol, expiry]
            if after is not None:
                where.append("s.id > ?")
                args.append(after)
            clause, day_args = _days_clause("s.captured_at", [day])
            where.append(clause)
            args += day_args
            if strikes:
                where.append("r.strike BETWEEN ? AND ?")
                args += list(strikes)
            got: dict[int, dict] = {}
            for sid, side, oi, volume in packed_rows(
                    conn, "SELECT s.id, r.side, SUM(r.oi), SUM(r.volume) FROM chain_rows r JOIN chain_snapshots s "
                    "ON s.id = r.snapshot_id WHERE " + " AND ".join(where) + " GROUP BY s.id, r.side", args, 4):
                row = got.setdefault(sid, {"ce_oi": None, "pe_oi": None, "ce_vol": None, "pe_vol": None})
                row[f"{side.lower()}_oi"], row[f"{side.lower()}_vol"] = oi, volume
            return {sid: row for sid, row in got.items() if row["ce_oi"] is not None and row["pe_oi"] is not None}

        def read(conn, _day):
            out = sums(conn, None)
            return out, len(out)

        def extend(conn, _day, held_version, held, version, held_rows):
            if held_version[1] is None:
                return None
            added = conn.execute(
                "SELECT count(*) FROM chain_snapshots WHERE symbol = ? AND captured_at >= ? AND captured_at < ? AND id > ?",
                (symbol, *day_range(day), held_version[1])).fetchone()[0]
            if not added or held_version[0] + added != version[0]:
                return None
            more = sums(conn, held_version[1])
            return {**held, **more}, held_rows + len(more)
        with self.connect() as conn:
            return self._day_read(conn, ("totals", symbol, day, expiry, strikes), symbol, day, read, extend)

    @staticmethod
    def _select_rows(conn, symbol: str, ids, days, expiry, strikes, after: int | None = None,
                     *, prices_only: bool = False) -> dict[int, dict]:
        where, args = ["s.symbol = ?"], [symbol]
        if after is not None:                 # T-4145: only the snapshots recorded after this id
            where.append("s.id > ?")
            args.append(after)
        if ids is not None:
            if not ids:
                return {}
            where.append(f"s.id IN ({','.join('?' * len(ids))})")
            args += list(ids)
        if days:
            clause, day_args = _days_clause("s.captured_at", days)
            where.append(clause)
            args += day_args
        if expiry:
            where.append("s.expiry = ?")
            args.append(expiry)
        if strikes:
            where.append("r.strike BETWEEN ? AND ?")
            args += list(strikes)
        out: dict[int, dict] = {}
        if prices_only:
            rows = packed_rows(
                conn, "SELECT s.id, r.strike, r.side, r.ltp FROM chain_rows r "
                "JOIN chain_snapshots s ON s.id = r.snapshot_id WHERE " + " AND ".join(where), args, 4)
            for sid, strike, side, ltp in rows:
                out.setdefault(sid, {}).setdefault(strike, {})[side] = {"ltp": ltp}
            return out
        # T-4303: ~30,000 option rows per index and day: ONE SQLite step (a row at a time waited for an interpreter turn each)
        cur = packed_rows(
            conn, "SELECT s.id, r.strike, r.side, r.ltp, r.bid, r.ask, r.oi, r.oi_change, r.volume, r.iv FROM chain_rows r "
            "JOIN chain_snapshots s ON s.id = r.snapshot_id WHERE " + " AND ".join(where), args, 10)
        for sid, strike, side, ltp, bid, ask, oi, oi_chg, volume, iv in cur:
            out.setdefault(sid, {}).setdefault(strike, {})[side] = {
                "ltp": ltp, "bid": bid, "ask": ask, "oi": oi, "oi_chg": oi_chg, "volume": volume, "iv": iv}
        return out

    def _day_read(self, conn, key: tuple, symbol: str, day: str, read, extend=None):
        """One thread reads a held key at a time (T-4043, cold reads: 19 Nov 12:57, the Options page's ten requests for the
        same few indexes arrived together, a build-up timeline and a price-vs-positions read each with and without the
        trade date, and every one of them read the same day from SQLite on its own thread at once: 7-8 s for reads that
        take 0.1 s alone). A thread that finds the key being read waits for that read (at most DAY_FLIGHT_WAIT_S) and
        then asks again: the held value answers it, or, if the day moved on meanwhile, it reads the change itself."""
        with self._day_lock:
            flight = self._flights.get(key)
            if flight is None:
                self._flights[key] = threading.Event()
        if flight is not None:
            self.day_read_counts["coalesced"] = self.day_read_counts.get("coalesced", 0) + 1
            flight.wait(DAY_FLIGHT_WAIT_S)
            return self._day_read_once(conn, key, symbol, day, read, extend)
        try:
            return self._day_read_once(conn, key, symbol, day, read, extend)
        finally:
            with self._day_lock:
                done = self._flights.pop(key, None)
            if done is not None:
                done.set()

    def _day_read_once(self, conn, key: tuple, symbol: str, day: str, read, extend=None):
        """``read(conn, day)`` -> (value, rows) for one day, held while the day's snapshot version is unchanged
        (T-2191, DAY_READ_MAX_ROWS). The version and the read share one read transaction, so a held value always
        belongs to the version it is held under. ``extend(conn, day, held_version, held_value, version, held_rows)``
        (optional, T-2995 the timeline, T-4145 the option rows) -> (value, rows) brings a value held under an older
        version up to ``version`` from the change alone, or None for a full ``read``; counted as ``extends``."""
        own = not conn.in_transaction
        if own:
            conn.execute("BEGIN")
        try:
            version = conn.execute("SELECT count(*), max(id) FROM chain_snapshots WHERE symbol = ? AND captured_at >= ? "
                                   "AND captured_at < ?", (symbol, *day_range(day))).fetchone()
            version = tuple(version)
            with self._day_lock:
                hit = self._day_reads.get(key)
                if hit is not None and hit[0] == version:
                    self._day_reads.move_to_end(key)
                    self.day_read_counts["hits"] += 1
                    return hit[1]
            extended = (extend(conn, day, hit[0], hit[1], version, hit[2])
                        if extend is not None and hit is not None else None)
            value, rows = extended if extended is not None else read(conn, day)
        finally:
            if own:
                conn.rollback()
        with self._day_lock:
            self.day_read_counts["extends" if extended is not None else "reads"] += 1
            old = self._day_reads.pop(key, None)
            if old is not None:
                self._day_rows -= old[2]
            # 5 Nov 2026 (live: market-data 445 of 640 MB): in session the day's version changes every recorded minute,
            # and a value is answered only under the version it was read with, so every held read of this symbol and
            # day under an OLDER snapshot (a smaller newest id) can never be answered again; it stayed until the LRU
            # bound pushed it out (a read for another strike range, range or kind of the same day kept its whole-day
            # rows). Dropped now; a read under a newer version, if another thread already holds one, stays.
            # T-4145: held option rows ("rows") and their totals ("totals") are the exception: their next read brings them up to the newer
            # version from the new snapshots alone (chain_rows' extend), so they CAN be answered again. They stay,
            # counted in the one row bound (DAY_READ_MAX_ROWS, memory_budget snapshot_day_rows) and in the strike
            # ranges kept per symbol, day and expiry, least recently used first; rows the bound cannot hold are
            # read whole again as before.
            newest = version[1] or 0
            for stale in [k for k, held in self._day_reads.items()
                          if k[0] not in ("rows", "totals") and k[1] == symbol and k[2] == day and (held[0][1] or 0) < newest]:
                self._day_rows -= self._day_reads.pop(stale)[2]
            evicted = 0
            cap = self._day_cap()
            if rows <= cap:
                self._day_reads[key] = (version, value, rows)
                self._day_rows += rows
                if key[0] in ("rows", "totals"):   # T-4043: at most DAY_READ_RANGES_KEPT strike ranges of one symbol, day, expiry
                    ranges = [k for k in self._day_reads if k[0] == "rows" and k[:4] == key[:4]]
                    for gone in ranges[:max(0, len(ranges) - DAY_READ_RANGES_KEPT)]:   # least recently used first
                        self._day_rows -= self._day_reads.pop(gone)[2]
                        evicted += 1
            while self._day_rows > cap and self._day_reads:
                self._day_rows -= self._day_reads.popitem(last=False)[1][2]
                evicted += 1
            self.day_read_counts["evicted"] = self.day_read_counts.get("evicted", 0) + evicted
            if evicted and self._evicted_logged != (today := self._clock().astimezone(IST).date().isoformat()):
                self._evicted_logged = today
                log.info("Snapshot day reads reached their memory bound: the least recently used reads leave memory "
                         "and are read again from the store when asked (held rows %d, bound %d rows, %d strike "
                         "ranges a day)", self._day_rows, DAY_READ_MAX_ROWS, DAY_READ_RANGES_KEPT)
        return value

    def atm_iv_history(self, symbol: str, before_day: str) -> list[tuple[str, float]]:
        """T-2982: one ATM IV (percent, CE and PE averaged) per stored session before ``before_day``, the last snapshot
        of each day, oldest first. The recorder keeps the nearest expiries only, so this is a near-expiry ATM IV
        history, not a constant-maturity series (option guide design doc). Served by GET /api/snapshots/atm-iv-history."""
        with self.connect() as conn:
            live = {str(d): float(v) for d, v in conn.execute(ATM_IV_SQL, (symbol.upper(), before_day))}
            kept = {str(d): float(v) for d, v in conn.execute(   # T-3028: the pruned sessions' values
                "SELECT day, iv FROM atm_iv_daily WHERE symbol = ? AND day < ?", (symbol.upper(), before_day))}
        return sorted({**kept, **live}.items())

    def summary(self, day: str) -> dict:
        """The day's chain snapshots per symbol (``minutes``: distinct minutes captured; the two nearest expiries make
        ``snapshots`` about twice that) and the minutes with an index snapshot (T-2443 daily reliability numbers)."""
        bounds = day_range(day)
        with self.connect() as conn:
            rows = conn.execute("SELECT symbol, COUNT(*), COUNT(DISTINCT captured_at), MIN(captured_at), MAX(captured_at) "
                                "FROM chain_snapshots WHERE captured_at >= ? AND captured_at < ? GROUP BY symbol",
                                bounds).fetchall()
            index_minutes = conn.execute("SELECT COUNT(DISTINCT captured_at) FROM index_snapshots WHERE captured_at >= ? "
                                         "AND captured_at < ?", bounds).fetchone()[0]
        return {"date": day, "keep_days": keep_days(), "path": str(self.path), "index_minutes": index_minutes,
                "symbols": {s: {"snapshots": n, "minutes": m, "first": a, "last": b} for s, n, m, a, b in rows}}


MISSED_KEEP = 400      # T-446: at most one session of missed minutes kept for the status route
MISSED_GAP_MAX = 30    # a longer gap (service down) records its first 30 minutes, then the restart says the rest
GAP_RESTART = "market-data restarted"            # T-2424: the Recorder started in session after its last recorded minute
GAP_SKIPPED = "no recorder pass in this minute"
GAP_CHAINS_FAILED = "every option chain failed"
GAP_DOWN_AT_CLOSE = "market-data was not running until the close"   # T-2494: the session's tail after the last minute
PASS_OFFSET_S = 2.0    # a pass starts this many seconds into its minute


def next_pass_delay(now: datetime, minute: datetime) -> float:
    """T-2494: seconds until the next pass, PASS_OFFSET_S into the minute after ``minute`` (the one this pass recorded);
    0 when that moment has passed. The loop used to sleep ``60 - now.second + 2``: a pass (or its half-minute refresh)
    ending at second 0 or 1 of the next minute slept 61-62 s and skipped that whole minute, and a pass that ran into
    the next minute slept to the minute after it. A late pass now records the current minute at once."""
    target = minute + timedelta(seconds=RECORD_EVERY + PASS_OFFSET_S)
    return max(0.0, (target - now).total_seconds())


def gap_note(gaps: list[dict]) -> str | None:
    """T-2424: the one label a chart shows for its gaps: consecutive minutes folded into runs, each with its reason
    ("Not recorded: 10:12-10:15 (market-data restarted)"); None when the day has no gap."""
    runs: list[list[dict]] = []
    for gap in gaps:
        if runs and gap["reason"] == runs[-1][-1]["reason"] and (
                datetime.fromisoformat(gap["timestamp"]) - datetime.fromisoformat(runs[-1][-1]["timestamp"])
                == timedelta(minutes=1)):
            runs[-1].append(gap)
        else:
            runs.append([gap])
    if not runs:
        return None
    parts = [f"{r[0]['time']}" + (f"-{r[-1]['time']}" if len(r) > 1 else "") + f" ({r[0]['reason']})" for r in runs]
    return "Not recorded (no data stored for these minutes, nothing filled in): " + "; ".join(parts)


class Recorder:
    """Background loop: one snapshot per symbol per minute while the session is OPEN; failures are logged
    and skipped (the API and live decisions are never affected)."""

    def __init__(self, data: InsightData, store: SnapshotStore):
        self.data, self.store = data, store
        self.last_error: str | None = None
        self.last_minute: str | None = None
        # T-446 (01 F2): a session minute without a snapshot is an operational event, not a silent gap.
        # on_event(event, **data) is wired to the service's telemetry; missed holds today's missed minutes.
        self.on_event = None
        self.missed: list[str] = []
        # T-1467 (live 23 Oct 12:25-12:31 IST: ten 'Snapshot X failed' lines while the Docker host stalled): one WARN
        # per symbol when its chain starts failing, the repeats counted, one info line when it records again
        self._incident = IncidentLog(log, "snapshot_failed")
        self._tail_checked: date | None = None      # T-2494: the session whose close-time tail was already labelled
        self._next_expiry: dict[str, str | None] = {}   # symbol -> the next expiry the last pass recorded (5 Nov)
        self._final_chains: datetime | None = None   # T-3268: the settled instant whose final chains are built
        self.plan: dict | None = None                 # T-3662: the last pass's Kite budget plan (record_budget.summary)

    def _missed(self, minute: datetime, reason: str) -> None:
        stamp = minute.isoformat()
        if self.missed and self.missed[0][:10] != stamp[:10]:
            self.missed = []
        if stamp in self.missed:
            return
        self.missed = (self.missed + [stamp])[-MISSED_KEEP:]
        if self.on_event is not None:
            try:
                self.on_event("snapshot_minute_missed", minute=stamp, reason=reason)
            except Exception:  # noqa: BLE001 — telemetry must never stop the recorder
                log.exception("snapshot_minute_missed could not be recorded")

    async def _note_missing_minutes(self, minute: datetime) -> None:
        """The session minutes between the last recorded one and this one that no pass captured are stored as labelled
        gaps (T-2424). A pass in this process continues from its own last minute (a skipped pass, also an operational
        event: T-446); the first pass after a start continues from the newest stored minute of the day, or from the
        session open when nothing is stored (the service was down: a restart, a crash, a hotfix), so a restart never
        leaves a silent hole. The start-up gap is not a per-minute event: the stored gap and the restart say it."""
        previous, reason = None, GAP_SKIPPED
        if self.last_minute:
            try:
                previous = datetime.fromisoformat(self.last_minute)
            except ValueError:
                previous = None
        else:
            reason = GAP_RESTART
            previous = await asyncio.to_thread(self.store.last_recorded, minute.date().isoformat())
            if previous is None:
                opened = shared.session.session_open_at(minute.date())
                previous = opened - timedelta(minutes=1) if opened else None   # the open minute was not captured either
        if previous is None or previous.date() != minute.date():
            return
        previous = previous.astimezone(IST)
        count = int((minute - previous).total_seconds() // 60) - 1
        if count <= 0:
            return
        missing = [previous + timedelta(minutes=step) for step in range(1, count + 1)]
        await asyncio.to_thread(self.store.record_gaps, missing, reason)
        if reason == GAP_SKIPPED:
            for stamp in missing[:MISSED_GAP_MAX]:
                self._missed(stamp, reason)

    async def _note_session_tail(self, now: datetime) -> None:
        """T-2494: off-market, the last session's minutes after its newest recorded one up to the F&O close are stored as
        labelled gaps. A pass labels only the minutes BEFORE it (_note_missing_minutes), so a Recorder that stopped
        before the close (crash, stopped container, a hang) and came back after it left the session's tail a silent hole.
        Only a session the Recorder recorded at least once is labelled (a day it never ran is not its to describe);
        once per session per process."""
        day = shared.session.session_of(now)
        if day is None or day == self._tail_checked:
            return
        sched = shared.session.load()
        close = sched.close_time(day, "FO")
        close_at = sched.at(day, close) if close is not None else None
        if close_at is None or now < close_at:
            return                                       # this session has not closed yet (pre-open, unverified era)
        self._tail_checked = day
        last = await asyncio.to_thread(self.store.last_recorded, day.isoformat())
        if last is None:
            return
        last = last.astimezone(IST)
        final = close_at - timedelta(minutes=1)          # the last minute the Recorder records (market_session OPEN)
        count = int((final - last).total_seconds() // 60)
        if count <= 0:
            return
        reason = GAP_SKIPPED if (self.last_minute or "")[:10] == day.isoformat() else GAP_DOWN_AT_CLOSE
        await asyncio.to_thread(self.store.record_gaps, [last + timedelta(minutes=step) for step in range(1, count + 1)],
                                reason)

    async def record_once(self, now: datetime | None = None) -> int:
        now = (now or datetime.now(IST)).astimezone(IST)
        if not market_session(now)["is_market_open"]:
            try:
                await self._note_session_tail(now)
            except Exception:  # noqa: BLE001 - labelling is never allowed to stop the recorder
                log.exception("snapshot session tail not labelled")
            try:   # T-3268: the close's final chains are built here, so no reader waits for one
                self._final_chains = await prepare_final_chains(self.data, now, self._final_chains)
            except Exception:  # noqa: BLE001 - never stops the recorder; the first reader builds as before
                log.exception("final chains not prepared")
            return 0
        minute = now.replace(second=0, microsecond=0)
        await self._note_missing_minutes(minute)
        saved, failed = 0, 0

        async def chains_of(symbol: str) -> list[dict]:
            # 5 Nov 2026 (live kite_market_request events 12:40 IST): the next expiry's chain was built only after the
            # front one, so its index quote missed the 1.5 s quote cache and cost a Kite /quote call of its own (4 per
            # pass, 07:11:03 / :06 / :07 / :08 UTC) and the pass held the quote budget ~1.2 s longer. The next expiry
            # the last pass found is now built together with the front chain: one shared index quote, all option quotes
            # in one batch (3 calls per pass). The front chain's own expiry list still decides; when it names another
            # next expiry (the series rolled), that one is built after it, as before. Same chains, same save order.
            known = self._next_expiry.get(symbol)
            reads = [self.data.option_chain(symbol, recorded=True)]
            if known:
                reads.append(self.data.option_chain(symbol, known, recorded=True))
            built = await asyncio.gather(*reads, return_exceptions=True)
            if isinstance(built[0], BaseException):
                raise built[0]
            chain = built[0]
            chains = [chain]
            expiries = sorted({str(expiry) for expiry in chain.get("expiry_list", []) if expiry})
            wanted = expiries[1] if chain.get("expiry") and len(expiries) > 1 else None
            self._next_expiry[symbol] = wanted
            if wanted:
                second = built[1] if known == wanted else await self.data.option_chain(symbol, wanted, recorded=True)
                if isinstance(second, BaseException):
                    raise second
                if second.get("expiry") != wanted:
                    raise ValueError(f"{symbol} returned an unexpected second expiry")
                chains.append(second)
            return chains
        # T-2600 (live 2 Nov: option-quotes p95 = its 2.0 s wait cap, option-context p95 1.3-3.8 s, the quote budget
        # NEAR_LIMIT): the chains were built one symbol after another, so each build's index and option quotes were
        # separate Kite /quote calls (about 16 a minute through the 0.8/s quote budget: ~20 s of it every minute, the
        # readers' quotes queued behind them). Built together, their quote reads meet in the shared T-1716 batches
        # (kite.quote): the same quotes in ~4 calls. The index list joins the same batch. Saves stay in symbol order.
        # T-3662: every recorded index inside the recorder's share of the Kite quote target; a set that does not fit
        # rotates (each index every plan.rotation_minutes minutes), said once in the log and in self.plan, never dropped.
        plan = recording_plan(SYMBOLS)
        summary = plan.summary()
        if not plan.fits and summary != self.plan:
            log.warning("snapshot recorder rotates: %s indices need %s Kite quote calls a minute, %s allowed",
                        len(plan.symbols), plan.full_calls_per_minute, summary["allowed_per_minute"],
                        extra={"log_event": "insight_snapshot_rotation", "log_fields": summary})
        self.plan = summary
        symbols = plan.for_minute(minute)
        built = await asyncio.gather(*(chains_of(s) for s in symbols), self.data.indices(), return_exceptions=True)
        for result in built:
            if isinstance(result, BaseException) and not isinstance(result, Exception):
                raise result                        # cancelled: the pass stops as before
        for symbol, chains in zip(symbols, built):
            try:
                if isinstance(chains, Exception):
                    raise chains
                for item in chains:
                    saved += await asyncio.to_thread(self.store.save_chain, minute, item)
                self._incident.recovered(symbol)
            # T-2494: any failure of ONE symbol (the ValueError raised just above for a wrong second expiry, a malformed
            # chain's TypeError, ...) is that symbol's; it used to escape the loop and lose the rest of the minute: the
            # later symbols, the index snapshot and last_minute (which the gap rule continues from).
            except Exception as exc:  # noqa: BLE001
                self.last_error = f"{symbol}: {type(exc).__name__}: {exc}"[:200]
                detail = str(exc).replace('"', "'")[:120]
                self._incident.failed(symbol, type(exc).__name__, detail=f'"{detail}"', next_try_s=60)
                failed += 1
        if symbols and failed == len(symbols):
            self._missed(minute, GAP_CHAINS_FAILED)
            await asyncio.to_thread(self.store.record_gaps, [minute], GAP_CHAINS_FAILED)
        try:
            indices = built[-1]
            if isinstance(indices, Exception):
                raise indices
            await asyncio.to_thread(self.store.save_indices, minute, indices)
        except Exception as exc:  # noqa: BLE001 - T-2494: the minute's bookkeeping below must always run
            self.last_error = f"indices: {type(exc).__name__}"
        self.last_minute = minute.isoformat()
        return saved

    prune_record = "snapshot-prune.json"   # T-3028: next to snapshots.db; System > Storage shows it (storage_stores.json)

    def maybe_start_prune(self, now: datetime) -> asyncio.Task | None:
        """T-3028 (lead review 6 Nov 2026): the day's prune (its first run deletes ~16 sessions: archive checksums, the
        ATM IV copy, cascade deletes) runs ONLY outside the change freeze (shared.session.change_freeze: deploy/ops.conf
        FREEZE_START/END on a trading day, so never in session) and in its own task the recording loop never awaits.
        The day is marked attempted before it starts, so a failure is recorded once (log + the prune record), never
        retried every minute; the next day tries again."""
        day = now.astimezone(IST).date()
        if getattr(self, "pruned_on", None) == day or (getattr(self, "_prune_task", None) and not self._prune_task.done()):
            return None
        if shared.session.change_freeze(now)["held"]:
            return None
        self.pruned_on = day
        self._prune_task = asyncio.get_running_loop().create_task(self._prune(now), name="snapshot-prune")
        return self._prune_task

    async def _prune(self, now: datetime) -> dict:
        try:
            await asyncio.to_thread(self.store.prune, now)
            last = self.store.last_prune or {}
            record = {"ok": not last.get("kept"), "removed": last.get("removed") or [],
                      "failed": [{"day": d, "error": f"kept: {r}"} for d, r in (last.get("kept") or {}).items()]}
        except Exception as exc:  # noqa: BLE001 - recorded, never raised into the recording loop
            log.warning("snapshot prune failed: %s", type(exc).__name__,
                        extra={"log_event": "insight_snapshot_prune_failed", "log_fields": {"error": str(exc)[:200]}})
            record = {"ok": False, "removed": [], "failed": [{"day": now.astimezone(IST).date().isoformat(),
                                                             "error": f"{type(exc).__name__}: {str(exc)[:160]}"}]}
        record = {"schema": "mm.snapshot_prune.v1", "at": datetime.now(timezone.utc).isoformat(), **record}
        try:
            import json
            path = Path(self.store.path).parent / self.prune_record
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps(record, separators=(",", ":")), encoding="utf-8")
            os.replace(tmp, path)
        except OSError as exc:
            log.warning("snapshot prune record not written: %s", type(exc).__name__)
        return record

    async def run(self) -> None:
        while True:
            now = datetime.now(IST)
            minute = now.replace(second=0, microsecond=0)
            try:
                await self.record_once(now)
                self.maybe_start_prune(now)   # T-3028: never awaited here
                await self.refresh_at_half_minute(minute=minute)
            except Exception as exc:  # noqa: BLE001 — the loop must survive anything and keep recording
                self.last_error = f"{type(exc).__name__}: {exc}"[:200]
                log.exception("snapshot loop error")
            await asyncio.sleep(next_pass_delay(datetime.now(IST), minute))   # T-2494: never skips a minute

    async def refresh_at_half_minute(self, sleep=asyncio.sleep, minute: datetime | None = None) -> list[str]:
        """T-1954: half a minute after this minute's builds, the chains readers asked for are rebuilt once more (no
        snapshot is saved), each ~30 s after its own minute build, so a read never finds its chain past the 30 s serve
        window and waits for an inline Kite build. Skipped when this minute's pass ran past the half-minute.
        T-2494: ``minute`` is the minute the pass recorded (default: now's). A pass that ran into the NEXT minute used
        to wait for that minute's half-minute and so skip it; and the refresh is waited for only until the next pass
        is due, after that it finishes in the background (the next pass joins its builds)."""
        now = datetime.now(IST)
        minute = minute if minute is not None else now.replace(second=0, microsecond=0)
        delay = (minute + timedelta(seconds=RECORD_EVERY / 2 + PASS_OFFSET_S) - now).total_seconds()
        if delay <= 0:
            return []
        await sleep(delay)
        task = asyncio.ensure_future(self.data.refresh_read_chains())
        budget = (minute + timedelta(seconds=RECORD_EVERY) - datetime.now(IST)).total_seconds()
        done, _ = await asyncio.wait({task}, timeout=max(0.0, budget))
        if task in done:
            return task.result()
        task.add_done_callback(lambda t: t.cancelled() or t.exception())   # never an unretrieved exception
        return []
