"""T-1589 family ladder: RESEARCH -> PAPER -> ELIGIBLE -> DEMOTED, with automatic demotion when forward results decay.

Quant review 24 Oct 2026 (#9, "learning must tighten fast and loosen slowly"):

* RESEARCH: the family (strategies.yaml) is not PUBLISHED_PRIOR; the gate holds it as UNPROVEN_FAMILY.
* PAPER: published, but no CERTIFIED certification with the owner's approval for the live config version.
* ELIGIBLE: CERTIFIED (replay_lab/backtest/certify.py, one per family x side, T-1584) AND owner-approved
  (``certify approve``, manual only). Promotion is never automatic: nothing here writes a certification or an approval.
* DEMOTED: ELIGIBLE, then the forward PAPER results (orchestrator/paper_ledger.py LIVE rows closed after the approval)
  fell: a one-sided CUSUM (Page 1954) on per-session mean net R detects a drift to ``-drift_r``. A breach appends one
  row to the gate cache's append-only ``family_demotions`` table and the gate HOLDs the family (code DEMOTED). The
  owner's approval row is never removed or altered; re-promotion needs a new certification and a new approval.

CUSUM: z_t = x_t / sigma (sigma = sample sd of the sessions so far, at least the first ``min_sessions``),
S_t = max(0, S_{t-1} - z_t - k), k = drift_r / (2 sigma); breach when S_t > h after at least ``min_sessions``
sessions. Settings: risk.yaml ``family_ladder`` (outside the backtest_gate block, so the backtest config version does
not change). UNCALIBRATED: tuned on simulated noise (tests/test_t1589_family_ladder.py).

Batch job (config/batches.yaml ``family_ladder``):  python -m orchestrator.family_ladder
Decision support only: never an order; the only write is the demotion row (tighten), which fails closed.
"""
from __future__ import annotations

import argparse
import json
import logging
import statistics
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

RESEARCH, PAPER, ELIGIBLE, DEMOTED = "RESEARCH", "PAPER", "ELIGIBLE", "DEMOTED"
REASON = "FORWARD_DECAY_CUSUM"
EXIT_CONFIG_ERROR = 2
_log = logging.getLogger("orchestrator.family_ladder")


def ladder_config(risk: dict | None) -> dict:
    """risk.yaml ``family_ladder``; KeyError when a setting is missing (the job exits as a config error)."""
    cfg = (risk or {})["family_ladder"]
    return {"min_sessions": int(cfg["min_sessions"]), "drift_r": float(cfg["drift_r"]),
            "cusum_h": float(cfg["cusum_h"])}


def gate_side(row: dict) -> str | None:
    """The gate's side of a paper-ledger row: CE / PE for an option (from its tradingsymbol), else the trade side."""
    symbol = str(row.get("tradingsymbol") or "").upper()
    if str(row.get("kind") or "").upper() == "OPTION":
        return symbol[-2:] if symbol[-2:] in ("CE", "PE") else None
    return str(row.get("side") or "").upper() or None


def session_r(rows: list[dict]) -> list[tuple[str, float]]:
    """(session, mean net R) in session order over the CLOSED rows with a net R."""
    by: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        if row.get("status") == "CLOSED" and row.get("net_r") is not None:
            by[row["session"]].append(float(row["net_r"]))
    return [(s, sum(v) / len(v)) for s, v in sorted(by.items())]


def cusum_breach(series: list[float], drift_r: float, h: float, min_sessions: int) -> dict:
    """One-sided lower CUSUM of ``series`` (see the module docstring). Returns {"breached", "index", "statistic",
    "sigma", "sessions"}; ``index`` is the first breaching position (0-based) or None."""
    out = {"breached": False, "index": None, "statistic": 0.0, "sigma": None, "sessions": len(series)}
    if len(series) < max(2, min_sessions):
        return out
    s = 0.0
    for i, x in enumerate(series):
        sigma = max(statistics.stdev(series[:max(i + 1, min_sessions)]), 1e-6)
        s = max(0.0, s - (x + drift_r / 2.0) / sigma)
        out.update(statistic=round(s, 4), sigma=round(sigma, 4))
        if i + 1 >= min_sessions and s > h:
            out.update(breached=True, index=i)
            return out
    return out


def step_of(family_status: str | None, cert: dict | None, demotion: dict | None) -> str:
    """The ladder step of one family x side from its library status, its live certification and latest demotion."""
    from orchestrator.ideas.backtest_gate import demoted_after
    if family_status != "PUBLISHED_PRIOR":
        return RESEARCH
    if not cert or cert.get("verdict") != "CERTIFIED" or not str(cert.get("approval_ref") or "").strip():
        return PAPER
    return DEMOTED if demoted_after(demotion, cert) else ELIGIBLE


def evaluate(rows: list[dict], certs: list[dict], library: dict, demotions: dict, cfg: dict,
             now: datetime | None = None) -> dict:
    """Pure ladder pass. ``certs``: first non-repeat certifications of the live config version; ``demotions``:
    (family, side) -> latest demotion. Returns {"families": step rows, "demote": new demotion rows to append}."""
    from replay_lab.backtest.gate_rules import ALL_MARKETS
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    families = library.get("families") or {}
    approved: dict[tuple, dict] = {}
    for c in certs:
        if c.get("market_regime") == ALL_MARKETS and not c.get("repeat"):
            approved.setdefault((c["family"], c["side"]), c)
    forward: dict[tuple, list[dict]] = defaultdict(list)
    for row in rows:
        side = gate_side(row)
        if row.get("provenance") == "LIVE" and row.get("family") and side:
            forward[(row["family"], side)].append(row)
    out, demote = [], []
    for family, side in sorted(set(approved) | set(forward)):
        cert, last = approved.get((family, side)), demotions.get((family, side))
        step = step_of((families.get(family) or {}).get("status"), cert, last)
        entry = {"family": family, "side": side, "step": step, "approval_ref": (cert or {}).get("approval_ref"),
                 "demoted_at": (last or {}).get("demoted_at")}
        if step == ELIGIBLE:
            since = str(cert.get("approved_at") or "")[:10]
            series = session_r([r for r in forward[(family, side)] if r["session"] > since])
            check = cusum_breach([v for _, v in series], cfg["drift_r"], cfg["cusum_h"], cfg["min_sessions"])
            entry["forward"] = {**check, "since": since, "mean_r": (round(sum(v for _, v in series) / len(series), 4)
                                                                      if series else None)}
            if check["breached"]:
                session = series[check["index"]][0]
                demote.append({"family": family, "side": side, "demoted_at": stamp, "session": session,
                               "reason": REASON, "approval_ref": cert.get("approval_ref"),
                               "evidence": {**entry["forward"], "drift_r": cfg["drift_r"], "cusum_h": cfg["cusum_h"],
                                            "basis": "PAPER (LIVE paper-ledger rows)"}})
                entry["step"] = DEMOTED
        out.append(entry)
    return {"families": out, "demote": demote}


def run(ledger, store, library: dict, version: str, cfg: dict, now: datetime | None = None) -> dict:
    """Read the paper ledger and the gate cache, append the new demotions, return the ladder."""
    if ledger.exists():
        with ledger.read() as conn:
            rows = [dict(r) for r in conn.execute("SELECT * FROM paper_ledger WHERE provenance = 'LIVE'")]
    else:
        rows = []
    certs = store.certifications(version)
    keys = {(c["family"], c["side"]) for c in certs}
    demotions = {k: d for k in keys if (d := store.latest_demotion(*k))}
    result = evaluate(rows, certs, library, demotions, cfg, now)
    for row in result["demote"]:
        store.record_demotion(row)
        _log.warning("family_demoted", extra={"log_event": "family_demoted", "log_fields": {
            "family": row["family"], "side": row["side"], "session": row["session"], "reason": row["reason"]}})
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="T-1589 family ladder: automatic demotion on forward decay "
                                                 "(PAPER evidence; never an order, never a promotion).")
    parser.add_argument("--db", default=None, help="trading database (default: ORCHESTRATOR_DB_PATH)")
    args = parser.parse_args(argv)
    from orchestrator.config import trading_db_path
    from orchestrator.ideas.risk_gate import load_config as risk_config
    from orchestrator.paper_ledger import PaperLedger, ledger_path, report_job
    from replay_lab.backtest import data_root, gate_store, load_config
    db = Path(args.db) if args.db else trading_db_path()
    bt = load_config()
    root = data_root(bt)
    try:
        cfg = ladder_config(risk_config()[0])
    except (KeyError, TypeError, ValueError) as exc:
        print(f"CONFIG: risk.yaml family_ladder unreadable ({exc})", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    path = gate_store.store_path(root, bt) if root is not None else None
    if path is None or not path.is_file():
        print(f"CONFIG: no gate cache at {path or 'any configured data root'}", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    store = gate_store.GateStore(path)
    store.initialize()
    result = run(PaperLedger(ledger_path(db)), store, gate_store.load_strategies(), gate_store.current_version(), cfg)
    steps = defaultdict(int)
    for row in result["families"]:
        steps[row["step"]] += 1
    detail = (f"family ladder: {dict(sorted(steps.items())) or 'no family'}; demoted now {len(result['demote'])}")
    report_job(len(result["families"]), len(result["families"]), len(result["families"]), detail=detail)
    print(detail)
    print(json.dumps(result["families"], default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
