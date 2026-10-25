"""T-1342 / T-1839 (owner approved 25 Oct 2026): FORWARD paper trials of pre-registered variants, labelled PAPER TRIAL.

Only sessions from a trial's ``start`` (the first session after the owner's yes) are ever recorded, so every result is
out of sample by construction; earlier sessions are refused. Nothing here changes a live rule, an approval, a size or an
order: the variants run in the replay tools on recorded data, and the result is a report for the owner's decision.

* T-1839: T1 raised to >= 1.0R and hold to the 15:15 session exit (replay_lab.tools.payoff_shape_study, T-1590 modelled
  +17 per idea, not proven) on the target_exit_study candidates of each new session (one layer per candidates file;
  REAL_OPTION and MODELLED never mixed);
* T-1342: staged activation on a closed 5-minute bar beyond the recent range and the compression filter
  (replay_lab.tools.staged_activation_study variants) on each new recorded session.

Ledger: one append-only JSONL file (--ledger, under the replay data root); one row per trial x session x layer x
variant, recorded once (a re-run of a session adds nothing). Report: per variant sessions, trades, net Rs per trade, and
the per-session paired difference against the trial's first variant (session bootstrap, replay_lab.tools.study_common).

    python -m replay_lab.tools.forward_paper_trial record --trial T-1839 --session 2026-10-26 --ledger L \\
        --candidates cand_real.jsonl.gz cand_model.jsonl.gz
    python -m replay_lab.tools.forward_paper_trial record --trial T-1342 --session 2026-10-26 --ledger L --data-dir D
    python -m replay_lab.tools.forward_paper_trial report --ledger L
"""
from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Iterable
from datetime import date
from pathlib import Path

LABEL = "PAPER TRIAL / SIMULATED: forward sessions only; never a live rule, approval, size or order"
TRIALS = {
    "T-1839": {"start": "2026-10-26", "kind": "candidates", "study": "replay_lab.tools.payoff_shape_study",
               "variants": ["B0 live rules", "R1 T1 raised to 1.0R", "H2 static stop or 15:15 exit"]},
    "T-1342": {"start": "2026-10-26", "kind": "staged", "study": "replay_lab.tools.staged_activation_study",
               "variants": ["CURRENT", "A_close_beyond_range", "B_compression"]},
}


def check_forward(trial: str, session: str) -> None:
    if trial not in TRIALS:
        raise ValueError(f"unknown trial {trial}; pre-registered: {sorted(TRIALS)}")
    if session < TRIALS[trial]["start"]:
        raise ValueError(f"{trial} is forward only: {session} is before its start {TRIALS[trial]['start']}")


def from_candidates(candidates: Iterable, session: str, fns: dict[str, Callable]) -> dict[str, list[float]]:
    """Net Rs per traded candidate of ``session`` per variant (a skip is no trade)."""
    out: dict[str, list[float]] = {name: [] for name in fns}
    for c in candidates:
        if c.session.isoformat() != session:
            continue
        for name, fn in fns.items():
            got = fn(c)
            if isinstance(got, dict) and got.get("net") is not None:
                out[name].append(float(got["net"]))
    return out


def from_staged(data_dir: Path, session: str, variants: list[str]) -> dict[str, list[float]]:
    from replay_lab.tools import staged_activation_study as sas
    day = [date.fromisoformat(session)]
    return {v: [float(t["net"]) for t in sas.run_variant(day, Path(data_dir), sas.VARIANTS[v])
                if t.get("entered") and t.get("net") is not None] for v in variants}


def record(ledger: Path, trial: str, session: str, layer: str, nets: dict[str, list[float]]) -> int:
    """Append one row per variant for a forward session (idempotent). Returns rows added."""
    from replay_lab.trial_ledger import append_jsonl, read_rows
    check_forward(trial, session)
    ledger = Path(ledger)
    seen = {(r.get("trial"), r.get("session"), r.get("layer"), r.get("variant")) for r in read_rows(ledger)}
    rows = [{"trial": trial, "session": session, "layer": layer, "variant": v, "n": len(x),
             "net_total": round(sum(x), 2), "nets": [round(n, 2) for n in x], "label": LABEL}
            for v, x in nets.items() if (trial, session, layer, v) not in seen]
    if rows:
        append_jsonl(ledger, rows)
    return len(rows)


def report(ledger: Path) -> dict:
    from replay_lab.trial_ledger import read_rows
    from replay_lab.tools.study_common import _paired_bootstrap
    rows = [r for r in read_rows(Path(ledger)) if r.get("trial") in TRIALS]
    out = {"label": LABEL, "trials": {}}
    for trial, spec in TRIALS.items():
        mine = [r for r in rows if r["trial"] == trial]
        layers = sorted({r["layer"] for r in mine})
        block = {"start": spec["start"], "layers": {}}
        for layer in layers:
            by = {(r["variant"], r["session"]): r for r in mine if r["layer"] == layer}
            base = spec["variants"][0]
            res = {}
            for v in spec["variants"]:
                got = [r for (name, _), r in by.items() if name == v]
                n = sum(r["n"] for r in got)
                row = {"sessions": len(got), "trades": n,
                       "net_per_trade": round(sum(r["net_total"] for r in got) / n, 1) if n else None}
                if v != base:
                    diffs = {s: [by[(v, s)]["net_total"] - by[(base, s)]["net_total"]]
                             for (name, s) in by if name == v and (base, s) in by}
                    mean, ci, p = _paired_bootstrap(diffs)
                    row.update(session_diff_vs_baseline=mean, diff_ci=ci, diff_p=p)
                res[v] = row
            block["layers"][layer] = res
        out["trials"][trial] = block
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["record", "report"])
    parser.add_argument("--ledger", required=True, type=Path)
    parser.add_argument("--trial", choices=sorted(TRIALS))
    parser.add_argument("--session")
    parser.add_argument("--candidates", nargs="*", type=Path, default=[])
    parser.add_argument("--data-dir", type=Path)
    args = parser.parse_args(argv)
    if args.command == "report":
        print(json.dumps(report(args.ledger), indent=1))
        return 0
    if not args.trial or not args.session:
        parser.error("record needs --trial and --session")
    check_forward(args.trial, args.session)
    spec, added = TRIALS[args.trial], 0
    if spec["kind"] == "candidates":
        from replay_lab.tools import payoff_shape_study as pss
        from replay_lab.tools.target_exit_study import iter_candidates, scan, study_config
        params, costs_cfg, _ = study_config()
        fns = {k: f for k, f in pss.variant_functions(params, costs_cfg).items() if k in spec["variants"]}
        for path in args.candidates:
            added += record(args.ledger, args.trial, args.session, scan(path)["layer"],
                            from_candidates(iter_candidates(path), args.session, fns))
    else:
        if not args.data_dir:
            parser.error("T-1342 needs --data-dir (recorded staged session data)")
        added += record(args.ledger, args.trial, args.session, "STAGED_REPLAY",
                        from_staged(args.data_dir, args.session, spec["variants"]))
    print(f"recorded {added} rows ({LABEL})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
