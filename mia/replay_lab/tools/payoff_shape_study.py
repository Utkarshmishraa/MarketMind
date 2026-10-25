"""T-1590 payoff shape: stop distance, first-target distance and holding horizon of staged option ideas (REPLAY ONLY,
report only: nothing here changes a live rule, idea or database; Kite is never contacted).

Question (quant review 24 Oct 2026, local-data/plugin-reviews/quant-specialist-2026-10-24.md): the staged families
risk 1 to make about 0.7 at T1, so they need 61-65 % wins after costs while they win 53-59 %. Is the geometry (where
the stop and T1 sit, how long a trade is held) rather than the entry the main loser? target_exit_study (T-557) already
tested target re-pricing, T1 at 1.3 R and 1.0 R and the T1 handling; this study adds stop distance and holding time and
keeps T1 at 1.0 R as the link to T-557's V2.

Pre-registered variants (fixed 25 Oct 2026 before any result was computed; the engine's IDEA-time ladder, the same
candidates for every variant; multiples are "to calibrate", none is from a cited source):

    B0  live rules
    S1  stop at 0.75 x the idea's risk (tighter), targets unchanged
    S2  stop at 1.25 x the idea's risk (wider), targets unchanged
    R1  T1 raised to 1.0 R (target_exit_study V2, reference)
    R2  T1 raised to 1.5 R
    H1  one target = T2, static stop
    H2  no target: static stop or the 15:15 session exit
    H3  live rules with a 60-minute time stop (closed at the last close by 60 minutes after activation)

Every variant's table row also shows its break-even win rate (mean loss / (mean win + mean loss) of its own trades,
net of costs): a variant only helps when its win rate clears its own break-even.

Candidates: target_exit_study extract (REAL_OPTION and MODELLED layers, never mixed). Scoring: replay_lab.tools.
study_common (development only, held-out counted not run, session-bootstrap intervals, paired differences vs B0 with
Holm-adjusted p, walk-forward test windows). Costs: config/costs.yaml, 1 lot, net of costs.

    python -m replay_lab.tools.payoff_shape_study cand_real.jsonl.gz cand_model.jsonl.gz --markdown out.md --json out.json
"""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from replay_lab.tools import study_common
from replay_lab.tools.target_exit_study import raise_to_rr, study_config, trade_row

TIME_STOP_MINUTES = 60          # H3 holding cap ("to calibrate")

VARIANTS: dict[str, dict] = {
    "B0 live rules": {},
    "S1 stop 0.75x risk": {"stop_x": 0.75},
    "S2 stop 1.25x risk": {"stop_x": 1.25},
    "R1 T1 raised to 1.0R": {"rr": 1.0},
    "R2 T1 raised to 1.5R": {"rr": 1.5},
    "H1 one target T2, static stop": {"hold": "t2"},
    "H2 static stop or 15:15 exit": {"hold": "session"},
    "H3 live with a 60-minute time stop": {"minutes": TIME_STOP_MINUTES},
}


def variant_trade(c, spec: dict, params: dict, costs_cfg: dict, tick: float = 0.05):
    """The trade row of one candidate under one variant, or the reason it is not traded."""
    if not c.premium:
        return "no premium path"
    if not c.stop < c.entry:
        return "no valid ladder"
    stop, targets = c.stop, list(c.targets)
    if spec.get("stop_x"):
        stop = math.floor(round((c.entry - spec["stop_x"] * (c.entry - c.stop)) / tick, 6)) * tick
        if stop <= 0:
            return "stop below zero"
    if spec.get("rr"):
        targets = raise_to_rr(c.entry, stop, targets, spec["rr"], tick)
    manage = "live"
    if spec.get("hold") == "t2":
        if len(targets) < 2:
            return "no T2"
        targets, manage = targets[1:2], "all_t1"        # all_t1 = one target (the first given), static stop
    elif spec.get("hold") == "session":
        targets, manage = [math.inf], "all_t1"          # never reached: stop or the session exit
    if spec.get("minutes"):
        end = c.activated_at + timedelta(minutes=spec["minutes"])
        window = [b for b in c.premium if b.ts + timedelta(minutes=1) <= end]
        if not window:
            return "no bar inside the time stop"
        c = replace(c, premium=window)
    row = trade_row(c, stop, targets, {"manage": manage}, params, costs_cfg)
    if not math.isfinite(row["t1_r"]):
        row["t1_r"] = None
    return row


def variant_functions(params: dict, costs_cfg: dict) -> dict:
    tick = params.get("tick", 0.05)
    return {name: (lambda c, spec=spec: variant_trade(c, spec, params, costs_cfg, tick)) for name, spec in VARIANTS.items()}


def breakeven_markdown(result: dict) -> str:
    lines = ["", "", "| Variant | Win rate | Break-even win rate | Mean win Rs | Mean loss Rs |", "|---|---|---|---|---|"]
    for name, s in result["variants"].items():
        if not s["n"] or s.get("breakeven_win") is None:
            continue
        lines.append(f"| {name} | {s['win_rate'] * 100:.1f} % | {s['breakeven_win'] * 100:.1f} % | "
                     f"{s['mean_win']:,.0f} | {s['mean_loss']:,.0f} |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("candidates", type=Path, nargs="+")
    parser.add_argument("--markdown", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    params, costs_cfg, config_version = study_config()
    report = {"ticket": "T-1590", "config_version": config_version, "costs_version": costs_cfg["config_version"],
              "variants": VARIANTS, "layers": {}}
    md = []
    for path in args.candidates:
        result = study_common.run_layer(path, variant_functions(params, costs_cfg))
        report["layers"][result["layer"]] = result
        md.append(study_common.markdown(result) + breakeven_markdown(result))
    text = "\n\n".join(md)
    print(text)
    if args.markdown:
        args.markdown.write_text(text + "\n", encoding="utf-8")
    if args.json:
        args.json.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
