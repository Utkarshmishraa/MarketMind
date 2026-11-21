"""The thin entry point of the quant engine: nightly research calls ``analyse_outcomes`` on a strategy's recorded
outcomes; ``python -m backtest.quant`` prints the same in plain words. Every output is labelled SIMULATED (or MODEL)
and never gates, sizes or approves an alert.

    python -m backtest.quant risk --file outcomes.jsonl --capital 200000 --seed 7 [--paths 10000] [--horizon 250]
        [--daily-loss-limit 5000] [--capital-limit 40000] [--ruin-threshold 0.5] [--extra-cost 20 --extra-cost 40]
        [--value-key net] [--session-key session] [--benchmark 0] [--save <folder>]
    python -m backtest.quant jump --file day_bars.json [--bootstrap 30] [--seed 7]
    python -m backtest.quant sizing --file outcomes.jsonl --seed 7 --base-fraction 0.005 [--value-key r] [--reps 1000]
        [--session-key session] [--trades 500] [--paths 5000] [--halt-drawdown 0.1 --pause-trades 20]
        (R per trade; T-4116, backtest.quant.growth)
    python -m backtest.quant first-passage --file option_bars.json --entry 100 --stop 80 --target 130 --hold 12 --seed 7
    python -m backtest.quant profile --file bars.json --minutes 5 [--min-obs 30]
    python -m backtest.quant price --forward 25000 --strike 25200 --days 7 --iv 0.14 --side CE [--rate 0.055]
        [--jump-rate 5 --jump-mean -0.02 --jump-sd 0.03]
    python -m backtest.quant surface --archive <market-data archive day folder> --symbol NIFTY --at 10:00
        [--min-oi 500] [--max-spread 0.10] [--save <data root>]
    python -m backtest.quant calibrate --archive <day folder> --symbol NIFTY --at 10:00 [--weight spread|vega]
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


def sizing_lines(rows: Sequence[dict], *, seed: int, base_fraction: float, value_key: str = "r",
                 session_key: str = "session", reps: int = 1000, n_trades: int = 500, n_paths: int = 5000,
                 halt_drawdown: float | None = None, pause_trades: int | None = None) -> list[str]:
    """Plain words for the growth-optimal fraction of a record of R multiples: its point value, the spread over resampled
    sessions, the ceiling, and a fixed-fraction against a doubling-after-a-loss simulation (the refused policy)."""
    from backtest.quant import growth
    vals, sess = [], []
    for o in rows:
        try:
            f = float(o.get(value_key))
        except (TypeError, ValueError):
            continue
        if math.isfinite(f):
            vals.append(f)
            sess.append(o.get(session_key) if session_key else None)
    if len(vals) < growth.MIN_TRADES:
        return [f"{LABEL}: not enough data ({len(vals)} trades with a numeric '{value_key}'); nothing simulated."]
    if not session_key or any(x is None for x in sess):
        sess = [str(i) for i in range(len(vals))]     # no sessions: every trade is its own unit
    spread = growth.fraction_spread(vals, sess, reps=reps, seed=seed)
    ceiling = growth.fraction_ceiling(vals, sess, reps=reps, seed=seed)
    lines = [f"{LABEL} - growth-optimal fraction of equity risked per 1 R, {len(vals)} trades in {spread['sessions']} "
             f"{spread['unit']}s: {_pct(spread['point'])} on the record as it stands."]
    if spread["p05"] is not None:
        lines.append(f"Over {reps} resamples of whole sessions it runs from {_pct(spread['p05'])} (5th) to "
                     f"{_pct(spread['p95'])} (95th), and is zero in {_pct(spread['share_zero'])} of them: a short record "
                     "does not pin it down.")
    lines.append(f"Ceiling, information only: {_pct(ceiling['fraction'])} (UNCALIBRATED: a quarter of the 25th percentile; "
                 "zero while the mean R is not positive). Never a gate or an order size.")
    for policy in growth.POLICIES:
        sim = growth.simulate_sizing(vals, policy, base_fraction=base_fraction, n_trades=n_trades, n_paths=n_paths,
                                     seed=seed)
        lines.append(f"{policy.replace('_', ' ')} from {_pct(base_fraction)}{' (refused policy)' if sim['refused_policy'] else ''}: "
                     f"{_pct(sim['p_end_below_start'])} end below the start, {_pct(sim['p_drawdown_over_half'])} draw down "
                     f"more than half, {_pct(sim['p_below_ruin_level'])} fall below {_pct(sim['ruin_level'])} of the start "
                     f"({n_trades} trades, {n_paths:,} paths).")
    if halt_drawdown is not None and pause_trades:
        sim = growth.simulate_drawdown_halt(vals, base_fraction=base_fraction, halt_drawdown=halt_drawdown,
                                            pause_trades=pause_trades, n_trades=n_trades, n_paths=n_paths, seed=seed)
        lines.append(f"fixed from {_pct(base_fraction)} with a drawdown stop (UNCALIBRATED: sit out {pause_trades} trades "
                     f"after a {_pct(halt_drawdown)} fall): {_pct(sim['p_drawdown_over_half'])} draw down more than half, "
                     f"{_pct(sim['share_of_trades_skipped'])} of trades sat out, {sim['halts_per_path']:.1f} halts a path, "
                     f"median end equity {sim['median_end_equity']:.2f}.")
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


def _snapshot_at(archive: str, symbol: str, at: str):
    """(captured instant, {expiry: chain}) of the first snapshot at or after HH:MM; (None, None) when there is none."""
    from datetime import datetime
    from backtest.quant.surface import load_archive
    day = load_archive(archive, symbol)
    for stamp in sorted(day):
        when = datetime.fromisoformat(stamp)
        if when.strftime("%H:%M") >= at:
            return when, day[stamp]
    return None, None


def _vp(v) -> str:
    return "n/a" if v is None else f"{100 * v:.2f}"


def _pricing_cli(a) -> int:
    import market_rates
    from shared.contracts import option_facts as of
    rate = a.rate if a.rate is not None else market_rates.risk_free_rate()
    if a.cmd == "price":
        from backtest.quant.pricing import MertonQ, price
        t = a.days / 365.0
        b76 = of.black76_price(a.forward, a.strike, t, a.iv, rate, a.side)
        disc = math.exp(-rate * t)
        print(f"MODEL - Black-76 on the forward {a.forward:g}, strike {a.strike:g} {a.side}, {a.days:g} days, IV "
              f"{100 * a.iv:.2f}%, rate {100 * rate:.2f}%: price {b76:.2f}; delta "
              f"{disc * of.bs_delta(a.forward, a.strike, t, a.iv, 0.0, a.side):.4f}, gamma "
              f"{disc * of.bs_gamma(a.forward, a.strike, t, a.iv, 0.0):.6f}, vega per vol point "
              f"{disc * of.bs_vega(a.forward, a.strike, t, a.iv, 0.0) / 100:.2f}, theta per day "
              f"{disc * of.bs_theta_per_day(a.forward, a.strike, t, a.iv, 0.0, a.side):.2f}. Never a gate.")
        if a.jump_rate > 0:
            law = MertonQ(a.iv, a.jump_rate, a.jump_mean, a.jump_sd)
            print(f"MODEL - Merton (implied-by-prices law: {a.jump_rate:g} jumps a year of mean {a.jump_mean:+.2%}, "
                  f"sd {a.jump_sd:.2%}, diffusion {a.iv:.2%}): price {price(law, a.forward, a.strike, t, rate, a.side):.2f}")
        return 0
    when, chain = _snapshot_at(a.archive, a.symbol, a.at)
    if chain is None:
        print(f"no {a.symbol} snapshot at or after {a.at} in {a.archive}")
        return 1
    from backtest.quant.surface import snapshot_surface, write_cache
    surf = snapshot_surface(chain, when, rate=rate, min_oi=a.min_oi, max_rel_spread=a.max_spread)
    if a.cmd == "surface":
        print(f"MODEL - {a.symbol} implied-volatility surface at {when.isoformat()} (Black-76 on the parity forward, "
              f"vol points). Never a gate.")
        for expiry, e in sorted(surf["expiries"].items()):
            if e.get("state") != "OK":
                print(f"{expiry}: NOT ENOUGH DATA ({e.get('reason') or str(e.get('fit', {}).get('points', 0)) + ' points'})")
                continue
            print(f"{expiry}: forward {e['forward']['forward']:.2f} ({e['years'] * 365:.2f} days), ATM {_vp(e['atm_iv'])}, "
                  f"RR25 {_vp(e['rr25'])}, BF25 {_vp(e['bf25'])}, {e['fit']['points']} points, fit error "
                  f"{e['fit']['rmse_vol_points']:.2f}")
        slope = surf["term"]["slope_per_30d"]
        print(f"term slope per 30 days: {'n/a' if slope is None else f'{slope:+.2f}'} vol points; 30-day ATM "
              f"{_vp(surf['term']['cm30_atm_iv'])}")
        if a.save:
            print(f"saved {write_cache(a.save, when.date().isoformat(), a.symbol, {'snapshots': {when.isoformat(): surf}})}")
        return 0
    from backtest.quant.pricing import calibrate_q
    from backtest.quant.surface import clean_quotes
    print(f"MODEL - Merton jump-diffusion implied by {a.symbol} option prices at {when.isoformat()} (Q, risk-neutral; "
          f"not odds of the real world). Never a gate.")
    for expiry, e in sorted(surf["expiries"].items()):
        if e.get("state") != "OK":
            print(f"{expiry}: NOT ENOUGH DATA")
            continue
        good, _ = clean_quotes(chain[expiry]["quotes"], max_rel_spread=a.max_spread, min_oi=a.min_oi)
        f = e["forward"]["forward"]
        otm = [q for q in good if (q["side"] == "CE") == (q["strike"] >= f)]
        res = calibrate_q(otm, forward=f, years=e["years"], rate=rate, atm_iv=e["atm_iv"], weight=a.weight)
        if res["state"] != "OK":
            print(f"{expiry}: NOT ENOUGH DATA ({res['quotes']} clean quotes)")
            continue
        p = res["law"]
        print(f"{expiry}: diffusion {p['sigma']:.2%}, {p['lam']:.2f} jumps a year of mean {p['m']:+.2%} (sd {p['s']:.2%}); "
              f"{res['quotes']} quotes, error Rs {res['rmse_rupees']:.2f} RMS ({res['rmse_half_spreads']:.2f} "
              f"half-spreads), {res['inside_spread']:.0%} inside the spread"
              f"{'; on a bound: ' + ', '.join(res['bounds_hit']) if res['bounds_hit'] else ''}"
              f"{'' if res['identified'] else '; jump part not identified'}")
    return 0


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
    z = sub.add_parser("sizing")
    z.add_argument("--file", required=True)
    z.add_argument("--seed", type=int, required=True)
    z.add_argument("--base-fraction", type=float, required=True)
    z.add_argument("--value-key", default="r")
    z.add_argument("--session-key", default="session")
    z.add_argument("--reps", type=int, default=1000)
    z.add_argument("--trades", type=int, default=500)
    z.add_argument("--paths", type=int, default=5000)
    z.add_argument("--halt-drawdown", type=float)
    z.add_argument("--pause-trades", type=int)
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
    px = sub.add_parser("price")
    px.add_argument("--forward", type=float, required=True)
    px.add_argument("--strike", type=float, required=True)
    px.add_argument("--days", type=float, required=True)
    px.add_argument("--iv", type=float, required=True)
    px.add_argument("--side", choices=("CE", "PE"), required=True)
    px.add_argument("--rate", type=float)
    px.add_argument("--jump-rate", type=float, default=0.0)
    px.add_argument("--jump-mean", type=float, default=0.0)
    px.add_argument("--jump-sd", type=float, default=0.0)
    for name in ("surface", "calibrate"):
        s = sub.add_parser(name)
        s.add_argument("--archive", required=True)
        s.add_argument("--symbol", required=True)
        s.add_argument("--at", required=True, help="HH:MM, the first snapshot at or after it")
        s.add_argument("--min-oi", type=float, default=500)
        s.add_argument("--max-spread", type=float, default=0.10)
        s.add_argument("--rate", type=float)
        if name == "surface":
            s.add_argument("--save")
        else:
            s.add_argument("--weight", choices=("spread", "vega"), default="spread")
    a = ap.parse_args(argv)
    if a.cmd in ("price", "surface", "calibrate"):
        return _pricing_cli(a)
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
    elif a.cmd == "sizing":
        print("\n".join(sizing_lines(rows, seed=a.seed, base_fraction=a.base_fraction, value_key=a.value_key,
                                     session_key=a.session_key, reps=a.reps, n_trades=a.trades, n_paths=a.paths,
                                     halt_drawdown=a.halt_drawdown, pause_trades=a.pause_trades)))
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
