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
* T-2770 (owner 5 Nov 2026): the strategy matrix's PROMISING NIFTY BANK Supertrend(7,4) flip on 30-minute bars, ATM,
  exit on the opposite flip or the plan exit: a forward PAPER-only research idea type (layer MODELLED), recorded through
  the matrix engine from the backtest cache; indicators warm up on the trial's own sessions only. It never makes a card
  and is never "ready to take" (T-2688 watch only).
A trial with ``sessions`` stops recording after that many forward sessions (its report says complete).

T-1342 / T-1350 / T-2347 (found 6 Nov 2026): every staged row from 26 Oct was n = 0 because the replay read folders no
live volume has, and "no input" looked exactly like "no trade". A staged trial now records only with the session's bars
in hand (STAGED_NO_INPUT: no row, the job exits 2) and each row carries ``replay`` (symbols, ideas). An n = 0 row without
it is VOID: it counts for nothing and does not block the session. ``recompute`` re-runs the staged trials of a past
session from recorded bars, today's rules and costs; those rows say ``recomputed`` and the report counts them apart.

Ledger: one append-only JSONL file (--ledger, under the replay data root); one row per trial x session x layer x
variant, recorded once (a re-run of a session adds nothing). Report: per variant sessions, trades, net Rs per trade, and
the per-session paired difference against the trial's first variant (session bootstrap, backtest.tools.study_common).

    python -m backtest.tools.forward_paper_trial record --trial T-1839 --session 2026-10-26 --ledger L \\
        --candidates cand_real.jsonl.gz cand_model.jsonl.gz
    python -m backtest.tools.forward_paper_trial record --trial T-1342 --session 2026-10-26 --ledger L --data-dir D
    python -m backtest.tools.forward_paper_trial report --ledger L
    python -m backtest.tools.forward_paper_trial nightly --session 2026-10-26     # T-1922: the batch job
    python -m backtest.tools.forward_paper_trial recompute --session 2026-11-02   # staged trials, labelled recomputed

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
from shared.contracts.money import rupees   # T-2976: the one money formatter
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
    # T-2770 (owner 5 Nov): the T-2642 matrix's PROMISING NIFTY BANK Supertrend(7,4) flip on 30-minute bars (selection
    # +0.18 R, out of sample +0.05 R per trade, interval spans 0): a forward PAPER-only research idea type, ATM, exit on
    # the opposite flip or at the plan exit (15:15, shared.session). Never a card, never "ready to take" (T-2688).
    "T-2770": {"start": "2026-11-05", "kind": "matrix", "study": "backtest.tools.strategy_matrix_study",
               "root": "BANKNIFTY", "variant": ("ST", "30m", (7, 4)),
               "variants": ["NIFTY BANK|ST(7,4)|30m"]},
}
# The staged-rule variants (staged_activation_study.run_variant ``overrides`` / ``managed``). LIVE_RULE = ideas.yaml as
# the live engine runs it (cancel_premium_below_stop false, cost share 15 %), labelled t1_or_stop.
RULE_VARIANTS = {
    "LIVE_RULE": {"overrides": {}, "managed": False},
    "CANCEL_BELOW_STOP": {"overrides": {"cancel_premium_below_stop": True}, "managed": False},
    "MANAGED_EXIT_COST_CAP_10": {"overrides": {"loss_filters": {"cost_share": {"enabled": True, "max_pct": 10.0}}},
                                 "managed": True},
}
STAGED_KINDS = {"staged", "staged_rule"}
STAGED_NO_INPUT = "no input: the session's underlying bars are not in the replay data"


def void_row(row: dict) -> bool:
    """A staged row that proves nothing: n = 0 recorded before rows carried ``replay`` (the replay saw no symbol)."""
    return TRIALS.get(row.get("trial"), {}).get("kind") in STAGED_KINDS and not row.get("n") and "replay" not in row


def staged_input(root: Path, session: str) -> dict:
    """What the staged replay has for ``session``: {symbols, session_bars} (backtest.tools.staged_activation_study)."""
    from backtest.tools import staged_activation_study as sas
    return sas.replay_input(Path(root), date.fromisoformat(session))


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


def matrix_session(d, spec: dict, session: str, pricer, times: dict, params: dict) -> list[dict] | None:
    """T-2770: the trial variant's priced trade(s) of ``session`` through the strategy matrix engine on bars ``d`` (the
    trial's own forward sessions only: indicators warm up from its start, never on earlier sessions); None when the
    session has no bars yet or a signal could not be priced (recorded on a later night, never as an empty session)."""
    from backtest.tools import strategy_matrix_study as sm
    day = date.fromisoformat(session)
    if day not in d.days:
        return None
    k = d.days.index(day)
    v = sm.Variant(*spec["variant"])
    sigs = [s for s in sm.signals(d, v, params) if d.sess[s.i] == k]
    rows = sm.walk_rows(d, v, sigs, params, times, pricer)
    inside = [s for s in sigs if times["from"] <= d.close_time(s.i) <= times["until"]]
    if inside and not rows:
        return None
    return rows


def from_matrix(root: Path, session: str, spec: dict) -> dict[str, list[float]] | None:
    """Net rupees (1 lot, after costs, MODELLED premium) of the session's trade per variant; None = not recordable."""
    from backtest.core import engine, load_config
    from backtest.core.data import Cache
    from backtest.tools import strategy_matrix_study as sm
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    pre = sm.load_prereg()
    p = pre["params"]
    config = load_config()
    cache = Cache(Path(root), config)
    ctx = engine.Context(config, cache)
    symbol = INDEX_SPOT_NAMES[spec["root"]]
    bars = cache.bars("5minute", symbol)
    keep = {b.ts.date().isoformat() for b in bars if spec["start"] <= b.ts.date().isoformat() <= session}
    d = sm.build_data(bars, keep, pre["data"]["min_session_bars"])
    if not d.ts:
        return None
    underlying = spec["root"]
    entry_from, entry_until, exit_by = sm.session_times()
    times = {"from": sm.hm(entry_from), "until": sm.hm(entry_until), "exit_by": sm.hm(exit_by),
             "cut": sm.hm(p["owner"]["last_entry"])}
    rows = matrix_session(d, spec, session, sm.Pricer(ctx, underlying, symbol), times, p)
    return None if rows is None else {spec["variants"][0]: [float(r["net_rupees"]) for r in rows]}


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
    out = {"trial": trial, "session": session, "label": LABEL, "ideas_compared": len(runs[base]),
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
                        f"{rupees(pair['dropped_net'], signed=True)} (1 lot each), {pair['dropped_t1']} reached T1.")
    return out


def record(ledger: Path, trial: str, session: str, layer: str, nets: dict[str, list[float]],
           extra: dict | None = None) -> int:
    """Append one row per variant for a forward session (idempotent; a void row does not count as recorded). ``extra``:
    fields every row carries (``replay``, ``recomputed``). Returns rows added."""
    from backtest.trial_ledger import append_jsonl, read_rows
    check_forward(trial, session)
    ledger = Path(ledger)
    seen = {(r.get("trial"), r.get("session"), r.get("layer"), r.get("variant")) for r in read_rows(ledger)
            if not void_row(r)}
    rows = [{"trial": trial, "session": session, "layer": layer, "variant": v, "n": len(x),
             "net_total": round(sum(x), 2), "nets": [round(n, 2) for n in x], "label": LABEL,
             **(extra or {})}
            for v, x in nets.items() if (trial, session, layer, v) not in seen]
    if rows:
        append_jsonl(ledger, rows)
    return len(rows)


def report(ledger: Path) -> dict:
    from backtest.trial_ledger import read_rows
    from backtest.tools.study_common import _paired_bootstrap
    every = [r for r in read_rows(Path(ledger)) if r.get("trial") in TRIALS]
    rows = [r for r in every if not void_row(r)]
    out = {"label": LABEL, "trials": {}}
    for trial, spec in TRIALS.items():
        mine = [r for r in rows if r["trial"] == trial]
        layers = sorted({r["layer"] for r in mine})
        block = {"start": spec["start"], "layers": {}, "sessions_planned": spec.get("sessions"),
                 "sessions_recorded": len({r["session"] for r in mine}),
                 "sessions_recomputed": len({r["session"] for r in mine if r.get("recomputed")}),
                 "sessions_void": len({r["session"] for r in every if r["trial"] == trial and void_row(r)}
                                      - {r["session"] for r in mine})}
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
    done = {r.get("session") for r in read_rows(Path(ledger)) if r.get("trial") == trial and not void_row(r)}
    return session not in done and len(done) >= int(limit)


def nightly(session: str, root: Path, extract: Callable | None = None, record_candidates: Callable | None = None,
            staged: Callable = from_staged, rules: Callable = rule_runs, matrix: Callable = from_matrix,
            recomputed: bool = False) -> dict:
    """T-1922: record the pre-registered trials for one finished session (idempotent). Returns rows added per trial.
    T-1350 / T-2347: a staged-rule trial also writes the day's comparison to <root>/forward_trials/<session>/
    daily_<trial>.json (the owner's daily report). ``recomputed``: the staged trials only, rows labelled so."""
    root = Path(root)
    work, ledger = root / "forward_trials" / session, root / "forward_trials" / "ledger.jsonl"
    added: dict[str, int | str] = {}
    memo: dict = {}
    replay: dict | None = None
    for trial, spec in TRIALS.items():
        if recomputed and spec["kind"] not in STAGED_KINDS:
            continue
        if session < spec["start"]:
            added[trial] = "not started"
            continue
        if complete(ledger, trial, session):
            added[trial] = f"complete ({spec['sessions']} sessions)"
            continue
        if spec["kind"] in STAGED_KINDS:
            replay = replay if replay is not None else staged_input(root, session)
            if not (replay["symbols"] and replay["session_bars"]):
                added[trial] = STAGED_NO_INPUT
                continue
        extra = {"replay": replay, **({"recomputed": True} if recomputed else {})}
        if spec["kind"] == "staged_rule":
            runs = rules(root, session, spec["variants"], memo)
            shown = {**extra, "replay": {**replay, "ideas": len(runs[spec["variants"][0]])}}
            added[trial] = record(ledger, trial, session, "STAGED_REPLAY", rule_nets(trial, runs), shown)
            work.mkdir(parents=True, exist_ok=True)
            (work / f"daily_{trial}.json").write_text(json.dumps({**daily_comparison(trial, session, runs),
                                                                  **({"recomputed": True} if recomputed else {})},
                                                                 indent=1), encoding="utf-8")
            continue
        if spec["kind"] == "matrix":
            nets = matrix(root, session, spec)
            added[trial] = "waiting for the session's bars" if nets is None else record(
                ledger, trial, session, "MODELLED", nets)
            continue
        if spec["kind"] == "candidates":
            if extract is None:
                from backtest.tools.target_exit_study import extract_candidates as extract
            paths = [work / "cand_real.jsonl.gz", work / "cand_model.jsonl.gz"]
            for layer, path in zip(("REAL_OPTION", "MODELLED"), paths):
                extract(layer, path, date.fromisoformat(session))
            added[trial] = (record_candidates or _record_candidates)(ledger, trial, session, paths, ["REAL_OPTION", "MODELLED"])
        else:
            added[trial] = record(ledger, trial, session, "STAGED_REPLAY", staged(root, session, spec["variants"]), extra)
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
    parser.add_argument("command", choices=["record", "report", "nightly", "recompute"])
    parser.add_argument("--ledger", type=Path)
    parser.add_argument("--trial", choices=sorted(TRIALS))
    parser.add_argument("--session")
    parser.add_argument("--candidates", nargs="*", type=Path, default=[])
    parser.add_argument("--data-dir", type=Path)
    args = parser.parse_args(argv)
    if args.command in ("nightly", "recompute"):
        if not args.session:
            parser.error(f"{args.command} needs --session")
        root = args.data_dir or default_root()
        if not Path(root).is_dir():
            print(f"no replay data root at {root}")
            return 2
        added = nightly(args.session, root, recomputed=args.command == "recompute")
        print(json.dumps({"session": args.session, "rows_added": added, "label": LABEL}))
        return 2 if STAGED_NO_INPUT in added.values() else 0   # a trial that could not run is a failed job, never n = 0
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
    elif spec["kind"] == "matrix":
        nets = from_matrix(args.data_dir or default_root(), args.session, spec)
        added += 0 if nets is None else record(args.ledger, args.trial, args.session, "MODELLED", nets)
    else:
        if not args.data_dir:
            parser.error("T-1342 needs --data-dir (recorded staged session data)")
        added += record(args.ledger, args.trial, args.session, "STAGED_REPLAY",
                        from_staged(args.data_dir, args.session, spec["variants"]))
    print(f"recorded {added} rows ({LABEL})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
