"""T-2954 backtest exploration: a pre-registered variant search on the index option engine (owner 5 Nov 2026 16:12).
RESEARCH ONLY: nothing here changes a live rule, card or setting; no Kite call; reads the backtest cache read-only.

Every value comes from ``backtest/studies/t2954_variant_search_preregistration.json`` (committed before the first run).
The data, the walk, the option leg, the costs and the metrics are ``strategy_matrix_study``'s; the development bar, the
holdout bar and the paired comparison are ``owner_pattern_study``'s (one engine, one judge). Bases: ORB(60) 15m, PDH
15m and the live STAGED index families re-sampled on the matrix walk (T-2770 ``live_signals``); modifiers: with the
NIFTY day, two real-time chop filters, entry windows, ITM strikes, no target / runner / stepped trails, a TWAP (VWAP
proxy) side, an EMA-trend side, a premium floor and a fixed list of two-way combinations.

    python -m backtest.tools.variant_search_study --register YYYY-MM-DD       (before the development run)
    python -m backtest.tools.variant_search_study --out <dir>                 (development; holdout dropped)
    python -m backtest.tools.variant_search_study --out <dir> --holdout       (scores the holdout ONCE, every trial)
    python -m backtest.tools.variant_search_study --out <dir> --final         (the ranked table; reads no data)
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
from collections import defaultdict
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

from backtest.tools import owner_pattern_study as op
from backtest.tools import strategy_matrix_study as sm
from shared.contracts import indicators as ind

PREREG = Path(__file__).resolve().parents[1] / "studies" / "t2954_variant_search_preregistration.json"
LABEL = ("RESEARCH · MODELLED option premium (Black-Scholes, VIX_PATH IV) · index only · T-2954 variant search · "
         "UNPROVEN unless the holdout confirms")
TICKET, FAMILY = "T-2954", "VARIANT_SEARCH"
INSTRUMENT_NAMES = sm.INSTRUMENT_NAMES
BASES = {"ORB(60)|15m": sm.Variant("ORB", "15m", (60,)), "PDH|15m": sm.Variant("PDH", "15m"),
         "STAGED|5m": sm.Variant("STAGED", "5m")}
STAGED_FAMILIES = (("STAGED_BREAKOUT", "CE"), ("STAGED_BREAKDOWN", "PE"))
MODIFIERS = ("WITHNIFTY", "CHOP_ER", "CHOP_ADX", "W0930_1100", "W1100_1330", "W1330_1500", "ITM05", "ITM10", "NOT1",
             "RUNNER", "TRAIL05", "TRAIL10", "TWAP", "EMA", "PREMFLOOR")
DEFAULT_TRADES = Path("D:/MarketMind/local-data/volume-backup/2026-11-04/replay-data/data/backtest/trades.jsonl")
GAP_PCT = 0.5                                   # gap-down / gap-up session: |open / previous close - 1| >= 0.5 %


def load_prereg(path: Path = PREREG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def digest(path: Path = PREREG) -> str:
    from backtest.core.holdout_once import digest as normalised   # T-2968: one digest, line endings normalised
    return normalised(path)


# ── the registered trials ─────────────────────────────────────────────────────────────────────────────────────
def spec_name(inst: str, base: str, mods: tuple) -> str:
    return f"{inst}|{base}" + "".join("|" + m for m in mods)


def trial_specs(pre: dict | None = None) -> list[tuple[str, str, tuple]]:
    """(instrument, base key, modifiers) in pre-registration order: bases, single modifiers, combinations; the
    exact duplicates of T-2737 trials are left out."""
    pre = pre or load_prereg()
    skip = set(pre["trials"]["excluded_duplicates_of_T-2737"])
    combos = [tuple(c.split("|")) for c in pre["trials"]["combinations_of_two"]]
    out = []
    for inst in INSTRUMENT_NAMES:
        out += [(inst, b, ()) for b in BASES]
        out += [(inst, b, (m,)) for b in BASES for m in MODIFIERS]
        out += [(inst, f"{c[0]}|{c[1]}", tuple(c[2:])) for c in combos]
    return [s for s in out if spec_name(*s) not in skip]


REFERENCE = "NIFTY 50|ORB(15)|15m"                  # the T-2642 reference (never a trial, never run here)
VARIANTS = [REFERENCE] + [spec_name(*s) for s in trial_specs()]


# ── real-time filters (facts up to the signal bar's close only) ───────────────────────────────────────────────
def day_moves(d: sm.Data) -> dict:
    """5-minute bar open time -> (since-open %, last-60-minute %) at that bar's close (T-2737 H4's two numbers)."""
    out = {}
    for i in range(len(d.ts)):
        a = d.first[d.sess[i]]
        ref = d.c[i - 12] if i - 12 >= a else d.o[a]
        out[d.ts[i]] = ((d.c[i] / d.o[a] - 1) * 100, (d.c[i] / ref - 1) * 100)
    return out


def with_nifty(d: sm.Data, sig: sm.Signal, ref: dict, q: dict) -> bool:
    got = ref.get(d.ts[sig.i])
    if got is None:
        return False                                           # no NIFTY bar at that time: fails closed
    since, m60 = got
    return sig.side * since >= q["with_day_since_open_pct"] and sig.side * m60 >= -q["with_day_m60_against_max_pct"]


def chop_er(d: sm.Data, sig: sm.Signal, q: dict) -> bool:
    er = sm.session_er(d, sig.i)
    return er is not None and er >= q["chop_er_min"]


def _tf_bar(d: sm.Data, tf: str, i: int):
    s = sm.series(d, tf)
    return s, sm.last_done(d, s)[i]


def chop_adx(d: sm.Data, sig: sm.Signal, q: dict) -> bool:
    s, m = _tf_bar(d, q["chop_tf"], sig.i)
    adx = sm._ind(s, f"adx{q['chop_adx_len']}", lambda: ind.adx(s.h, s.l, s.c, q["chop_adx_len"]))
    return m >= 0 and adx[m] is not None and adx[m] >= q["chop_adx_min"]


def in_window(d: sm.Data, sig: sm.Signal, window: list) -> bool:
    return sm.hm(window[0]) <= d.close_time(sig.i) < sm.hm(window[1])


def twap_side(d: sm.Data, sig: sm.Signal) -> bool:
    a = d.first[d.sess[sig.i]]
    typ = [(d.h[x] + d.l[x] + d.c[x]) / 3 for x in range(a, sig.i + 1)]
    return sig.side * (d.c[sig.i] - sum(typ) / len(typ)) > 0


def ema_side(d: sm.Data, sig: sm.Signal, q: dict) -> bool:
    s, m = _tf_bar(d, q["ema_tf"], sig.i)
    ema = sm._ind(s, f"ema{q['ema_len']}", lambda: ind.ema(s.c, q["ema_len"]))
    if m < 1 or ema[m] is None or ema[m - 1] is None:
        return False
    return sig.side * (s.c[m] - ema[m]) > 0 and sig.side * (ema[m] - ema[m - 1]) > 0


def premium_ok(d: sm.Data, sig: sm.Signal, vehicle: str, p: dict, q: dict, pricer) -> bool:
    j = sig.i + 1
    if j >= len(d.ts):
        return False
    spot = d.o[j]
    got = pricer.contract(d.days[d.sess[j]], spot, "CE" if sig.side == 1 else "PE", vehicle, p["min_days_to_expiry"])
    if got is None:
        return False
    p0 = pricer.premium(got[0], spot, d.ts[j])
    return p0 is not None and p0 >= q["premium_floor_pct_of_spot"] / 100 * spot


def keep_signal(d, sig, mod, vehicle, p, q, ref, pricer) -> bool:
    if mod == "WITHNIFTY":
        return with_nifty(d, sig, ref, q)
    if mod == "CHOP_ER":
        return chop_er(d, sig, q)
    if mod == "CHOP_ADX":
        return chop_adx(d, sig, q)
    if mod in q["windows"]:
        return in_window(d, sig, q["windows"][mod])
    if mod == "TWAP":
        return twap_side(d, sig)
    if mod == "EMA":
        return ema_side(d, sig, q)
    if mod == "PREMFLOOR":
        return premium_ok(d, sig, vehicle, p, q, pricer)
    return True                                                 # exit / vehicle modifiers keep every signal


def staged_signals(d: sm.Data, entries: list, p: dict) -> list[sm.Signal]:
    out = []
    for fam, side in STAGED_FAMILIES:
        out += sm.live_signals(d, entries, fam, side, "5m", p)
    return sorted(set(out), key=lambda x: (x.i, -x.side))


def base_signals(d: sm.Data, base: str, p: dict, entries: list) -> list[sm.Signal]:
    return staged_signals(d, entries, p) if base == "STAGED|5m" else sm.signals(d, BASES[base], p)


def plan(mods: tuple, q: dict) -> tuple[str, bool, dict | None]:
    """(vehicle, keep the 2 R target, walk manage dict) of a modifier set."""
    vehicle = next((m for m in mods if m in q["itm_pct"]), "ATM")
    manage = None
    if "RUNNER" in mods:
        manage = {"partial_at_r": q["runner_partial_at_r"], "partial_frac": q["runner_partial_frac"],
                  "trail_step_r": q["runner_trail_step_r"]}
    for m in mods:
        if m in q["trail_step_r"]:
            manage = {"trail_step_r": q["trail_step_r"][m]}
    target = not any(m in ("NOT1", "RUNNER") or m in q["trail_step_r"] for m in mods)
    return vehicle, target, manage


def variant_rows(d, base, mods, p, q, times, pricer, ref, entries) -> list[dict]:
    vehicle, target, manage = plan(mods, q)
    sigs = base_signals(d, base, p, entries)
    sigs = [s for s in sigs if all(keep_signal(d, s, m, vehicle, p, q, ref, pricer) for m in mods)]
    if not target:
        sigs = [replace(s, target=False) for s in sigs]
    b = BASES[base]
    v = sm.Variant(b.family, b.tf, b.arg, vehicle=vehicle)
    return sm.walk_rows(d, v, sigs, p, times, pricer, None, manage)


# ── stress: gap days, regimes, years ──────────────────────────────────────────────────────────────────────────
def open_gaps(d: sm.Data) -> dict[str, float]:
    """session -> its open vs the previous kept session's close, % (only when that session is <= 5 days before)."""
    out = {}
    for k in range(1, len(d.days)):
        if (d.days[k] - d.days[k - 1]).days <= 5:
            out[d.days[k].isoformat()] = (d.o[d.first[k]] / d.c[d.last[k - 1]] - 1) * 100
    return out


def _mean(rows: list[dict]) -> dict:
    if not rows:
        return {"n": 0}
    return {"n": len(rows), "mean_net_r": round(sum(x["net_r"] for x in rows) / len(rows), 4),
            "mean_net_rupees": round(sum(x["net_rupees"] for x in rows) / len(rows), 1)}


def stress(rows: list[dict], gaps: dict[str, float]) -> dict:
    reg: dict = defaultdict(list)
    yrs: dict = defaultdict(list)
    for x in rows:
        reg[str(x.get("regime"))].append(x)
        yrs[x["session"][:4]].append(x)
    years = {y: _mean(v)["mean_net_r"] for y, v in sorted(yrs.items())}
    worst = min(years.items(), key=lambda kv: kv[1]) if years else None
    return {"by_regime": {k: _mean(v) for k, v in sorted(reg.items())},
            "gap_down": _mean([x for x in rows if gaps.get(x["session"], 0) <= -GAP_PCT]),
            "gap_up": _mean([x for x in rows if gaps.get(x["session"], 0) >= GAP_PCT]),
            "years": years, "worst_year": list(worst) if worst else None,
            "worst_trade_r": min((x["net_r"] for x in rows), default=None)}


# ── run ───────────────────────────────────────────────────────────────────────────────────────────────────────
def run(out: Path, holdout: bool = False, trades: Path = DEFAULT_TRADES) -> dict:
    from backtest.baseline import expectancy_interval, expectancy_p_value
    from backtest.core import data_root, engine, load_config
    from backtest.core.certify import bh_adjusted
    from backtest.core.data import Cache
    from backtest.splits import embargoed_split
    from backtest.tools.index_study_common import INSTRUMENTS, SELECTION_END, development_windows
    from strategy_lab.stats import deflated_sharpe_from_returns, pbo_cscv
    pre, tm = load_prereg(), sm.load_prereg()
    p, q = tm["params"], pre["params"]
    key = digest()
    from backtest.core.holdout_once import marker as spent_marker   # T-2968: also the committed ledger
    marker = spent_marker(PREREG, out)
    if holdout:
        if marker.exists():
            return {"status": "REFUSED_SPENT_HOLDOUT", "prereg": key}
        if not (out / "variant_search_report.json").exists():
            return {"status": "REFUSED_NO_DEVELOPMENT_REPORT", "prereg": key}
    config = load_config()
    cache = Cache(data_root(config), config)
    ctx = engine.Context(config, cache)
    regime = engine.regime_labeller(ctx)
    entry_from, entry_until, exit_by = sm.session_times()
    times = {"from": sm.hm(entry_from), "until": sm.hm(entry_until), "exit_by": sm.hm(exit_by),
             "cut": sm.hm(p["owner"]["last_entry"])}
    report = {"label": LABEL, "ticket": TICKET, "prereg": PREREG.name, "prereg_digest": key, "holdout": holdout,
              "times": [entry_from, entry_until, exit_by], "params": q, "windows": None, "variants": {}}
    built, sessions = {}, set()
    for symbol, underlying in INSTRUMENTS.items():
        bars5 = cache.bars("5minute", symbol)
        all_s = sorted({b.ts.date().isoformat() for b in bars5})
        windows = development_windows(all_s)
        hold = set(embargoed_split(all_s)["holdout"]) if holdout else set()
        report["windows"] = report["windows"] or {k: ([min(v), max(v), len(v)] if isinstance(v, set) and v else v)
                                                  for k, v in windows.items()}
        if holdout:
            report["windows"]["holdout"] = [min(hold), max(hold), len(hold)] if hold else None
        keep = windows["development"] | hold                          # holdout bars only when it is scored
        d = sm.build_data(bars5, keep, tm["data"]["min_session_bars"])
        _, vix = engine.iv_inputs(ctx, d.days[-1] + timedelta(days=1))
        sm.daily_context(d, p, vix, regime)
        built[symbol] = (underlying, d, windows, hold, sm.Pricer(ctx, underlying, symbol), open_gaps(d))
        sessions |= keep
    ref = day_moves(built[q["with_day_reference"]][1])
    entries = sm.live_entries(Path(trades), set(STAGED_FAMILIES), sessions)
    report["staged_entries"] = {u: len(entries.get(u, [])) for u, *_ in built.values()}
    sink = gzip.open(out / ("variant_search_holdout_trades.jsonl.gz" if holdout else "variant_search_trades.jsonl.gz"),
                     "wt", encoding="utf-8")
    base_rows: dict = {}
    for inst, base, mods in trial_specs(pre):
        underlying, d, windows, hold, pricer, gaps = built[inst]
        name = spec_name(inst, base, mods)
        rows = variant_rows(d, base, mods, p, q, times, pricer, ref, entries.get(underlying, []))
        for x in rows:
            x["variant"] = name
            x["regime"] = regime(date.fromisoformat(x["session"]))
            x["gap_open_pct"] = round(gaps[x["session"]], 3) if x["session"] in gaps else None
            x["part"] = ("holdout" if x["session"] in hold else
                         "selection" if x["session"] <= SELECTION_END else "oos")
            sink.write(json.dumps(x) + "\n")
        if not mods:
            base_rows[(inst, base)] = rows
        entry = {"instrument": inst, "base": base, "modifiers": list(mods)}
        br = base_rows.get((inst, base)) if mods else None
        if holdout:
            hr = [x for x in rows if x["part"] == "holdout"]
            m = sm.metrics(hr)
            entry.update(holdout=m, status=op.holdout_verdict(m), stress=stress(hr, gaps),
                         p_value=expectancy_p_value([x["net_r"] for x in hr], [x["session"] for x in hr]),
                         paired_vs_base=op.paired(hr, [x for x in br if x["part"] == "holdout"], hold) if br else None)
            report["variants"][name] = entry
            continue
        s = sm.summarize(rows, {})
        whole = expectancy_interval([x["net_r"] for x in rows], [x["session"] for x in rows], ci_level=0.90)
        pair = {w: op.paired(rows, br, windows[w]) for w in ("selection", "oos")} if br is not None else None
        sel, oos = s["selection"], s["oos"]
        entry.update(selection=sel, oos=oos, development=sm.metrics(rows), positive_years=s["positive_years"],
                     walk_forward_years=s["walk_forward_years"], whole_development=whole,
                     p_value=expectancy_p_value([x["net_r"] for x in rows], [x["session"] for x in rows]),
                     paired_vs_base=pair, stress=stress(rows, gaps),
                     status=op.verdict(sel, oos, (whole.get("ci") or [None])[0], s["positive_years"], pair),
                     _session_r_selection=s["_session_r_selection"], _months=s["_months"])
        report["variants"][name] = entry
    sink.close()
    names = list(report["variants"])
    if holdout:
        marker.write_text(json.dumps({"prereg": key, "variants": len(names)}, indent=1), encoding="utf-8")
    else:
        from backtest.trial_ledger import STUDY_REGISTER, read_rows
        srs = []
        for n in names:
            r = report["variants"][n]["_session_r_selection"]
            if len(r) > 2:
                mu = sum(r) / len(r)
                sd = math.sqrt(sum((x - mu) ** 2 for x in r) / (len(r) - 1))
                if sd > 0:
                    srs.append(mu / sd)
        var = (sum((x - sum(srs) / len(srs)) ** 2 for x in srs) / (len(srs) - 1)) if len(srs) > 1 else 0.0
        trials = len(read_rows(STUDY_REGISTER))           # this study's rows are registered before the run
        for n in names:
            rep = report["variants"][n]
            sr = rep.pop("_session_r_selection")
            rep["dsr"] = deflated_sharpe_from_returns(sr, trials, var) if var > 0 and len(sr) > 2 else None
        months = {n: report["variants"][n].pop("_months") for n in names}
        report["pbo"] = pbo_cscv({n: m for n, m in months.items() if m}, 10) if len(months) > 1 else None
        adj = bh_adjusted({n: report["variants"][n]["p_value"] for n in names})
        for n in names:
            report["variants"][n]["bh_p"] = adj[n]
        report["fdr_q"] = op.load_validation_fdr() or 0.10
        report["dsr_trials"] = trials
    (out / ("variant_search_holdout.json" if holdout else "variant_search_report.json")).write_text(
        json.dumps(report, indent=1, default=str), encoding="utf-8")
    return report


# ── the judged, ranked table (no data read) ───────────────────────────────────────────────────────────────────
TIERS = ("PROVEN + BH", "PROVEN", "SUPPORTED, HOLDOUT FAILED", "PROMISING", "NOT PROVEN")


def tier(dev_status: str, hold_status: str | None, bh_ok: bool) -> str:
    if dev_status == "SUPPORTED":
        if hold_status == "PROVEN":
            return "PROVEN + BH" if bh_ok else "PROVEN"
        return "SUPPORTED, HOLDOUT FAILED"
    return "PROMISING" if dev_status == "PROMISING" else "NOT PROVEN"


def judged(dev: dict, hold: dict) -> list[dict]:
    """One row per trial, in the pre-registered ranking (tier, then development mean net R)."""
    q = dev.get("fdr_q") or 0.10
    rows = []
    for n, v in dev["variants"].items():
        h = (hold.get("variants") or {}).get(n) or {}
        hm_ = h.get("holdout") or {}
        bh_ok = (v.get("bh_p") if v.get("bh_p") is not None else 1.0) <= q
        dm = v["development"]
        hp = h.get("status")
        rows.append({
            "variant": n, "tier": tier(v["status"], hp, bh_ok), "dev_status": v["status"],
            "holdout_status": hp, "holdout_only": v["status"] != "SUPPORTED" and hp == "PROVEN",
            "dev_trades": dm.get("trades"), "dev_mean_r": dm.get("mean_net_r"),
            "dev_mean_rupees": round(dm["net_rupees_total"] / dm["trades"], 1) if dm.get("trades") else None,
            "dev_pf": dm.get("profit_factor"), "dev_ci90": (v.get("whole_development") or {}).get("ci"),
            "sel_mean_r": v["selection"].get("mean_net_r"), "oos_mean_r": v["oos"].get("mean_net_r"),
            "oos_mean_rupees": (round(v["oos"]["net_rupees_total"] / v["oos"]["trades"], 1)
                                if v["oos"].get("trades") else None),
            "paired_sel_oos": [((v.get("paired_vs_base") or {}).get(w) or {}).get("mean_diff_r_per_session")
                               for w in ("selection", "oos")] if v.get("paired_vs_base") else None,
            "dev_p": v.get("p_value"), "bh_p": v.get("bh_p"), "dsr": (v.get("dsr") or {}).get("dsr"),
            "ho_trades": hm_.get("trades"), "ho_mean_r": hm_.get("mean_net_r"),
            "ho_mean_rupees": round(hm_["net_rupees_total"] / hm_["trades"], 1) if hm_.get("trades") else None,
            "ho_pf": hm_.get("profit_factor"), "ho_ci95": hm_.get("mean_net_r_ci95"), "ho_p": h.get("p_value"),
            "ho_paired": (h.get("paired_vs_base") or {}).get("mean_diff_r_per_session"),
            "dev_stress": v.get("stress"), "ho_stress": h.get("stress")})
    rows.sort(key=lambda r: (TIERS.index(r["tier"]), -(r["dev_mean_r"] if r["dev_mean_r"] is not None else -9)))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows


def _n(x, fmt="+.3f", w=7):
    return f"{'-':>{w}}" if x is None else f"{x:{fmt}}".rjust(w)


def table_text(rows: list[dict]) -> str:
    head = (f"{'rk':>3} {'tier':<26} {'variant':<44} | {'dev n':>5} {'R/tr':>7} {'Rs/tr':>7} {'PF':>5} "
            f"{'90% CI':>17} {'BH p':>6} | {'HO n':>4} {'R/tr':>7} {'Rs/tr':>7} {'PF':>5} {'95% CI':>17} {'HO':<12}")
    out = [head, "-" * len(head)]
    for r in rows:
        ci = r["dev_ci90"] or [None, None]
        hci = r["ho_ci95"] or [None, None]
        out.append(
            f"{r['rank']:>3} {r['tier']:<26} {r['variant']:<44} | {r['dev_trades'] or 0:>5} {_n(r['dev_mean_r'])} "
            f"{_n(r['dev_mean_rupees'], '+.0f')} {_n(r['dev_pf'], '.2f', 5)} [{_n(ci[0], '+.3f', 7)},{_n(ci[1], '+.3f', 7)}] "
            f"{_n(r['bh_p'], '.3f', 6)} | {r['ho_trades'] or 0:>4} {_n(r['ho_mean_r'])} {_n(r['ho_mean_rupees'], '+.0f')} "
            f"{_n(r['ho_pf'], '.2f', 5)} [{_n(hci[0], '+.3f', 7)},{_n(hci[1], '+.3f', 7)}] "
            f"{(r['holdout_status'] or '-') + (' *' if r['holdout_only'] else ''):<12}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out")
    parser.add_argument("--holdout", action="store_true", help="score the holdout ONCE for every trial")
    parser.add_argument("--trades", default=str(DEFAULT_TRADES), help="the nightly backtest trades (staged signals)")
    parser.add_argument("--final", action="store_true", help="write the judged, ranked table from the two reports")
    parser.add_argument("--register", metavar="YYYY-MM-DD", help="register every trial (before the development run)")
    args = parser.parse_args(argv)
    if args.register:
        from backtest import trial_ledger
        from backtest.core import gate_store
        n = trial_ledger.register(trial_ledger.study_rows(TICKET, "backtest.tools.variant_search_study", ["MODELLED"],
                                                          args.register, gate_store.gate_config_version(), FAMILY))
        print(f"{n} T-2954 trials registered")
        return 0
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.final:
        dev = json.loads((out / "variant_search_report.json").read_text(encoding="utf-8"))
        hold = json.loads((out / "variant_search_holdout.json").read_text(encoding="utf-8"))
        rows = judged(dev, hold)
        (out / "variant_search_ranked.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
        (out / "variant_search_ranked.txt").write_text(table_text(rows) + "\n", encoding="utf-8")
        print(table_text(rows))
        return 0
    report = run(out, args.holdout, Path(args.trades))
    print(json.dumps({k: v.get("status") for k, v in report.get("variants", {}).items()} or report, indent=0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
