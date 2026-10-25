"""Selection model pipeline CLI (SHADOW research; no live effect, no Kite calls).

    python -m replay_lab.selection.cli build  --sessions 2026-09-30 2026-10-01     # features + labels -> dataset
    python -m replay_lab.selection.cli train                                       # walk-forward + holdout report
    python -m replay_lab.selection.cli report                                      # print the last report summary

``--sessions`` omitted = every session with ideas in the replay database. ``train --min-train N`` below the
validated value (config/validation.yaml) is allowed only to prove the pipeline and is labelled DIAGNOSTIC.
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from replay_lab.paths import reports_dir
from replay_lab.selection import load_config
from replay_lab.selection.dataset import build_dataset, read_dataset, save_dataset
from replay_lab.selection.walkforward import run

DATASET = "selection_dataset"
REPORT = "selection_report.json"


def _out(config: dict, override: str | None) -> Path:
    if override:
        return Path(override)
    configured = Path(config["data"]["output_dir"])   # relative: under the reports home, never the code tree
    return configured if configured.is_absolute() else reports_dir() / configured


def summary(report: dict) -> dict:
    oof = (report.get("walk_forward") or {}).get("out_of_fold") or {}
    hold = report.get("holdout") or {}
    return {"status": report["status"], "split": report["split"], "rows": report["rows"],
            "folds": len(report["walk_forward"]["folds"]),
            "out_of_fold": {k: oof.get(k) for k in ("model_top_k", "baseline_top_k", "all_labelled")} if oof else None,
            "holdout": {k: hold.get(k) for k in ("skipped", "evaluation_number", "model_top_k", "baseline_top_k",
                                                 "all_labelled") if k in hold},
            "final_model": {k: v for k, v in (report.get("final_model") or {}).items() if k != "coefficients"},
            "top_coefficients": (report.get("final_model") or {}).get("coefficients", [])[:6],
            "ranking_file": report.get("ranking_file")}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["build", "train", "report"])
    parser.add_argument("--sessions", nargs="*", help="YYYY-MM-DD sessions (default: all in the idea database)")
    parser.add_argument("--ideas-db", type=Path, help="build: IdeaStore to read (a Test-a-day run's sandbox database)")
    parser.add_argument("--out", help="output directory (default: data.output_dir in config/selection.yaml)")
    parser.add_argument("--config", help="alternative selection.yaml")
    parser.add_argument("--min-train", type=int, help="DIAGNOSTIC override of walk_forward_min_train")
    parser.add_argument("--step", type=int)
    parser.add_argument("--no-holdout", action="store_true", help="skip the once-only holdout evaluation")
    parser.add_argument("--allow-holdout-repeat", action="store_true")
    args = parser.parse_args(argv)
    config = load_config(Path(args.config) if args.config else None)
    out = _out(config, args.out)
    if args.command == "build":
        sessions = [date.fromisoformat(s) for s in args.sessions] if args.sessions else None
        rows, meta = build_dataset(config, sessions, ideas_db=args.ideas_db)
        paths = save_dataset(rows, meta, out, DATASET)
        print(json.dumps({**{k: meta[k] for k in ("rows", "labelled_rows", "sessions", "labelled_sessions",
                                                  "label_source", "label_status_counts", "vix_available", "news")},
                          "files": {k: str(v) for k, v in paths.items()}}, indent=1, default=str))
        return
    if args.command == "train":
        rows = read_dataset(out / f"{DATASET}.jsonl")
        if args.sessions:
            rows = [r for r in rows if r["session"] in set(args.sessions)]
        report = run(rows, config, out, min_train=args.min_train, step=args.step,
                     allow_holdout_repeat=args.allow_holdout_repeat, evaluate_holdout=not args.no_holdout)
        (out / REPORT).write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
        print(json.dumps(summary(report), indent=1, default=str))
        return
    path = out / REPORT
    if not path.is_file():
        raise SystemExit(f"No report at {path}; run `train` first")
    print(json.dumps(summary(json.loads(path.read_text(encoding="utf-8"))), indent=1, default=str))


if __name__ == "__main__":
    main()
