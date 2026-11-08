"""T-1390 (Test a day 5/8): run the live idea lanes over one recorded session in a sandbox, on a simulated clock.

    python -m backtest.sandbox.run_day --date 2026-10-22 --out /var/tmp/test-a-day/2026-10-22
    python -m backtest.sandbox.run_day --date 2026-10-22 --out <dir> --source local-data/volume-backup/2026-10-22
    python -m backtest.sandbox.run_day --date 2026-10-22 --out <dir> --start 09:15 --end 10:15 --speed 60
    python -m backtest.sandbox.run_day --date 2026-10-22 --out <dir2> --resume-from <dir> --start 13:00 --end 15:30

``--option-bars stream`` (T-1552 stage 3): option contracts' session bars as the stream path builds them from their
recorded tick tapes (backtest.sandbox.ports.TapeOptionBars); default ``kite_history`` = the recorded Kite bars.
backtest.tools.stage3_compare runs a day both ways and compares them.

``--resume-from`` (T-1492): a restart mid-session. The run continues an earlier run of the same day over a copy of
that run's sandbox store as it stopped (no rewind), with a fresh service (empty caches, as after a restart or deploy).

What runs: the LIVE ideas worker's two loops, exactly the code the decisions service runs (ideas.ideas.service
``IdeasService.fast_pass``: staged option lane, stop watch, NIFTY index plan; ``slow_pass``: equity 15m lane and the
intraday option lane), on the live pass grid (every 1-minute close + ``bar_settle_s``; the slow loop every
``slow_interval_s`` close + settle), through the REAL idea store, approval inbox and alert service, writing to a COPY
of the day's decisions database inside the run folder. Market data is the recorded day only (backtest.sandbox.ports:
1-minute bars, the quote tape, the instrument catalogue), on a ``SimClock``: every read the engine makes of the time
answers the simulated instant, and nothing after it is ever served.

Inputs (read-only; never the live volumes): ``--source`` an after-close volume backup (default
``local-data/volume-backup/<date>``: ``orchestrator-state/data/orchestrator.sqlite3`` + ``replay-data/data``), or
``--orchestrator-db`` / ``--data-dir`` explicitly. The database copy is REWOUND to the run's start: every row stamped
at or after it is deleted (the day's ideas, events, inbox, alerts, scans, daily bars of the day, snapshots), so the
engine starts from what live held at the open. The day's recorded NIFTY regime snapshots are kept apart and served by
capture time (the regime an entry is stamped with is the one live had at that instant).

Fenced: the run installs backtest.sandbox.guard first (no sockets, no processes, no writes outside the run folder,
no SQLite outside it except the read-only gate cache, no Kite client), refuses inside the change freeze on a trading day
(shared.session.change_freeze), and
places no orders (nothing on this path can). Deterministic: one process, worker-thread calls run inline on the loop,
time moves only between passes, so two runs of one day give the same event list (``fingerprint``).

Output (``--out``): ``sandbox/orchestrator.sqlite3`` (the sandbox database after the run), ``events.jsonl`` (every
idea event, inbox row and alert event the run produced, with its simulated time, sorted), ``passes.jsonl`` (one line
per pass: sim time, lane, ideas created, wall seconds) and ``manifest.json`` (inputs, versions, the DATA_GAP list,
duration, peak memory, the sim vs live counts, the fingerprint). Every file says SIMULATED / replay of <date>.

The options alert lane (owner 8 Nov 2026; backtest.sandbox.lane_pass): its own code at every 1-minute close + settle,
after the fast pass, over the same ports, quotes from the day's tape at that instant (NO_TAPE when the tape has none),
writing through the sandbox store's inbox and alert service; every decision in ``lane.jsonl``. ``--lanes option_lane``
runs it alone (backtest.sandbox.lane_check judges it against the recorded tape).

Not run (stated in the manifest): the NIFTY context source (ideas/nifty_context_source.py: its bars come
from market-data, not the sandbox's ports; its regime is replayed from the recorded snapshots instead), the picks board, the early-exit and
observed-signal workers (tracker / engine inputs), the end-of-day scan (it runs after the close, for the next day).
T-1393 (headless candidate mode): ``--override staged.trigger_atr=0.6`` (repeatable) runs the day with changed
config/ideas.yaml values. The changed copy is written INTO the run folder (``ideas.override.yaml``) and the engine reads
it there for this process only; nothing is ever written under core/config (a run folder there is refused), every key must
already exist in config/ideas.yaml, and the manifest lists the overrides (the run is a SIMULATED candidate, never a rule).
Decision support only: nothing here places, modifies or cancels an order.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import shared.session
from ideas.clock import IST, ManualClock

UTC = timezone.utc
SCHEMA = "run_day/1"
LABEL = "SIMULATED"
DEFAULT_START, DEFAULT_END = "09:15", "15:45"
DEFAULT_BUDGET_MB = 1200.0      # a run shares the WSL VM with the live stack (23 Oct: two runs filled its swap)
REPO = Path(__file__).resolve().parents[3]
SANDBOX_DB = "sandbox/orchestrator.sqlite3"
OVERRIDE_FILE = "ideas.override.yaml"   # T-1393: the run's own copy of config/ideas.yaml with its overrides
CONFIG_DIR = REPO / "core" / "config"
REGIME_TABLE = "replay_regime_snapshots"

# (table, time expression, kind) of the rows the rewind deletes: 'ts' = an ISO stamp compared as an instant with the
# run start; 'day' = an IST session date compared with the run's date. A table not listed is kept as copied.
REWIND = [
    ("idea_events", "COALESCE(detected_at, at)", "ts"),
    ("idea_notify_log", "session", "day"),
    ("idea_outcomes", "session", "day"),
    ("idea_marks", "recorded_at", "ts"),
    ("idea_alert_snapshots", "received_at", "ts"),
    ("idea_position_links", "session", "day"),
    ("idea_daily_bars", "session", "day"),
    ("idea_scans", "created_at", "ts"),
    ("notification_inbox", "received_at", "ts"),
    ("alerts", "first_fired_at", "ts"),
    ("alert_events", "at", "ts"),
    ("alert_refs", "at", "ts"),
    ("alert_history", "recorded_at", "ts"),
    ("alert_history_marks", "marked_at", "ts"),
    ("alert_acks", "acked_at", "ts"),
    ("contract_checks", "checked_at", "ts"),
    ("engine_signals", "received_at", "ts"),
    ("observed_signal_outcomes", "session", "day"),
    ("picks_events", "at", "ts"),
    ("picks_rows", "session", "day"),
    ("picks_sessions", "session", "day"),
    ("early_exit_warnings", "fired_at", "ts"),
    ("decisions", "created_at", "ts"),
    ("ai_validations", "requested_at", "ts"),
    ("regime_snapshots", "captured_at", "ts"),
    ("capital_snapshots", "first_read_at", "ts"),
    ("config_snapshots", "captured_at", "ts"),
    ("index_membership_snapshots", "fetched_at", "ts"),
    ("fno_ban_list_attempts", "attempted_at", "ts"),
]
# The F&O ban list of a day is published the evening before; a later reload of the same list re-stamps its rows
# (added_at / loaded_at), so a list is kept when a successful fetch of it (fno_ban_list_attempts) came before the start.
BAN_TABLES = (("fno_ban_list", "added_at"), ("fno_ban_list_loads", "loaded_at"))
ENTRY_TYPES = {"NEW_IDEA", "ACTIVATED"}
NOT_RUN = {
    "nifty_context": "the NIFTY context source reads its bars from market-data, not the sandbox's ports; the NIFTY "
                     "regime an entry is stamped with is replayed from the day's recorded snapshots instead",
    "picks_board": "PicksService worker (not an alert lane)",
    "early_exit_worker": "needs the Trade Tracker's live positions",
    "observed_signals": "needs the signal engine's live signals",
    "end_of_day_scan": "runs after the close for the next session (the copy keeps the previous evening's scan)",
}


BAN_UNKNOWN = ("ban list unknown at open: no record shows this day's F&O ban list was held before the open, so the gate "
               "kept stock options closed all day and this replay under-counts them")


def tape_names(tapes: list[Path]) -> set[str]:
    """Every contract on the day's quote tapes; an unreadable line is skipped (the snapshot counts those)."""
    names: set[str] = set()
    for path in tapes:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                name = row.get("symbol") or row.get("tradingsymbol")
                if name:
                    names.add(str(name).rsplit(":", 1)[-1])
    return names


def report_gaps(gaps: list[tuple[str, str]], data_dir: Path, session: date, tapes: list[Path]) -> list[dict]:
    """T-3186: run_day used to call any gap a DATA_GAP (2-6 Nov: every day, capture complete). Each now says why."""
    from backtest.sandbox.report import classified
    from shared.contracts.minute_universe import fno_underlyings
    stored = {p.parent.name.removeprefix("symbol=") for p in (data_dir / "market_minds" / "bars_1m").glob(f"symbol=*/date={session}")}
    try:
        fno = {s.replace(" ", "_") for s in fno_underlyings(data_dir / "catalogue" / "nfo_options.json", session)}
    except (OSError, ValueError, KeyError):
        fno = set()
    return classified(gaps, stored=stored, fno=fno, tape=tape_names(tapes))


class RefusedInFreeze(SystemExit):
    pass


class SimClock(ManualClock):
    """The run's clock (on ManualClock): it moves only when the driver sets the next pass time; ``sleep`` only yields
    and ``monotonic`` follows simulated time, so a pass deadline never trips while a pass runs (time is frozen)."""
    label = "SIMULATED"

    def __init__(self, start: datetime, session: date) -> None:
        super().__init__(start)
        self.replay_of = session.isoformat()


def ist_at(text: str, day: date) -> datetime:
    hour, minute = (int(x) for x in text.split(":"))
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST)


def epoch(text) -> float | None:
    """An ISO stamp (UTC or +05:30, 'Z' allowed) as epoch seconds; None when it is not one."""
    if text is None:
        return None
    try:
        at = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    return at.timestamp()


def ro_uri(path: Path) -> str:
    return f"{Path(path).resolve().as_uri()}?mode=ro"


# ----------------------------------------------------------------------------- the sandbox database

def _repository(path: Path):
    from ideas.storage import Repository   # the shared pool: WAL + busy_timeout (SQLite rule)
    return Repository(path)


def copy_database(source: Path, dest: Path) -> None:
    """A consistent copy of ``source`` (its WAL included) through SQLite's backup API; the source is opened read-only."""
    src = sqlite3.connect(ro_uri(source), uri=True)
    try:
        with _repository(dest).connect() as conn:
            src.backup(conn)
    finally:
        src.close()


def rewind(db: Path, session: date, start: datetime) -> dict:
    """Delete from the copied database every row stamped at or after ``start`` (REWIND), keep the day's recorded
    NIFTY regime snapshots apart (REGIME_TABLE) and put ideas opened before the day back in the state they had at the
    open (the day's events are gone; an idea with an entry left is ACTIVE again). Returns what it did."""
    cutoff, day = start.timestamp(), session.isoformat()
    report: dict = {"cutoff": start.isoformat(), "deleted": {}, "kept_tables": [], "reopened_ideas": []}
    with _repository(db).connect() as conn:
        conn.create_function("ts_epoch", 1, epoch, deterministic=True)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "regime_snapshots" in tables:
            conn.execute(f"DROP TABLE IF EXISTS {REGIME_TABLE}")
            conn.execute(f"CREATE TABLE {REGIME_TABLE} AS SELECT instrument, captured_at, payload_json FROM "
                         "regime_snapshots WHERE ts_epoch(captured_at) >= ? AND substr(captured_at, 1, 10) <= ?",
                         (cutoff - 86400, day))
        # the append-only triggers of the live store (idea history, evidence) guard LIVE records; the sandbox copy is
        # cut back to the start once, here, with them lifted for this one transaction and put back unchanged after it
        triggers = conn.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger' AND sql IS NOT NULL").fetchall()
        for name, _ in triggers:
            conn.execute(f'DROP TRIGGER "{name}"')
        touched = []
        if "ideas" in tables:   # ideas opened before the day whose state the day changed
            touched = [r[0] for r in conn.execute(
                "SELECT idea_id FROM ideas WHERE opened_session < ? AND ts_epoch(updated_at) >= ?", (day, cutoff))]
            cur = conn.execute("DELETE FROM ideas WHERE opened_session >= ?", (day,))
            report["deleted"]["ideas"] = cur.rowcount
        if "fno_ban_list_attempts" in tables:
            known = {r[0] for r in conn.execute(
                "SELECT file_trade_date FROM fno_ban_list_attempts WHERE status='OK' AND ts_epoch(attempted_at) < ?"
                " AND file_trade_date IS NOT NULL", (cutoff,))}
            report["ban_lists_known_at_start"] = sorted(known)
            for table, column in BAN_TABLES:
                if table in tables:
                    marks = ",".join("?" * len(known)) or "''"
                    cur = conn.execute(f"DELETE FROM {table} WHERE ts_epoch({column}) >= ? AND as_of_date NOT IN"
                                       f" ({marks})", (cutoff, *sorted(known)))
                    report["deleted"][table] = cur.rowcount
            if "fno_ban_list_loads" in tables:   # T-3182: the gate still fails closed; the run says so
                held = conn.execute("SELECT 1 FROM fno_ban_list_loads WHERE as_of_date = ?", (day,)).fetchone()
                report["ban_list_known_at_open"] = held is not None
        for table, column, kind in REWIND:
            if table not in tables:
                continue
            if kind == "day":
                cur = conn.execute(f"DELETE FROM {table} WHERE {column} >= ?", (day,))
            else:
                cur = conn.execute(f"DELETE FROM {table} WHERE ts_epoch({column}) >= ?", (cutoff,))
            report["deleted"][table] = cur.rowcount
        if "idea_events" in tables and "ideas" in tables:
            conn.execute("DELETE FROM idea_events WHERE idea_id NOT IN (SELECT idea_id FROM ideas)")
        for idea_id in touched:
            types = [r[0] for r in conn.execute("SELECT type FROM idea_events WHERE idea_id=? ORDER BY rowid",
                                                (idea_id,))]
            status = "ACTIVE" if ENTRY_TYPES & set(types) else "PENDING"
            row = conn.execute("SELECT payload_json FROM ideas WHERE idea_id=?", (idea_id,)).fetchone()
            payload = json.loads(row[0]) if row and row[0] else {}
            payload["status"] = status
            payload["events"] = [e for e in payload.get("events") or []
                                 if (epoch(e.get("detected_at") or e.get("at")) or 0) < cutoff]
            conn.execute("UPDATE ideas SET status=?, payload_json=?, updated_at=? WHERE idea_id=?",
                         (status, json.dumps(payload, sort_keys=True, default=str), start.isoformat(), idea_id))
            report["reopened_ideas"].append({"idea_id": idea_id, "status": status})
        for _, sql in triggers:
            conn.execute(sql)
        report["triggers_restored"] = len(triggers)
        report["kept_tables"] = sorted(tables - {t for t, _, _ in REWIND} - {t for t, _ in BAN_TABLES}
                                       - {"ideas", REGIME_TABLE})
    return report


def regime_source(db: Path):
    """The NIFTY regime as live had it at the simulated instant: the newest recorded snapshot captured by then."""
    from ideas import clock as clk
    from ideas import regime_vocab
    repo = _repository(db)
    rows: list[tuple[float, str, str]] = []
    with repo.connect() as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if REGIME_TABLE in tables:
            rows = sorted((epoch(r[0]) or 0.0, r[0], r[1]) for r in conn.execute(
                f"SELECT captured_at, payload_json FROM {REGIME_TABLE} WHERE instrument='NIFTY'"))

    def source():
        now = clk.epoch()
        known = [r for r in rows if r[0] <= now]
        if not known:
            return None
        return regime_vocab.evidence_regime(json.loads(known[-1][2]), known[-1][1])
    return source


# ----------------------------------------------------------------------------- what the run produced

def collect(db: Path, start: datetime) -> list[dict]:
    """Every idea event, inbox row and alert event stamped at or after ``start``, with its simulated time, sorted."""
    cutoff, out = start.timestamp(), []
    with _repository(db).connect() as conn:
        conn.create_function("ts_epoch", 1, epoch, deterministic=True)
        for r in conn.execute(
                "SELECT e.event_id, e.idea_id, e.type, e.at, e.price, e.detected_at, e.data_source, i.family, i.symbol,"
                " i.kind, i.side FROM idea_events e LEFT JOIN ideas i ON i.idea_id = e.idea_id"
                " WHERE ts_epoch(COALESCE(e.detected_at, e.at)) >= ?", (cutoff,)):
            out.append({"stream": "idea_event", "sim_at": r["detected_at"] or r["at"], "event_id": r["event_id"],
                        "idea_id": r["idea_id"], "type": r["type"], "bar_time": r["at"], "price": r["price"],
                        "family": r["family"], "symbol": r["symbol"], "kind": r["kind"], "side": r["side"],
                        "data_source": r["data_source"]})
        for r in conn.execute("SELECT event_id, received_at, event_at, source, category, symbol, status, title"
                              " FROM notification_inbox WHERE ts_epoch(received_at) >= ?", (cutoff,)):
            out.append({"stream": "inbox", "sim_at": r["received_at"], "event_id": r["event_id"],
                        "event_at": r["event_at"], "source": r["source"], "category": r["category"],
                        "symbol": r["symbol"], "status": r["status"], "title": r["title"]})
        for r in conn.execute(
                "SELECT e.alert_id, e.at, e.action, e.producer, e.producer_ref, e.reason, e.severity, a.kind,"
                " a.subject FROM alert_events e LEFT JOIN alerts a ON a.alert_id = e.alert_id"
                " WHERE ts_epoch(e.at) >= ?", (cutoff,)):
            out.append({"stream": "alert_event", "sim_at": r["at"], "alert_id": r["alert_id"], "action": r["action"],
                        "kind": r["kind"], "subject": r["subject"], "producer": r["producer"],
                        "producer_ref": r["producer_ref"], "reason": r["reason"], "severity": r["severity"]})
    for row in out:
        row["sim_at"] = datetime.fromtimestamp(epoch(row["sim_at"]) or 0, IST).isoformat()
    out.sort(key=event_order)
    return out


def event_order(row: dict) -> tuple:
    return row["sim_at"], row["stream"], json.dumps(row, sort_keys=True, default=str)


def fingerprint(events: list[dict]) -> str:
    digest = hashlib.sha256()
    for row in events:
        digest.update(json.dumps(row, sort_keys=True, default=str).encode("utf-8") + b"\n")
    return digest.hexdigest()


def counts(events: list[dict]) -> dict:
    ideas = {e["idea_id"] for e in events if e["stream"] == "idea_event"}
    out = {"ideas_touched": len(ideas), "idea_events": {}, "inbox": {}, "alerts_fired": {}, "my_strategy_signals": {}}
    for e in events:
        if e["stream"] == MY_STREAM:
            out["my_strategy_signals"][e["family"]] = out["my_strategy_signals"].get(e["family"], 0) + 1
        elif e["stream"] == "idea_event":
            out["idea_events"][e["type"]] = out["idea_events"].get(e["type"], 0) + 1
        elif e["stream"] == "inbox":
            out["inbox"][e["category"]] = out["inbox"].get(e["category"], 0) + 1
        elif e["action"] == "FIRED":
            out["alerts_fired"][e["kind"]] = out["alerts_fired"].get(e["kind"], 0) + 1
    out["ideas_opened"] = len({e["idea_id"] for e in events if e["stream"] == "idea_event"
                               and e["type"] in ("IDEA", "WATCHLIST", "NEW_IDEA", "APPROACHING")})
    return out


def live_counts(source_db: Path, session: date, start: datetime, end: datetime) -> dict:
    """What live recorded for the same window (read-only on the source copy; the comparison the step-6 report reads)."""
    lo, hi, day = start.timestamp(), end.timestamp(), session.isoformat()
    out: dict = {"source": str(source_db), "label": "LIVE RECORD (read-only)"}
    conn = sqlite3.connect(ro_uri(source_db), uri=True)   # the guard's read-only snapshot form, never a write
    try:
        conn.create_function("ts_epoch", 1, epoch, deterministic=True)
        q = lambda sql, *a: conn.execute(sql, a).fetchall()   # noqa: E731
        out["ideas_opened"] = q("SELECT COUNT(*) FROM ideas WHERE mode='LIVE' AND opened_session=?", day)[0][0]
        out["ideas_by_family"] = dict(q("SELECT family, COUNT(*) FROM ideas WHERE mode='LIVE' AND opened_session=?"
                                        " GROUP BY 1 ORDER BY 1", day))
        out["idea_events"] = dict(q("SELECT type, COUNT(*) FROM idea_events WHERE mode='LIVE' AND"
                                    " ts_epoch(COALESCE(detected_at, at)) BETWEEN ? AND ? GROUP BY 1 ORDER BY 1", lo, hi))
        out["inbox"] = dict(q("SELECT category, COUNT(*) FROM notification_inbox WHERE COALESCE(test,0)=0 AND"
                              " source='IDEAS' AND ts_epoch(received_at) BETWEEN ? AND ? GROUP BY 1 ORDER BY 1", lo, hi))
        out["alerts_fired"] = dict(q("SELECT a.kind, COUNT(*) FROM alert_events e JOIN alerts a ON a.alert_id=e.alert_id"
                                     " WHERE COALESCE(a.test,0)=0 AND e.action='FIRED' AND ts_epoch(e.at) BETWEEN ? AND ?"
                                     " GROUP BY 1 ORDER BY 1", lo, hi))
    except sqlite3.Error as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        conn.close()
    return out


def sim_counts_by_family(db: Path, session: date) -> dict:
    with _repository(db).connect() as conn:
        return {"ideas_opened": conn.execute("SELECT COUNT(*) FROM ideas WHERE opened_session=?",
                                             (session.isoformat(),)).fetchone()[0],
                "ideas_by_family": {r[0]: r[1] for r in conn.execute(
                    "SELECT family, COUNT(*) FROM ideas WHERE opened_session=? GROUP BY 1 ORDER BY 1",
                    (session.isoformat(),))}}


# ----------------------------------------------------------------------------- the driver

def pass_grid(start: datetime, end: datetime, settle_s: float, slow_minutes: int) -> list[tuple[datetime, str]]:
    """(sim time, lane) of every pass, the live worker's grid: both loops at the start, then the fast loop at every
    1-minute close + settle and the slow loop at every ``slow_minutes`` close + settle (passes take no sim time, so
    each starts on its due time). Same instant: fast before slow."""
    from ideas.ideas.pacing import next_bar_close
    grid = []
    for lane, minutes in (("fast", 1), ("slow", slow_minutes)):
        at = start
        while at <= end:
            grid.append((at, lane))
            at = next_bar_close(at, minutes) + timedelta(seconds=settle_s)
    grid.sort(key=lambda item: (item[0], item[1] != "fast"))
    return grid


FAST_STATE = ("fast_universe", "fast_checked", "fast_skipped", "fast_armed", "fast_screened")
SLOW_STATE = ("slow_symbols", "slow_equity_urgent", "slow_equity_quiet", "slow_equity_triggered", "slow_option_lane")


class _Manager:
    """The service's manager in the sandbox: no HTTP client and no credentials (every market read goes through the
    installed ports; anything else would be refused by the guard anyway)."""
    client = None

    @staticmethod
    def zerodha_credentials():
        return None, None


async def _inline(func, /, *args, **kwargs):
    """asyncio.to_thread in the sandbox: run on the loop (one thread, deterministic order; same calls, same results)."""
    return func(*args, **kwargs)


MY_STREAM = "my_strategy_signal"
LANE_ONLY = "option_lane"   # --lanes: the options alert lane alone (backtest.sandbox.lane_check)


def my_strategy_sink(service, store, recorded: list[dict]):
    """T-3243: the My strategies pass's sink in the sandbox. Each signal goes through the SAME route live uses
    (ideas.signal_router accept_my_strategy: window, contract, premium from the recorded bars, levels, risk gate), on the
    sandbox store and the simulated clock, so an accepted signal becomes a paper idea the fast pass follows to its exit
    like any system idea. No network (the guard refuses it), no live entry-quote read (the sandbox has no stream: the
    entry stays MODELLED unless the day's tape priced it), no order. Every signal and the route's answer is appended to
    ``recorded`` as a SIMULATED event of events.jsonl."""
    from ideas import clock as clk
    from ideas.signal_router import build_router

    async def no_live_quote(_contract) -> None:   # a replay never reads a live quote
        return None
    gateway = build_router(None, service, store, now=clk.now, entry_quote=no_live_quote)

    async def sink(signal: dict) -> dict:
        try:
            answer = await gateway.accept_my_strategy(signal)
        except Exception as exc:   # recorded as failed; the pass logs it as live does
            answer = {"status": "failed", "reason": f"{type(exc).__name__}: {exc}"[:300], "idea_id": None}
            recorded.append(_my_event(signal, answer, clk.now()))
            raise
        recorded.append(_my_event(signal, answer, clk.now()))
        return answer
    return sink


def _my_event(signal: dict, answer: dict, at: datetime) -> dict:
    bar = signal.get("trigger_bar") or {}
    return {"stream": MY_STREAM, "label": LABEL, "sim_at": at.astimezone(IST).isoformat(),
            "signal_id": signal.get("signal_id"), "family": signal.get("family"), "symbol": signal.get("symbol"),
            "side": signal.get("side"), "tf": bar.get("tf"), "bar_time": bar.get("ts_open"),
            "trigger_close": signal.get("trigger_close"), "invalidation": signal.get("invalidation"),
            "target_level": signal.get("target_level"), "status": answer.get("status"),
            "reason": answer.get("reason"), "idea_id": answer.get("idea_id")}


class MemoryBudgetExceeded(RuntimeError):
    pass


def rss_mb() -> float | None:
    """This process's resident memory now (Linux /proc; None elsewhere)."""
    try:
        pages = int(Path("/proc/self/statm").read_text().split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return round(pages * os.sysconf("SC_PAGE_SIZE") / 2 ** 20, 1)


def drive(service, clock, grid: list[tuple[datetime, str]], speed: float, log,
          budget_mb: float | None = None, lane=None, lanes: str = "all") -> list[dict]:
    """Run the passes of ``grid``. A run shares the machine with the live stack: past ``budget_mb`` of resident memory
    it stops after the pass (MemoryBudgetExceeded; the manifest then says ABORTED), it never swaps on. ``lane``
    (lane_pass.LanePass): the options alert lane, run at every 1-minute close after the fast pass; ``lanes`` LANE_ONLY
    runs it alone (the old lanes' passes are not run)."""
    asyncio.to_thread = _inline
    passes: list[dict] = []
    if lanes == LANE_ONLY:
        grid = [(at, name) for at, name in grid if name == "fast"]

    async def run() -> None:
        wall0, sim0 = time.monotonic(), grid[0][0] if grid else None
        if lane is not None and grid:
            clock.set(max(clock.now(), grid[0][0]))
            await lane.warm()
        for at, name in grid:
            if at > clock.now():
                clock.set(at)
            if speed > 0:   # pace: ``speed`` simulated seconds per wall second
                lag = (at - sim0).total_seconds() / speed - (time.monotonic() - wall0)
                if lag > 0:
                    time.sleep(lag)
            began = time.perf_counter()
            error = None
            created = 0
            if lanes != LANE_ONLY:
                try:
                    created = await (service.fast_pass() if name == "fast" else service.slow_pass())
                except Exception as exc:  # noqa: BLE001 - a failed pass is recorded; the live loop also carries on
                    created, error = 0, f"{type(exc).__name__}: {exc}"[:300]
                mine = getattr(service, "_my_task", None)   # T-3243: the My strategies pass finishes on this pass's clock
                if mine is not None and not mine.done():
                    await mine
            decided = len(await lane.run(at)) if lane is not None and name == "fast" else None
            view = service.state.get("timeliness") or {}
            keys = FAST_STATE if name == "fast" else SLOW_STATE
            row = {"sim_at": at.astimezone(IST).isoformat(), "lane": name, "created": created,
                   "wall_s": round(time.perf_counter() - began, 3), "error": error,
                   "state": {k: view.get(k) for k in keys if k in view}}
            # T-1492: a card that failed inside the pass (P3 isolates it: the pass itself completes), e.g. a store or
            # inbox ValueError on save; the fast pass resets these per pass
            row["card_errors"] = dict(service.state.get("card_errors") or {}) if name == "fast" else {}
            if decided is not None:
                row["option_lane_decisions"] = decided
            row["rss_mb"] = rss_mb()
            passes.append(row)
            log(row)
            if budget_mb and row["rss_mb"] and row["rss_mb"] > budget_mb:
                raise MemoryBudgetExceeded(f"resident memory {row['rss_mb']:.0f} MB > budget {budget_mb:.0f} MB "
                                           f"at sim {row['sim_at']}")
    asyncio.run(run())
    return passes


def warm_underlyings(bars, catalogue) -> int:
    """Read the recorded 1-minute files of every F&O underlying and index spot once (the options lane's warm-up)."""
    from ideas.ideas.index_targets import index_targets
    roots = sorted({str(r.get("name") or "") for r in catalogue.nfo()} - {""})
    spots = {bars.names.get(t.token) for t in index_targets({"index_targets": roots})[0]}
    names = set(roots) | {n for n in spots if n}
    held = [n for n in sorted(names) if n in bars.tokens]
    for name in held:
        bars.recorded.minute(name)
    return len(held)


def resumed_run(args) -> dict | None:
    """T-1492: the earlier run ``--resume-from`` names (its manifest), or None. Its sandbox database at its stop is
    the store this run continues over; its inputs are this run's defaults."""
    if not getattr(args, "resume_from", None):
        return None
    earlier = Path(args.resume_from).resolve()
    try:
        manifest = json.loads((earlier / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SystemExit(f"{earlier} holds no finished run (manifest.json) to resume from") from None
    if manifest.get("session") != args.date or not (earlier / SANDBOX_DB).is_file():
        raise SystemExit(f"{earlier} is not a run of {args.date} with a sandbox database")
    if manifest.get("status") == "ABORTED":
        raise SystemExit(f"{earlier} was aborted ({manifest.get('aborted')}); resume from a run that finished")
    if ist_at(args.start, date.fromisoformat(args.date)).isoformat() < manifest["window"]["end"]:
        raise SystemExit(f"--start {args.start} is before the end of {earlier} ({manifest['window']['end']})")
    return {"run": str(earlier), "db": earlier / SANDBOX_DB, "manifest": manifest}


def resolve_inputs(args) -> tuple[Path, Path]:
    earlier = resumed_run(args)
    if earlier is not None:   # T-1492: the earlier run's inputs unless named again
        inputs = earlier["manifest"].get("inputs") or {}
        args.orchestrator_db = args.orchestrator_db or inputs.get("orchestrator_db")
        args.data_dir = args.data_dir or inputs.get("data_dir")
    source = Path(args.source) if args.source else REPO / "local-data" / "volume-backup" / args.date
    db = Path(args.orchestrator_db) if args.orchestrator_db else source / "orchestrator-state" / "data" / "orchestrator.sqlite3"
    data = Path(args.data_dir) if args.data_dir else source / "replay-data" / "data"
    if not db.is_file():
        raise SystemExit(f"no decisions database to copy at {db}")
    if not data.is_dir():
        raise SystemExit(f"no recorded market data at {data}")
    return db.resolve(), data.resolve()


def peak_rss_mb() -> float | None:
    try:
        import resource
    except ImportError:
        return None
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)   # KiB on Linux


def parse_overrides(pairs: list[str] | None) -> dict:
    """T-1393: ``key.path=value`` pairs -> {dotted key: value}; the value is JSON (0.6, true, "x", [1,2]) or plain text."""
    out: dict = {}
    for pair in pairs or []:
        key, sep, raw = pair.partition("=")
        if not sep or not key.strip():
            raise SystemExit(f"--override {pair!r}: expected key.path=value")
        try:
            out[key.strip()] = json.loads(raw)
        except json.JSONDecodeError:
            out[key.strip()] = raw
    return out


def write_override_config(base: Path, overrides: dict, out: Path) -> Path:
    """T-1393: config/ideas.yaml with ``overrides`` applied, written to ``out``/OVERRIDE_FILE (never into core/config).
    Every dotted key must already exist in the base file: a typo is refused, never added as a new setting."""
    import yaml
    target = (out / OVERRIDE_FILE).resolve()
    if CONFIG_DIR.resolve() in target.parents:
        raise SystemExit(f"refused: {target} is inside core/config (a candidate run never writes the live config)")
    params = yaml.safe_load(base.read_text(encoding="utf-8")) or {}
    for key, value in overrides.items():
        node, parts = params, key.split(".")
        for part in parts[:-1]:
            node = node.get(part) if isinstance(node, dict) else None
        if not isinstance(node, dict) or parts[-1] not in node:
            raise SystemExit(f"--override {key}: no such key in {base.name}")
        node[parts[-1]] = value
    target.write_text(yaml.safe_dump(params, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return target


def run(args) -> dict:
    session = date.fromisoformat(args.date)
    overrides = parse_overrides(getattr(args, "override", None))
    start, end = ist_at(args.start, session), ist_at(args.end, session)
    out = Path(args.out).resolve()
    if CONFIG_DIR.resolve() == out or CONFIG_DIR.resolve() in out.parents:
        raise SystemExit(f"refused: --out {out} is inside core/config (a run never writes the live config)")
    source_db, data_dir = resolve_inputs(args)
    resumed = resumed_run(args)
    wall_started = datetime.now(UTC)
    held = None if args.allow_during_freeze else shared.session.change_freeze(wall_started)   # T-1392: the one hold rule
    if held is not None and held["held"]:
        raise RefusedInFreeze(f"refused: {held['start']}-{held['end']} IST on a trading day (change freeze; a run is "
                              "CPU-heavy)")
    if (out / "manifest.json").exists() or (out / SANDBOX_DB).exists():
        raise SystemExit(f"{out} already holds a run; pick a new --out")
    out.mkdir(parents=True, exist_ok=True)
    try:   # one run per folder: a second run started on the same --out would write into the same sandbox database
        os.close(os.open(out / "run.lock", os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        raise SystemExit(f"{out} is taken by another run (run.lock); pick a new --out") from None
    # everything the run imports is loaded BEFORE the guard (an import after it could not write its bytecode)
    sys.dont_write_bytecode = True
    from ideas import clock as clk
    from shared.observability import provenance
    from ideas.ban_list import BanListStore
    from ideas.ideas import liquidity, ports  # noqa: F401 - loaded before the fence
    from ideas.ideas.service import IdeasService
    from ideas.ideas.store import IdeaStore
    from ideas import signal_router  # noqa: F401 - T-3243: the My strategy route, loaded before the fence
    from ideas.ideas import my_strategies, risk_gate  # noqa: F401
    from backtest import alert_filter  # noqa: F401 - the My strategies evaluator
    from ideas.watch_market import WatchMarket
    from quote_tape import TapeReplay
    from backtest.sandbox import guard
    from backtest.sandbox.lane_pass import LanePass
    from ideas.ideas.option_lane import runner as _lane_runner  # noqa: F401 - the options alert lane, before the fence
    from backtest.sandbox.ports import (AFTER_SESSION_NOTE, RecordedBars, ReplayBars, ReplayCatalogue, ReplayQuotes,
                                        TapeOptionBars)
    option_bars = getattr(args, "option_bars", None) or "kite_history"
    if overrides:   # T-1393: this process reads the run's own copy; config/ideas.yaml itself is never written
        from ideas.ideas import params as ideas_params
        ideas_params.DEFAULT_PATH = write_override_config(ideas_params.DEFAULT_PATH, overrides, out)
    code_commit = provenance.code_commit()

    gate_db = data_dir / "backtest" / "gate.sqlite3"
    os.environ["MIA_BACKTEST_DATA_DIR"] = str(data_dir)   # the gate cache of the recorded day (read-only)
    from ideas.paper_ledger import ledger_path
    ledger = Path(args.watchlist_ledger).resolve() if getattr(args, "watchlist_ledger", None) else ledger_path(source_db)
    ledger = ledger if ledger.is_file() else None   # the evening lists the options lane reads (absent: said in its block)
    fence = guard.install(out, allowed_ro_paths=[gate_db, source_db] + ([ledger] if ledger else [])
                          + ([resumed["db"]] if resumed else []))
    import logging
    logging.basicConfig(filename=str(out / "engine.log"), level=logging.WARNING, force=True,
                        format=f"%(asctime)s {LABEL} %(name)s %(levelname)s %(message)s")   # wall time; sim time is in passes
    db = out / SANDBOX_DB
    db.parent.mkdir(parents=True, exist_ok=True)
    if resumed is None:
        copy_database(source_db, db)
        rewound = rewind(db, session, start)
    else:   # T-1492: a restart: the earlier run's store as it stopped, not rewound; a fresh service (cold caches)
        copy_database(resumed["db"], db)
        rewound = {"resumed_from": resumed["run"], "earlier_window": resumed["manifest"]["window"],
                   "earlier_code_commit": (resumed["manifest"].get("versions") or {}).get("code_commit")}
    live = live_counts(source_db, session, start, end)
    if ledger is not None and not ledger_path(db).exists():   # a copy beside the sandbox store (the ledger's naming rule)
        copy_database(ledger, ledger_path(db))

    clock = SimClock(start, session)
    clk.install(clock)
    catalogue = ReplayCatalogue(data_dir, session)
    names = catalogue.names()
    if option_bars == "stream":   # T-1552: arm B of the stage-3 comparison
        recorded = TapeOptionBars(data_dir, session, {r["tradingsymbol"] for r in catalogue.nfo() if r.get("tradingsymbol")})
    else:
        recorded = RecordedBars(data_dir, session)
    bars = ReplayBars(recorded, names)
    tape_dir = data_dir / "live_sessions" / session.isoformat()
    tapes = [p for p in (tape_dir / "option_quotes.ndjson", tape_dir / "desk_quotes.ndjson") if p.is_file()]
    tape = TapeReplay(tapes) if tapes else None
    quotes = ReplayQuotes(tape, bars)
    ports.install(bars, quotes, catalogue)

    store = IdeaStore(db, "LIVE")          # the live store, on the sandbox copy
    store.data_source = "SANDBOX_REPLAY"   # every event it writes says where its bars came from
    store.initialize()
    store.regime_source = regime_source(db)
    ban = BanListStore(db)
    ban.initialize()
    service = IdeasService(None, _Manager(), WatchMarket(_Manager()), store, ban_list=ban)
    my_signals: list[dict] = []
    service.my_strategy_sink = my_strategy_sink(service, store, my_signals)   # T-3243: the My strategies pass runs too
    if tape is None:   # T-2013: no recorded option quotes, so strike liquidity cannot be judged: the strike rule alone
        async def _strike_rule_only(*_args, **_kwargs):   # (as backtest), reported below as a DATA_GAP
            return {}
        service._strike_liquidity = _strike_rule_only
    grid = pass_grid(start, end, service.tuning.bar_settle_s, max(1, round(service.tuning.slow_interval_s / 60)))
    lanes = getattr(args, "lanes", None) or "all"
    lane = LanePass(service, tape, out, warm_reads=lambda: warm_underlyings(bars, catalogue))

    passes_file = (out / "passes.jsonl").open("w", encoding="utf-8")
    passes_file.write(json.dumps({"label": f"{LABEL}: replay of {session}", "schema": SCHEMA}) + "\n")
    began = time.monotonic()
    passes: list[dict] = []
    aborted = None

    def log(row):
        passes.append(row)
        passes_file.write(json.dumps(row) + "\n")
        passes_file.flush()
    try:
        drive(service, clock, grid, float(args.speed or 0), log, args.memory_budget_mb, lane, lanes)
    except MemoryBudgetExceeded as exc:
        aborted = f"ABORTED_MEMORY_BUDGET: {exc}"
    finally:
        passes_file.close()
        lane_run = lane.close()
    duration = round(time.monotonic() - began, 1)

    events = sorted(collect(db, start) + my_signals, key=event_order)
    with (out / "events.jsonl").open("w", encoding="utf-8") as handle:
        handle.write(json.dumps({"label": f"{LABEL}: replay of {session}", "schema": SCHEMA,
                                 "events": len(events)}) + "\n")
        for row in events:
            handle.write(json.dumps(row, sort_keys=True, default=str) + "\n")
    gaps = sorted({**{f"bars:{k}": v for k, v in bars.gaps.items()},
                   **{f"quotes:{k}": v for k, v in quotes.gaps.items()},
                   **catalogue.gaps}.items())
    if tape is None:
        gaps.append(("quotes:tape", f"no quote tape recorded for {session}: strike liquidity (T-2013) not judged"))
    sim = counts(events)
    sim.update(sim_counts_by_family(db, session))
    gap_items = report_gaps(gaps, data_dir, session, tapes)
    manifest = {
        "schema": SCHEMA, "label": f"{LABEL}: replay of {session} (TEST / HISTORICAL REPLAY, not live)",
        "session": session.isoformat(), "window": {"start": start.isoformat(), "end": end.isoformat()},
        "status": "ABORTED" if aborted else "DATA_GAP" if any(g["state"] == "DATA_GAP" for g in gap_items) else "CLEAR",
        "aborted": aborted,
        "warnings": [BAN_UNKNOWN] if rewound.get("ban_list_known_at_open") is False else [],
        "inputs": {"orchestrator_db": str(source_db), "data_dir": str(data_dir), "gate_cache": str(gate_db),
                   "tapes": [str(p) for p in tapes], "catalogue": catalogue.source},
        "option_bars": {"source": option_bars,
                        "stream": dict(sorted(getattr(recorded, "stream", {}).items())),   # T-1552
                        "fetched_after_session": sorted(getattr(recorded, "after_session", ())),   # T-3252
                        "fetched_after_session_note": AFTER_SESSION_NOTE},
        "versions": {"code_commit": code_commit, "clock": clock.label, "ports": LABEL,
                     "config": "as-is (the checkout's config files at run time)" if not overrides else
                     f"the checkout's config files, config/ideas.yaml with the overrides ({OVERRIDE_FILE})",
                     "overrides": overrides},
        "watchlist_ledger": str(ledger) if ledger else None,
        "option_lane": lane_run,
        "lanes_run": ["option_lane (the options alert lane at every 1-minute close + settle; lane.jsonl)"] + (
            [] if lanes == LANE_ONLY else
            ["fast_pass (staged option lane, stop watch, NIFTY index plan)",
             "slow_pass (equity 15m lane, intraday option lane)",
             "my_strategies (config/my_strategies.yaml live rows through the live signal route; T-3243)"]),
        "lanes_not_run": NOT_RUN,
        "rewind": rewound, "guard": fence, "guard_violations": guard.violations(),
        "passes": {"total": len(passes), "fast": sum(p["lane"] == "fast" for p in passes),
                   "slow": sum(p["lane"] == "slow" for p in passes),
                   "failed": [p for p in passes if p["error"]][:50],
                   "card_errors": [{"sim_at": p["sim_at"], "errors": p["card_errors"]} for p in passes
                                   if p.get("card_errors")][:50],
                   "history_conflicts": (service.state.get("timeliness") or {}).get("history_conflicts", 0)},
        "resumed_from": resumed["run"] if resumed else None,
        "timing": {"wall_seconds": duration, "sim_seconds": (end - start).total_seconds(),
                   "peak_rss_mb": peak_rss_mb(), "memory_budget_mb": args.memory_budget_mb,
                   "speed": float(args.speed or 0),
                   "note": "a pass takes no simulated time: detected_at = bar close + settle (live passes took "
                           "real seconds, so live latencies are longer)"},
        "data_gaps": gap_items,
        "sim": sim, "live": live,
        "events": len(events), "fingerprint": fingerprint(events),
        "outputs": {"sandbox_db": SANDBOX_DB, "events": "events.jsonl", "passes": "passes.jsonl",
                    "engine_log": "engine.log", "option_lane": "lane.jsonl"},
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True, default=str), encoding="utf-8")
    return manifest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run one recorded session through the live idea lanes in a sandbox "
                                                 "(SIMULATED; no Kite, no network, no orders).")
    parser.add_argument("--date", required=True, help="the recorded session, YYYY-MM-DD")
    parser.add_argument("--out", required=True, help="a new run folder (sandbox database, events, manifest)")
    parser.add_argument("--source", help="an after-close volume backup (default local-data/volume-backup/<date>)")
    parser.add_argument("--orchestrator-db", help="the decisions database to copy (default from --source)")
    parser.add_argument("--data-dir", help="the recorded market data folder (default from --source)")
    parser.add_argument("--start", default=DEFAULT_START, help="IST start, HH:MM (default 09:15)")
    parser.add_argument("--end", default=DEFAULT_END, help="IST end, HH:MM (default 15:45)")
    parser.add_argument("--speed", type=float, default=0, help="simulated seconds per wall second (0 = flat out)")
    parser.add_argument("--memory-budget-mb", type=float, default=DEFAULT_BUDGET_MB,
                        help=f"stop after the pass that takes resident memory past this (default {DEFAULT_BUDGET_MB:.0f})")
    parser.add_argument("--resume-from", metavar="RUN",
                        help="T-1492 restart: continue an earlier run of the same day from where it stopped, over a copy "
                             "of its sandbox store (no rewind) with a fresh service; --start at or after its end")
    parser.add_argument("--option-bars", choices=("kite_history", "stream"), default="kite_history",
                        help="T-1552: option contracts' bars from the recorded Kite history (default) or rebuilt from "
                             "their recorded tick tapes as the stream path builds them")
    parser.add_argument("--override", action="append", metavar="KEY=VALUE",
                        help="T-1393 candidate mode: a config/ideas.yaml value for this run only (repeatable), e.g. "
                             "staged.trigger_atr=0.6; written to the run folder, never to core/config")
    parser.add_argument("--lanes", choices=("all", LANE_ONLY), default="all",
                        help="all (default): every live lane and the options alert lane; option_lane: the options "
                             "alert lane alone (backtest.sandbox.lane_check)")
    parser.add_argument("--watchlist-ledger", help="the paper ledger holding the evening lists (default: the one next "
                                                   "to the decisions database, when there is one)")
    parser.add_argument("--allow-during-freeze", action="store_true",
                        help="tests and tiny fixture runs only: skip the change-freeze refusal")
    args = parser.parse_args(argv)
    manifest = run(args)
    print(json.dumps({k: manifest[k] for k in ("label", "status", "events", "fingerprint")}
                     | {"wall_seconds": manifest["timing"]["wall_seconds"], "data_gaps": len(manifest["data_gaps"]),
                        "sim": manifest["sim"].get("ideas_opened"), "live": manifest["live"].get("ideas_opened")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
