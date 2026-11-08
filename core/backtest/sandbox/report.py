"""T-1391 (Test a day 6/8): the report of one simulated day (a run folder of backtest.sandbox.run_day).

    python -m backtest.sandbox.report --run /var/tmp/test-a-day/2026-10-22-a
    python -m backtest.sandbox.report --run <run dir> --live-db <decisions store or its after-close backup>
    python -m backtest.sandbox.report --run <run dir> --snapshot <day_snapshot folder>   (T-1386 live_day.sqlite3)

Writes ``REPORT.md`` and ``report.json`` into the run folder (and its work files under ``<run>/report_work/``);
nothing is written anywhere else (the CLI installs backtest.sandbox.guard on the run folder first). Every figure is
labelled with where it came from: SIMULATED (the sandbox run, paper) or LIVE RECORD (what live stored that day).

What it shows, all through the existing code (one engine per job, nothing re-implemented):

* per alert of the run: the facts on the card (levels, reasons, score), the backtest-gate verdict, whether the alert was
  shown or held and why (idea_notify_log), the written-rule check of each inbox row against the alert service
  (backtest.alert_check.check_rows: which rule R1-R10 applied, expected vs actual), the paper outcome (session
  outcomes read model + paper_ledger.paper_row: T1 / stop / other exit, rupees for 1 lot after costs where modelled,
  MFE / MAE) and the nightly review's flaw tags (ideas.alert_review.tag_session on the sandbox copy);
* trades, stops and targets: how many hit T1 first, the stop first, neither; per strategy family, per backtest-gate
  verdict and per alert filter (shown, or held by which rule): counts, net after costs, per trade, and
  paper_scores.score_cell (one day is INSUFFICIENT_SAMPLE: no rate is claimed), Holm across the families only where a
  cell has the sample; plus the COUNTERFACTUAL of the held alerts (what they would have made, descriptive);
* the diff against what live did that day: every idea of the session matched by its stable id (else by kind, symbol,
  side, family and contract), classed SAME / TIMING / LEVELS / OUTCOME / ALERT_DIFF / LIVE_DEFECT for ideas in both,
  SANDBOX_ONLY and LIVE_ONLY with a cause (DATA_GAP / CONFIG_DRIFT / UNEXPLAINED); live latency against the ideal
  (the sandbox sees a signal at bar close + settle, live saw it later) and the long quiet stretches of the live record
  (a restart or a quiet market: this database does not record restarts);
* the DATA_GAP list of the run summarised by kind, and a banner: SIMULATED, a replay, paper results.

Live side: read-only. ``--live-db`` is snapshotted with backtest.sandbox.day_snapshot (every source attached
``mode=ro``) into the run folder; ``--snapshot`` is copied in through SQLite's backup API from a read-only connection.
Default: the decisions store the run itself was copied from (manifest inputs). The live outcomes are recomputed with the
same outcome code on that copy, so both sides are measured alike (the live paper ledger is not read).
Decision support only: nothing here places, modifies or cancels an order, and no tag or figure changes a rule.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from backtest.sandbox.run_day import IST, SANDBOX_DB, copy_database, epoch

SCHEMA = "sandbox_report/1"
SIM = "SIMULATED"
LIVE = "LIVE RECORD"
SIM_BASIS = "SIMULATED (sandbox replay of a recorded day; paper results, 1 lot, no order)"
LIVE_BASIS = "LIVE RECORD (read-only copy of what live stored; outcomes recomputed on paper with the same code)"
WORK = "report_work"
REPORT_MD, REPORT_JSON = "REPORT.md", "report.json"
LEVEL_TOLERANCE_PCT = 0.5     # report tolerance for "same levels" (UNCALIBRATED, presentation only; not a market rule)
QUIET_MINUTES = 15            # a live silence this long while the sandbox recorded something is listed
ENTRY_TYPES = ("ACTIVATED", "NEW_IDEA")   # ideas.ideas.evidence.ENTRY_EVENT_TYPES
DIFF_CLASSES = ("SAME", "TIMING", "LEVELS", "OUTCOME", "ALERT_DIFF", "LIVE_DEFECT", "SANDBOX_ONLY", "LIVE_ONLY")
NOT_A_RESULT = ("HELD alerts were not shown; their figures are COUNTERFACTUAL (what the held card would have made on "
                "paper), descriptive only and never a result that happened")
LATENCY_NOTE = ("The sandbox sees each signal at its bar close + the live settle delay (a pass takes no simulated time): "
                "that is the IDEAL latency. Live passes took real seconds and live sometimes restarted, so live saw the "
                "same signal later; 'live later by' is live seen - sandbox seen for ideas entered on the same bar.")
RESTART_NOTE = ("The decisions database does not record service restarts. Listed below are stretches of {m}+ minutes "
                "with no live idea event or inbox row while the sandbox recorded some: a live restart, a stalled pass "
                "or simply a quiet market. Check the operations log before calling one a defect.")


def banner(session: str) -> str:
    return f"SIMULATED: replay of {session}, not live; figures are paper results"


# ----------------------------------------------------------------------------- inputs

def load_run(run_dir: Path) -> dict:
    """The run folder of backtest.sandbox.run_day: manifest + events (labels checked: a non-SIMULATED folder is
    refused, so a live record can never be reported as a simulation)."""
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    if not str(manifest.get("label", "")).startswith(SIM):
        raise SystemExit(f"{run_dir} is not a SIMULATED run folder (manifest label {manifest.get('label')!r})")
    lines = (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
    header = json.loads(lines[0]) if lines else {}
    if not str(header.get("label", "")).startswith(SIM):
        raise SystemExit(f"{run_dir}/events.jsonl is not labelled SIMULATED")
    events = [json.loads(line) for line in lines[1:] if line.strip()]
    if not (run_dir / SANDBOX_DB).is_file():
        raise SystemExit(f"{run_dir} has no {SANDBOX_DB}")
    return {"manifest": manifest, "events": events}


def _fresh(path: Path) -> Path:
    """A work file of this report (an earlier report's copy is replaced; nothing outside the run folder)."""
    for suffix in ("", "-wal", "-shm", "-journal"):
        extra = Path(str(path) + suffix)
        if extra.exists():
            extra.unlink()
    return path


def live_copy(work: Path, session: date, live_db: Path | None, snapshot: Path | None) -> tuple[Path | None, dict]:
    """(a work copy of the session's live record, its basis). The source is only ever read (mode=ro)."""
    from backtest.sandbox import day_snapshot
    if snapshot is not None:
        source = Path(snapshot) / day_snapshot.SNAPSHOT_FILE
        if not source.is_file():
            return None, {"status": "UNAVAILABLE", "reason": f"no {day_snapshot.SNAPSHOT_FILE} in {snapshot}"}
        manifest_file = Path(snapshot) / day_snapshot.MANIFEST_FILE
        snap = json.loads(manifest_file.read_text(encoding="utf-8")) if manifest_file.is_file() else {}
        basis = {"status": "OK", "source": "day_snapshot", "path": str(source), "gaps": snap.get("gaps") or []}
    elif live_db is not None and Path(live_db).is_file():
        folder = work / "live_snapshot"
        snap = day_snapshot.snapshot_day(session, folder, Path(live_db))
        source = folder / day_snapshot.SNAPSHOT_FILE
        basis = {"status": "OK", "source": "live decisions store (read-only)", "path": str(live_db),
                 "gaps": snap.get("gaps") or []}
    else:
        return None, {"status": "UNAVAILABLE", "reason": f"no live record: pass --live-db or --snapshot "
                                                         f"(decisions store {live_db} not found)"}
    dest = _fresh(work / "live_work.sqlite3")
    copy_database(source, dest)
    from ideas.ideas.store import IdeaStore
    IdeaStore(dest, "LIVE").initialize()   # the copy only: the read model needs the journal tables a snapshot omits
    return dest, basis


# ----------------------------------------------------------------------------- one side, measured by the live code

def _num(value) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _iso_ist(value) -> str | None:
    at = epoch(value)
    return datetime.fromtimestamp(at, IST).isoformat() if at is not None else None


def measure(db: Path, session: date, costs_cfg: dict | None, tape_roots: list[str], minute_dir: Path | None,
            cuts: dict | None, trades: list[dict] | None, trades_reason: str | None, basis: str) -> dict:
    """Every idea opened on ``session`` in ``db``: card facts, entry, shown / held, paper outcome and (``cuts`` given)
    flaw tags. The session outcomes read model + paper_ledger.paper_row + alert_review, unchanged."""
    from ideas import alert_review, paper_ledger, session_outcomes
    from ideas.ideas.level_check import levels_issue
    from ideas.ideas.store import IdeaStore
    iso = session.isoformat()
    store = IdeaStore(db, "LIVE")   # the store's own mode: a sandbox copy is the live store run on a copy
    built = session_outcomes.build(store, session, costs_cfg, limit=2000, tape_roots=tape_roots)
    items = built["items"]
    entered = [r for r in items if r.get("outcome") != "NOT_ENTERED"]
    tape, tape_basis = (session_outcomes.session_tape(session, tape_roots) if entered
                        else (None, {"status": "NOT_NEEDED", "reason": "no entered idea", "files": 0}))
    paper = {r["idea_id"]: paper_ledger.paper_row(r, iso, costs_cfg, tape) for r in entered}
    found = alert_review.read_session(store, iso, list(paper))
    with store.connect() as conn:
        held = {r[0]: r[1] for r in conn.execute("SELECT event_id, reason FROM idea_notify_log WHERE mode='LIVE'"
                                                 " AND session=? AND shown=0", (iso,))}
        payloads = {r[0]: json.loads(r[1] or "{}") for r in conn.execute(
            "SELECT idea_id, payload_json FROM ideas WHERE mode='LIVE' AND opened_session=?", (iso,))}
        quarantined = ({r[0] for r in conn.execute("SELECT idea_id FROM idea_quarantine")} if alert_review._table(
            conn, "idea_quarantine") else set())
    tags: dict[str, list[dict]] = {}
    tag_basis = None
    if cuts is not None:
        cache: dict = {}

        def bars_of(symbol):
            if symbol not in cache:
                minute = (alert_review.session_minute_bars(minute_dir, symbol, session)
                          if symbol and minute_dir else None)
                cache[symbol] = ((alert_review.five_minute_bars(minute), None) if minute else
                                 (None, f"the {iso} 1-minute bars of {symbol} are not in the recorded data"))
            return cache[symbol]
        rows = alert_review.tag_session(list(paper.values()), found, session, cuts, bars_of, trades, trades_reason,
                                        tape, tape_basis.get("reason"))
        for row in rows:
            tags.setdefault(row["idea_id"], []).append({k: row[k] for k in ("tag", "status", "reason")}
                                                       | {"value": json.loads(row["value_json"] or "null")})
        tag_basis = {"tag_version": alert_review.tag_version(cuts), "rows": len(rows),
                     "trades": None if trades is None else len(trades), "trades_reason": trades_reason}
    ideas = []
    for item in items:
        idea_id = item["idea_id"]
        events = found["events"].get(idea_id, [])
        entry = next((e for e in events if e["type"] in ENTRY_TYPES), None)
        shown = None if entry is None else bool(found["notify"].get(entry["event_id"]))
        payload = payloads.get(idea_id) or {}
        row = paper.get(idea_id) or {}
        targets = item.get("targets") or []
        backtest = (item.get("gates") or {}).get("backtest") or {}
        ideas.append({
            "basis": basis, "idea_id": idea_id, "family": item.get("family") or "UNKNOWN", "symbol": item.get("symbol"),
            "kind": item.get("kind"), "side": item.get("side"), "tradingsymbol": item.get("tradingsymbol"),
            "horizon": item.get("horizon"), "rule_version": item.get("rule_version"),
            "first_seen": _iso_ist((events[0].get("detected_at") or events[0]["at"]) if events else None),
            "entered": entry is not None,
            "entry_bar": _iso_ist((entry or {}).get("bar_time") or (entry or {}).get("at")),
            "entry_seen": _iso_ist((entry or {}).get("detected_at") or (entry or {}).get("at")),
            "facts": {"entry": item.get("entry"), "stop": item.get("stop"), "targets": targets,
                      "reasons": payload.get("reasons") or [], "score": payload.get("score"),
                      "regime": item.get("regime_label"), "levels_issue": item.get("levels_issue")},
            "backtest_gate": {"verdict": backtest.get("verdict") or "NONE", "code": backtest.get("code")},
            "shown": shown, "held_reason": held.get((entry or {}).get("event_id")) if shown is False else None,
            "outcome": item.get("outcome"), "exit_type": item.get("exit_type"), "exit_at": item.get("exit_at"),
            "exit_reason": item.get("exit_reason"), "r_multiple": item.get("r_multiple"),
            "mfe_r": item.get("mfe_r"), "mae_r": item.get("mae_r"),
            "paper": ({k: row.get(k) for k in ("status", "entry_fill", "entry_fill_basis", "exit_fill",
                                               "exit_fill_basis", "gross_rupees_1_lot", "costs_rupees_1_lot",
                                               "net_rupees_1_lot", "net_r", "cost_basis", "gate_verdict",
                                               "gate_code")} if row else None),
            "flaw_tags": tags.get(idea_id, []) if cuts is not None else None,
            "defect": ("QUARANTINED" if idea_id in quarantined else
                       levels_issue(item.get("side"), item.get("entry"), item.get("stop"), targets)
                       if entry is not None else None),
        })
    ideas.sort(key=lambda r: (r["entry_seen"] or r["first_seen"] or "", r["idea_id"]))
    return {"basis": basis, "ideas": ideas, "paper_rows": list(paper.values()), "tape": tape_basis,
            "flaw_tags": tag_basis, "costs": built.get("costs_basis")}


# ----------------------------------------------------------------------------- trades, stops, targets

def _outcome_class(outcome: str | None) -> str:
    return {"T1_BEFORE_STOP": "t1", "STOP_FIRST": "stop", "EXPIRED": "neither", "OPEN": "open"}.get(outcome or "", "")


def group(ideas: list[dict], rows_by_id: dict[str, dict], cfg: dict) -> dict:
    """Counts, net after costs and the honest score block of one group of entered ideas (paper)."""
    from ideas.paper_scores import score_cell
    entered = [i for i in ideas if i["entered"]]
    counts = Counter(_outcome_class(i["outcome"]) for i in entered)
    priced = [i["paper"]["net_rupees_1_lot"] for i in entered
              if i["paper"] and i["paper"]["status"] == "CLOSED" and _num(i["paper"]["net_rupees_1_lot"]) is not None]
    net = round(sum(priced), 2) if priced else None
    rows = [rows_by_id[i["idea_id"]] for i in entered if i["idea_id"] in rows_by_id]
    score = score_cell(rows, cfg)
    return {"entered": len(entered), "hit_t1": counts["t1"], "hit_stop": counts["stop"], "neither": counts["neither"],
            "open": counts["open"], "priced": len(priced), "net_rupees_1_lot": net,
            "net_per_trade": round(net / len(priced), 2) if priced else None,
            "paper_effect": ("NO_PRICED_TRADE" if net is None else "HELPED" if net > 0 else "HURT" if net < 0
                             else "FLAT"),
            "score": {k: score.get(k) for k in ("status", "n", "min_n", "hit_rate", "hit_rate_ci", "expectancy_r",
                                                "note")}}


def breakdown(side: dict, cfg: dict) -> dict:
    from ideas.paper_scores import INSUFFICIENT
    from backtest.baseline import expectancy_p_value, holm
    ideas = side["ideas"]
    rows_by_id = {r["idea_id"]: r for r in side["paper_rows"]}
    entered = [i for i in ideas if i["entered"]]

    def by(key) -> dict:
        out: dict[str, list] = {}
        for i in entered:
            out.setdefault(key(i), []).append(i)
        return {k: group(v, rows_by_id, cfg) for k, v in sorted(out.items())}

    families = by(lambda i: i["family"])
    # Holm across the families, only where a family has the sample (one day: none has; said, not faked)
    pvals = {}
    for name, cell in families.items():
        if cell["score"]["status"] != INSUFFICIENT:
            mine = [rows_by_id[i["idea_id"]] for i in entered if i["family"] == name and i["idea_id"] in rows_by_id
                    and rows_by_id[i["idea_id"]].get("net_r") is not None]
            pvals[name] = expectancy_p_value([r["net_r"] for r in mine], [r["session"] for r in mine],
                                             int(cfg["bootstrap_samples"]), int(cfg["bootstrap_seed"]))
    adjusted = holm(pvals) if pvals else {}
    for name, cell in families.items():
        p_adj, rejected = adjusted.get(name, (None, None))
        cell["holm"] = {"p_adjusted": p_adj, "rejected": rejected, "m": len(adjusted),
                        "note": None if name in adjusted else "not tested: INSUFFICIENT_SAMPLE"}
    held = [i for i in entered if i["shown"] is False]
    return {
        "basis": side["basis"],
        "totals": group(entered, rows_by_id, cfg) | {"ideas": len(ideas), "not_entered": len(ideas) - len(entered)},
        "exit_types": dict(sorted(Counter(i["exit_type"] or "OPEN" for i in entered).items())),
        "by_family": families,
        "by_backtest_gate": by(lambda i: i["backtest_gate"]["verdict"]),
        "by_alert_filter": by(lambda i: "SHOWN" if i["shown"] else f"HELD: {i['held_reason'] or 'unknown'}"),
        "held_counterfactual": {"label": NOT_A_RESULT, **group(held, rows_by_id, cfg)},
        "multiple_comparisons": "Holm step-down (alpha 0.05) across the families that have the sample "
                                "(backtest.baseline.holm); a family below validation.yaml reporting.min_n is not "
                                "tested and no rate is shown for it.",
    }


MY_BEST_NOTE = ("best = the highest paper net after costs of this one day among the strategies with a priced trade; one day "
                "is INSUFFICIENT_SAMPLE, so it says which worked best today, never that a strategy has an edge")


def my_strategies_section(events: list[dict], side: dict, cfg: dict) -> dict:
    """T-3243: every live My strategy of the run (config/my_strategies.yaml rows, family MY_<ID>): its signals (the
    run's my_strategy_signal events, with the route's answers) and the paper outcomes of the ideas they opened, through
    the same group() as the system families; plus the totals and the day's best by paper net. SIMULATED, paper."""
    from backtest.sandbox.run_day import MY_STREAM
    from ideas.ideas import my_strategies
    settings = my_strategies.load()
    rows_by_id = {r["idea_id"]: r for r in side["paper_rows"]}
    signals = [e for e in events if e.get("stream") == MY_STREAM]
    ideas = [i for i in side["ideas"] if my_strategies.is_mine(i["family"])]
    families = sorted({x.family for x in settings.live()} | {e["family"] for e in signals if e.get("family")}
                      | {i["family"] for i in ideas})
    rows = {}
    for family in families:
        held = settings.by_family(family)
        mine = [e for e in signals if e.get("family") == family]
        rows[family] = {"name": held.name if held else family, "signals": len(mine),
                        "answers": dict(sorted(Counter(str(e.get("status")) for e in mine).items())),
                        **group([i for i in ideas if i["family"] == family], rows_by_id, cfg)}
    totals = {"signals": len(signals), "answers": dict(sorted(Counter(str(e.get("status")) for e in signals).items())),
              **group(ideas, rows_by_id, cfg)}
    priced = [(r["net_rupees_1_lot"], f) for f, r in rows.items() if r["net_rupees_1_lot"] is not None]
    best = max(priced)[1] if priced else None
    return {"basis": SIM_BASIS, "label": "My strategies (SIMULATED)", "strategies": len(rows), "by_strategy": rows,
            "totals": totals, "best": None if best is None else {"family": best, "name": rows[best]["name"],
                                                                  "net_rupees_1_lot": rows[best]["net_rupees_1_lot"]},
            "best_note": MY_BEST_NOTE, "signals": signals}


def flaw_summary(ideas: list[dict]) -> dict:
    counts: dict[str, Counter] = {}
    for idea in ideas:
        for tag in idea.get("flaw_tags") or []:
            counts.setdefault(tag["tag"], Counter())[tag["status"]] += 1
    return {tag: dict(sorted(c.items())) for tag, c in sorted(counts.items())}


# ----------------------------------------------------------------------------- rule check

def rule_check(db: Path, work: Path, session: date, start: datetime) -> dict:
    """The run's inbox rows against the written rules and the production alert service (alert_check.check_rows)."""
    from backtest import alert_check
    rows = alert_check.inbox_rows(db, since=start)
    _fresh(work / "alerts_replay.sqlite3")
    result = alert_check.check_rows(rows, work, sessions=[session])
    by_idea: dict[str, list[dict]] = {}
    for r in result["rows"]:
        by_idea.setdefault(r["idea_id"] or "-", []).append(
            {"event_type": r["event_type"], "category": r["category"], "status": r["status"], "verdict": r["verdict"],
             "rule": r["expected"]["rule"], "why": r["expected"]["why"], "expected": r["expected"]["decision"],
             "service": r["actual"]["decision"], "differences": r["differences"], "event_time": r["event_time"]})
    return {"basis": SIM_BASIS, "rows": len(result["rows"]), "verdicts": dict(sorted(result["verdicts"].items())),
            "state_checks_failed": sum(not s["ok"] for s in result["state_checks"]), "by_idea": by_idea,
            "rules_source": "config/alerts.yaml, config/risk.yaml idea_gate.entry_events, config/ideas.yaml session "
                            "close (backtest.alert_check.expected_alerts R1-R10)"}


# ----------------------------------------------------------------------------- diff against live

def _key(i: dict) -> tuple:
    return (i["kind"], i["symbol"], i["side"], i["family"], i["tradingsymbol"])


def _close(a, b) -> bool:
    a, b = _num(a), _num(b)
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= max(abs(a), abs(b)) * LEVEL_TOLERANCE_PCT / 100


def _gap_for(idea: dict, gaps: list[dict]) -> list[str]:
    names = {str(n) for n in (idea.get("symbol"), idea.get("tradingsymbol")) if n}
    names |= {n.replace(" ", "_") for n in names}
    return [g["key"] for g in gaps if any(n and (n in g["key"] or n in str(g.get("detail") or "")) for n in names)]


def compare(sim: dict, live: dict, gaps: list[dict]) -> dict:
    """Pair every idea of the session (stable id first, else the same instrument key, nearest entry) and class it."""
    sim_ideas, live_ideas = list(sim["ideas"]), list(live["ideas"])
    live_by_id = {i["idea_id"]: i for i in live_ideas}
    pairs, used = [], set()
    rest = []
    for s in sim_ideas:
        if s["idea_id"] in live_by_id:
            pairs.append((s, live_by_id[s["idea_id"]]))
            used.add(s["idea_id"])
        else:
            rest.append(s)
    pool = [i for i in live_ideas if i["idea_id"] not in used]
    sim_only = []
    for s in rest:
        same = [i for i in pool if _key(i) == _key(s)]
        if same:
            at = epoch(s["entry_seen"] or s["first_seen"]) or 0
            best = min(same, key=lambda i: abs((epoch(i["entry_seen"] or i["first_seen"]) or 0) - at))
            pool.remove(best)
            pairs.append((s, best))
        else:
            sim_only.append(s)
    live_versions = {i["family"]: {x["rule_version"] for x in live_ideas if x["family"] == i["family"]}
                     for i in live_ideas}
    sim_versions = {i["family"]: {x["rule_version"] for x in sim_ideas if x["family"] == i["family"]}
                    for i in sim_ideas}
    rows = []
    for s, l in pairs:
        diffs, classes = [], []
        if l["defect"]:
            classes.append("LIVE_DEFECT")
            diffs.append(f"live record: {l['defect']}")
        if s["entered"] != l["entered"] or (s["entered"] and s["shown"] != l["shown"]):
            classes.append("ALERT_DIFF")
            diffs.append(f"entered/shown sim {s['entered']}/{s['shown']} vs live {l['entered']}/{l['shown']}"
                         + (f" (live held: {l['held_reason']})" if l["shown"] is False else "")
                         + (f" (sim held: {s['held_reason']})" if s["shown"] is False else ""))
        if s["entered"] and l["entered"] and s["outcome"] != l["outcome"]:
            classes.append("OUTCOME")
            diffs.append(f"outcome sim {s['outcome']} vs live {l['outcome']}")
        if s["entered"] and l["entered"]:
            levels = [(name, s["facts"][name], l["facts"][name]) for name in ("entry", "stop")]
            levels.append(("target_1", (s["facts"]["targets"] or [None])[0], (l["facts"]["targets"] or [None])[0]))
            moved = [f"{n} {a} vs {b}" for n, a, b in levels if not _close(a, b)]
            if moved:
                classes.append("LEVELS")
                diffs.append("levels " + ", ".join(moved))
            if s["entry_bar"] != l["entry_bar"]:
                classes.append("TIMING")
                diffs.append(f"entry bar sim {s['entry_bar']} vs live {l['entry_bar']}")
        delta = None
        if s["entry_seen"] and l["entry_seen"]:
            delta = round(epoch(l["entry_seen"]) - epoch(s["entry_seen"]), 1)
        rows.append({"class": classes[0] if classes else "SAME", "classes": classes or ["SAME"], "differences": diffs,
                     "sim_idea_id": s["idea_id"], "live_idea_id": l["idea_id"], "family": s["family"],
                     "symbol": s["symbol"], "tradingsymbol": s["tradingsymbol"], "side": s["side"],
                     "sim_seen": s["entry_seen"] or s["first_seen"], "live_seen": l["entry_seen"] or l["first_seen"],
                     "live_later_by_s": delta, "same_entry_bar": bool(s["entry_bar"] and s["entry_bar"] == l["entry_bar"]),
                     "sim_outcome": s["outcome"], "live_outcome": l["outcome"]})

    def only(idea: dict, where: str) -> dict:
        found = _gap_for(idea, gaps)
        mine, other = (sim_versions, live_versions) if where == "SANDBOX_ONLY" else (live_versions, sim_versions)
        if idea.get("defect") and where == "LIVE_ONLY":
            cause, why = "LIVE_DEFECT", f"live record: {idea['defect']}"
        elif found:
            cause, why = "DATA_GAP", "recorded data missing: " + ", ".join(found[:5])
        elif idea["family"] in other and other[idea["family"]] != mine.get(idea["family"]):
            cause, why = "CONFIG_DRIFT", (f"rule version of {idea['family']}: here {sorted(mine.get(idea['family']) or [])}"
                                          f", other side {sorted(other[idea['family']])}")
        else:
            cause, why = "UNEXPLAINED", "no data gap or rule-version change explains it"
        return {"class": where, "cause": cause, "differences": [why], "classes": [where, cause],
                "sim_idea_id": idea["idea_id"] if where == "SANDBOX_ONLY" else None,
                "live_idea_id": idea["idea_id"] if where == "LIVE_ONLY" else None, "family": idea["family"],
                "symbol": idea["symbol"], "tradingsymbol": idea["tradingsymbol"], "side": idea["side"],
                "sim_seen": (idea["entry_seen"] or idea["first_seen"]) if where == "SANDBOX_ONLY" else None,
                "live_seen": (idea["entry_seen"] or idea["first_seen"]) if where == "LIVE_ONLY" else None,
                "live_later_by_s": None, "same_entry_bar": False,
                "sim_outcome": idea["outcome"] if where == "SANDBOX_ONLY" else None,
                "live_outcome": idea["outcome"] if where == "LIVE_ONLY" else None}
    rows += [only(s, "SANDBOX_ONLY") for s in sim_only] + [only(l, "LIVE_ONLY") for l in pool]
    rows.sort(key=lambda r: (r["sim_seen"] or r["live_seen"] or "", r["sim_idea_id"] or r["live_idea_id"] or ""))
    lags = sorted(r["live_later_by_s"] for r in rows if r["same_entry_bar"] and r["live_later_by_s"] is not None)
    causes = Counter(f"{r['class']}:{r['cause']}" for r in rows if "cause" in r)
    return {"counts": {c: sum(r["class"] == c for r in rows) for c in DIFF_CLASSES},
            "only_causes": dict(sorted(causes.items())), "in_both": len(pairs), "rows": rows,
            "latency": {"note": LATENCY_NOTE, "pairs": len(lags),
                        "live_later_by_s_median": lags[len(lags) // 2] if lags else None,
                        "live_later_by_s_max": lags[-1] if lags else None,
                        "live_earlier": sum(1 for x in lags if x < 0)},
            "level_tolerance_pct": LEVEL_TOLERANCE_PCT,
            "level_tolerance_source": "report tolerance, UNCALIBRATED (presentation only, not a market rule)"}


def quiet_windows(live_db: Path, sim_events: list[dict], start: datetime, end: datetime) -> list[dict]:
    """Stretches of QUIET_MINUTES+ with no live idea event / inbox row while the sandbox recorded at least one."""
    import sqlite3
    from backtest.sandbox.run_day import ro_uri
    lo, hi = start.timestamp(), end.timestamp()
    conn = sqlite3.connect(ro_uri(live_db), uri=True)
    try:
        conn.create_function("ts_epoch", 1, epoch, deterministic=True)
        stamps = [r[0] for r in conn.execute(
            "SELECT ts_epoch(COALESCE(detected_at, at)) FROM idea_events WHERE mode='LIVE' UNION ALL "
            "SELECT ts_epoch(received_at) FROM notification_inbox WHERE COALESCE(test,0)=0") if r[0] is not None]
    finally:
        conn.close()
    stamps = sorted([lo] + [s for s in stamps if lo <= s <= hi] + [hi])
    sim = sorted(epoch(e["sim_at"]) for e in sim_events if epoch(e.get("sim_at")) is not None)
    out = []
    for a, b in zip(stamps, stamps[1:]):
        inside = sum(1 for s in sim if a < s < b)
        if b - a >= QUIET_MINUTES * 60 and inside:
            out.append({"from": datetime.fromtimestamp(a, IST).isoformat(), "to": datetime.fromtimestamp(b, IST).isoformat(),
                        "minutes": round((b - a) / 60, 1), "sandbox_events_inside": inside})
    return out


# ----------------------------------------------------------------------------- the report

# T-3182: a replay this far from what live alerted is not a plain "finished" (4 Nov: 5 alerts against 186). UNCALIBRATED: a
# line for "far", no trading value; below MIN_LIVE_ALERTS live alerted too little to judge by a share.
FAR_FROM_LIVE_SHARE = 0.5
MIN_LIVE_ALERTS = 10


def far_from_live(sim_alerts: int, live_alerts: int | None) -> str | None:
    """The plain warning when the replay's alerts are far from live's, in either direction, else None."""
    if live_alerts is None or max(sim_alerts, live_alerts) < MIN_LIVE_ALERTS:
        return None
    if min(sim_alerts, live_alerts) >= FAR_FROM_LIVE_SHARE * max(sim_alerts, live_alerts):
        return None
    return f"far from live: {sim_alerts} alerts in this replay against {live_alerts} live; do not read it as that day"


# T-3186: why the replay lacked something. Only REAL_LOSS is a hole in what was recorded; the others are what the replay asked of
# a record that was complete for what live did. An item with no cause (an older run) counts as real: never hidden.
REAL_LOSS, NEVER_STREAMED, ASKED_TOO_EARLY, TICK_SIZE_MISSING, NEVER_LEASED = (
    "REAL_LOSS", "NEVER_STREAMED", "ASKED_TOO_EARLY", "TICK_SIZE_MISSING", "NEVER_LEASED")
GAP_WORDS = {REAL_LOSS: "real data lost", NEVER_STREAMED: "stocks never on the stream", ASKED_TOO_EARLY: "asked before the first bar or quote",
             TICK_SIZE_MISSING: "tick sizes not in the instrument list", NEVER_LEASED: "strikes the replay chose that live never watched"}
OPTION_NAME = re.compile(r"\d(CE|PE)$")


def gap_cause(key: str, *, stored: set[str], fno: set[str], tape: set[str]) -> str:
    """One manifest gap's cause. ``stored``: names with recorded bars that session; ``fno``: F&O stocks (empty when unknown: a
    stock then counts as real); ``tape``: contracts on the quote tape."""
    if key == "catalogue:NFO:tick_size":
        return TICK_SIZE_MISSING
    if not key.startswith(("bars:", "quotes:")) or key == "quotes:tape":
        return REAL_LOSS
    name = key.rsplit(":", 1)[-1].replace(" ", "_")
    if OPTION_NAME.search(name):
        if key.startswith("quotes:"):
            return ASKED_TOO_EARLY if name in tape else NEVER_LEASED
        return ASKED_TOO_EARLY if name in stored else NEVER_LEASED
    if name in stored:
        return ASKED_TOO_EARLY
    if not fno or name in fno or name.startswith("NIFTY_"):
        return REAL_LOSS
    return NEVER_STREAMED


def classified(gaps: list[tuple[str, str]], **facts) -> list[dict]:
    """The manifest's gap items, each with its cause; ``state`` says DATA_GAP only for a real loss."""
    out = []
    for key, detail in gaps:
        cause = gap_cause(key, **facts)
        out.append({"key": key, "detail": detail, "cause": cause, "state": "DATA_GAP" if cause == REAL_LOSS else "NOTED"})
    return out


def gap_summary(gaps: list[dict]) -> dict:
    kinds = Counter(":".join(g["key"].split(":")[:2]) if g["key"].count(":") >= 2 else g["key"].split(":")[0]
                    for g in gaps)
    split = Counter(g.get("cause") or REAL_LOSS for g in gaps)
    words = ", ".join(f"{split[cause]} {GAP_WORDS[cause]}" for cause in GAP_WORDS if split[cause])
    plain = "" if not gaps else (words if split[REAL_LOSS] else f"no data lost; {words}")
    return {"total": len(gaps), "by_kind": dict(sorted(kinds.items())), "items": gaps, "split": dict(sorted(split.items())),
            "plain": plain, "state": "DATA_GAP" if split[REAL_LOSS] else "CLEAR"}


def build(run_dir: Path, live_db: Path | None = None, snapshot: Path | None = None,
          trades: list[dict] | None = None) -> dict:
    """Build report.json + REPORT.md in ``run_dir``; returns the report. Writes nothing outside ``run_dir``."""
    from ideas import alert_review
    from ideas.paper_scores import _settings
    from option_charges import load_costs
    run_dir = Path(run_dir).resolve()
    run = load_run(run_dir)
    manifest = run["manifest"]
    session = date.fromisoformat(manifest["session"])
    start = datetime.fromisoformat(manifest["window"]["start"])
    end = datetime.fromisoformat(manifest["window"]["end"])
    work = run_dir / WORK
    work.mkdir(exist_ok=True)
    data_dir = Path(manifest["inputs"]["data_dir"])
    tape_roots = [str(data_dir / "live_sessions")]
    minute_dir = data_dir / "minute_history"
    try:
        costs_cfg = load_costs()
    except Exception:   # noqa: BLE001 - a broken cost file never fakes a rupee figure (null, COSTS_UNAVAILABLE)
        costs_cfg = None
    cfg = _settings()
    cuts = alert_review.load_cuts()
    trades_reason = None if trades is not None else "the owner's trades were not given (--trades-file)"
    sandbox_db = run_dir / SANDBOX_DB

    sim = measure(sandbox_db, session, costs_cfg, tape_roots, minute_dir, cuts, trades, trades_reason, SIM_BASIS)
    checks = rule_check(sandbox_db, work, session, start)
    for idea in sim["ideas"]:
        idea["rule_check"] = checks["by_idea"].get(idea["idea_id"], [])
    for row in sim["paper_rows"]:
        row["provenance"] = SIM   # the sandbox runs the live store on a copy: its rows are SIMULATED, never LIVE

    if live_db is None and snapshot is None:
        live_db = Path(manifest["inputs"]["orchestrator_db"])
    live_path, live_basis = live_copy(work, session, live_db, snapshot)
    live = diff = quiet = None
    if live_path is not None:
        live = measure(live_path, session, costs_cfg, tape_roots, None, None, None, None, LIVE_BASIS)
        diff = compare(sim, live, manifest.get("data_gaps") or [])
        quiet = quiet_windows(live_path, run["events"], start, end)

    try:   # T-3266: the options alert lane's own block (a failure is said, never an empty block)
        lane = lane_section(run_dir, manifest)
    except Exception as exc:   # noqa: BLE001 - shown in the report with its reason
        lane = {"state": "ERROR", "pass": False, "note": f"the lane block could not be built: {type(exc).__name__}: {exc}"}
    sim_counts = Counter(e["stream"] for e in run["events"])
    far = far_from_live(sum(1 for i in sim["ideas"] if i["entered"]),
                        sum(1 for i in live["ideas"] if i["entered"]) if live_path is not None else None)
    report = {
        "schema": SCHEMA, "label": banner(session.isoformat()), "simulated": True, "basis": "PAPER",
        "orders": "none: decision support only, nothing here places, modifies or cancels an order",
        "session": session.isoformat(), "window": manifest["window"], "run_dir": str(run_dir),
        "run": {"status": manifest.get("status"), "aborted": manifest.get("aborted"),
                "fingerprint": manifest.get("fingerprint"), "events": len(run["events"]),
                "events_by_stream": dict(sorted(sim_counts.items())), "passes": manifest.get("passes"),
                "timing": manifest.get("timing"), "lanes_not_run": manifest.get("lanes_not_run"),
                "guard_violations": manifest.get("guard_violations"),
                "warnings": [*(manifest.get("warnings") or []), *([far] if far else [])]},
        "data_gaps": gap_summary(manifest.get("data_gaps") or []),
        "option_lane": lane,
        "sim": {"basis": SIM_BASIS, "alerts": [i for i in sim["ideas"] if i["entered"]],
                "watch_only": [i for i in sim["ideas"] if not i["entered"]],
                "rule_check": {k: v for k, v in checks.items() if k != "by_idea"},
                "trades": breakdown(sim, cfg), "my_strategies": my_strategies_section(run["events"], sim, cfg),
                "flaw_tags": {"basis": SIM_BASIS, **(sim["flaw_tags"] or {}),
                                                             "by_tag": flaw_summary(sim["ideas"])},
                "tape": sim["tape"], "costs": sim["costs"],
                "manifest_counts": {"basis": SIM_BASIS, **(manifest.get("sim") or {})}},
        "live": None if live is None else {
            "basis": LIVE_BASIS, "source": live_basis, "alerts": [i for i in live["ideas"] if i["entered"]],
            "trades": breakdown(live, cfg), "manifest_counts": {"basis": LIVE_BASIS, **(manifest.get("live") or {})}},
        "live_unavailable": None if live is not None else live_basis,
        "diff": None if diff is None else {**diff, "quiet_live_windows": quiet,
                                           "restart_note": RESTART_NOTE.format(m=QUIET_MINUTES)},
    }
    (run_dir / REPORT_JSON).write_text(json.dumps(report, indent=1, sort_keys=True, default=str), encoding="utf-8")
    (run_dir / REPORT_MD).write_text(markdown(report), encoding="utf-8")
    return report


# ----------------------------------------------------------------------------- REPORT.md

def _hm(value) -> str:
    return datetime.fromisoformat(value).astimezone(IST).strftime("%H:%M:%S") if value else "-"


def _rs(value) -> str:
    return "-" if value is None else f"{value:+,.2f}"


def _cell(text) -> str:
    return str(text if text not in (None, "") else "-").replace("|", "/").replace("\n", " ")


def _group_lines(title: str, groups: dict) -> list[str]:
    out = [f"| {title} | entered | hit T1 | hit stop | neither | open | net Rs (1 lot, after costs) | per trade | "
           f"paper effect | sample |", "|---|---|---|---|---|---|---|---|---|---|"]
    for name, g in groups.items():
        out.append(f"| {_cell(name)} | {g['entered']} | {g['hit_t1']} | {g['hit_stop']} | {g['neither']} | {g['open']} | "
                   f"{_rs(g['net_rupees_1_lot'])} | {_rs(g['net_per_trade'])} | {g['paper_effect']} | "
                   f"{g['score']['status']} (n={g['score']['n']}, min {g['score']['min_n']}) |")
    return out


def _my_lines(my: dict) -> list[str]:
    """T-3243: the My strategies (SIMULATED) table: one row per strategy, then the totals."""
    out = [f"## My strategies (SIMULATED, paper) - {my['strategies']} strategies, {my['totals']['signals']} signals", "",
           "| strategy | signals | route answers | entered | hit T1 first | hit stop first | neither | open | "
           "net Rs (1 lot, after costs) | per trade | sample |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for g in [*my["by_strategy"].values(), {**my["totals"], "name": "Total"}]:
        answers = ", ".join(f"{k} {v}" for k, v in g["answers"].items()) or "-"
        out.append(f"| {_cell(g['name'])} | {g['signals']} | {_cell(answers)} | {g['entered']} | {g['hit_t1']} | "
                   f"{g['hit_stop']} | {g['neither']} | {g['open']} | {_rs(g['net_rupees_1_lot'])} | "
                   f"{_rs(g['net_per_trade'])} | {g['score']['status']} (n={g['score']['n']}, min {g['score']['min_n']}) |")
    best = my["best"]
    out += ["", (f"Worked best today: **{_cell(best['name'])}** ({_rs(best['net_rupees_1_lot'])} Rs). " if best else
                 "Worked best today: none (no priced My strategy trade). ") + my["best_note"] + "."]
    return out


def markdown(report: dict) -> str:
    s, sim, live, diff, gaps = report["session"], report["sim"], report["live"], report["diff"], report["data_gaps"]
    t = sim["trades"]["totals"]
    out = [f"# {report['label']}", "",
           f"> **{report['label'].upper()}.** Every figure below marked SIMULATED comes from the sandbox run of the "
           f"recorded {s} session (paper, 1 lot, no order). Figures marked LIVE RECORD are what live stored that day. "
           f"Decision support only.", "",
           f"Run: status **{report['run']['status']}**, {report['run']['events']} events, passes "
           f"{(report['run']['passes'] or {}).get('total')}, window {_hm(report['window']['start'])}-"
           f"{_hm(report['window']['end'])} IST, fingerprint `{str(report['run']['fingerprint'])[:16]}`.", "",
           *[f"**Warning: {w}.**\n" for w in report["run"].get("warnings") or []],
           f"## Data gaps ({gaps['state']}: {gaps['total']}{'; ' + gaps['plain'] if gaps.get('plain') else ''})", ""]
    out += [f"- {k}: {v}" for k, v in gaps["by_kind"].items()] or ["- none"]
    out += _lane_lines(report.get("option_lane"))
    out += ["", f"## Trades, stops and targets (SIMULATED, paper)", "",
            f"{t['ideas']} ideas, {t['entered']} entered: **{t['hit_t1']} hit T1 first, {t['hit_stop']} hit the stop "
            f"first, {t['neither']} neither** (other exit), {t['open']} still open. Net after costs "
            f"{_rs(t['net_rupees_1_lot'])} Rs over {t['priced']} priced trades ({_rs(t['net_per_trade'])} per trade). "
            f"Exits: " + (", ".join(f"{k} {v}" for k, v in sim["trades"]["exit_types"].items()) or "none") + ".", ""]
    out += _group_lines("strategy family", sim["trades"]["by_family"]) + [""]
    out += _group_lines("backtest gate", sim["trades"]["by_backtest_gate"]) + [""]
    out += _group_lines("alert filter", sim["trades"]["by_alert_filter"]) + [""]
    out += _my_lines(sim["my_strategies"]) + [""]
    held = sim["trades"]["held_counterfactual"]
    out += [f"Held alerts, COUNTERFACTUAL: {held['entered']} held, {held['hit_t1']} would have hit T1, "
            f"{held['hit_stop']} the stop; net {_rs(held['net_rupees_1_lot'])} Rs. {held['label']}.", "",
            "One day is far below the sample any rate needs: every cell is INSUFFICIENT_SAMPLE unless it says otherwise; "
            "HELPED / HURT is the paper net of this day only.", "",
            f"## Alerts (SIMULATED) - {len(sim['alerts'])}", "",
            "| seen | idea | family | instrument | entry / stop / T1 | gate | shown | rule check | outcome | net Rs | "
            "flaw tags |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for a in sim["alerts"]:
        f = a["facts"]
        checks = "; ".join(f"{c['event_type']} {c['rule']} {c['verdict']}" for c in a.get("rule_check") or []) or "-"
        tagged = ", ".join(x["tag"] for x in a["flaw_tags"] or [] if x["status"] == "TAGGED") or "none"
        out.append(f"| {_hm(a['entry_seen'])} | {a['idea_id'][:10]} | {_cell(a['family'])} | "
                   f"{_cell(a['tradingsymbol'] or a['symbol'])} {a['side']} | {f['entry']} / {f['stop']} / "
                   f"{(f['targets'] or ['-'])[0]} | {a['backtest_gate']['verdict']} {_cell(a['backtest_gate']['code'])} | "
                   f"{'yes' if a['shown'] else 'HELD ' + _cell(a['held_reason'])} | {_cell(checks)} | "
                   f"{_cell(a['outcome'])} ({_cell(a['exit_type'])}) | "
                   f"{_rs((a['paper'] or {}).get('net_rupees_1_lot'))} | {_cell(tagged)} |")
    rc = sim["rule_check"]
    out += ["", f"Rule check: {rc['rows']} inbox rows against the written rules and the alert service: "
            + (", ".join(f"{k} {v}" for k, v in rc["verdicts"].items()) or "none")
            + f"; {rc['state_checks_failed']} session-close state checks failed.", "",
            "## Flaw tags (SIMULATED, nightly review rules)", ""]
    out += [f"- {tag}: " + ", ".join(f"{k} {v}" for k, v in c.items()) for tag, c in sim["flaw_tags"]["by_tag"].items()] \
        or ["- no entered idea to tag"]
    out += ["", "## Against live", ""]
    if diff is None:
        out += [f"Not compared: {report['live_unavailable']['reason']}."]
    else:
        lt = live["trades"]["totals"]
        out += [f"LIVE RECORD: {lt['ideas']} ideas, {lt['entered']} entered, {lt['hit_t1']} hit T1, {lt['hit_stop']} "
                f"hit the stop, net {_rs(lt['net_rupees_1_lot'])} Rs (paper, recomputed). SIMULATED: {t['ideas']} "
                f"ideas, {t['entered']} entered.", "",
                "Classes: " + ", ".join(f"{k} {v}" for k, v in diff["counts"].items() if v) + ".", ""]
        if diff["only_causes"]:
            out += ["Causes of one-sided ideas: " + ", ".join(f"{k} {v}" for k, v in diff["only_causes"].items()) + ".",
                    ""]
        lat = diff["latency"]
        out += [f"Latency: {lat['note']} Same-bar pairs {lat['pairs']}: live later by median "
                f"{lat['live_later_by_s_median']} s, max {lat['live_later_by_s_max']} s.", "",
                diff["restart_note"]]
        out += [f"- {_hm(w['from'])}-{_hm(w['to'])} ({w['minutes']} min, {w['sandbox_events_inside']} sandbox events)"
                for w in diff["quiet_live_windows"]] or ["- none"]
        out += ["", "| class | family | instrument | sim seen | live seen | live later by s | sim outcome | "
                    "live outcome | why |", "|---|---|---|---|---|---|---|---|---|"]
        for r in diff["rows"]:
            out.append(f"| {r['class']}{(' / ' + r['cause']) if r.get('cause') else ''} | {_cell(r['family'])} | "
                       f"{_cell(r['tradingsymbol'] or r['symbol'])} {r['side']} | {_hm(r['sim_seen'])} | "
                       f"{_hm(r['live_seen'])} | {_cell(r['live_later_by_s'])} | {_cell(r['sim_outcome'])} | "
                       f"{_cell(r['live_outcome'])} | {_cell('; '.join(r['differences']))} |")
    out += ["", "Decision support only: nothing here places, modifies or cancels an order, and no figure or tag "
                "changes a rule.", ""]
    return "\n".join(out)


# ----------------------------------------------------------------------------- the options alert lane (T-3266)
LANE_PASS_P95_S, LANE_PASS_MAX_S = 10.0, 20.0   # the owner's delay bar (8 Nov 2026), = option_lane target / hard delay
LANE_NOTE = ("EXPECTED is worked out here from the recorded minute tape (the index spots' and the list's 1-minute bars, "
             "the previous session's high and low from the recorded day bars; My strategies by their research evaluator "
             "on the same tape), independently of the lane's own bar reads. REACHED is a Desk alert row of the run. "
             "delay_s is the simulated delay (candle close -> written: the settle wait, plus a retried price read's "
             "minutes); live_delay_s adds the lane's measured work seconds, the delay a live close would add on top, "
             "and is counted to the first decision when the earlier attempts failed only because the tape held no "
             "quote yet (live would have read it then). A "
             "quote the day's tape does not hold is NO_TAPE (the replay cannot price it), never a pass of the check.")


def _p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))], 1)


def _lane_candles(minute: list, opened: datetime, minutes: int) -> list:
    """Every closed ``minutes`` candle of the session's recorded 1-minute candles (the recorded day is final)."""
    from shared.contracts import engine_bars
    rows = sorted((c for c in minute if c.open_time >= opened), key=lambda c: c.open_time)
    return engine_bars.resample(rows, minutes, opened, open_of=lambda c: c.open_time)


def _prev_high_low(recorded, name: str, session: date) -> tuple[float, float] | None:
    """The previous session's high and low from its recorded 1-minute bars (else its recorded day bar)."""
    from ideas.candles import parse_zerodha_candles
    import shared.session
    prev = shared.session.previous_session(session)
    minute = [c for c in recorded.minute(name) if c.open_time.astimezone(IST).date() == prev]
    if minute:
        return max(float(c.high) for c in minute), min(float(c.low) for c in minute)
    far = datetime.max.replace(tzinfo=IST)
    for c in parse_zerodha_candles(recorded.day(name), "day", 1440, now=far):
        if c.open_time.astimezone(IST).date() == prev:
            return float(c.high), float(c.low)
    return None


def lane_expected_levels(data_dir: Path, session: date, rows: list[dict], win, minutes: int) -> list[dict]:
    """The first ``minutes`` candle close beyond each row's level inside the window, from the recorded tape."""
    from backtest.sandbox.ports import RecordedBars
    from datetime import timedelta as _td
    recorded = RecordedBars(data_dir, session)
    out = []
    for row in rows:
        minute = [c for c in recorded.minute(row["name"]) if c.open_time.astimezone(IST).date() == session]
        if not minute:
            out.append({**row, "bar_close_at": None, "status": "NO_BARS"})
            continue
        sign = 1 if row["side"] == "CE" else -1
        for candle in _lane_candles(minute, win.opened, minutes):
            if sign * (candle.close - row["level"]) > 0:
                close_at = candle.at + _td(minutes=minutes)
                if win.start <= close_at <= win.end:
                    out.append({**row, "bar_close_at": close_at.isoformat(), "spot": candle.close})
                break
    return out


def lane_expected_mine(data_dir: Path, session: date, win) -> tuple[list[dict], str | None]:
    """My strategies' signals on the recorded tape: my_strategies.scan (the research evaluator) at every minute close,
    each kept when its candle closed inside its own entry window."""
    from datetime import timedelta as _td
    from backtest.sandbox.ports import RecordedBars
    from ideas.ideas import my_strategies
    from ideas.ideas.index_targets import index_targets
    from ideas.ideas.params import load_params
    from ideas.ideas.series import Bar
    from shared.contracts import engine_bars
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    settings = my_strategies.load()
    live = settings.live()
    if not live:
        return [], "no live My strategy"
    recorded = RecordedBars(data_dir, session)
    params = load_params()
    roots = {t.root: t.root for t in index_targets({"index_targets": list(settings.index_roots)})[0]}
    symbols = [(root, INDEX_SPOT_NAMES.get(root, root), True) for root in roots]
    if any(s.universe not in ("index", "other_index", "NIFTY", "BANKNIFTY") for s in live):
        if any(s.watchlist is None for s in live):   # a setup without a watchlist reads every F&O underlying
            from backtest.sandbox.ports import ReplayCatalogue
            listed = sorted({str(r.get("name") or r.get("underlying") or "").upper()
                             for r in ReplayCatalogue(data_dir, session).nfo()} - {""})
        else:
            listed = sorted(frozenset().union(*(s.watchlist for s in live)))
        symbols += [(s, s, False) for s in listed if s not in roots]
    series = {}
    for root, name, is_index in symbols:
        one = [Bar(c.open_time, c.open, c.high, c.low, c.close, c.volume) for c in recorded.minute(name)]
        if not one:
            continue
        earlier = [b for b in one if b.session < session]
        closed15 = [Bar(b.at, b.open, b.high, b.low, b.close, b.volume)
                    for b in engine_bars.resample(earlier, 15, engine_bars.FETCH_START, open_of=lambda b: b.ts)]
        series[root] = (is_index, closed15, [b for b in one if b.session == session])
    windows = {s.family: my_strategies.entry_window(settings, params, session, s) for s in live}
    seen: dict = {}
    out = []
    at = win.opened + _td(minutes=1, seconds=2)
    while at <= win.close:
        if my_strategies.due(settings, at):
            rows = [my_strategies.Row(root, is_index, my_strategies.series_of(c15, [b for b in today if b.ts + _td(minutes=1) <= at],
                                                                               session), None)
                    for root, (is_index, c15, today) in series.items()]
            nifty = [b for b in (series.get("NIFTY") or (None, [], []))[2] if b.ts + _td(minutes=1) <= at] or None
            signals, _stats = my_strategies.scan(settings, rows, nifty, at, seen)
            for s in signals:
                bar = s["trigger_bar"]
                close_at = datetime.fromisoformat(bar["ts_open"]) + _td(minutes=int(str(bar["tf"]).rstrip("m")))
                span = windows.get(s["family"])
                if span is not None and span[0] < close_at <= span[1]:
                    out.append({"source": "my_strategy", "family": s["family"], "root": s["symbol"], "side": s["side"],
                                "level": None, "bar_close_at": close_at.isoformat(), "spot": s["trigger_close"]})
        at += _td(minutes=1)
    return out, None


def lane_section(run_dir: Path, manifest: dict) -> dict:
    """The option_lane block: EXPECTED (the tape) against REACHED (the run's Desk alert rows), each miss with its reason."""
    import sqlite3
    from ideas.ideas.option_lane import check, fire
    from ideas.ideas.params import load_params
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    import shared.session
    session = date.fromisoformat(manifest["session"])
    data_dir = Path(manifest["inputs"]["data_dir"])
    cfg = check.settings(load_params())
    win = fire.window(session, cfg)
    if win is None:
        return {"state": "NO_SESSION", "pass": None, "note": f"{session} is not a verified session"}
    db = run_dir / SANDBOX_DB
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        log = [dict(r) for r in conn.execute("SELECT * FROM option_lane_log WHERE session=? ORDER BY id",
                                             (session.isoformat(),))]
        inbox = {r["event_id"]: dict(r) for r in conn.execute(
            "SELECT event_id, status, title, payload_json, event_at FROM notification_inbox WHERE category='OPTION_IDEA'")}
        alerts = {r["producer_ref"] for r in conn.execute("SELECT producer_ref FROM alerts") if r["producer_ref"]}
    except sqlite3.OperationalError as exc:
        return {"state": "NO_LANE_LOG", "pass": False, "note": f"the run holds no lane log ({exc})"}
    finally:
        conn.close()
    prev = {}
    from backtest.sandbox.ports import RecordedBars
    recorded = RecordedBars(data_dir, session)
    level_rows, notes = [], []
    for root in cfg["index_roots"]:
        name = INDEX_SPOT_NAMES.get(root, root)
        hl = _prev_high_low(recorded, name, session)
        if hl is None:
            notes.append(f"{root}: no recorded day bar of the previous session")
            continue
        prev[root] = hl
        for side, level in (("CE", hl[0]), ("PE", hl[1])):
            level_rows.append({"source": "index", "root": root, "name": name, "side": side, "level": level})
    ledger = run_dir / "sandbox" / "orchestrator-paper-ledger.sqlite3"
    watchlist_state = "NOT_IN_INPUTS"
    if ledger.is_file():
        from ideas import tomorrow_watchlist_read as twr
        from ideas.paper_ledger import PaperLedger
        from ideas.ideas.option_lane import watch
        row = twr.read(PaperLedger(ledger), session.isoformat())
        if row:
            watchlist_state = "READ"
            picks = watch.pick_rows(row["body"], session.isoformat(), _AnyToken(), _AnyToken(set(INDEX_SPOT_NAMES)))
            have = {(r.root, r.side) for r in picks}
            level_rows = [r for r in level_rows if (r["root"], r["side"]) not in have]
            level_rows += [{"source": "watchlist", "root": p.root, "name": INDEX_SPOT_NAMES.get(p.root, p.root),
                            "side": p.side, "level": p.level} for p in picks]
        else:
            watchlist_state = "NO_LIST_FOR_SESSION"
    expected = lane_expected_levels(data_dir, session, level_rows, win, int(cfg["pick_candle_minutes"]))
    mine, mine_note = lane_expected_mine(data_dir, session, win)
    if mine_note:
        notes.append(mine_note)
    expected += mine
    run_end = datetime.fromisoformat(manifest["window"]["end"])   # a partial run judges only what it ran
    expected = [e for e in expected if e.get("bar_close_at") is None
                or datetime.fromisoformat(e["bar_close_at"]) <= run_end]
    by_trigger: dict[str, list[dict]] = {}
    for r in log:
        by_trigger.setdefault(r["trigger_id"], []).append(r)

    def instant(text: str) -> str:
        return datetime.fromisoformat(text).astimezone(IST).isoformat()

    def lane_key(r: dict) -> tuple:
        return (r["source"] == "my_strategy", r["family"] if r["source"] == "my_strategy" else None, r["symbol"],
                r["side"], instant(r["bar_close_at"]))
    lane_by_key = {lane_key(rows[-1]): rows for rows in by_trigger.values()}
    table, matched = [], set()
    for e in expected:
        if e.get("bar_close_at") is None:
            table.append({**e, "status": "NO_BARS", "why": f"no recorded 1-minute bars of {e.get('name')}"})
            continue
        key = (e["source"] == "my_strategy", e.get("family") if e["source"] == "my_strategy" else None, e["root"],
               e["side"], instant(e["bar_close_at"]))
        rows = lane_by_key.get(key)
        if rows is None:   # the same root and side decided on another candle
            other = [k for k in lane_by_key if k[0] == key[0] and k[2:4] == key[2:4] and k[1] == key[1]]
            table.append({**e, "status": "MISSED", "why": ("the lane fired on another candle: " + ", ".join(
                _hm(k[4]) for k in other)) if other else "the lane never decided this trigger"})
            continue
        matched.add(key)
        last = rows[-1]
        quote = json.loads(last.get("quote_json") or "{}")
        tape_gap = any("DATA_GAP" in (r.get("words") or "") for r in rows)
        # the lane's own delay: from the candle close to its first decision when every earlier attempt was a price read
        # because the tape held no fresh quote yet (a live read asks the quote itself), else to the last one
        waited_on_tape = len(rows) > 1 and all(r["state"] == "RETRY" for r in rows[:-1])
        timed = rows[0] if waited_on_tape else last
        live_delay = round(float(timed["delay_s"]) + float(timed.get("work_s") or 0), 1)
        status = {"ALERTED": "REACHED", "REFUSED": f"REFUSED_{str(last.get('failed_check') or '').upper()}",
                  "RETRY": "PENDING_PRICE", "NO_CONTRACT": "NO_CONTRACT", "NO_LEVELS": "NO_LEVELS"}[last["state"]]
        if tape_gap and last["state"] in ("RETRY", "REFUSED") and last.get("failed_check") in (None, "price", "time"):
            status = "NO_TAPE"
        desk = inbox.get(last.get("event_id") or "")
        table.append({**e, "status": status, "fired_at": last["fired_at"], "delay_s": last["delay_s"],
                      "live_delay_s": live_delay, "tradingsymbol": last.get("tradingsymbol"), "quote": quote,
                      "words": last["words"], "desk_row": bool(desk), "alert": (last.get("event_id") in alerts),
                      "attempts": len(rows),
                      "why": (f"fresh tape quote only from {_hm(last['fired_at'])}" if waited_on_tape else None)
                      if status == "REACHED" else last["words"]})
    extra = [{"source": rows[-1]["source"], "root": rows[-1]["symbol"], "side": rows[-1]["side"],
              "family": rows[-1]["family"], "bar_close_at": rows[-1]["bar_close_at"], "state": rows[-1]["state"],
              "words": rows[-1]["words"]} for key, rows in lane_by_key.items() if key not in matched]
    alerted = [r for r in log if r["state"] == "ALERTED"]
    outside = [r for r in alerted if not (win.start <= datetime.fromisoformat(r["bar_close_at"]) <= win.end)
               or datetime.fromisoformat(r["fired_at"]) >= win.close]
    decided = [t for t in table if t["status"] == "REACHED" or t["status"].startswith("REFUSED_")]
    delays = [float(t["live_delay_s"]) for t in decided]
    counts = Counter(t["status"] for t in table)
    old_lane = 0
    for item in inbox.values():
        try:
            payload = json.loads(item["payload_json"] or "{}")
        except ValueError:
            continue
        if payload.get("event_type") in ("IDEA", "NEW_IDEA", "ACTIVATED") and "option_lane" not in payload \
                and str(item.get("event_at") or "")[:10] == session.isoformat():
            old_lane += 1
    special = shared.session.load().special_session(session) is not None
    failing = [t for t in table if not (t["status"] == "REACHED" or t["status"].startswith("REFUSED_")
                                        or t["status"] in ("NO_TAPE", "NO_BARS"))]
    p95, worst = _p95(delays), (round(max(delays), 1) if delays else None)
    reasons = []
    if failing:
        reasons.append(f"{len(failing)} expected trigger(s) neither reached nor refused by a check")
    if p95 is not None and p95 > LANE_PASS_P95_S:
        reasons.append(f"delay p95 {p95} s > {LANE_PASS_P95_S:g} s")
    if worst is not None and worst > LANE_PASS_MAX_S:
        reasons.append(f"delay max {worst} s > {LANE_PASS_MAX_S:g} s")
    if outside:
        reasons.append(f"{len(outside)} alert(s) outside the session window")
    if special and any(t.get("bar_close_at") for t in expected) and not alerted:
        reasons.append("special session: the tape shows a trigger but no alert was sent")
    return {"state": "RAN", "pass": not reasons, "fail_reasons": reasons, "note": LANE_NOTE,
            "special_session": special, "watchlist": watchlist_state, "notes": notes,
            "window": {"open": win.opened.isoformat(), "first_close": win.start.isoformat(),
                       "last_close": win.end.isoformat(), "fo_close": win.close.isoformat()},
            "expected": len([t for t in table if t.get("bar_close_at")]), "reached": counts.get("REACHED", 0),
            "refused": {k[len("REFUSED_"):].lower(): v for k, v in counts.items() if k.startswith("REFUSED_")},
            "no_tape": counts.get("NO_TAPE", 0), "missed": len(failing), "counts": dict(sorted(counts.items())),
            "delay_s": {"p95": p95, "max": worst, "n": len(delays)}, "outside_window": len(outside),
            "alerts_sent": len(alerted), "old_lane_alerts": old_lane, "rows": table, "lane_only": extra}


class _AnyToken(dict):
    """A token map that knows every name (the report needs the pick rows, not their tokens)."""

    def __init__(self, names=None):
        super().__init__()
        self.names = names

    def get(self, key, default=None):
        return 0 if self.names is None or key in self.names else default

    def __contains__(self, key):
        return self.names is not None and key in self.names


def _lane_lines(lane: dict | None) -> list[str]:
    if not lane:
        return []
    out = ["", "## Options alert lane (SIMULATED)", ""]
    if lane.get("state") != "RAN":
        return out + [f"Not judged: {lane.get('note')}."]
    d = lane["delay_s"]
    out += [f"**{'PASS' if lane['pass'] else 'FAIL'}**" + (": " + "; ".join(lane["fail_reasons"]) if lane["fail_reasons"] else ""),
            "", f"Expected {lane['expected']}, reached {lane['reached']}, refused " +
            (", ".join(f"{k} {v}" for k, v in lane["refused"].items()) or "0") +
            f", no tape {lane['no_tape']}, missed {lane['missed']}; delay p95 {d['p95']} s, max {d['max']} s "
            f"(n {d['n']}); alerts sent {lane['alerts_sent']}, outside the window {lane['outside_window']}; "
            f"old option lanes' alerts {lane['old_lane_alerts']} (information only). Watchlist: {lane['watchlist']}.",
            "", lane["note"], "", "| source | symbol | side | level | candle close | fired | delay s | live delay s | status | why |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    for r in lane["rows"]:
        out.append(f"| {r['source']}{' ' + r['family'] if r.get('family') else ''} | {r['root']} | {r['side']} | "
                   f"{_cell(r.get('level'))} | {_hm(r.get('bar_close_at'))} | {_hm(r.get('fired_at'))} | "
                   f"{_cell(r.get('delay_s'))} | {_cell(r.get('live_delay_s'))} | {r['status']} | {_cell(r.get('why'))} |")
    if lane["lane_only"]:
        out += ["", "Decided by the lane, not expected from the tape:", ""]
        out += [f"- {r['root']} {r['side']} {r['source']} {_hm(r['bar_close_at'])}: {r['state']} ({r['words']})"
                for r in lane["lane_only"]]
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Report of a simulated day (SIMULATED, paper; writes only into the run "
                                                 "folder; never an order).")
    parser.add_argument("--run", required=True, help="a run folder of backtest.sandbox.run_day")
    group_ = parser.add_mutually_exclusive_group()
    group_.add_argument("--live-db", help="the live decisions store (or its after-close backup), read only; default the "
                                          "store the run was copied from")
    group_.add_argument("--snapshot", help="a backtest.sandbox.day_snapshot folder (live_day.sqlite3)")
    parser.add_argument("--trades-file", help="the owner's trades: a JSON list of Trade Tracker trade items")
    args = parser.parse_args(argv)
    run_dir = Path(args.run).resolve()
    trades = json.loads(Path(args.trades_file).read_text(encoding="utf-8")) if args.trades_file else None
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    live_db = Path(args.live_db).resolve() if args.live_db else (
        None if args.snapshot else Path(manifest["inputs"]["orchestrator_db"]).resolve())
    snapshot = Path(args.snapshot).resolve() if args.snapshot else None
    # everything the report imports is loaded BEFORE the fence (a later import could not write its bytecode)
    sys.dont_write_bytecode = True
    from ideas import alert_review, paper_ledger, paper_scores, session_outcomes  # noqa: F401
    from ideas.ideas import level_check, my_strategies, store  # noqa: F401
    from backtest import alert_check, baseline, outcomes  # noqa: F401
    from backtest.sandbox import day_snapshot, guard
    allowed = [p for p in (live_db, live_db and day_snapshot.ledger_path(live_db),
                           snapshot and snapshot / day_snapshot.SNAPSHOT_FILE) if p]
    guard.install(run_dir, allowed_ro_paths=allowed)
    report = build(run_dir, live_db, snapshot, trades)
    lane = report.get("option_lane") or {}
    print(json.dumps({"option_lane": {k: lane.get(k) for k in ("state", "pass", "fail_reasons", "expected", "reached",
                                                                "refused", "no_tape", "missed", "delay_s",
                                                                "alerts_sent", "outside_window", "old_lane_alerts",
                                                                "watchlist", "note") if k in lane}}, default=str))
    print(json.dumps({"label": report["label"], "alerts": len(report["sim"]["alerts"]),
                      "diff": (report["diff"] or {}).get("counts"), "report": str(run_dir / REPORT_MD)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
