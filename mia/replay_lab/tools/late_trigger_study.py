"""T-860 late triggers (REPLAY ONLY, report only: nothing here changes a live rule, idea or database).

Question (owner 16 Oct 2026, CGPOWER 850 CE: level cross ~13:25, IDEA 13:50, ACTIVATED 14:00, 75 min to the 15:15 plan
exit): do staged ideas activated late, with little session left, do worse? The last-activation variants pre-registered
in T-557 (target_exit_study.VARIANTS: E1 no activation after 14:45, E2 no activation after 12:30) are re-scored on the
sessions recorded since that study, on the same candidates and with the same exit simulation (target_exit_study.evaluate),
beside the live rules (B0). A cut-off only removes trades, so for each one the trades it drops are listed with their
B0 result: what the cut-off would have avoided (or missed). B0 is also split by the minutes left from activation to the
session's plan exit (orchestrator.session_outcomes.plan_exit_time, resolved through market_schedule). The bucket edges
are descriptive, not tuned ("to calibrate" if they ever become a rule).

    # candidates: target_exit_study extract (REAL_OPTION premiums of the contracts the live engine chose)
    python -m replay_lab.tools.target_exit_study extract --layer real --since 2026-10-14 --out cand_real.jsonl.gz
    python -m replay_lab.tools.late_trigger_study cand_real.jsonl.gz --since 2026-10-14 [--json out.json]

Kite is never contacted. Net = rupees per lot after config/costs.yaml (fallback slippage), as in target_exit_study.
"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path

from orchestrator.ideas.series import IST
from replay_lab.tools import target_exit_study as tes

SCORED = ("B0 baseline (live rules)", "E1 no activation after 14:45", "E2 no activation after 12:30")
LEFT_BUCKETS = ((">= 180 min", 180, 10_000), ("90-180 min", 90, 180), ("< 90 min", -10_000, 90))
LABEL = "REPLAY ONLY (T-860): pre-registered T-557 cut-offs re-scored on new sessions; report, no rule change"


def _summary(rows: list[dict]) -> dict:
    n = len(rows)
    if not n:
        return {"n": 0}
    net = sum(r["net"] for r in rows)
    return {"n": n, "t1_rate": round(sum(r["t1_first"] for r in rows) / n, 3),
            "stop_first_rate": round(sum(r["stop_first"] for r in rows) / n, 3),
            "net_r_per_idea": round(sum(r["net_r"] for r in rows) / n, 3), "total_net": round(net, 1)}


def minutes_left(activated_at: str, plan_exit) -> float | None:
    at = datetime.fromisoformat(activated_at)
    exit_t, _why = plan_exit(at.astimezone(IST).date())
    if exit_t is None:
        return None
    return (datetime.combine(at.astimezone(IST).date(), exit_t, IST) - at).total_seconds() / 60


def score(cands, params: dict, costs_cfg: dict, plan_exit) -> dict:
    """Pure given its inputs. ``plan_exit(day)`` -> (time | None, reason)."""
    variants = {name: tes.VARIANTS[name] for name in SCORED}
    got = tes.evaluate(cands, params, costs_cfg, variants)
    base = got[SCORED[0]]["rows"]
    sessions = sorted({r["session"] for r in base})
    out: dict = {"label": LABEL, "sessions": sessions, "variants": {}, "b0_by_minutes_left": {}}
    for name in SCORED:
        rows = got[name]["rows"]
        entry = {"ALL": _summary(rows), **{s: _summary([r for r in rows if r["session"] == s]) for s in sessions},
                 "skipped": got[name]["skipped"]}
        spec = tes.VARIANTS[name]
        if spec.get("cutoff"):
            cutoff = spec["cutoff"]   # the same test as target_exit_study.variant_levels: activated after HH:MM
            dropped = [r for r in base
                       if datetime.fromisoformat(r["activated_at"]).astimezone(IST).strftime("%H:%M:%S") > cutoff + ":00"]
            entry["dropped_b0"] = {"ALL": _summary(dropped),
                                   **{s: _summary([r for r in dropped if r["session"] == s]) for s in sessions}}
        out["variants"][name] = entry
    for label, lo, hi in LEFT_BUCKETS:
        rows = [r for r in base if (m := minutes_left(r["activated_at"], plan_exit)) is not None and lo <= m < hi]
        out["b0_by_minutes_left"][label] = _summary(rows)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("candidates", type=Path, nargs="+")
    ap.add_argument("--since", type=date.fromisoformat, required=True)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    from orchestrator.ideas.params import load_params
    from orchestrator.session_outcomes import plan_exit_time
    from replay_lab.outcomes import load_costs
    cands = [c for path in args.candidates for c in tes.iter_candidates(path) if c.session >= args.since]
    layers = sorted({c.layer for c in cands})
    report = {"layers": layers, "since": args.since.isoformat(), "candidates": len(cands),
              **score(cands, load_params()["staged"], load_costs(), plan_exit_time)}
    print(json.dumps(report, indent=1))
    if args.json:
        args.json.write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
