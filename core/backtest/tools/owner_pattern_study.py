"""T-2737 owner pattern study: the owner's own winning behaviour (local-data/reviews/2026-11-05-owner-vs-system.txt) as
pre-registered variants of the T-2642 index matrix. RESEARCH ONLY: nothing here changes a live rule, card or setting; no
Kite call; reads the backtest cache read-only.

Every value comes from ``backtest/studies/t2737_owner_pattern_preregistration.json`` (written and committed before the
first run). The data, the walk, the option leg, the costs and the metrics are ``strategy_matrix_study``'s (one engine):
  H1 TCARRY        a 15:00 carry inside a multi-day trend (carry_decisions / carry_leg, FLOOR strike, expiry >= 4 days)
  H2 NOT1          the base family with no profit target (stop or the plan exit)
  H3 WCARRY        a base trade still open at the plan exit at >= +0.5 R, with the index on its side of the 50-day
                   average, held overnight with the stop at entry and closed next session by the carry gap plan
  H4 WITHDAY       the base signal only when the index is with the trade since the open and not against it over 60 min
The S2 holdout and its embargo are dropped before any bar is grouped; ``--holdout`` scores the holdout ONCE per
pre-registration digest, only for the variants the development report marked SUPPORTED.

    python -m backtest.tools.owner_pattern_study --out <dir>                      (development)
    python -m backtest.tools.owner_pattern_study --out <dir> --holdout <dev report.json>
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

from backtest.tools import strategy_matrix_study as sm
from shared.contracts import nifty_day

PREREG = Path(__file__).resolve().parents[1] / "studies" / "t2737_owner_pattern_preregistration.json"
LABEL = "RESEARCH · MODELLED option premium (Black-Scholes, VIX_PATH IV) · index only · T-2737 owner pattern · UNPROVEN"
TICKET, FAMILY = "T-2737", "OWNER_PATTERN"
INSTRUMENT_NAMES = sm.INSTRUMENT_NAMES
BASES = (sm.Variant("ORB", "15m", (60,)), sm.Variant("PDH", "15m"))     # H2-H4 bases (T-2642 variants, not trials)


def load_prereg(path: Path = PREREG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def digest(path: Path = PREREG) -> str:
    from backtest.core.holdout_once import digest as normalised   # T-2968: one digest, line endings normalised
    return normalised(path)


# ── the registered variants ───────────────────────────────────────────────────────────────────────────────────
def trial_specs() -> list[tuple[str, str, sm.Variant | None, tuple]]:
    """(hypothesis, instrument, base variant or None for a carry, modifiers) in pre-registration order."""
    out = []
    for inst in INSTRUMENT_NAMES:
        out += [("H1", inst, None, ("TCARRY", "CE")), ("H1", inst, None, ("TCARRY", "PE")),
                ("H1", inst, None, ("TCARRY_NOTREND", "CE"))]
    for inst in INSTRUMENT_NAMES:
        out += [("H2", inst, b, ("NOT1",)) for b in BASES]
    for inst in INSTRUMENT_NAMES:
        out += [("H3", inst, BASES[0], ("WCARRY",)), ("H3", inst, BASES[0], ("NOT1", "WCARRY"))]
    for inst in INSTRUMENT_NAMES:
        out += [("H4", inst, b, ("WITHDAY",)) for b in BASES]
    return out


def spec_name(inst: str, base: sm.Variant | None, mods: tuple) -> str:
    if base is None:
        return f"{inst}|{mods[0]}({mods[1]})"
    return base.name(inst) + "".join("|" + m for m in mods)


REFERENCE = BASES[0].name("NIFTY 50")              # the reference row: the plain base, not a trial
VARIANTS = [REFERENCE] + [spec_name(i, b, m) for _, i, b, m in trial_specs()]


# ── H1 trend carry ────────────────────────────────────────────────────────────────────────────────────────────
def tcarry_ok(d: sm.Data, k: int, i: int, ctx: dict, g: int, trend: bool, q: dict) -> bool:
    """H1's decision conditions at the close of bar ``i`` (prior sessions' facts + today's bars up to ``i`` only)."""
    a = d.first[k]
    hi, lo = max(d.h[a:i + 1]), min(d.l[a:i + 1])
    pos = (d.c[i] - lo) / (hi - lo) if hi > lo else 0.5
    pos = pos if g == 1 else 1 - pos
    if not (g * (d.c[i] / d.o[a] - 1) > 0 and pos >= q["range_pos_min"]):
        return False
    if not trend:
        return True
    daily = sm.series(d, "D").c
    n5 = q["trend_5d_sessions"]
    r5 = daily[k - 1] / daily[k - 1 - n5] - 1 if k - 1 - n5 >= 0 else None
    return (ctx["trend"] == g and ctx["tsmom"] is not None and g * ctx["tsmom"] > 0
            and r5 is not None and g * r5 > 0)


def tcarry_rows(d: sm.Data, side: str, trend: bool, q: dict, pricer) -> list[dict]:
    g = 1 if side == "CE" else -1
    out = []
    for k, i, ctx in sm.carry_decisions(d, sm.hm(q["carry_decision"])):
        if tcarry_ok(d, k, i, ctx, g, trend, q):
            row = sm.carry_leg(d, k, i, side, "FLOOR", q["carry_min_expiry_days"], q, pricer)
            if row is not None:
                out.append(row)
    return out


# ── H4 with the day ───────────────────────────────────────────────────────────────────────────────────────────
LOOKBACK_BARS = nifty_day.LOOKBACK_MINUTES // int(sm.STEP.total_seconds() // 60)   # 12 five-minute bars


def with_day(d: sm.Data, sig: sm.Signal, q: dict) -> bool:
    """H4 at the signal bar through THE live rule (shared.contracts.nifty_day.with_day, T-2952): one definition."""
    a = d.first[d.sess[sig.i]]
    back = d.c[sig.i - LOOKBACK_BARS] if sig.i - LOOKBACK_BARS >= a else None
    return nifty_day.with_day(sig.side, d.o[a], d.c[sig.i], back, q["with_day_since_open_pct"],
                               q["with_day_m60_against_max_pct"])["ok"]


# ── H3 winner carry ───────────────────────────────────────────────────────────────────────────────────────────
def winner_carry(q: dict, p: dict):
    """The ``extend`` hook of walk_rows: a TIME exit at >= winner_carry_min_r R with the index on the trade's side of
    its trend average is kept overnight (stop at entry, an open through it fills at the open; the target stays when
    the signal has one) and closed next session by the carry gap plan."""
    first_exit, last_exit = sm.hm(q["carry_first_exit"]), sm.hm(q["carry_last_exit"])

    def extend(d: sm.Data, sig: sm.Signal, t: sm.Trade) -> sm.Trade:
        k0 = d.sess[t.i_entry]
        ctx = d.daily[k0]
        if (t.outcome != "TIME" or ctx is None or ctx["trend"] != t.side or t.r < q["winner_carry_min_r"]
                or k0 + 1 >= len(d.days) or (d.days[k0 + 1] - d.days[k0]).days > 5):
            return t
        side, entry, risk = t.side, t.entry, t.risk
        target = entry + side * p["target_r"] * risk if sig.target else None
        nxt = k0 + 1
        gap = d.o[d.first[nxt]] / d.c[d.last[k0]] - 1
        g_pct = q["carry_gap_pct"] / 100
        if side * gap >= g_pct:
            plan = [(q["carry_gap_partial"], first_exit), (1 - q["carry_gap_partial"], last_exit)]
        elif side * gap <= -g_pct:
            plan = [(1.0, first_exit)]
        else:
            plan = [(1.0, last_exit)]
        legs, left, outcome = [], 1.0, "TIME"
        fav, adv = t.mfe_r, t.mae_r
        for i in range(t.i_exit + 1, d.last[nxt] + 1):
            o, h, l, c = d.o[i], d.h[i], d.l[i], d.c[i]
            if (o - entry) * side <= 0:                                 # opened at / through the stop at entry
                legs.append((left, t.i_entry, entry, i, o, True)); left = 0; outcome = "STOP"; break
            if (l <= entry) if side == 1 else (h >= entry):
                legs.append((left, t.i_entry, entry, i, entry, False)); left = 0; outcome = "STOP"; break
            fav = max(fav, side * ((h if side == 1 else l) - entry) / risk)
            adv = max(adv, side * (entry - (l if side == 1 else h)) / risk)
            if target is not None and ((h >= target) if side == 1 else (l <= target)):
                px = max(target, o) if side == 1 else min(target, o)
                legs.append((left, t.i_entry, entry, i, px, False)); left = 0; outcome = "TARGET"; break
            if d.sess[i] == nxt:
                for frac, when in list(plan):
                    if d.close_time(i) == when:
                        legs.append((min(frac, left), t.i_entry, entry, i, c, False))
                        left -= min(frac, left)
                        plan.remove((frac, when))
            if left <= 1e-9:
                break
        if left > 1e-9:
            i = d.last[nxt]
            legs.append((left, t.i_entry, entry, i, d.c[i], False))
        last = legs[-1]
        r = sum(u * side * (px - entry) / risk for u, _, _, _, px, _ in legs)
        return replace(t, i_exit=last[3], exit=last[4], exit_at_open=last[5], outcome=outcome, r=round(r, 4),
                       mfe_r=round(fav, 4), mae_r=round(adv, 4), legs=legs)
    return extend


# ── one variant's rows ────────────────────────────────────────────────────────────────────────────────────────
def variant_rows(d: sm.Data, base: sm.Variant | None, mods: tuple, p: dict, q: dict, times: dict, pricer) -> list[dict]:
    if base is None:
        return tcarry_rows(d, mods[1], mods[0] == "TCARRY", q, pricer)
    sigs = sm.signals(d, base, p)
    if "NOT1" in mods:
        sigs = [replace(s, target=False) for s in sigs]
    if "WITHDAY" in mods:
        sigs = [s for s in sigs if with_day(d, s, q)]
    extend = winner_carry(q, p) if "WCARRY" in mods else None
    rows = sm.walk_rows(d, base, sigs, p, times, pricer, extend)
    for r in rows:
        r["carried"] = r["exit_at"][:10] > r["session"]
    return rows


# ── scoring (pre-registered success bar) ──────────────────────────────────────────────────────────────────────
def by_session(rows: list[dict]) -> dict[str, float]:
    out: dict = defaultdict(float)
    for x in rows:
        out[x["session"]] += x["net_r"]
    return out


def paired(rows: list[dict], base_rows: list[dict], sessions: set[str]) -> dict:
    """Mean per-session net R difference vs the base over the window's sessions where either traded."""
    a, b = by_session([x for x in rows if x["session"] in sessions]), by_session([x for x in base_rows if x["session"] in sessions])
    keys = sorted(set(a) | set(b))
    if not keys:
        return {"sessions": 0, "mean_diff_r_per_session": None}
    diff = [a.get(s, 0.0) - b.get(s, 0.0) for s in keys]
    return {"sessions": len(keys), "mean_diff_r_per_session": round(sum(diff) / len(diff), 4),
            "total_diff_r": round(sum(diff), 3)}


def gap_side(rows: list[dict], gaps: dict[str, float]) -> dict:
    """Carried trades on nights whose next open gapped >= 0.5 % against the trade (the loss side of a carry). A carry
    row (H1) is always carried; a walked row says so in ``carried``."""
    carried = [x for x in rows if x.get("carried", True)]
    bad = []
    for x in carried:
        g = x.get("gap_next", gaps.get(x["session"]))
        if g is not None and (1 if x["side"] == "CE" else -1) * g <= -0.5:
            bad.append(x["net_r"])
    r = sorted(x["net_r"] for x in rows)
    return {"carried": len(carried), "adverse_gap_nights": len(bad),
            "adverse_mean_r": round(sum(bad) / len(bad), 3) if bad else None,
            "adverse_worst_r": round(min(bad), 3) if bad else None,
            "worst_r": round(r[0], 3) if r else None, "p5_r": round(r[int(0.05 * len(r))], 3) if r else None}


def verdict(sel: dict, oos: dict, whole_ci_lo: float | None, pos_years: float | None, pair: dict | None) -> str:
    """The pre-registration's development bar."""
    if not sel.get("trades") or not oos.get("trades"):
        return "NOT PROVEN"
    oos_rs = oos["net_rupees_total"] / oos["trades"]
    points = sel["mean_net_r"] > 0 and oos["mean_net_r"] > 0 and oos_rs > 0 and (pos_years or 0) >= 0.5
    if pair is not None:
        points = points and all((pair[w]["mean_diff_r_per_session"] or 0) > 0 for w in ("selection", "oos"))
    if points and oos["trades"] >= 30 and whole_ci_lo is not None and whole_ci_lo > 0:
        return "SUPPORTED"
    return "PROMISING" if points else "NOT PROVEN"


def holdout_verdict(m: dict) -> str:
    if not m.get("trades"):
        return "INSUFFICIENT"
    if m["trades"] < 30:
        return "INSUFFICIENT"
    return "PROVEN" if m["mean_net_r"] > 0 and m["net_rupees_total"] > 0 else "REFUTED"


def bh(pvals: dict[str, float | None], q: float) -> dict[str, bool]:
    """Benjamini-Hochberg at ``q`` over the variants with a p value (report only)."""
    items = sorted(((v, k) for k, v in pvals.items() if v is not None))
    m, keep = len(items), 0
    for rank, (pv, _) in enumerate(items, 1):
        if pv <= q * rank / m:
            keep = rank
    return {k: (i < keep) for i, (_, k) in enumerate(items)}


# ── run ───────────────────────────────────────────────────────────────────────────────────────────────────────
def run(out: Path, holdout_of: Path | None = None) -> dict:
    from backtest.baseline import expectancy_interval, expectancy_p_value
    from backtest.core import data_root, engine, load_config
    from backtest.core.data import Cache
    from backtest.splits import embargoed_split
    from backtest.tools.index_study_common import INSTRUMENTS, SELECTION_END, development_windows
    from strategy_lab.stats import deflated_sharpe_from_returns, pbo_cscv
    pre, tm = load_prereg(), sm.load_prereg()
    p = tm["params"]
    q = {**p["owner"], **pre["params"]}
    key = digest()
    from backtest.core.holdout_once import marker as spent_marker   # T-2968: also the committed ledger
    marker = spent_marker(PREREG, out)
    if holdout_of is not None:
        if marker.exists():
            return {"status": "REFUSED_SPENT_HOLDOUT", "prereg": key}
        dev_report = json.loads(Path(holdout_of).read_text(encoding="utf-8"))
        chosen = {n for n, v in dev_report["variants"].items() if v.get("status") == "SUPPORTED" and n != REFERENCE}
    config = load_config()
    cache = Cache(data_root(config), config)
    ctx = engine.Context(config, cache)
    regime = engine.regime_labeller(ctx)
    entry_from, entry_until, exit_by = sm.session_times()
    times = {"from": sm.hm(entry_from), "until": sm.hm(entry_until), "exit_by": sm.hm(exit_by),
             "cut": sm.hm(p["owner"]["last_entry"])}
    report = {"label": LABEL, "ticket": TICKET, "prereg": PREREG.name, "prereg_digest": key,
              "times": [entry_from, entry_until, exit_by], "params": q, "windows": None, "variants": {},
              "holdout": holdout_of is not None}
    sink = (out / ("owner_pattern_holdout_trades.jsonl" if holdout_of else "owner_pattern_trades.jsonl")).open(
        "w", encoding="utf-8")
    specs = [(h, i, b, m) for h, i, b, m in trial_specs()]
    for symbol, underlying in INSTRUMENTS.items():
        bars5 = cache.bars("5minute", symbol)
        all_s = sorted({b.ts.date().isoformat() for b in bars5})
        windows = development_windows(all_s)
        hold = set(embargoed_split(all_s)["holdout"]) if holdout_of else set()
        report["windows"] = report["windows"] or {k: ([min(v), max(v), len(v)] if isinstance(v, set) and v else v)
                                                  for k, v in windows.items()}
        keep = windows["development"] | hold                          # holdout bars only when it is scored
        d = sm.build_data(bars5, keep, tm["data"]["min_session_bars"])
        _, vix = engine.iv_inputs(ctx, d.days[-1] + timedelta(days=1))
        sm.daily_context(d, p, vix, regime)
        pricer = sm.Pricer(ctx, underlying, symbol)
        gaps = {d.days[k].isoformat(): (d.o[d.first[k + 1]] / d.c[d.last[k]] - 1) * 100 for k in range(len(d.days) - 1)}
        base_rows = {b.name(symbol): sm.walk_rows(d, b, sm.signals(d, b, p), p, times, pricer) for b in BASES}
        for rows_ in base_rows.values():
            for x in rows_:
                x["regime"] = regime(date.fromisoformat(x["session"]))
        for h, inst, b, mods in specs:
            if inst != symbol:
                continue
            name = spec_name(inst, b, mods)
            if holdout_of is not None and name not in chosen:
                continue
            rows = variant_rows(d, b, mods, p, q, times, pricer)
            for x in rows:
                x["variant"] = name
                x["regime"] = regime(date.fromisoformat(x["session"]))
                x["part"] = ("holdout" if x["session"] in hold else
                             "selection" if x["session"] <= SELECTION_END else "oos")
                sink.write(json.dumps(x) + "\n")
            entry = {"hypothesis": h, "instrument": inst, "modifiers": list(mods),
                     "base": b.name(inst) if b else None}
            if holdout_of is not None:
                m = sm.metrics([x for x in rows if x["part"] == "holdout"])
                entry.update(holdout=m, status=holdout_verdict(m),
                             gap_side=gap_side([x for x in rows if x["part"] == "holdout"], gaps))
                report["variants"][name] = entry
                continue
            dev_rows = [x for x in rows if x["part"] != "holdout"]
            s = sm.summarize(dev_rows, {})
            whole = expectancy_interval([x["net_r"] for x in dev_rows], [x["session"] for x in dev_rows],
                                        ci_level=0.90)
            pair = None
            if b is not None:
                br = base_rows[b.name(inst)]
                pair = {w: paired(dev_rows, br, windows[w]) for w in ("selection", "oos")}
            sel, oos = s["selection"], s["oos"]
            entry.update(selection=sel, oos=oos, positive_years=s["positive_years"],
                         walk_forward_years=s["walk_forward_years"], whole_development=whole,
                         p_value=expectancy_p_value([x["net_r"] for x in dev_rows], [x["session"] for x in dev_rows]),
                         paired_vs_base=pair, gap_side=gap_side(dev_rows, gaps),
                         status=verdict(sel, oos, (whole.get("ci") or [None])[0], s["positive_years"], pair),
                         _session_r_selection=s["_session_r_selection"], _months=s["_months"])
            report["variants"][name] = entry
        if holdout_of is None:
            for b in BASES:
                s = sm.summarize(base_rows[b.name(symbol)], {})
                report.setdefault("bases", {})[b.name(symbol)] = {"selection": s["selection"], "oos": s["oos"],
                                                                  "positive_years": s["positive_years"]}
    sink.close()
    if holdout_of is not None:
        marker.write_text(json.dumps({"prereg": key, "variants": sorted(report["variants"]),
                                      "dev_report": str(holdout_of)}, indent=1), encoding="utf-8")
    else:
        from backtest.trial_ledger import STUDY_REGISTER, read_rows
        names = list(report["variants"])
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
        report["bh_fdr"] = bh({n: report["variants"][n]["p_value"] for n in names},
                              (load_validation_fdr() or 0.10))
        report["dsr_trials"] = trials
    (out / ("owner_pattern_holdout.json" if holdout_of else "owner_pattern_report.json")).write_text(
        json.dumps(report, indent=1, default=str), encoding="utf-8")
    return report


def load_validation_fdr() -> float | None:
    from backtest.splits import load_validation
    return (load_validation().get("backtest_gate") or {}).get("fdr_q")


def register_trials(evaluated_at: str) -> int:
    from backtest import trial_ledger
    from backtest.core import gate_store
    return trial_ledger.register(trial_ledger.study_rows(TICKET, "backtest.tools.owner_pattern_study", ["MODELLED"],
                                                         evaluated_at, gate_store.gate_config_version(), FAMILY))


def text(report: dict) -> str:
    lines = [f"{'status':<11} {'variant':<44} | SEL: n    win%  R/tr     Rs/tr  | OOS: n   win%  R/tr     Rs/tr  | "
             f"dev R [90% CI]          | paired dR/sess sel / oos | yrs+  DSR   carried adverse(n, mean, worst) worst p5"]
    for n, v in report["variants"].items():
        if "selection" not in v:
            continue
        s, o = v["selection"], v["oos"]
        rs = lambda m: (m.get("net_rupees_total") or 0) / m["trades"] if m.get("trades") else 0
        w = v["whole_development"]
        pr = v.get("paired_vs_base") or {}
        ps = " / ".join(f"{(pr.get(k) or {}).get('mean_diff_r_per_session') or 0:+.3f}" for k in ("selection", "oos")) if pr else "      -"
        g = v["gap_side"]
        lines.append(
            f"{v['status']:<11} {n:<44} | {s.get('trades', 0):>5} {100 * (s.get('win_rate') or 0):5.1f} "
            f"{s.get('mean_net_r') or 0:+.3f} {rs(s):>+8.0f} | {o.get('trades', 0):>4} {100 * (o.get('win_rate') or 0):5.1f} "
            f"{o.get('mean_net_r') or 0:+.3f} {rs(o):>+8.0f} | {w.get('mean') or 0:+.3f} [{(w.get('ci') or [0, 0])[0]:+.3f},"
            f"{(w.get('ci') or [0, 0])[1]:+.3f}] | {ps:<24} | {v.get('positive_years') or 0:.2f} "
            f"{((v.get('dsr') or {}).get('dsr') or 0):.2f}  {g['carried']:>4} ({g['adverse_gap_nights']}, "
            f"{g['adverse_mean_r'] if g['adverse_mean_r'] is not None else '-'}, {g['adverse_worst_r'] if g['adverse_worst_r'] is not None else '-'}) "
            f"{g['worst_r']} {g['p5_r']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True)
    parser.add_argument("--holdout", help="the development report: score the holdout ONCE for its SUPPORTED variants")
    parser.add_argument("--register", metavar="YYYY-MM-DD", help="register every trial (before the development run)")
    args = parser.parse_args(argv)
    if args.register:
        print(f"{register_trials(args.register)} T-2737 trials registered")
        return 0
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report = run(out, Path(args.holdout) if args.holdout else None)
    if not args.holdout and "variants" in report:
        (out / "owner_pattern_report.txt").write_text(text(report) + "\n", encoding="utf-8")
    print(json.dumps({k: v.get("status") for k, v in report.get("variants", {}).items()} or report, indent=0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
