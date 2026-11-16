"""The thin entry point of the quant engine: nightly research calls ``analyse_outcomes`` on a strategy's recorded
outcomes; ``python -m backtest.quant`` prints the same in plain words. Every output is labelled SIMULATED (or MODEL)
and never gates, sizes or approves an alert.

    python -m backtest.quant risk --file outcomes.jsonl --capital 200000 --seed 7 [--paths 10000] [--horizon 250]
        [--daily-loss-limit 5000] [--capital-limit 40000] [--ruin-threshold 0.5] [--extra-cost 20 --extra-cost 40]
        [--value-key net] [--session-key session] [--benchmark 0] [--save <folder>]
    python -m backtest.quant jump --file day_bars.json [--bootstrap 30] [--seed 7]
    python -m backtest.quant first-passage --file option_bars.json --entry 100 --stop 80 --target 130 --hold 12 --seed 7
    python -m backtest.quant profile --file bars.json --minutes 5 [--min-obs 30]
Input files: a JSON list of objects, JSON lines or CSV with a header.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path
from typing import Sequence

from backtest.quant import LABEL
from backtest.quant import montecarlo as mc
from backtest.quant import permutation, risk, runs


def analyse_outcomes(outcomes: Sequence[dict], *, capital: float, seed: int, n_paths: int = 10000,
                     horizon: int | None = None, value_key: str = "net", session_key: str | None = "session",
                     daily_loss_limit: float | None = None, capital_limit: float | None = None,
                     ruin_threshold: float | None = None, benchmark=0.0, extra_costs: Sequence[float] = (),
                     scheme: str = "stationary", block: float | None = None, min_units: int = 30,
                     tries_counted: int | None = None, save_to: str | Path | None = None) -> dict:
    """Risk over simulated paths of the recorded NET outcomes, a block sign-flip test against ``benchmark`` and the
    run record. Fewer than ``min_units`` recorded sessions (or trades without sessions) gives NOT ENOUGH DATA."""
    vals, sess = [], []
    for o in outcomes:
        v = o.get(value_key)
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(f):
            vals.append(f)
            sess.append(o.get(session_key) if session_key else None)
    sessions = sess if session_key and all(s is not None for s in sess) and vals else None
    units = len(set(map(str, sessions))) if sessions else len(vals)
    spec = {"capital": capital, "n_paths": n_paths, "horizon": horizon, "scheme": scheme, "block": block,
            "daily_loss_limit": daily_loss_limit, "capital_limit": capital_limit, "ruin_threshold": ruin_threshold,
            "benchmark": benchmark, "extra_costs": list(extra_costs), "value_key": value_key, "session_key": session_key}
    if units < min_units:
        with runs.RunClock() as clock:
            pass
        rec = runs.record(kind="RISK", spec=spec, seed=seed, n_paths=0, inputs=[vals, sess], clock=clock, conv=None,
                          status=runs.NOT_ENOUGH, tries_counted=tries_counted)
        return {"label": LABEL, "state": runs.NOT_ENOUGH, "units": units, "needed": min_units, "record": rec,
                "lines": [f"{LABEL}: not enough data ({units} recorded {'sessions' if sessions else 'trades'}, "
                          f"{min_units} needed); nothing simulated."]}
    with runs.RunClock() as clock:
        paths = mc.empirical(vals, sessions, n_paths=n_paths, horizon=horizon, seed=seed, scheme=scheme, block=block)
        figures = risk.strategy_risk(paths, capital=capital, daily_loss_limit=daily_loss_limit,
                                     capital_limit=capital_limit, ruin_threshold=ruin_threshold, extra_costs=extra_costs)
        test = permutation.sign_flip_test(vals, sessions, benchmark, seed=seed + 1)
        conv = runs.convergence(paths)
    rec = runs.record(kind="RISK", spec=spec, seed=seed, n_paths=n_paths, inputs=[vals, sess], clock=clock, conv=conv,
                      status=runs.validation_status(conv, units, min_units), tries_counted=tries_counted)
    if save_to:
        runs.save({**rec, "risk": figures, "permutation": test}, save_to)
    out = {"label": LABEL, "state": "OK", "units": units, "risk": figures, "permutation": test, "record": rec}
    out["lines"] = plain_words(out)
    return out


def _money(v) -> str:
    return "n/a" if v is None else f"Rs {v:,.0f}"


def _pct(p) -> str:
    return "n/a" if p is None else f"{100 * p:.1f}%"


def plain_words(result: dict) -> list[str]:
    r, t, rec = result["risk"], result["permutation"], result["record"]
    unit = "sessions" if r["unit"] == "session" else "trades"
    lines = [f"{LABEL} - {r['paths']:,} simulated paths of {r['horizon_steps']} {unit} from {result['units']} recorded "
             f"{unit} (seed {rec['seed']}, run {rec['run_id']}, {rec['validation_status']}). Not a forecast, never a gate.",
             f"Chance the period ends in profit: {_pct(r['p_profit']['p'])} (+/- {_pct(r['p_profit']['se'])}).",
             f"Typical result: mean {_money(r['return']['mean'])}, median {_money(r['return']['median'])}; "
             f"1 in 20 paths ends below {_money(r['return']['distribution']['q05'])}."]
    dd = r["max_drawdown"]["quantiles"]
    lines.append(f"Deepest fall from a peak: half the paths beyond {_money(dd['q50'])}, 1 in 20 beyond {_money(dd['q95'])}.")
    st = r["losing_streak"]["quantiles"]
    lines.append(f"Longest losing run: typically {st['q50']:.0f} {unit} in a row, 1 in 20 paths {st['q95']:.0f} or more.")
    for lvl, v in r["var_es"].items():
        lines.append(f"At {lvl}% confidence the period can lose {_money(v['horizon_var'])} (VaR); when worse, "
                     f"{_money(v['horizon_es'])} on average (expected shortfall).")
    if "p_daily_loss_limit_breach" in r:
        b = r["p_daily_loss_limit_breach"]
        lines.append(f"Chance of at least one session losing {_money(b['limit'])} or more: {_pct(b['p'])}.")
    if "p_capital_limit_breach" in r:
        b = r["p_capital_limit_breach"]
        lines.append(f"Chance the running loss reaches {_money(b['limit'])}: {_pct(b['p'])}.")
    if "risk_of_ruin" in r:
        b = r["risk_of_ruin"]
        lines.append(f"Chance equity falls to {_money(b['ruin_level'])} ({b['threshold']:.0%} of capital lost): {_pct(b['p'])}.")
    rc = r["recovery"]
    lines.append(f"Paths still below their old peak at the end: {_pct(rc['never_recovered']['p'])}; when recovered, "
                 f"median {rc['median_steps_when_recovered'] or 0:.0f} {unit} from the low.")
    for row in r.get("cost_sensitivity", []):
        lines.append(f"With {_money(row['extra_cost_per_trade'])} more cost per trade: mean {_money(row['mean'])}, "
                     f"chance of profit {_pct(row['p_profit'])}.")
    if t.get("p") is not None:
        lines.append(f"Is it luck? Block sign-flip test against the benchmark: p = {t['p']:.4f} "
                     f"({t['sessions']} {unit}, blocks of {t['block']}).")
    if rec.get("tries_counted") is not None:
        lines.append(f"Tries counted behind this strategy: {rec['tries_counted']}.")
    return lines


def read_rows(path: str | Path) -> list[dict]:
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    if p.suffix.lower() == ".csv":
        return list(csv.DictReader(text.splitlines()))
    s = text.lstrip()
    if s.startswith("["):
        return json.loads(s)
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _num_rows(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        row = dict(r)
        for k in ("open", "high", "low", "close"):
            if k in row and row[k] not in (None, ""):
                row[k] = float(row[k])
        out.append(row)
    return out


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m backtest.quant", description="SIMULATED research figures, never a gate")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("risk")
    r.add_argument("--file", required=True)
    r.add_argument("--capital", type=float, required=True)
    r.add_argument("--seed", type=int, required=True)
    r.add_argument("--paths", type=int, default=10000)
    r.add_argument("--horizon", type=int)
    r.add_argument("--daily-loss-limit", type=float)
    r.add_argument("--capital-limit", type=float)
    r.add_argument("--ruin-threshold", type=float)
    r.add_argument("--extra-cost", type=float, action="append", default=[])
    r.add_argument("--value-key", default="net")
    r.add_argument("--session-key", default="session")
    r.add_argument("--benchmark", type=float, default=0.0)
    r.add_argument("--tries", type=int)
    r.add_argument("--save")
    j = sub.add_parser("jump")
    j.add_argument("--file", required=True)
    j.add_argument("--bootstrap", type=int, default=0)
    j.add_argument("--seed", type=int, default=7)
    f = sub.add_parser("first-passage")
    f.add_argument("--file", required=True)
    for k in ("entry", "stop", "target"):
        f.add_argument(f"--{k}", type=float, required=True)
    f.add_argument("--hold", type=int, required=True)
    f.add_argument("--seed", type=int, required=True)
    f.add_argument("--paths", type=int, default=20000)
    pr = sub.add_parser("profile")
    pr.add_argument("--file", required=True)
    pr.add_argument("--minutes", type=int, required=True)
    pr.add_argument("--min-obs", type=int, default=30)
    a = ap.parse_args(argv)
    rows = read_rows(a.file)
    if a.cmd == "risk":
        res = analyse_outcomes(rows, capital=a.capital, seed=a.seed, n_paths=a.paths, horizon=a.horizon,
                               value_key=a.value_key, session_key=a.session_key or None,
                               daily_loss_limit=a.daily_loss_limit, capital_limit=a.capital_limit,
                               ruin_threshold=a.ruin_threshold, benchmark=a.benchmark, extra_costs=a.extra_cost,
                               tries_counted=a.tries, save_to=a.save)
        print("\n".join(res["lines"]))
    elif a.cmd == "jump":
        from backtest.quant.jump import calibrate
        res = calibrate(_num_rows(rows), bootstrap=a.bootstrap, seed=a.seed)
        print("MODEL - Merton jump-diffusion fitted from past returns (P measure). Not a forecast, never a gate.")
        for name, part in res["parts"].items():
            mle = part.get("mle") if isinstance(part, dict) else None
            if not mle or mle.get("state") != "OK":
                print(f"{name}: not enough data")
                continue
            p = mle["params"]
            print(f"{name}: {mle['n']} returns, confidence {mle['confidence']}; volatility {p['sigma']:.1%} a year, "
                  f"{p['lam']:.1f} jumps a year of average {p['m']:+.2%} (spread {p['s']:.2%}); "
                  f"{part['against_gbm']['verdict']}.")
    elif a.cmd == "first-passage":
        from backtest.quant.first_passage import target_before_stop
        res = target_before_stop(entry=a.entry, stop=a.stop, target=a.target, hold_bars=a.hold,
                                 option_bars=_num_rows(rows), n_paths=a.paths, seed=a.seed)
        if res["state"] != "OK":
            print(f"{LABEL}: {res['state'].lower()} ({res.get('history_bars', 0)} bars of premium history).")
        else:
            print(f"{LABEL} on the option premium path ({res['history_bars']} recorded bars, {res['paths']:,} paths): "
                  f"target first {_pct(res['p_target_first'])}, stop first {_pct(res['p_stop_first'])}, "
                  f"neither within {a.hold} bars {_pct(res['p_neither_in_hold'])}. Never a gate.")
    else:
        from backtest.quant.seasonality import profile
        res = profile(_num_rows(rows), minutes=a.minutes, min_obs=a.min_obs)
        print(f"MODEL - time-of-day profile, {res['sessions']} sessions, {a.minutes}-minute buckets:")
        for key, row in res["buckets"].items():
            if "median_range" in row:
                print(f"{key}: typical candle range {row['median_range']:.3%}, share of the day's variance "
                      f"{_pct(row['variance_share'])} ({row['sessions']} sessions, {row['confidence']})")
            else:
                print(f"{key}: not enough data ({row['sessions']} sessions)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
