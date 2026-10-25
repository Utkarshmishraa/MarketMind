"""T-1346 phase 2: the nightly alert-candidate search (REPLAY / SIMULATED; never a rule change, never an order).

Owner 22 Oct 2026 ~18:55: "automatic nightly search, holdout scoring and forward shadow runs; proven winners come to me
for one-click approval." Nothing here switches a live rule: a candidate is a parameter set replayed on recorded days.

1. Grid: ``config/alert_review.yaml candidates.grid``, pre-registered and bounded: per TUNABLE flaw tag
   (orchestrator/alert_review.py TAGS) a staged parameter (config/ideas.yaml ``staged``) and its values. One candidate
   = the live parameters with ONE value changed.
2. Replay: the staged engine on the recorded sessions (replay_lab.tools.promote.staged_ledger, read-only caches, no
   downloads), the live parameters (baseline) and every candidate on the same sessions, labels and costs.
3. Development (replay_lab.splits embargoed split; the most recent validation.yaml split.holdout_fraction is the
   holdout): the candidate must not be worse than the baseline (promote rules: expectancy and drawdown) on at least
   ``minimum_sample.development_trades`` trades, and its paired per-session gain must be significant after Holm across
   every candidate of the run (one-sided session bootstrap p, replay_lab.baseline).
4. Holdout, ONCE: only a development survivor is scored on the holdout, and only on holdout sessions that candidate
   has never been scored on (spent sessions are recorded, the certify spent_holdout pattern). Counting before
   scoring: fewer than ``minimum_sample.holdout_trades`` trades = PENDING_SAMPLE, nothing spent.
5. A holdout PASS becomes an OPEN candidate (at most ``max_open_per_tag`` per tag; the rest DROPPED_CAP). Losers are
   dropped silently: they are only counted. Every attempted candidate is a row in the one trial ledger
   (replay_lab.trial_ledger, scope ALERT_REVIEW).

Storage: ``alert_candidate_evaluations`` in the paper-ledger side file (the alert_review precedent; written by the jobs,
read read-only by the Desk), append-only (UPDATE and DELETE refused by triggers).

Phase 3 (not here): the forward PAPER track of OPEN candidates on live sessions. Owner decisions (append-only, APPROVE
refused below the evidence bar): orchestrator/tuning_decisions.py; a decided candidate leaves the open list.

Batch job (config/batches.yaml ``alert_candidates``, 02:00 IST):  python -m orchestrator.alert_candidates
Exit 2 = configuration / missing input: not retried (T-930).
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Callable

from orchestrator import clock as clk
from orchestrator.alert_review import CONFIG_FILE, TAGS
from orchestrator.paper_ledger import EXIT_CONFIG_ERROR, PaperLedger, ledger_path   # the jobs' one config exit code

_log = logging.getLogger(__name__)
LABEL = "REPLAY / SIMULATED"
SCOPE = "ALERT_REVIEW"
PASS, FAIL, PENDING, REFUSED_SPENT, DROPPED_CAP = "PASS", "FAIL", "PENDING_SAMPLE", "REFUSED_SPENT_HOLDOUT", "DROPPED_CAP"
DEV_FAIL = "DEVELOPMENT_FAIL"

TABLE = """
CREATE TABLE IF NOT EXISTS alert_candidate_evaluations (
  evaluation_id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL, tag TEXT NOT NULL, param TEXT NOT NULL,
  value_json TEXT NOT NULL, evaluated_at TEXT NOT NULL, params_version TEXT, verdict TEXT NOT NULL,
  open INTEGER NOT NULL DEFAULT 0, holdout_sessions TEXT NOT NULL, holdout_trades INTEGER NOT NULL,
  result_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS alert_candidate_evaluations_candidate ON alert_candidate_evaluations(candidate_id);
CREATE TRIGGER IF NOT EXISTS alert_candidate_evaluations_no_update BEFORE UPDATE ON alert_candidate_evaluations
  BEGIN SELECT RAISE(ABORT, 'alert candidate evaluations are append-only (T-1346)'); END;
CREATE TRIGGER IF NOT EXISTS alert_candidate_evaluations_no_delete BEFORE DELETE ON alert_candidate_evaluations
  BEGIN SELECT RAISE(ABORT, 'alert candidate evaluations are append-only (T-1346)'); END;
"""


# -- configuration -----------------------------------------------------------------------------------------------------

def validation_rules() -> dict:
    """config/validation.yaml through its one loader (replay_lab.splits), for this module and tuning_decisions."""
    from replay_lab.splits import load_validation
    return load_validation()


def load_settings(path: Path = CONFIG_FILE) -> dict:
    """config/alert_review.yaml ``candidates``; KeyError / ValueError when unusable (the job exits as a config error)."""
    import yaml
    cfg = dict((yaml.safe_load(path.read_text(encoding="utf-8")) or {})["candidates"])
    for tag in cfg["grid"]:
        if TAGS.get(tag, ("", ""))[1] != "TUNABLE":
            raise ValueError(f"candidates.grid.{tag}: only TUNABLE flaw tags have candidates")
    return cfg


def grid(settings: dict) -> list[dict]:
    """Every candidate of the pre-registered grid: one staged parameter changed to one value."""
    out = []
    for tag, params in sorted((settings.get("grid") or {}).items()):
        for param, values in sorted(params.items()):
            for value in values:
                overrides: dict = {}
                node = overrides.setdefault("staged", {})
                parts = param.split(".")
                for part in parts[:-1]:
                    node = node.setdefault(part, {})
                node[parts[-1]] = value
                out.append({"candidate_id": f"{tag}:{param}={json.dumps(value)}", "tag": tag, "param": param,
                            "value": value, "overrides": overrides})
    return out


# -- evaluation (pure) ---------------------------------------------------------------------------------------------------

def _by_session(ledger: list[dict], sessions: set[str]) -> dict[str, float]:
    out: dict[str, float] = defaultdict(float)
    for t in ledger:
        if t["session"] in sessions:
            out[t["session"]] += float(t["net_rupees"])
    return out


def _paired_p(base: list[dict], cand: list[dict], sessions: list[str], samples: int) -> float | None:
    """One-sided session-bootstrap p of "candidate gain per session <= 0" (replay_lab.baseline, the one helper)."""
    from replay_lab.baseline import expectancy_p_value
    b, c = _by_session(base, set(sessions)), _by_session(cand, set(sessions))
    traded = [s for s in sessions if s in b or s in c]
    return expectancy_p_value([c.get(s, 0.0) - b.get(s, 0.0) for s in traded], traded, samples=samples)


def _compare(base: list[dict], cand: list[dict], sessions: list[str], validation: dict) -> dict:
    from replay_lab.tools.promote import _better, _stats
    b, c = _stats(base, set(sessions)), _stats(cand, set(sessions))
    return {"current": b, "candidate": c, "worse": _better(c, b, validation["promotion"])}


def search(sessions: list[str], ledger_of: Callable[[dict], list[dict]], base_params: dict, candidates: list[dict],
           validation: dict, settings: dict, spent: Callable[[str, list[str]], set[str]],
           open_counts: dict[str, int] | None = None, now: datetime | None = None) -> dict:
    """One search pass. ``ledger_of(params)`` replays ``sessions`` with ``params`` ([{session, entry_at, net_rupees}]);
    ``spent(candidate_id, sessions)`` = the holdout sessions that candidate was already scored on. Returns
    {"evaluations": rows to append (holdout looks only), "trials": trial-ledger rows (every candidate), "cells"}."""
    from replay_lab.baseline import holm
    from replay_lab.splits import calibration_sessions, embargo_sessions, embargoed_split
    from replay_lab.tools.promote import deep_merge
    stamp = (now or clk.now()).isoformat()
    split, minimum = validation["split"], validation["minimum_sample"]
    parts = embargoed_split(sorted(sessions), float(split["holdout_fraction"]), calibration_sessions(validation),
                            embargo_sessions(validation))
    dev, hold = list(parts["development"]), list(parts["holdout"])
    base = ledger_of(base_params)
    cells, p_values, dev_ok = [], {}, {}
    for c in candidates:
        ledger = ledger_of(deep_merge(base_params, c["overrides"]))
        d = _compare(base, ledger, dev, validation)
        cell = {k: c[k] for k in ("candidate_id", "tag", "param", "value")}
        cell["development"] = {"current": d["current"], "candidate": d["candidate"], "reasons": list(d["worse"])}
        if d["candidate"]["trades"] < int(minimum["development_trades"]):
            cell["development"]["reasons"].append(
                f"{d['candidate']['trades']} development trades < {minimum['development_trades']}")
        p_values[c["candidate_id"]] = _paired_p(base, ledger, dev, int(settings.get("bootstrap_samples", 2000)))
        cell["development"]["p_gain"] = p_values[c["candidate_id"]]
        cells.append(cell)
        if not cell["development"]["reasons"]:
            dev_ok[c["candidate_id"]] = (cell, ledger)
    adjusted = holm(p_values, float(settings["holm_alpha"]))
    evaluations, counts = [], dict(open_counts or {})
    for cell in cells:
        cid = cell["candidate_id"]
        cell["development"]["p_holm"] = (adjusted.get(cid) or (None, False))[0]
        if cid not in dev_ok or not (adjusted.get(cid) or (None, False))[1]:
            cell["status"] = DEV_FAIL
            continue
        used = set(spent(cid, hold))
        fresh = [s for s in hold if s not in used]
        if used and not fresh:
            cell["status"] = REFUSED_SPENT
            continue
        ledger = dev_ok[cid][1]
        n_hold = sum(1 for t in ledger if t["session"] in set(fresh))
        if n_hold < int(minimum["holdout_trades"]):        # counting only: no holdout outcome is looked at
            cell.update(status=PENDING, holdout_trades=n_hold)
            continue
        h = _compare(base, ledger, fresh, validation)       # the ONE look at these holdout sessions
        verdict = FAIL if h["worse"] else PASS
        is_open = verdict == PASS and counts.get(cell["tag"], 0) < int(settings["max_open_per_tag"])
        if is_open:
            counts[cell["tag"]] = counts.get(cell["tag"], 0) + 1
        status = verdict if verdict == FAIL or is_open else DROPPED_CAP
        cell.update(status=status, holdout={"current": h["current"], "candidate": h["candidate"],
                                            "reasons": h["worse"], "sessions": len(fresh)})
        evaluations.append({"evaluation_id": f"{cid}@{stamp}", "candidate_id": cid, "tag": cell["tag"],
                            "param": cell["param"], "value_json": json.dumps(cell["value"]), "evaluated_at": stamp,
                            "params_version": base_params.get("config_version"), "verdict": status,
                            "open": 1 if is_open else 0, "holdout_sessions": json.dumps(fresh),
                            "holdout_trades": n_hold,
                            "result_json": json.dumps({"label": LABEL, **cell}, sort_keys=True, default=str)})
    trials = [{"source": "ALERT_REVIEW", "scope": SCOPE, "family": "STAGED", "variant": c["candidate_id"],
               "ticket": "T-1346", "evaluated_at": stamp, "status": c["status"],
               "config_version": base_params.get("config_version"), "development": c["development"]}
              for c in cells]
    return {"label": LABEL, "evaluations": evaluations, "trials": trials, "cells": cells,
            "development": {"from": dev[0] if dev else None, "to": dev[-1] if dev else None, "sessions": len(dev)},
            "holdout": {"from": hold[0] if hold else None, "to": hold[-1] if hold else None, "sessions": len(hold)}}


# -- storage -------------------------------------------------------------------------------------------------------------

class CandidateStore:
    """The append-only evaluations table in the paper-ledger side file."""

    def __init__(self, ledger: PaperLedger) -> None:
        self.ledger = ledger

    def _ready(self, conn) -> bool:
        return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alert_candidate_evaluations'"
                            ).fetchone() is not None

    def append(self, rows: list[dict]) -> None:
        with self.ledger.connect() as conn:
            conn.executescript(TABLE)
            conn.executemany("INSERT INTO alert_candidate_evaluations (evaluation_id, candidate_id, tag, param, "
                             "value_json, evaluated_at, params_version, verdict, open, holdout_sessions, "
                             "holdout_trades, result_json) VALUES (:evaluation_id, :candidate_id, :tag, :param, "
                             ":value_json, :evaluated_at, :params_version, :verdict, :open, :holdout_sessions, "
                             ":holdout_trades, :result_json)", rows)

    def rows(self) -> list[dict]:
        if not self.ledger.exists():
            return []
        with self.ledger.read() as conn:
            if not self._ready(conn):
                return []
            return [dict(r) for r in conn.execute("SELECT * FROM alert_candidate_evaluations ORDER BY evaluated_at")]

    def spent(self, candidate_id: str, sessions: list[str]) -> set[str]:
        used: set[str] = set()
        for row in self.rows():
            if row["candidate_id"] == candidate_id:
                used |= set(json.loads(row["holdout_sessions"]))
        return used & set(sessions)

    def open_rows(self, decided: set[str] | None = None) -> list[dict]:
        """OPEN candidates (a holdout PASS inside the per-tag cap) without an owner decision yet."""
        return [r for r in self.rows() if r["open"] and r["evaluation_id"] not in (decided or set())]


# -- job -----------------------------------------------------------------------------------------------------------------

def run(ledger: PaperLedger, sessions: list[str], ledger_of, base_params: dict, settings: dict, validation: dict,
        trial_path: Path, decided: set[str] | None = None, now: datetime | None = None) -> dict:
    from replay_lab import trial_ledger
    store = CandidateStore(ledger)
    open_counts: dict[str, int] = defaultdict(int)
    for row in store.open_rows(decided):
        open_counts[row["tag"]] += 1
    result = search(sessions, ledger_of, base_params, grid(settings), validation, settings, store.spent,
                    dict(open_counts), now)
    if result["evaluations"]:
        store.append(result["evaluations"])
    trial_ledger.append_jsonl(trial_path, result["trials"])
    return result


def recorded_sessions(ledger: PaperLedger) -> list[str]:
    """The recorded days: every session the paper ledger holds LIVE rows for."""
    if not ledger.exists():
        return []
    with ledger.read() as conn:
        return [r[0] for r in conn.execute("SELECT DISTINCT session FROM paper_ledger WHERE provenance = 'LIVE' "
                                           "ORDER BY session")]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="T-1346 nightly alert-candidate search (REPLAY / SIMULATED; never a "
                                                 "rule change, never an order).")
    parser.add_argument("--db", default=None, help="trading database (default: ORCHESTRATOR_DB_PATH)")
    parser.add_argument("--data-dir", default=None, help="replay data (default: replay_lab.staged_replay.DATA)")
    args = parser.parse_args(argv)
    from orchestrator.config import trading_db_path
    from orchestrator.ideas.params import load_params
    from orchestrator.paper_ledger import report_job
    from orchestrator.tuning_decisions import decided_ids
    from replay_lab import staged_replay, trial_ledger
    from replay_lab.tools.promote import staged_ledger
    from replay_lab.tools.scoreboard import load_configs
    try:
        settings, validation = load_settings(), validation_rules()
    except (KeyError, TypeError, ValueError, OSError) as exc:
        print(f"CONFIG: config/alert_review.yaml candidates unreadable ({exc})", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    db = Path(args.db) if args.db else trading_db_path()
    ledger = PaperLedger(ledger_path(db))
    sessions = recorded_sessions(ledger)
    if not sessions:
        print("CONFIG: no recorded LIVE session in the paper ledger", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    data_dir = Path(args.data_dir) if args.data_dir else staged_replay.DATA
    label_cfg = load_configs()

    def ledger_of(params: dict) -> list[dict]:
        return staged_ledger(sessions, params, data_dir, label_cfg, "notified")

    result = run(ledger, sessions, ledger_of, load_params(), settings, validation, trial_ledger.ledger_path(),
                 decided_ids(db))
    counts: dict[str, int] = defaultdict(int)
    for cell in result["cells"]:
        counts[cell["status"]] += 1
    detail = f"alert candidates ({LABEL}): {len(result['cells'])} tried, {dict(sorted(counts.items()))}"
    report_job(len(result["cells"]), len(result["cells"]), len(result["cells"]), detail=detail)
    print(detail)
    return 0


if __name__ == "__main__":
    sys.exit(main())
