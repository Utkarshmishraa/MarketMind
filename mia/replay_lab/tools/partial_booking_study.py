"""T-1224 partial booking at T1 + stop to cost vs the current trailing exit (REPLAY ONLY, report only: nothing here
changes a live rule, idea or database; Kite is never contacted).

Hypothesis (an external service's stated method, unverified): book part of the position at T1, move the stop to cost,
trail to T1 at T2. The live exits (config/ideas.yaml exits, orchestrator.ideas.lifecycle.step_option) already move the
stop to cost at T1 and to T1 at T2 and trail (exits.trailing apply); the open questions are partial booking and the
dormant exits.stop_to_cost variant (stop to cost after a favourable move, before T1).

Pre-registered variants (fixed 25 Oct 2026 before any result was computed; IDEA-time levels of the live engine, the
same candidates for every variant; half = per 2 lots, 1 lot exits at T1, reported per lot as target_exit_study D4):

    B0  live rules (trailing apply, T1 stop -> cost, T2 stop -> T1)
    P1  book half at T1, rest on the live rules            (the hypothesis; = target_exit_study D4)
    P2  book half at T1, rest without trailing
    P3  stop to cost after +0.5 R before T1 (exits.stop_to_cost, its committed after_r), rest live
    P4  P1 + P3
    R1  live rules without trailing                        (reference: what trailing itself adds; = D1)

Candidates: target_exit_study extract (REAL_OPTION and MODELLED layers, never mixed). Scoring: replay_lab.tools.
study_common (development only, held-out counted not run, session-bootstrap intervals, paired differences vs B0 with
Holm-adjusted p, walk-forward test windows). Costs: config/costs.yaml, 1 lot, net of costs.

    python -m replay_lab.tools.partial_booking_study cand_real.jsonl.gz cand_model.jsonl.gz --markdown out.md --json out.json
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

from replay_lab.tools import study_common
from replay_lab.tools.target_exit_study import study_config, trade_row

VARIANTS: dict[str, dict] = {
    "B0 live rules": {"manage": "live"},
    "P1 half at T1, rest live": {"manage": "half_t1"},
    "P2 half at T1, rest no trailing": {"manage": "half_t1", "trailing": "off"},
    "P3 stop to cost after +0.5R": {"manage": "live", "stop_to_cost": True},
    "P4 P1 + P3": {"manage": "half_t1", "stop_to_cost": True},
    "R1 live without trailing": {"manage": "live", "trailing": "off"},
}


def variant_params(params: dict, spec: dict) -> dict:
    out = copy.deepcopy(params)
    exits = out.setdefault("exits", {})
    if spec.get("trailing") == "off":
        exits["trailing"] = {**(exits.get("trailing") or {}), "mode": "off"}
    if spec.get("stop_to_cost"):
        exits["stop_to_cost"] = {**(exits.get("stop_to_cost") or {}), "enabled": True}
    return out


def variant_functions(params: dict, costs_cfg: dict) -> dict:
    fns = {}
    for name, spec in VARIANTS.items():
        p = variant_params(params, spec)

        def fn(c, spec=spec, p=p):
            if not c.premium:
                return "no premium path"
            if not c.stop < c.entry:
                return "no valid ladder"
            return trade_row(c, c.stop, list(c.targets), {"manage": spec["manage"]}, p, costs_cfg)
        fns[name] = fn
    return fns


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("candidates", type=Path, nargs="+")
    parser.add_argument("--markdown", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    params, costs_cfg, config_version = study_config()
    report = {"ticket": "T-1224", "config_version": config_version, "costs_version": costs_cfg["config_version"],
              "stop_to_cost_after_r": (params.get("exits") or {}).get("stop_to_cost", {}).get("after_r"),
              "variants": VARIANTS, "layers": {}}
    md = []
    for path in args.candidates:
        result = study_common.run_layer(path, variant_functions(params, costs_cfg))
        report["layers"][result["layer"]] = result
        md.append(study_common.markdown(result))
    text = "\n\n".join(md)
    print(text)
    if args.markdown:
        args.markdown.write_text(text + "\n", encoding="utf-8")
    if args.json:
        args.json.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
