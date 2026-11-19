"""The session scorecard of the options lane (owner 12 Nov 2026: "verify how many alerts were fired today, how many were
successful, how many lost and how many are still active"). SIMULATED / PAPER, decision support only.

For one session, from the lane log (the ideas store's ``option_lane_log``: every alert the lane fired, its contract,
entry, stop, T1, NIFTY's regime and the scenario that chose it), the paper ledger (what each alert's paper trade did:
T1 hit, stopped, time exit, still open) and the contracts' 1-minute bars (backtest.sandbox.ports.RecordedBars):

* alerts fired;
* per alert: T1 hit, stopped, time exit + / - (after costs), still open, or no paper row (``unknown``);
* the result after costs under the base and stress execution models (backtest.research.execution: ask in, bid out,
  measured spread, slippage, stop gaps, T1 only on a trade-through), each alert to the exit plan in force that day
  (what its lane log row recorded: hold to the F&O close since owner 12 Nov 2026, else the plan exit;
  lane_outcome.recorded_exit_variant), 1 lot each;
* the same split by scenario, regime and family.

T-3361: an alert whose My strategy holds overnight (its recorded time exit: audit.hold_exit) is judged over its WHOLE
hold on the recorded bars of every session to its last (lane_outcome.hold_span: the overnight gap, decay and IV as the
premium moved; a next-open hold ends at the next session's first bar's open), never on its entry day alone. Until
those bars exist it is HOLD_PENDING (in no rupee figure, counted as ``hold_pending``), and a later night's run judges it
again and rewrites that session's card (``rescore_pending``).

The paper outcome is the paper ledger's (or, before tonight's ledger run, the app's own read GET /api/ideas/paper-today,
``--paper-json``); the base and stress figures are re-simulated here, so the card shows what the paper said and what a
trader filling at the quote would have got, side by side, never blended.

    python -m backtest.research.scorecard --session 2026-11-11 [--db D] [--ledger L | --paper-json F] [--data-dir R]
        [--out DIR] [--register]

Then, in the same run, the paper priority list (backtest.research.priority) is rebuilt in the same folder.

Writes ``<out>/<session>.json`` (default ``$MIA_SCORECARD_DIR``, the jobs-owned volume's ``scorecards`` folder, which
Backtest > Paper reads through GET /api/ideas/paper-scorecard) and, with ``--register``, one experiment row in the
research registry (backtest.research.registry). Read-only on the stores; no Kite, no order, nothing approved.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from shared.contracts.event_kinds import STOP_HIT_KINDS

LABEL = ("SIMULATED / PAPER: the lane's alerts of one session; paper outcomes from the paper ledger; base and stress "
         "from the execution-aware replay (ask in, bid out, measured spread, slippage); 1 lot each, the lane's exit plan")
SCHEMA = "lane_scorecard/1"
T1, STOPPED, TIME_POS, TIME_NEG, OPEN, UNKNOWN = "t1", "stopped", "time_positive", "time_negative", "open", "unknown"
OUTCOMES = (T1, STOPPED, TIME_POS, TIME_NEG, OPEN, UNKNOWN)
SPLITS = ("scenario", "regime", "family", "kind")
INDEX_OPTIONS, STOCK_OPTIONS = "Index options", "Stock options"


def kind_of(symbol) -> str | None:
    """T-3746 (2): the kind of option an alert is on, from its underlying: an index (kite_names, the one name list) or a
    stock; None when the row names no underlying (then it counts under "unknown", never as a stock)."""
    from shared.contracts.kite_names import is_index
    name = str(symbol or "").strip()
    if not name:
        return None
    return INDEX_OPTIONS if is_index(name) else STOCK_OPTIONS
SCORECARD_ENV = "MIA_SCORECARD_DIR"
ROW_KEYS = ("result", "net", "r", "reason", "until", "held_until")   # each model's figures kept on a card row


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def lane_alerts(store, session: str) -> list[dict]:
    """The session's lane alerts (the first ALERTED row of each trigger), with contract, levels, regime and scenario.
    Read-only on ``store`` (an IdeaStore or anything with ``connect()`` and ``mode``)."""
    with store.connect() as conn:
        rows = conn.execute(
            "SELECT trigger_id, idea_id, symbol, side, family, source, tradingsymbol, bar_close_at, fired_at, quote_json,"
            " levels_json FROM option_lane_log WHERE mode=? AND session=? AND state='ALERTED' ORDER BY fired_at, id",
            (store.mode, session)).fetchall()
    out, seen = [], set()
    for r in rows:
        if r[0] in seen:
            continue
        seen.add(r[0])
        facts = json.loads(r[9] or "{}")
        levels = json.loads(r[10] or "{}")
        audit = facts.get("audit") or {}
        quali = facts.get("qualification") or {}
        targets = levels.get("targets") or []
        out.append({"trigger_id": r[0], "idea_id": r[1], "symbol": r[2], "side": r[3], "family": r[4], "source": r[5],
                    "contract": r[6], "bar_close_at": r[7], "fired_at": r[8], "entry": _num(levels.get("entry")),
                    "stop": _num(levels.get("stop")), "t1": _num(targets[0]) if targets else None,
                    "lot": _num(facts.get("lot_size")),
                    # the time exit the lane recorded with the alert: the exit plan in force that day (simulate)
                    "time_exit": levels.get("time_exit") or (audit.get("levels") or {}).get("time_exit"),
                    "regime": (audit.get("regime") or {}).get("state") or quali.get("regime") or "unknown",
                    "scenario": "My strategy" if r[5] == "my_strategy" else
                    ((audit.get("scenario") or {}).get("label") or (audit.get("scenario") or {}).get("id") or "baseline")})
    return out


def outcome_of_ledger(row: dict | None) -> str:
    """A paper ledger row -> one of OUTCOMES (T1 first: a trade that reached T1 and was later trailed out counts T1)."""
    if not row:
        return UNKNOWN
    if row.get("status") == "OPEN":
        return OPEN
    if row.get("outcome") == "T1_BEFORE_STOP" or str(row.get("exit_type") or "").startswith("TARGET"):
        return T1
    if row.get("outcome") == "STOP_FIRST" or row.get("exit_type") in STOP_HIT_KINDS:
        return STOPPED
    net = _num(row.get("net_rupees_1_lot"))
    if net is None:
        net = _num(row.get("gross_rupees_1_lot"))
    return TIME_POS if (net or 0) > 0 else TIME_NEG


def outcome_of_paper_today(row: dict | None) -> str:
    """A GET /api/ideas/paper-today row -> one of OUTCOMES (the same rule as the ledger's)."""
    if not row:
        return UNKNOWN
    if row.get("state") != "closed":
        return OPEN
    kind = str((row.get("exit") or {}).get("type") or "")
    if kind.startswith("TARGET") or int(row.get("targets_hit") or 0) > 0:
        return T1
    if kind in STOP_HIT_KINDS:
        return STOPPED
    res = row.get("result") or {}
    net = _num(res.get("net_rupees"))
    if net is None:
        net = _num(res.get("gross_rupees"))
    return TIME_POS if (net or 0) > 0 else TIME_NEG


def paper_from_ledger(ledger_path: Path, session: str) -> dict:
    """{idea_id: (outcome, net after costs)} of the session's LIVE rows in the paper ledger file (read-only; {} when the
    file or its table is not there yet)."""
    if not Path(ledger_path).is_file():
        return {}
    with ReadOnly(ledger_path).connect() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paper_ledger'").fetchone():
            return {}
        rows = [dict(r) for r in conn.execute("SELECT * FROM paper_ledger WHERE session=? AND provenance='LIVE'",
                                              (session,))]
    return {r["idea_id"]: (outcome_of_ledger(r), _num(r.get("net_rupees_1_lot"))) for r in rows}


class ReadOnly:
    """A store opened for SELECTs only, through the shared pool (WAL + busy_timeout: the SQLite rule); ``mode`` is the
    ideas store's LIVE mode the lane log rows carry."""
    mode = "LIVE"

    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def connect(self):
        from shared.observability.sqlite_pool import pooled_connection
        with pooled_connection(self.path, busy_ms=5000, foreign_keys=False) as conn:
            conn.execute("PRAGMA query_only = ON")
            try:
                yield conn
            finally:
                conn.execute("PRAGMA query_only = OFF")   # the pooled connection is reused by this thread


def paper_from_today(body: dict) -> dict:
    """{idea_id: (outcome, net after costs)} from a GET /api/ideas/paper-today body (the app's own read)."""
    out = {}
    for r in body.get("rows") or []:
        res = r.get("result") if r.get("state") == "closed" else r.get("open")
        out[r.get("idea_id")] = (outcome_of_paper_today(r), _num((res or {}).get("net_rupees")))
    return out


def tick_of(contract: str | None, symbol: str | None, catalogue_tick: float | None = None) -> tuple[float, str]:
    """The contract's tick and where it came from: the instrument master's when recorded, else NSE/FAOP/70382 (23 Sep
    2025, https://nsearchives.nseindia.com/content/circulars/FAOP70382.pdf, retrieved 2026-10-24: stock options on
    underlyings below Rs 250 tick 0.01 from 3 Nov 2025) read from the strike (the first out-of-the-money strike sits
    next to the underlying), labelled ESTIMATED; index options and everything else 0.05."""
    if catalogue_tick and catalogue_tick > 0:
        return float(catalogue_tick), "instrument master"
    from backtest.research.scenarios import INDEX_ROOTS
    import re
    sym = str(symbol or "").upper()
    if sym in INDEX_ROOTS or not contract:
        return 0.05, "index option / default"
    m = re.match(re.escape(sym) + r"\d{2}[A-Z0-9]{3}(\d+(?:\.\d+)?)(CE|PE)$", str(contract).upper())
    if m and float(m.group(1)) < 250:
        return 0.01, "ESTIMATED from the strike (NSE/FAOP/70382: underlying below Rs 250)"
    return 0.05, "stock option at or above Rs 250 (NSE/FAOP/70382)"


def simulate(alerts: list[dict], session: str, data_dir: Path, models=("base", "stress")) -> dict:
    """{trigger_id: {model: execution outcome}} on the contracts' recorded 1-minute bars, each alert held to the exit
    plan in force that day (lane_outcome.recorded_exit_variant: what its lane log row recorded, never today's config
    for a session before the change)."""
    from backtest.research import costs as research_costs
    from backtest.research import execution
    from backtest.sandbox import lane_outcome
    from backtest.sandbox.lane_outcome import recorded_exit_variant, session_bars, session_exits
    from backtest.sandbox.ports import RecordedBars, ReplayCatalogue
    from option_charges import friction_for
    day = date.fromisoformat(session)
    bars = RecordedBars(Path(data_dir), day)
    master = {r["tradingsymbol"]: r for r in ReplayCatalogue(Path(data_dir), day).nfo()}
    costs, _ = research_costs.dated(session)
    plan, close = session_exits(day)
    out = {}
    for a in alerts:
        if not a.get("contract") or a.get("entry") is None or a.get("stop") is None:
            out[a["trigger_id"]] = {m: {"result": execution.UNAVAILABLE, "reason": "no contract or levels"}
                                    for m in models}
            continue
        start = datetime.fromisoformat(a["fired_at"]).replace(second=0, microsecond=0) + timedelta(minutes=1)
        row = master.get(a["contract"]) or {}
        lot = a.get("lot") or _num(row.get("lot_size"))
        tick, _ = tick_of(a["contract"], a["symbol"], _num(row.get("tick_size")))
        cell = friction_for(a["contract"], float(a["entry"]), a["fired_at"])
        # T-3361: an overnight hold is judged over its whole hold (the next sessions' recorded bars: the overnight gap,
        # decay and IV as the premium moved), or stays HOLD_PENDING until those bars exist; never on its entry day alone
        hold = lane_outcome.hold_plan(a.get("time_exit"), a.get("family"), day)
        if hold is not None:
            span = lane_outcome.hold_span(Path(data_dir), a["contract"], day, hold,
                                          bars_of=lambda d, c=a["contract"]: session_bars(
                                              bars if d == day else RecordedBars(Path(data_dir), d), c, d))
            if "pending" in span:
                out[a["trigger_id"]] = {m: {"result": lane_outcome.HOLD_PENDING, "reason": span["pending"],
                                            "until": str(hold.get("until") or "")} for m in models}
                continue
            minute, exit_at = span["bars"], span["exit_at"]
        else:
            minute = session_bars(bars, a["contract"], day)
            exit_at = execution.exit_time(recorded_exit_variant(a.get("time_exit"), day), start, plan, close)
        out[a["trigger_id"]] = {m: {**execution.simulate(
            ask=float(a["entry"]), stop=float(a["stop"]), target=a.get("t1"), bars=minute, start=start,
            exit_at=exit_at, lot=lot, model=execution.MODELS[m], cell=cell, tick=tick, costs=costs,
            symbol=a["contract"]), **({"held_until": hold["until"].isoformat()} if hold else {})} for m in models}
    return out


def rescore_pending(out_dir: Path, data_dir: Path, today: str) -> list[str]:
    """T-3361: every earlier scorecard with a HOLD_PENDING alert whose hold has ended by ``today`` is judged again over
    its whole hold and rewritten (its totals with it). -> the sessions rewritten."""
    from backtest.sandbox.lane_outcome import HOLD_PENDING
    done = []
    for path in sorted(Path(out_dir).glob("????-??-??.json")):
        if path.stem >= today:
            continue
        card = json.loads(path.read_text(encoding="utf-8"))
        waiting = [r for r in card.get("rows") or [] if any((r.get(m) or {}).get("result") == HOLD_PENDING
                                                             and str((r.get(m) or {}).get("until") or "") <= today
                                                             for m in ("base", "stress"))]
        if not waiting:
            continue
        sims = simulate(waiting, card["session"], Path(data_dir))
        for r in waiting:
            r.update({m: {k: (sims[r["trigger_id"]].get(m) or {}).get(k) for k in ROW_KEYS}
                      for m in sims.get(r["trigger_id"]) or {}})
        write({**card, **summarise(card["rows"])}, Path(out_dir))
        done.append(card["session"])
    return done


def _block(rows: list[dict]) -> dict:
    counts = {k: sum(1 for r in rows if r["outcome"] == k) for k in OUTCOMES}
    out = {"alerts": len(rows), **counts}
    paper = [r["paper_net"] for r in rows if r.get("paper_net") is not None and r["outcome"] != OPEN]
    out["paper_net"] = round(sum(paper), 2) if paper else None
    for m in ("base", "stress"):
        nets = [r[m]["net"] for r in rows if (r.get(m) or {}).get("net") is not None]
        out[m] = {"net": round(sum(nets), 2) if nets else None, "judged": len(nets),
                  "win": round(sum(1 for n in nets if n > 0) / len(nets), 3) if nets else None,
                  "hold_pending": sum(1 for r in rows if (r.get(m) or {}).get("result") == "HOLD_PENDING")}
    return out


def build(alerts: list[dict], paper: dict, sims: dict, session: str) -> dict:
    """The scorecard body: totals and each split (rows: one per alert, with its paper outcome and model results)."""
    rows = []
    for a in alerts:
        outcome, net = paper.get(a.get("idea_id"), (UNKNOWN, None))
        sim = sims.get(a["trigger_id"]) or {}
        rows.append({**{k: a.get(k) for k in ("trigger_id", "idea_id", "symbol", "side", "family", "source", "contract",
                                             "fired_at", "entry", "stop", "t1", "regime", "scenario", "lot",
                                             "time_exit")}, "kind": kind_of(a.get("symbol")),
                     "outcome": outcome, "paper_net": net,
                     **{m: {k: (sim.get(m) or {}).get(k) for k in ROW_KEYS} for m in sim}})
    return {"schema": SCHEMA, "label": LABEL, "session": session, "decision_support": "MarketMind places no order.",
            **summarise(rows)}


def summarise(rows: list[dict]) -> dict:
    """{totals, splits, rows} of a card's rows (a pending hold has no net yet, so it is in no rupee figure)."""
    splits = {}
    for key in SPLITS:
        groups: dict[str, list] = defaultdict(list)
        for r in rows:
            # a card written before the kind split has no kind on its rows: it is read from the row's underlying
            group = (r.get("kind") or kind_of(r.get("symbol"))) if key == "kind" else r.get(key)
            groups[str(group or "unknown")].append(r)
        splits[key] = {g: _block(v) for g, v in sorted(groups.items(), key=lambda kv: -len(kv[1]))}
    return {"totals": _block(rows), "splits": splits, "rows": rows}


def write(card: dict, out_dir: Path) -> Path:
    """``<out_dir>/<session>.json``: one file per session, rewritten by a rerun of the same session (atomic replace)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{card['session']}.json"
    tmp = path.with_suffix(".json.part")
    tmp.write_text(json.dumps(card, indent=1, sort_keys=True, default=str), encoding="utf-8")
    os.replace(tmp, path)
    return path


def register(card: dict, path: Path, base: Path | None = None) -> Path:
    """The night's experiment-registry row (owner 12 Nov 2026: a nightly row per session)."""
    from backtest.research import registry
    t = card["totals"]
    return registry.register_experiment({
        "name": f"session-scorecard-{card['session']}", "hypothesis": "measure: the live lane's alerts of one session",
        "baseline": "the live config of that session", "candidate": "none (measurement)", "changes": [],
        "dataset": {"days": [card["session"]], "scorecard": str(path)},
        "assumptions": [LABEL], "results": {"totals": t, "splits": {k: {g: {"alerts": b["alerts"], "base": b["base"]["net"],
                                                                           "stress": b["stress"]["net"]}
                                                                       for g, b in v.items()}
                                                                   for k, v in card["splits"].items()}},
        "decision": "measure only", "reason": "nightly session scorecard (owner 12 Nov 2026)", "status": "OK",
        "tuned_on": [], "judged_on": [card["session"]]}, base)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="The options lane's session scorecard (SIMULATED / PAPER; no orders).")
    parser.add_argument("--session", required=True)
    parser.add_argument("--db", help="the ideas store (default ORCHESTRATOR_DB_PATH)")
    parser.add_argument("--ledger", help="the paper ledger (default MIA_PAPER_LEDGER_DB)")
    parser.add_argument("--paper-json", help="a GET /api/ideas/paper-today body instead of the ledger")
    parser.add_argument("--data-dir", help="the replay data root (default MIA_BACKTEST_DATA_DIR)")
    parser.add_argument("--out", help=f"the scorecard folder (default ${SCORECARD_ENV})")
    parser.add_argument("--register", action="store_true", help="add the night's row to the research registry")
    args = parser.parse_args(argv)
    # the stores' places from the service environment (compose: ORCHESTRATOR_DB_PATH, MIA_PAPER_LEDGER_DB), read-only
    db = Path(args.db or os.getenv("ORCHESTRATOR_DB_PATH", ""))
    if not db.is_file():
        print(f"CONFIG: idea database not found: {db}", file=sys.stderr)
        return 2
    ledger = args.ledger or os.getenv("MIA_PAPER_LEDGER_DB")
    if not args.paper_json and not ledger:
        print("CONFIG: --ledger / MIA_PAPER_LEDGER_DB (or --paper-json) is required", file=sys.stderr)
        return 2
    data_dir = args.data_dir or os.getenv("MIA_BACKTEST_DATA_DIR")
    out_dir = args.out or os.getenv(SCORECARD_ENV)
    if not data_dir or not out_dir:
        print("CONFIG: --data-dir / MIA_BACKTEST_DATA_DIR and --out / MIA_SCORECARD_DIR are required", file=sys.stderr)
        return 2
    alerts = lane_alerts(ReadOnly(db), args.session)
    if args.paper_json:
        paper = paper_from_today(json.loads(Path(args.paper_json).read_text(encoding="utf-8")))
    else:
        paper = paper_from_ledger(Path(ledger), args.session)
    card = build(alerts, paper, simulate(alerts, args.session, Path(data_dir)), args.session)
    path = write(card, Path(out_dir))
    for earlier in rescore_pending(Path(out_dir), Path(data_dir), args.session):   # T-3361: holds that ended by today
        print(f"{earlier}: overnight holds judged over their whole hold, card rewritten")
    t = card["totals"]
    print(f"{args.session} alerts {t['alerts']} | T1 {t[T1]} stopped {t[STOPPED]} time+ {t[TIME_POS]} time- "
          f"{t[TIME_NEG]} open {t[OPEN]} unknown {t[UNKNOWN]} | base {t['base']['net']} stress {t['stress']['net']} "
          f"| {path}")
    # owner 12 Nov 2026: the second step of the same job, the paper priority list (backtest.research.priority): every setup
    # re-scored on its whole paper record under stress, the list rewritten. Needs the ledger; a bad rule writes no list.
    if ledger and not args.paper_json:
        from backtest.research import priority
        try:
            body = priority.run(args.session, Path(ledger), Path(data_dir), Path(out_dir))
            print(f"priority list: {len(body['listed'])} listed of {len(body['setups'])} setups: "
                  + (", ".join(e["family"] for e in body["listed"]) or "none"))
        except ValueError as exc:
            print(f"CONFIG: priority list not written: {exc}", file=sys.stderr)
            return 2
    if args.register:
        # the registry is the host's folder (local-data/research/registry); a service without it (the jobs container
        # mounts no registry: tests/ops/architecture/test_store_mounts keeps that bind read-only) says so, never fails
        if os.getenv("MM_RESEARCH_REGISTRY"):
            print("registered", register(card, path))
        else:
            print("registry row not written: MM_RESEARCH_REGISTRY is not set on this machine (the scorecard file is the "
                  "night's record)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
