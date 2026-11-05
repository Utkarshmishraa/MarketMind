"""T-2648 research strategy library (mandate W6): published strategy families adapted to what MarketMind can trade,
each a labelled RESEARCH candidate. RESEARCH ONLY: nothing here changes a live rule, card or setting; no Kite call;
reads the backtest cache read-only; never alerting.

Every value comes from ``backtest/studies/t2648_strategy_library_preregistration.json`` (committed before this code).
The data, the walk, the option leg, the costs and the metrics are ``strategy_matrix_study``'s; the development bar, the
holdout bar and the paired comparison are ``owner_pattern_study``'s; the tiers and the ranked table are
``variant_search_study``'s; the one-read holdout is ``backtest.core.holdout_once`` (one engine, one judge).

    python -m backtest.tools.strategy_library_study --register YYYY-MM-DD   (before the development run)
    python -m backtest.tools.strategy_library_study --out <dir>             (development; no bar after it is walked)
    python -m backtest.tools.strategy_library_study --out <dir> --holdout   (scores the holdout ONCE, every trial)
    python -m backtest.tools.strategy_library_study --out <dir> --final     (the ranked table; reads no data)
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from statistics import median

from backtest.tools import owner_pattern_study as op
from backtest.tools import strategy_matrix_study as sm
from backtest.tools import variant_search_study as vs

PREREG = Path(__file__).resolve().parents[1] / "studies" / "t2648_strategy_library_preregistration.json"
LABEL = ("RESEARCH · MODELLED option premium = UPPER BOUND (T-2647) · index + F&O stocks on today's catalogue "
         "(survivorship-biased) · T-2648 strategy library · never live, never alerting · UNPROVEN unless the holdout "
         "confirms")
TICKET, FAMILY = "T-2648", "STRATEGY_LIBRARY"
INDEX_NAMES = sm.INSTRUMENT_NAMES
STOCKS = "FNO STOCKS"
NIFTY = "NIFTY 50"
INDEX_CANDIDATES = ("TSMOM12", "TSMOM12|VOLMANAGED", "TRB50", "TRB200", "INTRADAY_MOM")
STOCK_CANDIDATES = ("XSMOM6", "XSMOM6|VOLMANAGED", "HIGH52", "STREV1W")
FIRST_HALF_HOUR = "CM_CAS.open+30m"         # 09:45 IST: the close ending the first half-hour (shared.session anchor)
FAR = 0.5                                   # structural stop 50 % away: the walk clips it to the timeframe's upper bound

# candidate -> (walk variant, min calendar days to expiry) - prereg 'candidates'
PLAN = {
    "TSMOM12": (sm.Variant("TSMOM12", "D", hold=21), 38),
    "TSMOM12|VOLMANAGED": (sm.Variant("TSMOM12", "D", hold=21), 38),
    "TRB50": (sm.Variant("TRB50", "D", hold=10), 22),
    "TRB200": (sm.Variant("TRB200", "D", hold=10), 22),
    "INTRADAY_MOM": (sm.Variant("INTRADAY_MOM", "5m"), 2),
    "XSMOM6": (sm.Variant("XSMOM6", "D", hold=21), 38),
    "XSMOM6|VOLMANAGED": (sm.Variant("XSMOM6", "D", hold=21), 38),
    "HIGH52": (sm.Variant("HIGH52", "D", hold=21), 38),
    "STREV1W": (sm.Variant("STREV1W", "D", hold=5), 15),
}
BASE_OF = {"TSMOM12|VOLMANAGED": "TSMOM12", "XSMOM6|VOLMANAGED": "XSMOM6"}
TSMOM_BARS, VAR_BARS, VAR_MIN_HISTORY = 252, 21, 12
XS_FORM, XS_SKIP, XS_DECILE = 126, 5, 0.10
H52_BARS, H52_SHARE = 252, 0.30
REV_BARS, REV_DECILE = 5, 0.10
MAX_GAP_DAYS = 5


def load_prereg(path: Path = PREREG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def digest(path: Path = PREREG) -> str:
    from backtest.core.holdout_once import digest as normalised
    return normalised(path)


def trial_names() -> list[str]:
    return [f"{i}|{c}" for i in INDEX_NAMES for c in INDEX_CANDIDATES] + [f"{STOCKS}|{c}" for c in STOCK_CANDIDATES]


REFERENCE = "NO TRADE (none of these families is live)"          # never a trial, never run
VARIANTS = [REFERENCE] + trial_names()


# ── decision sessions and daily features (prior information only: bars up to and including the decision) ───────
def month_ends(sessions: list[str]) -> list[str]:
    """The last session of each calendar month in ``sessions`` (sorted ISO dates)."""
    out: dict = {}
    for s in sorted(sessions):
        out[s[:7]] = s
    return sorted(out.values())


def week_ends(sessions: list[str]) -> list[str]:
    """The last session of each ISO week."""
    out: dict = {}
    for s in sorted(sessions):
        out[date.fromisoformat(s).isocalendar()[:2]] = s
    return sorted(out.values())


class Daily:
    """One symbol's daily bars as arrays, indexed by ISO session."""

    def __init__(self, bars: list) -> None:
        bars = sorted(bars, key=lambda b: b.session)
        self.s = [b.session.isoformat() for b in bars]
        self.c = [float(b.close) for b in bars]
        self.h = [float(b.high) for b in bars]
        self.pos = {s: i for i, s in enumerate(self.s)}

    def ret(self, s: str, back: int, skip: int = 0) -> float | None:
        i = self.pos.get(s)
        if i is None or i - skip - back < 0 or i - skip < 0:
            return None
        a, b = self.c[i - skip - back], self.c[i - skip]
        return b / a - 1 if a > 0 else None

    def realised_var(self, s: str, n: int = VAR_BARS) -> float | None:
        i = self.pos.get(s)
        if i is None or i - n < 0:
            return None
        return sum(math.log(self.c[t] / self.c[t - 1]) ** 2 for t in range(i - n + 1, i + 1))

    def channel(self, s: str, n: int) -> int:
        """BLL trading range break: +1 close above the previous n closes' max, -1 below their min, else 0."""
        i = self.pos.get(s)
        if i is None or i - n < 0:
            return 0
        prev = self.c[i - n:i]
        return 1 if self.c[i] > max(prev) else -1 if self.c[i] < min(prev) else 0

    def high_ratio(self, s: str, n: int = H52_BARS) -> float | None:
        i = self.pos.get(s)
        if i is None or i - n + 1 < 0:
            return None
        hi = max(self.h[i - n + 1:i + 1])
        return self.c[i] / hi if hi > 0 else None


def sign(x: float | None) -> int:
    return 0 if x is None or x == 0 else (1 if x > 0 else -1)


def vol_keep(decisions: list[str], var_of) -> set[str]:
    """Moreira-Muir as take / skip: a decision is kept when its realised variance is <= the median of the variance at
    every EARLIER decision (at least VAR_MIN_HISTORY earlier ones with a value; fewer -> skipped, fails closed)."""
    keep, hist = set(), []
    for s in sorted(decisions):
        v = var_of(s)
        if v is None:
            continue
        if len(hist) >= VAR_MIN_HISTORY and v <= median(hist):
            keep.add(s)
        hist.append(v)
    return keep


def index_sides(cand: str, daily: Daily, sessions: list[str], keep_vol: set[str] | None = None) -> dict[str, int]:
    """Decision session -> side for a positional index candidate."""
    if cand.startswith("TSMOM12"):
        out = {s: sign(daily.ret(s, TSMOM_BARS)) for s in month_ends(sessions)}
        if cand.endswith("VOLMANAGED"):
            out = {s: v for s, v in out.items() if s in (keep_vol or set())}
    elif cand in ("TRB50", "TRB200"):
        n = int(cand[3:])
        out = {s: daily.channel(s, n) for s in sessions}
    else:
        raise ValueError(cand)
    return {s: v for s, v in out.items() if v}


def ranked_picks(scores: dict[str, float], share: float, reverse: bool = False) -> dict[str, int]:
    """Top ``share`` (ceil) -> +1 (CE), bottom ``share`` -> -1 (PE); ``reverse`` flips them (reversal: losers CE).
    Ties are broken by symbol so a run is reproducible; fewer than 2 names -> none."""
    from shared.observability.percentile import nearest_rank
    names = sorted(scores, key=lambda k: (scores[k], k))
    n = int(nearest_rank(range(1, len(names) + 1), share) or 0)      # ceil(len * share), the one nearest rank
    if len(names) < 2 or n * 2 > len(names):
        return {}
    hi, lo = (1, -1) if not reverse else (-1, 1)
    return {**{k: lo for k in names[:n]}, **{k: hi for k in names[-n:]}}


def stock_picks(cand: str, dailies: dict[str, Daily], sessions: list[str], keep_vol: set[str] | None = None
                ) -> dict[str, dict[str, int]]:
    """symbol -> {decision session -> side} for a cross-sectional stock candidate."""
    out: dict = defaultdict(dict)
    if cand.startswith("XSMOM6"):
        dec, share, rev = month_ends(sessions), XS_DECILE, False
        score = lambda d, s: d.ret(s, XS_FORM, XS_SKIP)
        if cand.endswith("VOLMANAGED"):
            dec = [s for s in dec if s in (keep_vol or set())]
    elif cand == "HIGH52":
        dec, share, rev = month_ends(sessions), H52_SHARE, False
        score = lambda d, s: d.high_ratio(s)
    elif cand == "STREV1W":
        dec, share, rev = week_ends(sessions), REV_DECILE, True
        score = lambda d, s: d.ret(s, REV_BARS)
    else:
        raise ValueError(cand)
    for s in dec:
        scores = {}
        for sym, d in dailies.items():
            x = score(d, s)
            if x is not None:
                scores[sym] = x
        for sym, side in ranked_picks(scores, share, rev).items():
            out[sym][s] = side
    return dict(out)


# ── signals on the walk's 5-minute data ───────────────────────────────────────────────────────────────────────
def session_signals(d: sm.Data, sides: dict[str, int]) -> list[sm.Signal]:
    """A decision at the close of session s -> a signal on that session's last 5-minute bar (entry = the next
    session's first open), only when the next kept session is at most MAX_GAP_DAYS calendar days later."""
    out = []
    for k, day in enumerate(d.days):
        side = sides.get(day.isoformat())
        if not side or k + 1 >= len(d.days) or (d.days[k + 1] - day).days > MAX_GAP_DAYS:
            continue
        i = d.last[k]
        out.append(sm.Signal(i, side, d.c[i] * (1 - side * FAR), target=False))
    return out


def intraday_mom_signals(d: sm.Data, decide) -> list[sm.Signal]:
    """Gao-Han-Li-Zhou: sign of (close of the bar ending the first half-hour / previous session close - 1), traded
    from the bar closing at ``decide`` (the plan window's last entry) to the plan exit. ``decide`` is a time."""
    import shared.session
    out = []
    for k in range(1, len(d.days)):
        if (d.days[k] - d.days[k - 1]).days > MAX_GAP_DAYS:
            continue
        a, z = d.first[k], d.last[k]
        t30 = shared.session.resolve_time(FIRST_HALF_HOUR, d.days[k])
        i30 = next((i for i in range(a, z + 1) if d.close_time(i) == t30), None)
        idec = next((i for i in range(a, z + 1) if d.close_time(i) == decide), None)
        if i30 is None or idec is None or idec <= i30:
            continue
        side = sign(d.c[i30] / d.c[d.last[k - 1]] - 1)
        if side:
            out.append(sm.Signal(idec, side, d.c[idec] * (1 - side * FAR), target=False))
    return out


def rows_for(d, cand, sigs, p, times, pricer) -> list[dict]:
    v, min_days = PLAN[cand]
    q = dict(p, swing_min_expiry_days=min_days, min_days_to_expiry=min_days)
    return sm.walk_rows(d, v, sigs, q, times, pricer)


# ── stress (report only) ──────────────────────────────────────────────────────────────────────────────────────
def stress(rows: list[dict]) -> dict:
    side: dict = defaultdict(list)
    yrs: dict = defaultdict(list)
    for x in rows:
        side[x["side"]].append(x)
        yrs[x["session"][:4]].append(x)
    years = {y: vs._mean(v)["mean_net_r"] for y, v in sorted(yrs.items())}
    worst = min(years.items(), key=lambda kv: kv[1]) if years else None
    und = [x["underlying_r"] for x in rows if x.get("underlying_r") is not None]
    return {"by_side": {k: vs._mean(v) for k, v in sorted(side.items())}, "years": years,
            "worst_year": list(worst) if worst else None,
            "worst_trade_r": min((x["net_r"] for x in rows), default=None),
            "underlying_gross_r_mean": round(sum(und) / len(und), 4) if und else None,
            "instruments": len({x.get("instrument") for x in rows})}


# ── run ───────────────────────────────────────────────────────────────────────────────────────────────────────
def stock_universe(cache) -> list[str]:
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    return sorted(u for u in cache.contracts() if u not in INDEX_SPOT_NAMES)


def run(out: Path, holdout: bool = False, limit_stocks: int | None = None) -> dict:
    from backtest.baseline import expectancy_interval, expectancy_p_value
    from backtest.core import data_root, engine, load_config
    from backtest.core.certify import bh_adjusted
    from backtest.core.data import Cache
    from backtest.core.holdout_once import marker as spent_marker
    from backtest.splits import embargoed_split
    from backtest.tools.index_study_common import INSTRUMENTS, SELECTION_END, development_windows
    from strategy_lab.stats import deflated_sharpe_from_returns, pbo_cscv
    p = sm.load_prereg()["params"]
    min_bars = sm.load_prereg()["data"]["min_session_bars"]
    key = digest()
    marker = spent_marker(PREREG, out)
    if holdout:
        if marker.exists():
            return {"status": "REFUSED_SPENT_HOLDOUT", "prereg": key}
        if not (out / "strategy_library_report.json").exists():
            return {"status": "REFUSED_NO_DEVELOPMENT_REPORT", "prereg": key}
    config = load_config()
    cache = Cache(data_root(config), config)
    ctx = engine.Context(config, cache)
    regime = engine.regime_labeller(ctx)
    entry_from, entry_until, exit_by = sm.session_times()
    times = {"from": sm.hm(entry_from), "until": sm.hm(entry_until), "exit_by": sm.hm(exit_by),
             "cut": sm.hm(p["owner"]["last_entry"])}
    all_s = sorted({b.ts.date().isoformat() for b in cache.bars("5minute", NIFTY)})
    windows = development_windows(all_s)
    hold = set(embargoed_split(all_s)["holdout"]) if holdout else set()
    keep = windows["development"] | hold
    decide = sorted(keep)                                     # decision sessions: development (+ holdout) only
    report = {"label": LABEL, "ticket": TICKET, "prereg": PREREG.name, "prereg_digest": key, "holdout": holdout,
              "times": [entry_from, entry_until, exit_by], "variants": {}, "universe": None,
              "windows": {k: ([min(v), max(v), len(v)] if isinstance(v, set) and v else v) for k, v in windows.items()}}
    if holdout:
        report["windows"]["holdout"] = [min(hold), max(hold), len(hold)] if hold else None
    rows_by: dict[str, list] = defaultdict(list)

    def label(rows, name, inst):
        for x in rows:
            x["variant"], x["instrument"] = name, inst
            x["regime"] = regime(date.fromisoformat(x["session"]))
            x["part"] = ("holdout" if x["session"] in hold else
                         "selection" if x["session"] <= SELECTION_END else "oos")
        rows_by[name].extend(rows)

    nifty_daily = Daily(cache.daily(NIFTY))
    for inst in INDEX_NAMES:
        d = sm.build_data(cache.bars("5minute", inst), keep, min_bars)
        daily = Daily(cache.daily(inst))
        pricer = sm.Pricer(ctx, INSTRUMENTS[inst], inst)
        kv = vol_keep(month_ends(decide), daily.realised_var)
        for cand in INDEX_CANDIDATES:
            if cand == "INTRADAY_MOM":
                sigs = intraday_mom_signals(d, times["until"])
            else:
                sigs = session_signals(d, index_sides(cand, daily, decide, kv))
            label(rows_for(d, cand, sigs, p, times, pricer), f"{inst}|{cand}", inst)
    universe = [u for u in stock_universe(cache)][: limit_stocks or None]
    dailies = {}
    for u in universe:
        bars = cache.daily(u)
        if bars:
            dailies[u] = Daily(bars)
    kv_mkt = vol_keep(month_ends(decide), nifty_daily.realised_var)
    picks = {c: stock_picks(c, dailies, decide, kv_mkt) for c in STOCK_CANDIDATES}
    report["universe"] = {"catalogue_stocks": len(universe), "with_daily": len(dailies),
                          "picked": {c: len(v) for c, v in picks.items()}}
    for u in sorted(dailies):
        wanted = {c: picks[c].get(u) for c in STOCK_CANDIDATES if picks[c].get(u)}
        if not wanted:
            continue
        bars5 = cache.bars("5minute", u)
        if not bars5:
            continue
        d = sm.build_data(bars5, keep, min_bars)
        del bars5
        pricer = sm.Pricer(ctx, u, u)
        for cand, sides in wanted.items():
            label(rows_for(d, cand, session_signals(d, sides), p, times, pricer), f"{STOCKS}|{cand}", u)
    sink = gzip.open(out / ("strategy_library_holdout_trades.jsonl.gz" if holdout else "strategy_library_trades.jsonl.gz"),
                     "wt", encoding="utf-8")
    for name in trial_names():
        for x in sorted(rows_by[name], key=lambda r: r["entry_at"]):
            sink.write(json.dumps(x) + "\n")
    sink.close()
    for name in trial_names():
        rows = sorted(rows_by[name], key=lambda r: r["entry_at"])
        inst, cand = name.split("|", 1)
        base = BASE_OF.get(cand)
        br = sorted(rows_by[f"{inst}|{base}"], key=lambda r: r["entry_at"]) if base else None
        entry = {"instrument": inst, "candidate": cand}
        if holdout:
            hr = [x for x in rows if x["part"] == "holdout"]
            m = sm.metrics(hr)
            entry.update(holdout=m, status=op.holdout_verdict(m), stress=stress(hr),
                         p_value=expectancy_p_value([x["net_r"] for x in hr], [x["session"] for x in hr]) if hr else None,
                         paired_vs_base=op.paired(hr, [x for x in br if x["part"] == "holdout"], hold) if br else None)
            report["variants"][name] = entry
            continue
        s = sm.summarize(rows, {})
        whole = (expectancy_interval([x["net_r"] for x in rows], [x["session"] for x in rows], ci_level=0.90)
                 if rows else {})
        pair = {w: op.paired(rows, br, windows[w]) for w in ("selection", "oos")} if br is not None else None
        sel, oos = s["selection"], s["oos"]
        entry.update(selection=sel, oos=oos, development=sm.metrics(rows), positive_years=s["positive_years"],
                     walk_forward_years=s["walk_forward_years"], whole_development=whole,
                     p_value=expectancy_p_value([x["net_r"] for x in rows], [x["session"] for x in rows]) if rows else None,
                     paired_vs_base=pair, stress=stress(rows),
                     status=op.verdict(sel, oos, (whole.get("ci") or [None])[0], s["positive_years"], pair),
                     _session_r_selection=s["_session_r_selection"], _months=s["_months"])
        report["variants"][name] = entry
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
            report["variants"][n]["bh_p"] = adj.get(n)
        report["fdr_q"] = op.load_validation_fdr() or 0.10
        report["dsr_trials"] = trials
    (out / ("strategy_library_holdout.json" if holdout else "strategy_library_report.json")).write_text(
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
        n = trial_ledger.register(trial_ledger.study_rows(TICKET, "backtest.tools.strategy_library_study",
                                                          ["MODELLED"], args.register,
                                                          gate_store.gate_config_version(), FAMILY))
        print(f"{n} T-2648 trials registered")
        return 0
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.final:
        dev = json.loads((out / "strategy_library_report.json").read_text(encoding="utf-8"))
        hold = json.loads((out / "strategy_library_holdout.json").read_text(encoding="utf-8"))
        rows = vs.judged(dev, hold)
        (out / "strategy_library_ranked.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
        (out / "strategy_library_ranked.txt").write_text(vs.table_text(rows) + "\n", encoding="utf-8")
        print(vs.table_text(rows))
        return 0
    report = run(out, args.holdout)
    print(json.dumps({k: v.get("status") for k, v in report.get("variants", {}).items()} or report, indent=0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
