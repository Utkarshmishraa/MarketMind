"""T-1386 (Test a day 1/8): freeze one session's LIVE record so a sandbox run can be diffed against what live did.

    python -m backtest.sandbox.day_snapshot --session 2026-10-22
    python -m backtest.sandbox.day_snapshot --session 2026-10-22 --out /dev/shm/snap     (any output folder)

Reads, read-only (every source attached as ``file:...?mode=ro``; nothing is written to a source):

* the decisions store (``--orchestrator-db``, default ``$ORCHESTRATOR_DB_PATH``): the session's LIVE ideas, idea events,
  in-app inbox rows, idea notify log, alerts + alert events, idea outcomes and config snapshots;
* its paper-ledger side file (``--ledger-db``, default ideas.paper_ledger.ledger_path: ``<db stem>-paper-ledger``
  next to it, or the jobs-owned volume for the live store, T-1640): the LIVE paper-ledger rows and runs, the
  alert-review tags and runs;
* the tracker store (``--tracker-db``, default ``$MIA_TRACKER_DB_ARCHIVE``, the read-only tracker mount the Kite
  archive also reads; unset = a TRACKER_STORE_UNAVAILABLE gap): the owner's positions alive that session, broker
  orders + order events and position events, copied as ``tracker_<table>``;
* the recorded market data under ``--data-dir`` (default ``$MIA_BACKTEST_DATA_DIR``): bar files per kind, the quote
  tape, the recorder log; only counted, never copied.

Writes ``<out>/live_day.sqlite3`` (default ``<data-dir>/live_sessions/<d>/``) and ``<out>/manifest.json``: rows per
table, bars available per kind (symbols, bars, first/last bar), quote-tape coverage, option contracts covered versus the
contracts live used, the market-calendar state of the day, config snapshots + code commits, and the known gaps. A
manifest with a gap says ``DATA_GAP``, never ``CLEAR``; the snapshot is labelled a LIVE RECORD (read-only copy).
No Kite, no network, no order. A jobs step after the close (scheduled in core/config/batches.yaml by its owner)."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from shared.session import IST   # T-1852: the one IST (no fixed-offset copy here)
from backtest.core.recorded import LIVE_DIRS, partition_coverage
SCHEMA = "day_snapshot/1"
LABEL = "LIVE RECORD (read-only copy of the live stores)"
SNAPSHOT_FILE = "live_day.sqlite3"
MANIFEST_FILE = "manifest.json"
TAPE_HOLE_MINUTES = 10        # a tape silence longer than this inside the F&O window is a gap
TAPE_EDGE_MINUTES = 10        # tape starting later / ending earlier than this around the window is a gap
BAR_KINDS = {                 # manifest kind -> folder under the data dir (Kite candle JSON, one file per symbol)
    "minute": "minute_history/minute",
    "5minute": "universe/5minute",
    "15minute": "universe/15minute",
    "day": "universe/day",
    "options_minute": "universe/options_minute",
}

# (destination table, source alias, source table, WHERE on the source with :d = the session)
ORCH_TABLES = [
    ("ideas", "orch", "ideas",
     "mode = 'LIVE' AND (opened_session = :d"
     " OR idea_id IN (SELECT idea_id FROM orch.idea_events WHERE mode = 'LIVE' AND ist_date(at) = :d)"
     " OR idea_id IN (SELECT idea_id FROM orch.idea_outcomes WHERE mode = 'LIVE' AND session = :d)"
     " OR idea_id IN (SELECT idea_id FROM orch.idea_notify_log WHERE mode = 'LIVE' AND session = :d))"),
    ("idea_events", "orch", "idea_events", "mode = 'LIVE' AND ist_date(at) = :d"),
    ("notification_inbox", "orch", "notification_inbox", "COALESCE(test, 0) = 0 AND ist_date(received_at) = :d"),
    ("idea_notify_log", "orch", "idea_notify_log", "mode = 'LIVE' AND session = :d"),
    ("alerts", "orch", "alerts", "COALESCE(test, 0) = 0 AND session = :d"),
    ("alert_events", "orch", "alert_events",
     "alert_id IN (SELECT alert_id FROM orch.alerts WHERE COALESCE(test, 0) = 0 AND session = :d)"),
    ("idea_outcomes", "orch", "idea_outcomes", "mode = 'LIVE' AND session = :d"),
    # T-3549: the Desk's verdict log and the alert lifecycle, so a recorded day replays its alert lifecycle
    ("card_verdict_log", "orch", "card_verdict_log", "session = :d"),
    ("alert_lifecycle", "orch", "alert_lifecycle", "session = :d"),
    ("alert_updates", "orch", "alert_updates", "session = :d"),
    ("alert_sent_messages", "orch", "alert_sent_messages", "session = :d"),   # T-3554: each READY as it was sent
    ("alert_news_context", "orch", "alert_news_context", "session = :d"),   # T-3611: each sent alert's news context
    ("config_snapshots", "orch", "config_snapshots", "session_date = :d"),
]
LEDGER_TABLES = [
    ("paper_ledger", "ledger", "paper_ledger", "provenance = 'LIVE' AND session = :d"),
    ("paper_ledger_runs", "ledger", "paper_ledger_runs", "session = :d"),
    ("alert_review_tags", "ledger", "alert_review_tags", "session = :d"),
    ("alert_review_runs", "ledger", "alert_review_runs", "session = :d"),
]
TRACKER_TABLES = [
    ("tracker_personal_positions", "trk", "personal_positions",
     "ist_date(COALESCE(opened_at, first_seen)) <= :d AND (closed_at IS NULL OR ist_date(closed_at) >= :d)"),
    # T-1828: the advisory levels of those positions (every version), stored apart from the payload
    ("tracker_personal_trade_advice", "trk", "personal_trade_advice",
     "position_id IN (SELECT id FROM trk.personal_positions WHERE ist_date(COALESCE(opened_at, first_seen)) <= :d "
     "AND (closed_at IS NULL OR ist_date(closed_at) >= :d))"),
    ("tracker_personal_events", "trk", "personal_events", "ist_date(at) = :d"),
    ("tracker_broker_orders", "trk", "broker_orders", "session = :d"),
    ("tracker_broker_order_events", "trk", "broker_order_events",
     "order_id IN (SELECT order_id FROM trk.broker_orders WHERE session = :d)"),
]


def ist_date(value) -> str | None:
    """The IST session date of a stored timestamp (stores mix UTC and +05:30; a naive value is IST)."""
    if value is None:
        return None
    text = str(value).strip()
    try:
        at = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text[:10] or None
    if at.tzinfo is None:
        return at.date().isoformat()
    return at.astimezone(IST).date().isoformat()


def ledger_path(orchestrator_db: Path) -> Path:
    """The paper-ledger file of the decisions store: the ONE rule of ideas.paper_ledger.ledger_path (next to it,
    or the jobs-owned volume for the live store, T-1640)."""
    from ideas.paper_ledger import ledger_path as owner_rule   # lazy: the snapshot imports nothing else of it
    return owner_rule(orchestrator_db)


def default_tracker_db() -> Path | None:
    """``$MIA_TRACKER_DB_ARCHIVE`` (the variable backtest.tools.kite_archive reads for the same read-only mount)."""
    return _env_path("MIA_TRACKER_DB_ARCHIVE")


def ro_uri(path: Path) -> str:
    return f"{Path(path).resolve().as_uri()}?mode=ro"


def _gap(gaps: list, code: str, detail: str) -> None:
    gaps.append({"code": code, "detail": detail})


def _copy_tables(dest: sqlite3.Connection, alias: str, tables, session: str, gaps: list, rows: dict) -> None:
    present = {r[0] for r in dest.execute(f"SELECT name FROM {alias}.sqlite_master WHERE type = 'table'")}
    for target, _alias, source, where in tables:
        if source not in present:
            rows[target] = None
            _gap(gaps, "TABLE_MISSING", f"{alias}.{source} is not in the source store")
            continue
        cols = dest.execute(f'PRAGMA {alias}.table_info("{source}")').fetchall()
        spec = ", ".join(f'"{c[1]}" {c[2] or ""}'.strip() for c in cols)
        dest.execute(f'CREATE TABLE main."{target}" ({spec})')
        try:
            dest.execute(f'INSERT INTO main."{target}" SELECT * FROM {alias}."{source}" WHERE {where}', {"d": session})
        except sqlite3.OperationalError as exc:   # schema drift: say so, never a silently empty table
            rows[target] = None
            _gap(gaps, "TABLE_UNREADABLE", f"{alias}.{source}: {exc}")
            continue
        rows[target] = dest.execute(f'SELECT COUNT(*) FROM main."{target}"').fetchone()[0]


def _attach(dest: sqlite3.Connection, alias: str, path: Path | None, gaps: list, code: str) -> bool:
    if path is None or not Path(path).is_file():
        _gap(gaps, code, f"{alias} store not found: {path}")
        return False
    try:
        literal = ro_uri(path).replace("'", "''")   # a literal, so the sandbox guard's authorizer can check the file
        dest.execute(f"ATTACH DATABASE '{literal}' AS {alias}")
        dest.execute(f"SELECT COUNT(*) FROM {alias}.sqlite_master").fetchone()
    except sqlite3.DatabaseError as exc:
        _gap(gaps, code, f"{alias} store not readable read-only: {exc}")
        return False
    return True


def copy_live_rows(dest_path: Path, session: str, orchestrator_db: Path, ledger_db: Path | None,
                   tracker_db: Path | None, gaps: list, trading: bool = True) -> dict:
    """Build the snapshot database from the read-only sources; returns {table: rows | None}."""
    rows: dict = {}
    dest = sqlite3.connect(Path(dest_path).resolve().as_uri(), uri=True)   # URI mode so ATTACH honours mode=ro
    try:
        dest.create_function("ist_date", 1, ist_date, deterministic=True)
        dest.execute("PRAGMA journal_mode = DELETE")   # a single file: the sandbox opens it mode=ro without -shm
        for alias, path, tables, code in (("orch", orchestrator_db, ORCH_TABLES, "DECISIONS_STORE_UNAVAILABLE"),
                                          ("ledger", ledger_db, LEDGER_TABLES, "PAPER_LEDGER_UNAVAILABLE"),
                                          ("trk", tracker_db, TRACKER_TABLES, "TRACKER_STORE_UNAVAILABLE")):
            if _attach(dest, alias, path, gaps, code):
                _copy_tables(dest, alias, tables, session, gaps, rows)
                dest.commit()
                dest.execute(f"DETACH DATABASE {alias}")
            else:
                rows.update({t[0]: None for t in tables})
        if trading and _table_present(dest, "config_snapshots") and not rows.get("config_snapshots") and _attach(
                dest, "orch", orchestrator_db, [], "DECISIONS_STORE_UNAVAILABLE"):
            # no snapshot taken that day: the latest earlier one was the config in force (said as a gap)
            dest.execute("INSERT INTO main.config_snapshots SELECT * FROM orch.config_snapshots WHERE session_date < :d "
                         "ORDER BY session_date DESC, captured_at DESC LIMIT 1", {"d": session})
            dest.commit()
            dest.execute("DETACH DATABASE orch")
            _gap(gaps, "CONFIG_SNAPSHOT_NOT_ON_DAY", "no config snapshot taken on the session; the latest earlier one "
                                                     "is copied as the config in force")
        dest.commit()
    finally:
        dest.close()
    return rows


def _table_present(dest: sqlite3.Connection, table: str) -> bool:
    return dest.execute("SELECT 1 FROM main.sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone() is not None


# ---- recorded market data (counted, not copied) ----------------------------------------------------------------------

def _candle_coverage(folder: Path, day: str) -> dict:
    """Symbols / bars of one day in Kite candle JSON files (``["YYYY-MM-DDT...`` opens each candle); text scan only."""
    needle = f'["{day}T'
    symbols, bars, first, last = [], 0, None, None
    if not folder.is_dir():
        return {"folder": str(folder), "present": False, "symbols": 0, "bars": 0, "first": None, "last": None,
                "symbol_list": []}
    for path in sorted(folder.glob("*.json")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        n = text.count(needle)
        if not n:
            continue
        symbols.append(path.stem)
        bars += n
        lo = text.find(needle) + 2
        hi = text.rfind(needle) + 2
        f, l_ = text[lo:lo + 24].split('"')[0], text[hi:hi + 24].split('"')[0]
        first = f if first is None or f < first else first
        last = l_ if last is None or l_ > last else last
    return {"folder": str(folder), "present": True, "symbols": len(symbols), "bars": bars, "first": first,
            "last": last, "symbol_list": symbols}


def _tape_coverage(folder: Path, window: tuple[datetime, datetime] | None) -> dict:
    out: dict = {}
    for path in sorted(folder.glob("*_quotes.ndjson")) if folder.is_dir() else []:
        times, contracts, bad = [], set(), 0
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    rec = json.loads(line)
                    at = datetime.fromisoformat(str(rec["r"]).replace("Z", "+00:00"))
                except (ValueError, KeyError, TypeError):
                    bad += 1
                    continue
                times.append(at if at.tzinfo else at.replace(tzinfo=IST))
                symbol = (rec.get("q") or {}).get("tradingsymbol")
                if symbol:
                    contracts.add(symbol)
        times.sort()
        holes = []
        inside = [t for t in times if window is None or window[0] <= t <= window[1]]
        for a, b in zip(inside, inside[1:]):
            if (b - a) > timedelta(minutes=TAPE_HOLE_MINUTES):
                holes.append([a.astimezone(IST).isoformat(), b.astimezone(IST).isoformat()])
        out[path.name] = {"lines": len(times), "bad_lines": bad, "contracts": len(contracts),
                          "contract_list": sorted(contracts),
                          "first": times[0].astimezone(IST).isoformat() if times else None,
                          "last": times[-1].astimezone(IST).isoformat() if times else None, "holes": holes}
    return out


def _live_contracts(snapshot: Path) -> list[str]:
    """Option contracts the live ideas used that session (outcomes + paper ledger), from the snapshot itself."""
    out: set[str] = set()
    with sqlite3.connect(ro_uri(snapshot), uri=True) as conn:
        for table in ("idea_outcomes", "paper_ledger"):
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (table,)).fetchone():
                out |= {r[0] for r in conn.execute(f"SELECT DISTINCT tradingsymbol FROM {table} "
                                                   "WHERE tradingsymbol LIKE '%CE' OR tradingsymbol LIKE '%PE'") if r[0]}
    return sorted(out)


def _config(snapshot: Path) -> dict:
    with sqlite3.connect(ro_uri(snapshot), uri=True) as conn:
        def rows(sql):
            try:
                return conn.execute(sql).fetchall()
            except sqlite3.OperationalError:
                return []
        snaps = [{"snapshot_id": r[0], "session_date": r[1], "captured_at": r[2], "kind": r[3], "config_id": r[4],
                  "code_commit": r[5]} for r in rows("SELECT snapshot_id, session_date, captured_at, kind, config_id, "
                                                     "code_commit FROM config_snapshots ORDER BY captured_at")]
        commits = sorted({r[0] for r in rows("SELECT DISTINCT code_commit FROM idea_events") if r[0]})
    return {"snapshots": snaps, "event_code_commits": commits}


def _calendar(day: date) -> dict:
    import shared.session
    schedule = shared.session.load()
    status = schedule.status(day)
    windows = {seg: schedule.window(day, seg) for seg in ("CM_CAS", "FO")}
    return {"state": schedule.day_state(day), "reasons": list(status.reasons), "era": status.era_id,
            "sources": list(status.sources),
            **{f"{seg.lower()}_window": [w.isoformat() for w in win] if win else None for seg, win in windows.items()}}


def _window(day: date, pair: list[str] | None) -> tuple[datetime, datetime] | None:
    if not pair:
        return None
    open_t, close_t = (time.fromisoformat(t) for t in pair)
    return datetime.combine(day, open_t, IST), datetime.combine(day, close_t, IST)


def build_manifest(day: date, snapshot: Path, rows: dict, data_dir: Path | None, gaps: list, sources: dict,
                   now: datetime | None = None) -> dict:
    d = day.isoformat()
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    calendar = _calendar(day)
    trading = calendar["state"] == "OPEN"
    window = _window(day, calendar["fo_window"])            # options trade (and are taped) in the F&O window
    bar_windows = {"minute": _window(day, calendar["cm_cas_window"]), "options_minute": window}
    if window:
        if now < window[1] + timedelta(minutes=15):
            _gap(gaps, "SESSION_NOT_CLOSED", f"snapshot taken {now.isoformat()}, before the close + 15 min: partial")
    if calendar["state"] not in ("OPEN", "WEEKEND", "HOLIDAY"):
        _gap(gaps, "CALENDAR_UNVERIFIED", f"market calendar says {calendar['state']}: {calendar['reasons']}")

    bars: dict = {}
    tape: dict = {}
    recorder_lines = None
    if data_dir is None:
        _gap(gaps, "DATA_DIR_UNSET", "no recorded-data folder given: bars and tape not checked")
    else:
        for kind, rel in BAR_KINDS.items():
            bars[kind] = _candle_coverage(data_dir / rel, d)
        for kind, rel in LIVE_DIRS.items():   # T-1898: the one reader of our own recordings
            bars[kind] = partition_coverage(data_dir / rel, d)
        session_dir = data_dir / "live_sessions" / d
        tape = _tape_coverage(session_dir, window)
        log = session_dir / "session_log.jsonl"
        if log.is_file():
            with log.open("rb") as handle:
                recorder_lines = sum(1 for _ in handle)
        if trading:
            for kind, cov in bars.items():
                if not cov.get("symbols"):
                    _gap(gaps, "BARS_MISSING", f"{kind}: no symbol has bars for {d}")
            for kind, win in bar_windows.items():   # stock bars end with the CAS continuous session (15:15)
                last = bars[kind].get("last")
                if win and last and datetime.fromisoformat(last[:19]).replace(tzinfo=IST) < win[1] - timedelta(minutes=15):
                    _gap(gaps, "BARS_END_EARLY", f"{kind}: last bar {last}, session to {win[1].time().isoformat()}")
            if not tape:
                _gap(gaps, "QUOTE_TAPE_MISSING", f"no *_quotes.ndjson in live_sessions/{d}: liquidity / hard-to-exit "
                                                 "cannot be replayed from recorded quotes")
            for name, cov in tape.items():
                if window and cov["first"] and datetime.fromisoformat(cov["first"]) > window[0] + timedelta(minutes=TAPE_EDGE_MINUTES):
                    _gap(gaps, "QUOTE_TAPE_LATE_START", f"{name} starts {cov['first']}")
                if window and cov["last"] and datetime.fromisoformat(cov["last"]) < window[1] - timedelta(minutes=TAPE_EDGE_MINUTES):
                    _gap(gaps, "QUOTE_TAPE_EARLY_END", f"{name} ends {cov['last']}")
                for a, b in cov["holes"]:
                    _gap(gaps, "QUOTE_TAPE_HOLE", f"{name} silent {a} -> {b}")
                if cov["bad_lines"]:
                    _gap(gaps, "QUOTE_TAPE_BAD_LINES", f"{name}: {cov['bad_lines']} unreadable lines")

    live_used = _live_contracts(snapshot)
    covered_bars = set(bars.get("options_minute", {}).get("symbol_list") or [])
    covered_tape = set().union(*[set(c["contract_list"]) for c in tape.values()]) if tape else set()
    not_bars = sorted(set(live_used) - covered_bars)
    not_any = sorted(set(live_used) - covered_bars - covered_tape)
    # T-3186: with no data folder nothing was checked (DATA_DIR_UNSET says so); "93 of 93 have no bars" was not a finding
    if trading and not_bars and data_dir is not None:
        _gap(gaps, "OPTION_BARS_MISSING", f"{len(not_bars)} of {len(live_used)} option contracts live used have no "
                                          f"1-minute bars: {', '.join(not_bars[:20])}{' ...' if len(not_bars) > 20 else ''}")
    if trading and not_any and data_dir is not None:
        _gap(gaps, "OPTION_CONTRACT_UNCOVERED", f"{len(not_any)} contracts live used have neither bars nor tape quotes")

    config = _config(snapshot)
    if trading and not config["snapshots"]:
        _gap(gaps, "CONFIG_SNAPSHOT_MISSING", "no config snapshot for the session")
    if any((s["code_commit"] or "unknown") == "unknown" for s in config["snapshots"]):
        _gap(gaps, "CODE_COMMIT_UNKNOWN", "a config snapshot records code_commit 'unknown'")
    if trading and rows.get("tracker_broker_orders") == 0:
        _gap(gaps, "NO_BROKER_ORDERS", "the tracker holds no broker orders for the session (order history not "
                                       "recorded then): the owner's trades cannot be matched order by order")
    if trading and not rows.get("ideas"):
        _gap(gaps, "NO_LIVE_IDEAS", "the decisions store has no LIVE idea for the session")

    for cov in bars.values():
        cov.pop("symbol_list", None)
    for cov in tape.values():
        cov.pop("contract_list", None)
    status = "NOT_A_TRADING_DAY" if calendar["state"] in ("WEEKEND", "HOLIDAY") else ("DATA_GAP" if gaps else "COMPLETE")
    return {"schema": SCHEMA, "session": d, "label": LABEL, "status": status, "generated_at": now.isoformat(),
            "calendar": calendar, "sources": sources, "tables": rows, "bars": bars, "quote_tape": tape,
            "recorder_log_lines": recorder_lines,
            "option_contracts": {"options_minute": len(covered_bars), "tape": len(covered_tape),
                                 "live_used": len(live_used), "live_used_without_bars": not_bars,
                                 "live_used_without_bars_or_tape": not_any},
            "config": config, "gaps": gaps}


def snapshot_day(day: date, out_dir: Path, orchestrator_db: Path, ledger_db: Path | None = None,
                 tracker_db: Path | None = None, data_dir: Path | None = None, now: datetime | None = None) -> dict:
    """Write ``live_day.sqlite3`` + ``manifest.json`` into ``out_dir`` (replaced whole); returns the manifest."""
    out_dir.mkdir(parents=True, exist_ok=True)
    gaps: list = []
    tmp = out_dir / f".{SNAPSHOT_FILE}.tmp"
    if tmp.exists():
        tmp.unlink()
    orchestrator_db = Path(orchestrator_db)
    ledger_db = Path(ledger_db) if ledger_db else ledger_path(orchestrator_db)
    trading = _calendar(day)["state"] == "OPEN"
    rows = copy_live_rows(tmp, day.isoformat(), orchestrator_db, ledger_db, tracker_db, gaps, trading)
    os.replace(tmp, out_dir / SNAPSHOT_FILE)
    sources = {"orchestrator_db": str(orchestrator_db), "ledger_db": str(ledger_db),
               "tracker_db": str(tracker_db) if tracker_db else None, "data_dir": str(data_dir) if data_dir else None}
    manifest = build_manifest(day, out_dir / SNAPSHOT_FILE, rows, data_dir, gaps, sources, now)
    tmp_manifest = out_dir / f".{MANIFEST_FILE}.tmp"
    tmp_manifest.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    os.replace(tmp_manifest, out_dir / MANIFEST_FILE)
    return manifest


def _env_path(name: str) -> Path | None:
    value = os.getenv(name, "").strip()
    return Path(value) if value else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--session", required=True, type=date.fromisoformat, help="IST session date YYYY-MM-DD")
    parser.add_argument("--orchestrator-db", type=Path, default=None, help="default: $ORCHESTRATOR_DB_PATH")
    parser.add_argument("--ledger-db", type=Path, default=None, help="default: the paper-ledger side file next to it")
    parser.add_argument("--tracker-db", type=Path, default=None, help="default: $MIA_TRACKER_DB_ARCHIVE")
    parser.add_argument("--data-dir", type=Path, default=None, help="default: $MIA_BACKTEST_DATA_DIR")
    parser.add_argument("--out", type=Path, default=None, help="default: <data-dir>/live_sessions/<session>")
    args = parser.parse_args(argv)
    orchestrator_db = args.orchestrator_db or _env_path("ORCHESTRATOR_DB_PATH")
    if orchestrator_db is None:
        parser.error("pass --orchestrator-db or set ORCHESTRATOR_DB_PATH")
    data_dir = args.data_dir or _env_path("MIA_BACKTEST_DATA_DIR")
    out = args.out or (data_dir / "live_sessions" / args.session.isoformat() if data_dir else None)
    if out is None:
        parser.error("pass --out or --data-dir (or set MIA_BACKTEST_DATA_DIR)")
    manifest = snapshot_day(args.session, out, orchestrator_db, args.ledger_db,
                            args.tracker_db or default_tracker_db(), data_dir)
    print(json.dumps({"session": manifest["session"], "status": manifest["status"], "out": str(out),
                      "tables": manifest["tables"], "gaps": [g["code"] for g in manifest["gaps"]]}, indent=1))
    # a missing decisions store is a failed step; data gaps are a recorded, honest result
    return 1 if any(g["code"] == "DECISIONS_STORE_UNAVAILABLE" for g in manifest["gaps"]) else 0


if __name__ == "__main__":
    sys.exit(main())
