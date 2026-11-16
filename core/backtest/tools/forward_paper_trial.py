"""FORWARD paper trials of pre-registered variants, labelled PAPER TRIAL.

Only sessions from a trial's ``start`` (the first session after the owner's yes) are ever recorded, so every result is
out of sample by construction; earlier sessions are refused. Nothing here changes a live rule, an approval, a size or an
order: the variants run in the replay tools on recorded data, and the result is a report for the owner's decision.

* T-2770 (owner 5 Nov 2026): the strategy matrix's PROMISING NIFTY BANK Supertrend(7,4) flip on 30-minute bars, ATM,
  exit on the opposite flip or the plan exit: a forward PAPER-only research idea type (layer MODELLED), recorded through
  the matrix engine from the backtest cache; indicators warm up on the trial's own sessions only. It never makes a card
  and is never "ready to take" (T-2688 watch only).
A trial with ``sessions`` stops recording after that many forward sessions (its report says complete).

Ledger: one append-only JSONL file (--ledger, under the replay data root); one row per trial x session x layer x
variant, recorded once (a re-run of a session adds nothing). Report: per variant sessions, trades, net Rs per trade, and
the per-session paired difference against the trial's first variant (session bootstrap, backtest.tools.study_common).

    python -m backtest.tools.forward_paper_trial record --trial T-2770 --session 2026-11-05 --ledger L
    python -m backtest.tools.forward_paper_trial report --ledger L
    python -m backtest.tools.forward_paper_trial nightly --session 2026-11-05     # the batch job

Nightly (core/config/batches.yaml job ``forward_paper_trial``, after the session's bars are final): every trial for one
session from the replay data root (MIA_BACKTEST_DATA_DIR, else core/replay_lab/data); the ledger is
<root>/forward_trials/ledger.jsonl. A session before a trial's start records nothing for it.
"""
from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2508: the data keeps its folder (core/replay_lab/data)

LABEL = "PAPER TRIAL / SIMULATED: forward sessions only; never a live rule, approval, size or order"
TRIALS = {
    # T-2770 (owner 5 Nov): the T-2642 matrix's PROMISING NIFTY BANK Supertrend(7,4) flip on 30-minute bars (selection
    # +0.18 R, out of sample +0.05 R per trade, interval spans 0): a forward PAPER-only research idea type, ATM, exit on
    # the opposite flip or at the plan exit (15:15, shared.session). Never a card, never "ready to take" (T-2688).
    "T-2770": {"start": "2026-11-05", "kind": "matrix", "study": "backtest.tools.strategy_matrix_study",
               "root": "BANKNIFTY", "variant": ("ST", "30m", (7, 4)),
               "variants": ["NIFTY BANK|ST(7,4)|30m"]},
    # CUSTOM v1 (owner 16 Nov 2026 night; core/backtest/studies/custom_v1_forward_trial_preregistration.json): only the
    # cells that graded SMALL EDGE or better out of sample in the purged walk-forward on development sessions, frozen;
    # PAPER ONLY, never an alert, a card's Ready state, an approval, a size or an order.
    "CUSTOM-V1": {"start": "2026-11-17", "kind": "custom",
                  "cells": {"NIFTY|PE": {"rule": "CUSTOM_IDX|k=1.0|s=FO.open+60m|t=em", "iv": "any"}},
                  "variants": ["NIFTY|PE"]},
}
def check_forward(trial: str, session: str) -> None:
    if trial not in TRIALS:
        raise ValueError(f"unknown trial {trial}; pre-registered: {sorted(TRIALS)}")
    if session < TRIALS[trial]["start"]:
        raise ValueError(f"{trial} is forward only: {session} is before its start {TRIALS[trial]['start']}")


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


def from_custom(root: Path, session: str, spec: dict) -> dict[str, list[float]] | None:
    """CUSTOM v1 (custom_v1_forward_trial_preregistration.json): each frozen cell's trade of ``session`` on the
    index's 1-minute bars (the norms and the volatility forecast warm up on the 40 sessions before it: inputs, never
    results), priced as the MODELLED ATM option through the rules test program's corrected cost model. Net rupees per
    lot per cell; a cell without a trigger records an empty list (the session still counts); None = no bars yet."""
    from backtest.core import engine, load_config
    from backtest.core.data import Cache
    from backtest.tools import custom_family as cf
    from backtest.tools import rules_test_program as rtp
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    config = load_config()
    cache = Cache(Path(root), config)
    ctx = engine.Context(config, cache)
    out: dict[str, list[float]] = {}
    for cell, p in spec["cells"].items():
        index, side = cell.split("|")
        m1 = cache.bars("minute", INDEX_SPOT_NAMES[index])
        keep = sorted({b.ts.date().isoformat() for b in m1 if b.ts.date().isoformat() <= session})[-41:]
        if not keep or keep[-1] != session:
            return None
        days = rtp.build_days([b for b in m1 if b.ts.date().isoformat() in set(keep)], set(keep))
        if not days or days[-1].day.isoformat() != session:
            return None
        trend = rtp.Trend15(days)
        sigs = [s for s in cf.signals_for_rule(p["rule"], days, index, trend)
                if s.day.isoformat() == session and s.side == side]
        calendar = sorted({b.ts.date() for b in m1})
        model = rtp.OptionModel(ctx, index, INDEX_SPOT_NAMES[index], calendar)
        nets = []
        for s in sigs:
            row = model.price(s, days[-1], models=("base",))
            if row.get("state") == "PRICED" and cf.iv_ok(row, p["iv"]) and row["base"].get("net") is not None:
                nets.append(float(row["base"]["net"]))
        out[cell] = nets
    return out


def record(ledger: Path, trial: str, session: str, layer: str, nets: dict[str, list[float]],
           extra: dict | None = None) -> int:
    """Append one row per variant for a forward session (idempotent). ``extra``: fields every row carries. Returns rows
    added."""
    from backtest.trial_ledger import append_jsonl, read_rows
    check_forward(trial, session)
    ledger = Path(ledger)
    seen = {(r.get("trial"), r.get("session"), r.get("layer"), r.get("variant")) for r in read_rows(ledger)}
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


def nightly(session: str, root: Path, matrix: Callable = from_matrix, custom: Callable = from_custom) -> dict:
    """Record the pre-registered trials for one finished session (idempotent). Returns rows added per trial."""
    root = Path(root)
    ledger = root / "forward_trials" / "ledger.jsonl"
    added: dict[str, int | str] = {}
    for trial, spec in TRIALS.items():
        if session < spec["start"]:
            added[trial] = "not started"
            continue
        if complete(ledger, trial, session):
            added[trial] = f"complete ({spec['sessions']} sessions)"
            continue
        nets = (custom if spec.get("kind") == "custom" else matrix)(root, session, spec)
        added[trial] = "waiting for the session's bars" if nets is None else record(
            ledger, trial, session, "MODELLED", nets)
    return added


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["record", "report", "nightly"])
    parser.add_argument("--ledger", type=Path)
    parser.add_argument("--trial", choices=sorted(TRIALS))
    parser.add_argument("--session")
    parser.add_argument("--data-dir", type=Path)
    args = parser.parse_args(argv)
    if args.command == "nightly":
        if not args.session:
            parser.error("nightly needs --session")
        root = args.data_dir or default_root()
        if not Path(root).is_dir():
            print(f"no replay data root at {root}")
            return 2
        added = nightly(args.session, root)
        print(json.dumps({"session": args.session, "rows_added": added, "label": LABEL}))
        return 0
    if not args.ledger:
        parser.error(f"{args.command} needs --ledger")
    if args.command == "report":
        print(json.dumps(report(args.ledger), indent=1))
        return 0
    if not args.trial or not args.session:
        parser.error("record needs --trial and --session")
    check_forward(args.trial, args.session)
    spec = TRIALS[args.trial]
    nets = (from_custom if spec.get("kind") == "custom" else from_matrix)(args.data_dir or default_root(), args.session, spec)
    added = 0 if nets is None else record(args.ledger, args.trial, args.session, "MODELLED", nets)
    print(f"recorded {added} rows ({LABEL})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
