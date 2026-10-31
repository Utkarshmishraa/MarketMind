"""T-1342 / T-1839 (owner approved 25 Oct 2026): FORWARD paper trials of pre-registered variants, labelled PAPER TRIAL.

Only sessions from a trial's ``start`` (the first session after the owner's yes) are ever recorded, so every result is
out of sample by construction; earlier sessions are refused. Nothing here changes a live rule, an approval, a size or an
order: the variants run in the replay tools on recorded data, and the result is a report for the owner's decision.

* T-1839: T1 raised to >= 1.0R and hold to the 15:15 session exit (backtest.tools.payoff_shape_study, T-1590 modelled
  +17 per idea, not proven) on the target_exit_study candidates of each new session (one layer per candidates file;
  REAL_OPTION and MODELLED never mixed);
* T-1342: staged activation on a closed 5-minute bar beyond the recent range and the compression filter
  (backtest.tools.staged_activation_study variants) on each new recorded session.
* T-1350 (owner 30 Oct 2026 07:05: 10 more sessions, a DAILY comparison, then decide; the switch stays OFF live):
  cancel a pending staged idea whose premium closes at / below its stop before entry (ideas.yaml
  staged.cancel_premium_below_stop) against the live rule. The daily report lists every idea the rule would have
  cancelled with what the live rule made on it.
* T-2347 (docs/reviews/2026-10-30-strategy-research.md C1, a near miss: paper only): STAGED_BREAKDOWN PE with the
  managed exit (half at T1, rest stop at entry, 2 x T1-distance target, flat by the plan exit) and a 10 % cost-share cap
  against the live rule, 40 sessions, compared daily.
A trial with ``sessions`` stops recording after that many forward sessions (its report says complete).

Ledger: one append-only JSONL file (--ledger, under the replay data root); one row per trial x session x layer x
variant, recorded once (a re-run of a session adds nothing). Report: per variant sessions, trades, net Rs per trade, and
the per-session paired difference against the trial's first variant (session bootstrap, backtest.tools.study_common).

    python -m backtest.tools.forward_paper_trial record --trial T-1839 --session 2026-10-26 --ledger L \\
        --candidates cand_real.jsonl.gz cand_model.jsonl.gz
    python -m backtest.tools.forward_paper_trial record --trial T-1342 --session 2026-10-26 --ledger L --data-dir D
    python -m backtest.tools.forward_paper_trial report --ledger L
    python -m backtest.tools.forward_paper_trial nightly --session 2026-10-26     # T-1922: the batch job

Nightly (T-1922, core/config/batches.yaml job ``forward_paper_trial``, a night job after the session's bars are final):
both trials for one session from the replay data root (MIA_BACKTEST_DATA_DIR, else core/replay_lab/data): the T-1839
candidates are extracted for that session into <root>/forward_trials/<session>/, the T-1342 staged replay reads the
root; the ledger is <root>/forward_trials/ledger.jsonl. A session before a trial's start records nothing for it.
"""
from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Iterable
from datetime import date
from pathlib import Path
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2508: the data keeps its folder (core/replay_lab/data)

LABEL = "PAPER TRIAL / SIMULATED: forward sessions only; never a live rule, approval, size or order"
TRIALS = {
    "T-1839": {"start": "2026-10-26", "kind": "candidates", "study": "backtest.tools.payoff_shape_study",
               "variants": ["B0 live rules", "R1 T1 raised to 1.0R", "H2 static stop or 15:15 exit"]},
    "T-1342": {"start": "2026-10-26", "kind": "staged", "study": "backtest.tools.staged_activation_study",
               "variants": ["CURRENT", "A_close_beyond_range", "B_compression"]},
    "T-1350": {"start": "2026-10-30", "sessions": 10, "kind": "staged_rule",
               "study": "backtest.tools.staged_activation_study", "variants": ["LIVE_RULE", "CANCEL_BELOW_STOP"]},
    "T-2347": {"start": "2026-10-30", "sessions": 40, "kind": "staged_rule",
               "study": "backtest.tools.staged_activation_study", "families": ["STAGED_BREAKDOWN"],
               "variants": ["LIVE_RULE", "MANAGED_EXIT_COST_CAP_10"]},
}
# The staged-rule variants (staged_activation_study.run_variant ``overrides`` / ``managed``). LIVE_RULE = ideas.yaml as
# the live engine runs it (cancel_premium_below_stop false, cost share 15 %), labelled t1_or_stop.
RULE_VARIANTS = {
    "LIVE_RULE": {"overrides": {}, "managed": False},
    "CANCEL_BELOW_STOP": {"overrides": {"cancel_premium_below_stop": True}, "managed": False},
    "MANAGED_EXIT_COST_CAP_10": {"overrides": {"loss_filters": {"cost_share": {"enabled": True, "max_pct": 10.0}}},
                                 "managed": True},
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
    from backtest.tools import staged_activation_study as sas
    day = [date.fromisoformat(session)]
    return {v: [float(t["net"]) for t in sas.run_variant(day, Path(data_dir), sas.VARIANTS[v])
                if t.get("entered") and t.get("net") is not None] for v in variants}


def rule_runs(data_dir: Path, session: str, variants: list[str], memo: dict | None = None) -> dict[str, list[dict]]:
    """The staged engine once per RULE_VARIANTS entry on ``session`` (rows of staged_activation_study.run_variant),
    memoised in ``memo`` so two trials that share a variant run it once."""
    from backtest.tools import staged_activation_study as sas
    memo = memo if memo is not None else {}
    day = [date.fromisoformat(session)]
    for v in variants:
        if v not in memo:
            spec = RULE_VARIANTS[v]
            memo[v] = sas.run_variant(day, Path(data_dir), {}, overrides=spec["overrides"], managed=spec["managed"])
    return {v: memo[v] for v in variants}


def rule_nets(trial: str, runs: dict[str, list[dict]]) -> dict[str, list[float]]:
    """Net Rs per entered trade per variant of a staged-rule trial (the managed variant scores ``managed_net``)."""
    families = set(TRIALS[trial].get("families") or [])
    out = {}
    for v, rows in runs.items():
        key = "managed_net" if RULE_VARIANTS[v]["managed"] else "net"
        out[v] = [float(r[key]) for r in rows if r["entered"] and r.get(key) is not None
                  and (not families or r["family"] in families)]
    return out


def daily_comparison(trial: str, session: str, runs: dict[str, list[dict]]) -> dict:
    """The owner's DAILY comparison of one session (PAPER TRIAL / SIMULATED). T-1350: every idea the cancel rule would
    have cancelled (entered under the live rule, not under the rule) with what the live rule made on it, and ideas the
    rule entered differently. T-2347: trades and net of the live rule vs the trial (PE only)."""
    nets = rule_nets(trial, runs)
    base, cand = TRIALS[trial]["variants"]
    out = {"trial": trial, "session": session, "label": LABEL,
           "variants": {v: {"trades": len(x), "net_total": round(sum(x), 2)} for v, x in nets.items()},
           "difference_vs_live_rule": round(sum(nets[cand]) - sum(nets[base]), 2)}
    if trial == "T-1350":
        from backtest.tools.staged_activation_study import paired
        pair = paired(runs[base], runs[cand])
        out["cancelled_by_rule"] = pair["dropped"]
        out["live_rule_net_of_cancelled"] = pair["dropped_net"]
        out["cancelled_that_reached_t1"] = pair["dropped_t1"]
        out["entered_only_under_rule"] = pair["added"]
        out["plain"] = (f"{len(pair['dropped'])} idea(s) would have been cancelled; under the live rule they made "
                        f"Rs {pair['dropped_net']:+,.0f} (1 lot each), {pair['dropped_t1']} reached T1.")
    return out


def record(ledger: Path, trial: str, session: str, layer: str, nets: dict[str, list[float]]) -> int:
    """Append one row per variant for a forward session (idempotent). Returns rows added."""
    from backtest.trial_ledger import append_jsonl, read_rows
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
    from backtest.trial_ledger import read_rows
    from backtest.tools.study_common import _paired_bootstrap
    rows = [r for r in read_rows(Path(ledger)) if r.get("trial") in TRIALS]
    out = {"label": LABEL, "trials": {}}
    for trial, spec in TRIALS.items():
        mine = [r for r in rows if r["trial"] == trial]
        layers = sorted({r["layer"] for r in mine})
        block = {"start": spec["start"], "layers": {}, "sessions_planned": spec.get("sessions"),
                 "sessions_recorded": len({r["session"] for r in mine})}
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


def default_root() -> Path:
    """The replay data root the nightly job reads: MIA_BACKTEST_DATA_DIR, else core/replay_lab/data."""
    import os
    env = os.getenv("MIA_BACKTEST_DATA_DIR", "").strip()
    return Path(env) if env else BACKTEST_DATA_DIR


def complete(ledger: Path, trial: str, session: str) -> bool:
    """A trial with ``sessions`` has recorded that many forward sessions before ``session`` (it records no more)."""
    from backtest.trial_ledger import read_rows
    limit = TRIALS[trial].get("sessions")
    if not limit:
        return False
    done = {r.get("session") for r in read_rows(Path(ledger)) if r.get("trial") == trial}
    return session not in done and len(done) >= int(limit)


def nightly(session: str, root: Path, extract: Callable | None = None, record_candidates: Callable | None = None,
            staged: Callable = from_staged, rules: Callable = rule_runs) -> dict:
    """T-1922: record the pre-registered trials for one finished session (idempotent). Returns rows added per trial.
    T-1350 / T-2347: a staged-rule trial also writes the day's comparison to <root>/forward_trials/<session>/
    daily_<trial>.json (the owner's daily report)."""
    root = Path(root)
    work, ledger = root / "forward_trials" / session, root / "forward_trials" / "ledger.jsonl"
    added: dict[str, int | str] = {}
    memo: dict = {}
    for trial, spec in TRIALS.items():
        if session < spec["start"]:
            added[trial] = "not started"
            continue
        if complete(ledger, trial, session):
            added[trial] = f"complete ({spec['sessions']} sessions)"
            continue
        if spec["kind"] == "staged_rule":
            runs = rules(root, session, spec["variants"], memo)
            added[trial] = record(ledger, trial, session, "STAGED_REPLAY", rule_nets(trial, runs))
            work.mkdir(parents=True, exist_ok=True)
            (work / f"daily_{trial}.json").write_text(json.dumps(daily_comparison(trial, session, runs), indent=1),
                                                      encoding="utf-8")
            continue
        if spec["kind"] == "candidates":
            if extract is None:
                from backtest.tools.target_exit_study import extract_candidates as extract
            paths = [work / "cand_real.jsonl.gz", work / "cand_model.jsonl.gz"]
            for layer, path in zip(("REAL_OPTION", "MODELLED"), paths):
                extract(layer, path, date.fromisoformat(session))
            added[trial] = (record_candidates or _record_candidates)(ledger, trial, session, paths, ["REAL_OPTION", "MODELLED"])
        else:
            added[trial] = record(ledger, trial, session, "STAGED_REPLAY", staged(root, session, spec["variants"]))
    return added


def _record_candidates(ledger: Path, trial: str, session: str, paths: list[Path], layers: list[str] | None = None) -> int:
    """Record a candidates trial from candidate files; ``layers`` names each file's layer when the file may be empty
    (a session with no activated idea records n=0 rows, never a row without a layer)."""
    from backtest.tools import payoff_shape_study as pss
    from backtest.tools.target_exit_study import iter_candidates, scan, study_config
    params, costs_cfg, _ = study_config()
    fns = {k: f for k, f in pss.variant_functions(params, costs_cfg).items() if k in TRIALS[trial]["variants"]}
    return sum(record(ledger, trial, session, scan(p)["layer"] or (layers[i] if layers else None),
                      from_candidates(iter_candidates(p), session, fns)) for i, p in enumerate(paths))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["record", "report", "nightly"])
    parser.add_argument("--ledger", type=Path)
    parser.add_argument("--trial", choices=sorted(TRIALS))
    parser.add_argument("--session")
    parser.add_argument("--candidates", nargs="*", type=Path, default=[])
    parser.add_argument("--data-dir", type=Path)
    args = parser.parse_args(argv)
    if args.command == "nightly":
        if not args.session:
            parser.error("nightly needs --session")
        root = args.data_dir or default_root()
        if not Path(root).is_dir():
            print(f"no replay data root at {root}")
            return 2
        print(json.dumps({"session": args.session, "rows_added": nightly(args.session, root), "label": LABEL}))
        return 0
    if not args.ledger:
        parser.error(f"{args.command} needs --ledger")
    if args.command == "report":
        print(json.dumps(report(args.ledger), indent=1))
        return 0
    if not args.trial or not args.session:
        parser.error("record needs --trial and --session")
    check_forward(args.trial, args.session)
    spec, added = TRIALS[args.trial], 0
    if spec["kind"] == "candidates":
        added += _record_candidates(args.ledger, args.trial, args.session, args.candidates)
    elif spec["kind"] == "staged_rule":
        if not args.data_dir:
            parser.error(f"{args.trial} needs --data-dir (recorded staged session data)")
        runs = rule_runs(args.data_dir, args.session, spec["variants"])
        added += record(args.ledger, args.trial, args.session, "STAGED_REPLAY", rule_nets(args.trial, runs))
        print(json.dumps(daily_comparison(args.trial, args.session, runs), indent=1))
    else:
        if not args.data_dir:
            parser.error("T-1342 needs --data-dir (recorded staged session data)")
        added += record(args.ledger, args.trial, args.session, "STAGED_REPLAY",
                        from_staged(args.data_dir, args.session, spec["variants"]))
    print(f"recorded {added} rows ({LABEL})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
