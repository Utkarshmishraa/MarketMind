"""T-2882 gap-day index plan: a pre-registered backtest of opening-range levels for a session that opens outside the
previous day's range (5 Nov 2026: NIFTY gapped +1.74 %, the live band was crossed and the card showed no contract).
RESEARCH ONLY: nothing here changes a live rule, card or setting; no Kite call; reads the backtest cache read-only.

Every value comes from ``backtest/studies/t2882_gap_day_plan_preregistration.json`` (committed before this code). The
data, the walk, the option leg, the costs and the metrics are ``strategy_matrix_study``'s; the development bar, the
holdout bar and the paired comparison are ``owner_pattern_study``'s; the tiers and the ranked table are
``variant_search_study``'s; the with-the-NIFTY-day rule is ``shared.contracts.nifty_day.with_day`` (one engine, one judge).

    python -m backtest.tools.gap_day_study --register YYYY-MM-DD       (before the development run)
    python -m backtest.tools.gap_day_study --out <dir>                 (development; no bar after it is read)
    python -m backtest.tools.gap_day_study --out <dir> --holdout       (scores the holdout ONCE, every trial)
    python -m backtest.tools.gap_day_study --out <dir> --final         (the ranked table; reads no data)
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from backtest.tools import owner_pattern_study as op
from backtest.tools import strategy_matrix_study as sm
from backtest.tools import variant_search_study as vs
from shared.contracts.nifty_day import with_day

PREREG = Path(__file__).resolve().parents[1] / "studies" / "t2882_gap_day_plan_preregistration.json"
LABEL = ("RESEARCH · MODELLED option premium (Black-Scholes, VIX_PATH IV) · index only · T-2882 gap-day plan · "
         "UNPROVEN unless the holdout confirms")
TICKET, FAMILY = "T-2882", "GAP_DAY_PLAN"
INSTRUMENT_NAMES = sm.INSTRUMENT_NAMES
SIDES = ("GAPUP", "GAPDN")
RANGES = {"OR15": 3, "OR30": 6}                     # opening range -> its five-minute bars
PLANS = ("GO", "FADE")
NIFTY = "NIFTY 50"
WITH_DAY = (0.2, 0.1)                               # since-open min %, last-60-min against max % (T-2737 H4 / T-2952)
LOOKBACK_BARS = 12                                  # nifty_day.LOOKBACK_MINUTES / 5
SIZE_BUCKETS = ((0.0, 0.5, "<0.5%"), (0.5, 1.0, "0.5-1.0%"), (1.0, 1e9, ">=1.0%"))
STUDY_VARIANT = sm.Variant("GAPPLAN", "5m")         # the walk's timeframe (5m risk clip) and ATM vehicle


def load_prereg(path: Path = PREREG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def digest(path: Path = PREREG) -> str:
    from backtest.core.holdout_once import digest as normalised   # T-2968: one digest, line endings normalised
    return normalised(path)


# ── the registered trials ─────────────────────────────────────────────────────────────────────────────────────
def trial_specs() -> list[tuple[str, str, str, str, bool]]:
    """(instrument, gap side, opening range, plan, with the NIFTY day) in pre-registration order."""
    return [(inst, side, rng, plan, wn) for inst in INSTRUMENT_NAMES for side in SIDES for rng in RANGES
            for plan in PLANS for wn in (False, True)]


def spec_name(inst: str, side: str, rng: str, plan: str, wn: bool) -> str:
    return f"{inst}|{side}|{rng}|{plan}" + ("|WITHNIFTY" if wn else "")


REFERENCE = "NO PLAN (live: no contract on a crossed-band day)"     # never a trial, never run
VARIANTS = [REFERENCE] + [spec_name(*s) for s in trial_specs()]


# ── gap days (facts known at the open) ────────────────────────────────────────────────────────────────────────
def daily_ohlc(bars5: list, until: str | None) -> tuple[list[str], dict]:
    """Every cache session up to ``until`` (inclusive; None = all) -> (high, low, close, five-minute bar count)."""
    agg: dict = {}
    for b in bars5:
        s = b.ts.date().isoformat()
        if until is not None and s > until:
            continue
        h, l, c, n, last = agg.get(s, (-math.inf, math.inf, None, 0, None))
        if last is None or b.ts >= last:
            c, last = b.close, b.ts
        agg[s] = (max(h, b.high), min(l, b.low), c, n + 1, last)
    days = sorted(agg)
    return days, {s: v[:4] for s, v in agg.items()}


def gap_days(d: sm.Data, days: list[str], ohlc: dict, min_bars: int) -> dict[str, dict]:
    """session -> {side GAPUP / GAPDN, gap % vs the previous close} for every kept session whose first open is
    outside the previous cache session's range; the previous session must be complete (>= ``min_bars``)."""
    pos = {s: i for i, s in enumerate(days)}
    out = {}
    for k, day in enumerate(d.days):
        s = day.isoformat()
        i = pos.get(s)
        if not i:
            continue
        ph, pl, pc, n = ohlc[days[i - 1]]
        if n < min_bars:
            continue                                            # previous session not verified: fails closed
        o = d.o[d.first[k]]
        side = "GAPUP" if o > ph else "GAPDN" if o < pl else None
        if side:
            out[s] = {"side": side, "gap_pct": round((o / pc - 1) * 100, 3), "prev": days[i - 1]}
    return out


# ── the plans ─────────────────────────────────────────────────────────────────────────────────────────────────
def plan_signals(d: sm.Data, gaps: dict, side: str, rng: str, plan: str) -> list[sm.Signal]:
    """The first 5-minute close beyond the opening range on the plan's side, on the gap days of ``side``."""
    n = RANGES[rng]
    g = 1 if side == "GAPUP" else -1
    want = g if plan == "GO" else -g
    out = []
    for k, day in enumerate(d.days):
        if (gaps.get(day.isoformat()) or {}).get("side") != side:
            continue
        a, z = d.first[k], d.last[k]
        if a + n > z:
            continue
        hi, lo = max(d.h[a:a + n]), min(d.l[a:a + n])
        for i in range(a + n, z + 1):
            if want == 1 and d.c[i] > hi:
                out.append(sm.Signal(i, 1, lo)); break
            if want == -1 and d.c[i] < lo:
                out.append(sm.Signal(i, -1, hi)); break
    return out


def nifty_closes(d: sm.Data) -> dict:
    """NIFTY 50 bar open time -> (session open, close, close LOOKBACK_BARS earlier in the session or None)."""
    out = {}
    for i in range(len(d.ts)):
        a = d.first[d.sess[i]]
        out[d.ts[i]] = (d.o[a], d.c[i], d.c[i - LOOKBACK_BARS] if i - LOOKBACK_BARS >= a else None)
    return out


def with_nifty(d: sm.Data, sig: sm.Signal, ref: dict) -> bool:
    got = ref.get(d.ts[sig.i])
    if got is None:
        return False                                            # no NIFTY 50 bar at that time: fails closed
    return with_day(sig.side, got[0], got[1], got[2], *WITH_DAY)["ok"]


def trial_rows(d, gaps, side, rng, plan, wn, p, times, pricer, ref) -> list[dict]:
    sigs = plan_signals(d, gaps, side, rng, plan)
    if wn:
        sigs = [s for s in sigs if with_nifty(d, s, ref)]
    return sm.walk_rows(d, STUDY_VARIANT, sigs, p, times, pricer)


# ── stress (report only) ──────────────────────────────────────────────────────────────────────────────────────
def size_bucket(gap_pct: float | None) -> str | None:
    if gap_pct is None:
        return None
    return next(lbl for lo, hi, lbl in SIZE_BUCKETS if lo <= abs(gap_pct) < hi)


def stress(rows: list[dict]) -> dict:
    reg: dict = defaultdict(list)
    yrs: dict = defaultdict(list)
    size: dict = defaultdict(list)
    for x in rows:
        reg[str(x.get("regime"))].append(x)
        yrs[x["session"][:4]].append(x)
        size[str(size_bucket(x.get("gap_open_pct")))].append(x)
    years = {y: vs._mean(v)["mean_net_r"] for y, v in sorted(yrs.items())}
    worst = min(years.items(), key=lambda kv: kv[1]) if years else None
    return {"by_regime": {k: vs._mean(v) for k, v in sorted(reg.items())},
            "by_gap_size": {k: vs._mean(size[k]) for k in [b[2] for b in SIZE_BUCKETS] if k in size},
            "years": years, "worst_year": list(worst) if worst else None,
            "worst_trade_r": min((x["net_r"] for x in rows), default=None)}


def gap_counts(gaps: dict, sessions: set[str]) -> dict:
    return {s: sum(1 for k, v in gaps.items() if k in sessions and v["side"] == s) for s in SIDES}


# ── run ───────────────────────────────────────────────────────────────────────────────────────────────────────
def run(out: Path, holdout: bool = False) -> dict:
    from backtest.baseline import expectancy_interval, expectancy_p_value
    from backtest.core import data_root, engine, load_config
    from backtest.core.certify import bh_adjusted
    from backtest.core.data import Cache
    from backtest.splits import embargoed_split
    from backtest.tools.index_study_common import INSTRUMENTS, SELECTION_END, development_windows
    from strategy_lab.stats import deflated_sharpe_from_returns, pbo_cscv
    tm = sm.load_prereg()
    p = tm["params"]
    min_bars = tm["data"]["min_session_bars"]
    key = digest()
    from backtest.core.holdout_once import marker as spent_marker   # T-2968: also the committed ledger
    marker = spent_marker(PREREG, out)
    if holdout:
        if marker.exists():
            return {"status": "REFUSED_SPENT_HOLDOUT", "prereg": key}
        if not (out / "gap_day_report.json").exists():
            return {"status": "REFUSED_NO_DEVELOPMENT_REPORT", "prereg": key}
    config = load_config()
    cache = Cache(data_root(config), config)
    ctx = engine.Context(config, cache)
    regime = engine.regime_labeller(ctx)
    entry_from, entry_until, exit_by = sm.session_times()
    times = {"from": sm.hm(entry_from), "until": sm.hm(entry_until), "exit_by": sm.hm(exit_by),
             "cut": sm.hm(p["owner"]["last_entry"])}
    report = {"label": LABEL, "ticket": TICKET, "prereg": PREREG.name, "prereg_digest": key, "holdout": holdout,
              "times": [entry_from, entry_until, exit_by], "windows": None, "gap_days": {}, "variants": {}}
    built = {}
    for symbol in INSTRUMENTS:
        bars5 = cache.bars("5minute", symbol)
        all_s = sorted({b.ts.date().isoformat() for b in bars5})
        windows = development_windows(all_s)
        hold = set(embargoed_split(all_s)["holdout"]) if holdout else set()
        report["windows"] = report["windows"] or {k: ([min(v), max(v), len(v)] if isinstance(v, set) and v else v)
                                                  for k, v in windows.items()}
        if holdout:
            report["windows"]["holdout"] = [min(hold), max(hold), len(hold)] if hold else None
        keep = windows["development"] | hold
        days, ohlc = daily_ohlc(bars5, None if holdout else max(windows["development"]))
        d = sm.build_data(bars5, keep, min_bars)
        _, vix = engine.iv_inputs(ctx, d.days[-1] + timedelta(days=1))
        sm.daily_context(d, p, vix, regime)
        gaps = gap_days(d, days, ohlc, min_bars)
        report["gap_days"][symbol] = {w: gap_counts(gaps, s) for w, s in
                                      (("selection", windows["selection"]), ("oos", windows["oos"]), ("holdout", hold))}
        built[symbol] = (d, windows, hold, sm.Pricer(ctx, INSTRUMENTS[symbol], symbol), gaps)
    ref = nifty_closes(built[NIFTY][0])
    sink = gzip.open(out / ("gap_day_holdout_trades.jsonl.gz" if holdout else "gap_day_trades.jsonl.gz"),
                     "wt", encoding="utf-8")
    plain_rows: dict = {}
    for inst, side, rng, plan, wn in trial_specs():
        d, windows, hold, pricer, gaps = built[inst]
        name = spec_name(inst, side, rng, plan, wn)
        rows = trial_rows(d, gaps, side, rng, plan, wn, p, times, pricer, ref)
        for x in rows:
            x["variant"] = name
            x["regime"] = regime(date.fromisoformat(x["session"]))
            x["gap_open_pct"] = gaps[x["session"]]["gap_pct"]
            x["part"] = ("holdout" if x["session"] in hold else
                         "selection" if x["session"] <= SELECTION_END else "oos")
            sink.write(json.dumps(x) + "\n")
        if not wn:
            plain_rows[(inst, side, rng, plan)] = rows
        br = plain_rows.get((inst, side, rng, plan)) if wn else None
        entry = {"instrument": inst, "gap_side": side, "opening_range": rng, "plan": plan, "with_nifty": wn}
        if holdout:
            hr = [x for x in rows if x["part"] == "holdout"]
            m = sm.metrics(hr)
            entry.update(holdout=m, status=op.holdout_verdict(m), stress=stress(hr),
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
                     paired_vs_base=pair, stress=stress(rows),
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
        trials = len(read_rows(STUDY_REGISTER))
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
    (out / ("gap_day_holdout.json" if holdout else "gap_day_report.json")).write_text(
        json.dumps(report, indent=1, default=str), encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out")
    parser.add_argument("--holdout", action="store_true", help="score the holdout ONCE for every trial")
    parser.add_argument("--final", action="store_true", help="write the judged, ranked table from the two reports")
    parser.add_argument("--register", metavar="YYYY-MM-DD", help="register every trial (before the development run)")
    args = parser.parse_args(argv)
    if args.register:
        from backtest import trial_ledger
        from backtest.core import gate_store
        n = trial_ledger.register(trial_ledger.study_rows(TICKET, "backtest.tools.gap_day_study", ["MODELLED"],
                                                          args.register, gate_store.gate_config_version(), FAMILY))
        print(f"{n} T-2882 trials registered")
        return 0
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.final:
        dev = json.loads((out / "gap_day_report.json").read_text(encoding="utf-8"))
        hold = json.loads((out / "gap_day_holdout.json").read_text(encoding="utf-8"))
        rows = vs.judged(dev, hold)
        (out / "gap_day_ranked.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
        (out / "gap_day_ranked.txt").write_text(vs.table_text(rows) + "\n", encoding="utf-8")
        print(vs.table_text(rows))
        return 0
    report = run(out, args.holdout)
    print(json.dumps({k: v.get("status") for k, v in report.get("variants", {}).items()} or report, indent=0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
