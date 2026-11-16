"""The daily PAPER record of the multi-leg Strategy ideas (owner 16 Nov 2026: the certification path). PAPER / SIMULATED,
decision support only: nothing here places, modifies or cancels an order, and no gate reads it.

Every Strategy idea the Desk showed (a ``STRATEGY_IDEA`` alert of the one alert service, ideas/ideas/strategy_ideas) is
followed from its real recorded quotes to its exit by the one multi-leg outcome engine (backtest.multileg_quotes: each
leg at its own ask or bid at the decision time with the recorded depth, the researched exits at each session close,
charges once per leg, the stress cost model), so a live out-of-sample record accumulates without any order.

One owner, no second ledger: the rows live in the paper ledger's file (ideas/paper_ledger.py), table ``paper_multileg``
(+ ``paper_multileg_runs``), written by the same after-close batch job (``paper_ledger``, jobs container, off-market)
right after the single-leg rows. A row is CLOSED or NOT_FORMED once and never rewritten (a NOT_FORMED row of an older
outcome engine, multileg_quotes.ENGINE, is walked again once); an OPEN row is walked again on every run until its exit.

Owner 16 Nov 2026 night: the set "replayed from recorded quotes" (backtest.multileg_retro: the live proposer code on past
sessions' quote tapes) lives in its own table ``paper_multileg_replayed`` (same columns, provenance REPLAYED), never in
``paper_multileg``; the certification rule counts it only up to its cap (multileg_certify.counted_replayed). The run then evaluates the certification rule of every family (backtest.multileg_certify) and
writes its report under the backtest data root, which the Desk's Strategy ideas read.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime
from pathlib import Path

from ideas import clock as clk

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

TABLE = """
CREATE TABLE IF NOT EXISTS paper_multileg (
  alert_id TEXT PRIMARY KEY, session TEXT NOT NULL, provenance TEXT NOT NULL, template TEXT, underlying TEXT,
  decided_at TEXT, state TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('OPEN','CLOSED','NOT_FORMED')),
  outcome TEXT, reason TEXT, entered_at TEXT, exit_day TEXT, sessions_held INTEGER, gross REAL, charges REAL, net REAL,
  stress_cost REAL, net_stress REAL, margin REAL, margin_basis TEXT, return_on_margin REAL, max_loss REAL,
  max_profit REAL, expiry TEXT, row_json TEXT NOT NULL, built_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS paper_multileg_cell ON paper_multileg(template, underlying, session);
CREATE TABLE IF NOT EXISTS paper_multileg_replayed (
  alert_id TEXT PRIMARY KEY, session TEXT NOT NULL, provenance TEXT NOT NULL, template TEXT, underlying TEXT,
  decided_at TEXT, state TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('OPEN','CLOSED','NOT_FORMED')),
  outcome TEXT, reason TEXT, entered_at TEXT, exit_day TEXT, sessions_held INTEGER, gross REAL, charges REAL, net REAL,
  stress_cost REAL, net_stress REAL, margin REAL, margin_basis TEXT, return_on_margin REAL, max_loss REAL,
  max_profit REAL, expiry TEXT, row_json TEXT NOT NULL, built_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS paper_multileg_runs (
  session TEXT PRIMARY KEY, built_at TEXT NOT NULL, rows INTEGER NOT NULL, closed INTEGER NOT NULL,
  open INTEGER NOT NULL, not_formed INTEGER NOT NULL, report TEXT);
"""
COLUMNS = ("alert_id", "session", "provenance", "template", "underlying", "decided_at", "state", "status", "outcome",
           "reason", "entered_at", "exit_day", "sessions_held", "gross", "charges", "net", "stress_cost", "net_stress",
           "margin", "margin_basis", "return_on_margin", "max_loss", "max_profit", "expiry", "row_json", "built_at")
REPLAYED_TABLE = "paper_multileg_replayed"
LIVE, REPLAYED = "LIVE", "REPLAYED"
REFRESH_SESSIONS = 40   # how far back OPEN rows are walked again (a 5-session time stop, a monthly expiry at most)


def strategy_alerts(conn, sessions: list[str]) -> list[dict]:
    """The Strategy idea alerts of ``sessions`` ({alert_id, session, first_fired_at, fired_at, detail}), read only."""
    from shared.contracts.alert_types import STRATEGY_IDEA
    if not sessions or conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alerts'").fetchone() is None:
        return []
    marks = ",".join("?" * len(sessions))
    out = []
    for r in conn.execute(f"SELECT alert_id, session, first_fired_at, fired_at, detail_json FROM alerts WHERE kind=? "
                          f"AND session IN ({marks}) ORDER BY first_fired_at, alert_id", (STRATEGY_IDEA, *sessions)):
        try:
            detail = json.loads(r[4] or "{}") or {}
        except ValueError:
            detail = {}
        out.append({"alert_id": r[0], "session": r[1], "first_fired_at": r[2], "fired_at": r[3], "detail": detail})
    return out


def status_of(row: dict) -> str:
    from backtest import multileg_quotes as mq
    if row.get("state") == mq.NOT_FORMED:
        return "NOT_FORMED"
    return "CLOSED" if row.get("outcome") in mq.CLOSED else "OPEN"


def record(row: dict, session: str, built_at: str, provenance: str = LIVE) -> dict:
    """One engine row as a table row (the whole engine row kept in row_json)."""
    out = {k: row.get(k) for k in COLUMNS}
    out.update({"alert_id": row["id"], "session": session, "provenance": provenance, "status": status_of(row),
                "max_loss": row.get("max_loss") if isinstance(row.get("max_loss"), (int, float)) else None,
                "max_profit": row.get("max_profit") if isinstance(row.get("max_profit"), (int, float)) else None,
                "row_json": json.dumps(row, sort_keys=True, default=str), "built_at": built_at})
    return out


def stored(conn) -> list[dict]:
    """Every stored engine row (row_json) with its ``provenance`` (LIVE: the forward paper record; REPLAYED: the set
    replayed from recorded quotes, its own table), oldest decision first."""
    out = []
    for table in ("paper_multileg", REPLAYED_TABLE):
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is None:
            continue
        out += [{**json.loads(raw), "provenance": prov}
                for raw, prov in conn.execute(f"SELECT row_json, provenance FROM {table}")]
    return sorted(out, key=lambda r: (str(r.get("decided_at") or ""), str(r.get("id") or "")))


def store_replayed(ledger, rows: list[dict], session_of: dict, built_at: str) -> int:
    """Write the replayed-from-recorded-quotes rows into their own table (never ``paper_multileg``); returns how many."""
    table = [record(r, session_of[r["id"]], built_at, REPLAYED) for r in rows]
    with ledger.connect() as conn:
        conn.executescript(TABLE)
        conn.executemany(f"INSERT OR REPLACE INTO {REPLAYED_TABLE} ({', '.join(COLUMNS)}) VALUES "
                         f"({', '.join('?' * len(COLUMNS))})", [tuple(t[k] for k in COLUMNS) for t in table])
    return len(table)


def cells() -> list[tuple[str, str]]:
    """Every family the Desk proposes (backtest.multileg_certify.proposer_cells: config/strategy_ideas.yaml)."""
    from backtest.multileg_certify import proposer_cells
    return proposer_cells()


def run(store, ledger, run_day: date, tape_roots=None, costs_cfg: dict | None = None, now: datetime | None = None,
        schedule=None) -> dict:
    """Walk ``run_day``'s Strategy ideas and every earlier OPEN one on the recorded quotes up to ``run_day``'s close,
    store them, then evaluate and write the certification report. Returns a summary for the job line."""
    import shared.session
    from backtest import multileg_quotes as mq
    from backtest.core import multileg
    from ideas.paper_ledger import store_day_close
    from quote_tape import tape_dir
    sched = schedule or shared.session.load()
    now = now or clk.now()
    built = now.isoformat()
    roots = [Path(r) for r in tape_roots] if tape_roots else [p for p in [tape_dir()] if p is not None]
    with ledger.connect() as conn:
        conn.executescript(TABLE)
        open_sessions = [r[0] for r in conn.execute(
            "SELECT DISTINCT session FROM paper_multileg WHERE (status='OPEN' OR (status='NOT_FORMED' AND "
            "COALESCE(json_extract(row_json, '$.engine'), '') != ?)) AND session<? ORDER BY session DESC LIMIT ?",
            (mq.ENGINE, run_day.isoformat(), REFRESH_SESSIONS))]
        done = {r[0] for r in conn.execute(
            "SELECT alert_id FROM paper_multileg WHERE status='CLOSED' OR (status='NOT_FORMED' AND "
            "json_extract(row_json, '$.engine') = ?)", (mq.ENGINE,))}
    sessions = sorted({*open_sessions, run_day.isoformat()})
    with store.connect() as conn:
        alerts = [a for a in strategy_alerts(conn, sessions) if a["alert_id"] not in done]
    cfg = mq.load_config()
    templates = dict(multileg.load_config().get("templates") or {})
    close = store_day_close(store)
    until = sched.at(run_day, sched.close_time(run_day, "FO", any_day=True)) or now
    if costs_cfg is None:
        from option_charges import load_costs
        costs_cfg = load_costs()
    books = mq.TapeBooks(roots)
    rows = mq.run_all(alerts, books=books, until=until, costs=costs_cfg, cfg=cfg, templates=templates, schedule=sched,
                      settle_close=lambda spot, day: close(spot.split(":", 1)[-1], day))
    session_of = {a["alert_id"]: a["session"] for a in alerts}
    table = [record(r, session_of[r["id"]], built) for r in rows]
    with ledger.connect() as conn:
        conn.executemany(f"INSERT OR REPLACE INTO paper_multileg ({', '.join(COLUMNS)}) VALUES "
                         f"({', '.join('?' * len(COLUMNS))})", [tuple(t[k] for k in COLUMNS) for t in table])
        everything = stored(conn)
    counts = {s: sum(1 for t in table if t["status"] == s) for s in ("CLOSED", "OPEN", "NOT_FORMED")}
    report_path, report_error = None, None
    try:
        report_path = certify(store, everything, cfg, templates, now, alerts)
    except Exception as exc:   # noqa: BLE001 - the paper rows above are stored; the report's absence is stated
        report_error = f"{type(exc).__name__}: {exc}"[:200]
        _log.warning("paper_multileg_certification_failed error=%s", type(exc).__name__, exc_info=True)
    with ledger.connect() as conn:
        conn.execute("INSERT OR REPLACE INTO paper_multileg_runs (session, built_at, rows, closed, open, not_formed, "
                     "report) VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (run_day.isoformat(), built, len(table), counts["CLOSED"], counts["OPEN"], counts["NOT_FORMED"],
                      str(report_path) if report_path else f"FAILED: {report_error}"))
    _log.info("paper_multileg_written session=%s rows=%d closed=%d open=%d not_formed=%d no_depth=%d",
              run_day.isoformat(), len(table), counts["CLOSED"], counts["OPEN"], counts["NOT_FORMED"],
              sum(books.no_depth.values()))
    return {"rows": len(table), **{k.lower(): v for k, v in counts.items()}, "report": str(report_path) if report_path
            else None, "report_error": report_error}


def certify(store, rows: list[dict], cfg: dict, templates: dict, now: datetime, alerts: list[dict]) -> Path | None:
    """The certification report of every family (backtest.multileg_certify.report) under the backtest data root;
    None when no data root is configured."""
    from backtest import multileg_certify as mc
    from ideas.ideas.backtest_gate import verdict_root
    from shared.contracts.kite_names import index_daily_key
    root = verdict_root()
    if root is None:
        return None
    gate, _root = mc.store_and_root()
    newest = {}
    for a in alerts:
        idea = (a.get("detail") or {}).get("idea") or {}
        if idea.get("template") and idea.get("underlying"):
            newest[mc.cell_key(idea["template"], idea["underlying"])] = idea
    families = cells()
    closes = {}
    for u in {u for _t, u in families}:
        key = index_daily_key(u)
        closes[u] = [b.close for b in store.daily_bars(key)][-120:] if key else []
    body = mc.report(rows, mc.load_config(), templates, store=gate, now=now, cells=families, ideas=newest,
                     closes=closes)
    return mc.write_report(root, body)
