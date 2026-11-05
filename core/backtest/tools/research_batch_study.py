"""Research batch 6 Nov 2026 (T-2757, T-2914, T-2350, T-1726, T-2961): one pre-registered study, one holdout read.
RESEARCH ONLY: nothing here changes a live rule, card or setting; no Kite call; reads a read-only copy of the cache.

Every value comes from ``backtest/studies/t2757_research_batch_preregistration.json`` (committed before this code).
Part A re-runs the one replay engine (``backtest.core.engine.run``) twice with the pre-registered overrides (the live
loss filters in shadow mode, so every verdict is on the row; E10 = a first staged target at 1.0 R) and scores
populations of its trade rows: the cost_share filter at 1.5 R targets (T-2757), a first target at 1.0 R (T-2350), the
same-side cap (T-2914) and stock entries in the 15 minutes after the first 15 (T-1726). Part B re-uses the T-2954 index walk for NIFTY BANK fixes
(T-2961). The judge is ``owner_pattern_study``'s (development bar, holdout bar, paired comparison), the ranking
``variant_search_study``'s.

    python -m backtest.tools.research_batch_study --register YYYY-MM-DD          (before the development run)
    python -m backtest.tools.research_batch_study --engine E15|E10 --out <dir>   (an engine re-run; scores nothing)
    python -m backtest.tools.research_batch_study --out <dir>                    (development; holdout dropped)
    python -m backtest.tools.research_batch_study --out <dir> --holdout          (scores the holdout ONCE, every trial)
    python -m backtest.tools.research_batch_study --out <dir> --final            (the ranked table; reads no data)
"""
from __future__ import annotations

import argparse
import copy
import gzip
import json
import math
import random
from collections import defaultdict
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

from backtest.tools import owner_pattern_study as op
from backtest.tools import strategy_matrix_study as sm
from backtest.tools import variant_search_study as vs

PREREG = Path(__file__).resolve().parents[1] / "studies" / "t2757_research_batch_preregistration.json"
LABEL = ("RESEARCH · MODELLED option premium (Black-Scholes, VIX_PATH IV) · stocks on today's F&O list "
         "(CURRENT_LIST_SURVIVORSHIP) · research batch 6 Nov 2026 · UNPROVEN unless the holdout confirms")
FAMILY = "RESEARCH_BATCH_6NOV"
DEV_FROM, DEV_TO, HOLD_FROM = "2016-10-18", "2024-04-24", "2024-04-29"
OPTION_FAMILIES = ("STAGED_BREAKOUT", "STAGED_BREAKDOWN", "INTRADAY_BREAKOUT", "INTRADAY_BREAKDOWN")
STAGED_FAMILIES = OPTION_FAMILIES[:2]
ENGINE_RUNS = {"E15": {"targets_r": None, "families": OPTION_FAMILIES},
               "E10": {"targets_r": [1.0, 1.5, 2.0], "families": STAGED_FAMILIES}}
SIDES = ("CE", "PE")
CS_RULES = {"CS_OFF": None, "CS15": 15.0, "CS10": 10.0, "CS075": 7.5}
CAPS = {"CAP3": 3, "CAP5": 5}
# T-1726: the early window = the cash open + 15 / + 30 minutes (09:30 / 09:45 IST in every era so far), shared.session
EARLY_FROM, EARLY_UNTIL = "CM_CAS.open+15m", "CM_CAS.open+30m"
BANK = "NIFTY BANK"
B_REFS = {"ORB": f"{BANK}|ORB(60)|15m", "STAGED": f"{BANK}|STAGED|5m"}
B_TRIALS = ("ORB(60)|15m|WITHSELF", "ORB(60)|15m|BOTHDAY", "ORB(60)|15m|WITHSELF|CHOP_ER", "ORB(60)|15m|WIDE",
            "ORB(60)|15m|WITHSELF|WIDE", "ORB(90)|15m", "ORB(120)|15m", "ORB(120)|15m|WITHSELF",
            "STAGED|5m|WITHSELF", "STAGED|5m|BOTHDAY", "STAGED|5m|WIDE", "STAGED|5m|WITHSELF|CHOP_ER")
WIDE_FACTOR = 1.5
WEEKLY_LAST = "2024-11-13"          # NSE/FAOP/64506: the last BANKNIFTY weekly expiry (backtest.yaml weekly_expiries)
BOOT_SEEDS = {"T-2757": 2757, "T-2914": 2914, "T-1726": 1726}


def load_prereg(path: Path = PREREG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def digest(path: Path = PREREG) -> str:
    from backtest.core.holdout_once import digest as normalised
    return normalised(path)


# ── the registered trials ─────────────────────────────────────────────────────────────────────────────────────
def trial_names() -> dict[str, list[str]]:
    """ticket -> its trial names, in pre-registration order."""
    return {"T-2757": [f"T-2757|{s}|{r}" for s in SIDES for r in CS_RULES],
            "T-2350": [f"T-2350|{s}|{r}" for s in SIDES for r in ("T1R10_ALL", "T1R10_INDEX")],
            "T-2914": [f"T-2914|{s}|{r}" for s in SIDES for r in ("NOCAP", "CAP3", "HELD3", "CAP5")],
            "T-1726": [f"T-1726|{s}|{r}" for s in SIDES for r in ("EARLY", "NOT_EARLY")],
            "T-2961": [f"{BANK}|{t}" for t in B_TRIALS]}


VARIANTS = ["(live rules)"] + [n for names in trial_names().values() for n in names]


# ── Part A: the engine re-runs ────────────────────────────────────────────────────────────────────────────────
def engine_overrides(name: str, config: dict, params: dict) -> tuple[dict, dict]:
    """(backtest config, ideas params) of a pre-registered engine run: copies, the committed files untouched."""
    spec = ENGINE_RUNS[name]
    cfg, prm = copy.deepcopy(config), copy.deepcopy(params)
    cfg["engine"]["families"] = list(spec["families"])
    cfg["engine"]["modelled"]["fo_membership"]["missing_history"] = "current_list"
    prm["staged"]["loss_filters"]["mode"] = "shadow"
    if spec["targets_r"] is not None:
        prm["staged"]["targets_r"] = list(spec["targets_r"])
    return cfg, prm


def engine_run(name: str, out: Path, symbols: list[str] | None = None, workers: int | None = None) -> dict:
    """Re-run the replay engine with ``name``'s overrides; every trade row (holdout sessions too, sealed: only the
    holdout run reads them) to ``<out>/engine_<name>.jsonl.gz``. The worker processes are forked, so they inherit the
    patched parameter loader."""
    import multiprocessing
    from backtest.core import engine, load_config
    cfg, prm = engine_overrides(name, load_config(), engine.load_params())
    engine.load_params = lambda path=None: copy.deepcopy(prm)
    summary: dict = {}
    trades = engine.run(cfg, symbols=symbols, intervals=["5minute"], layers=["MODELLED"], workers=workers,
                        incremental=False, summary=summary)
    out.mkdir(parents=True, exist_ok=True)
    with gzip.open(out / f"engine_{name}.jsonl.gz", "wt", encoding="utf-8") as sink:
        for t in trades:
            sink.write(json.dumps(t, separators=(",", ":"), default=str) + "\n")
    meta = {"name": name, "trades": len(trades), "summary": summary, "start_method": multiprocessing.get_start_method(),
            "targets_r": prm["staged"].get("targets_r"), "loss_filters_mode": prm["staged"]["loss_filters"]["mode"],
            "families": cfg["engine"]["families"], "prereg_digest": digest()}
    (out / f"engine_{name}.meta.json").write_text(json.dumps(meta, indent=1, default=str), encoding="utf-8")
    return meta


def index_roots() -> set[str]:
    from backtest.core import load_config
    return set(load_config()["engine"]["modelled"]["fo_membership"].get("index_since") or {})


def part_of(session: str) -> str | None:
    if session >= HOLD_FROM:
        return "holdout"
    if DEV_FROM <= session <= DEV_TO:
        return "selection" if session <= sm_selection_end() else "oos"
    return None


def sm_selection_end() -> str:
    from backtest.tools.index_study_common import SELECTION_END
    return SELECTION_END


def study_row(r: dict, indices: set[str], costs: dict | None) -> dict | None:
    """One engine row as a study row (the managed exit, 1 lot, after costs), or None without a managed result."""
    from backtest.tools.strategy_research_study import cost_share_pct
    m = r.get("managed_exit") or {}
    net_r, net_rs = m.get("net_r_multiple"), m.get("net_rupees")
    if net_r is None or net_rs is None or not r.get("risk_rupees"):
        return None
    stop_first = m.get("outcome") == "STOP_FIRST"
    exit_at = (r.get("first_touch_at") if stop_first else None) or m.get("plan_exit_at") or r["entry_at"]
    outcome = "STOP" if stop_first else "TARGET" if str(m.get("outcome", "")).startswith("T1") else "TIME"
    cost = float(m.get("cost_rupees") or 0.0)
    failed = [x for x in str(r.get("loss_filters_failed") or "").split(",") if x]
    cs = (cost_share_pct(r, costs) if costs is not None and r["family"] in STAGED_FAMILIES and r.get("t1") else None)
    return {"session": r["session"], "side": r["side"], "family": r["family"], "symbol": r["symbol"],
            "index": r["symbol"] in indices, "entry_at": r["entry_at"], "exit_at": exit_at, "outcome": outcome,
            "net_r": float(net_r), "net_rupees": float(net_rs), "cost_rupees": cost,
            "cost_r": cost / float(r["risk_rupees"]), "underlying_r": 0.0, "mfe_r": 0.0, "mae_r": 0.0,
            "regime": r.get("regime"), "failed": failed, "cost_share_pct": cs, "part": part_of(r["session"])}


def read_engine(path: Path, holdout: bool) -> list[dict]:
    """The study rows of one engine file: development sessions, plus the holdout only when it is scored."""
    from option_charges import load_costs
    costs, indices = load_costs(), index_roots()
    rows = []
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            r = json.loads(line)
            p = part_of(r["session"])
            if p is None or (p == "holdout" and not holdout):
                continue
            if (r.get("layer"), r.get("interval")) != ("MODELLED", "5minute") or r.get("family") not in OPTION_FAMILIES:
                continue
            x = study_row(r, indices, costs)
            if x is not None:
                rows.append(x)
    return rows


def entry_clock(at: str):
    """(entry time of day in IST, the early window's start and end that session from shared.session)."""
    import shared.session
    from backtest.core.engine import IST
    t = datetime.fromisoformat(at).astimezone(IST)
    day = t.date()
    return (t.time().replace(tzinfo=None), shared.session.resolve_time(EARLY_FROM, day),
            shared.session.resolve_time(EARLY_UNTIL, day))


def early(at: str) -> bool | None:
    """True inside the early window, False at or after its end, None before its start (or no era: not scored)."""
    t, a, z = entry_clock(at)
    if a is None or z is None:
        return None
    return True if a <= t < z else False if t >= z else None


def cap_split(rows: list[dict], cap: int) -> tuple[list[dict], list[dict]]:
    """(taken, held) of one direction's rows under a same-side cap across every underlying: per session in entry
    order (then symbol, family); a slot is held from entry_at until the row's exit_at (pre-registered model)."""
    taken, held = [], []
    by: dict = defaultdict(list)
    for x in rows:
        by[x["session"]].append(x)
    for s in sorted(by):
        open_until: list[datetime] = []
        for x in sorted(by[s], key=lambda y: (y["entry_at"], y["symbol"], y["family"])):
            at = datetime.fromisoformat(x["entry_at"])
            open_until = [u for u in open_until if u > at]
            if len(open_until) < cap:
                taken.append(x)
                open_until.append(max(datetime.fromisoformat(x["exit_at"]), at))
            else:
                held.append(x)
    return taken, held


def part_a_trials(e15: list[dict], e10: list[dict]) -> dict[str, tuple[list[dict], list[dict] | None]]:
    """trial name -> (rows, paired base rows or None) of every Part A trial, plus the questions' groups."""
    live = [x for x in e15 if not x["failed"]]
    out: dict = {}
    for side in SIDES:
        pop = [x for x in e15 if x["side"] == side and x["family"] in STAGED_FAMILIES and not x["index"]
               and set(x["failed"]) <= {"cost_share"}]
        off = pop
        for name, limit in CS_RULES.items():
            rows = off if limit is None else [x for x in pop if x["cost_share_pct"] is not None
                                              and x["cost_share_pct"] <= limit]
            out[f"T-2757|{side}|{name}"] = (rows, None if limit is None else off)
        ref = [x for x in live if x["side"] == side and x["family"] in STAGED_FAMILIES]
        t10 = [x for x in e10 if x["side"] == side and not x["failed"]]
        out[f"T-2350|{side}|T1R10_ALL"] = (t10, ref)
        out[f"T-2350|{side}|T1R10_INDEX"] = ([x for x in t10 if x["index"]], [x for x in ref if x["index"]])
        mine = [x for x in live if x["side"] == side]
        taken3, held3 = cap_split(mine, CAPS["CAP3"])
        taken5, _ = cap_split(mine, CAPS["CAP5"])
        out[f"T-2914|{side}|NOCAP"] = (mine, None)
        out[f"T-2914|{side}|CAP3"] = (taken3, mine)
        out[f"T-2914|{side}|HELD3"] = (held3, None)
        out[f"T-2914|{side}|CAP5"] = (taken5, mine)
        stock = [x for x in mine if not x["index"]]
        when = [(x, early(x["entry_at"])) for x in stock]
        out[f"T-1726|{side}|EARLY"] = ([x for x, e in when if e is True], None)
        out[f"T-1726|{side}|NOT_EARLY"] = ([x for x, e in when if e is False], stock)
    return out


def boot_diff(a: list[dict], b: list[dict], seed: int, reps: int = 2000) -> dict:
    """mean net R of ``a`` minus that of ``b`` with a 90 % session-bootstrap interval (sessions resampled jointly)."""
    if not a or not b:
        return {"n_a": len(a), "n_b": len(b), "diff": None, "ci90": None}
    acc: dict = defaultdict(lambda: [0.0, 0, 0.0, 0])
    for x in a:
        v = acc[x["session"]]; v[0] += x["net_r"]; v[1] += 1
    for x in b:
        v = acc[x["session"]]; v[2] += x["net_r"]; v[3] += 1
    keys = sorted(acc)
    cells = [acc[k] for k in keys]
    rng = random.Random(seed)
    diffs = []
    for _ in range(reps):
        sa = na = sb = nb = 0
        for _k in range(len(cells)):
            c = cells[rng.randrange(len(cells))]
            sa += c[0]; na += c[1]; sb += c[2]; nb += c[3]
        if na and nb:
            diffs.append(sa / na - sb / nb)
    diffs.sort()
    ma, mb = sum(x["net_r"] for x in a) / len(a), sum(x["net_r"] for x in b) / len(b)
    return {"n_a": len(a), "mean_a": round(ma, 4), "n_b": len(b), "mean_b": round(mb, 4), "diff": round(ma - mb, 4),
            "ci90": [round(diffs[int(0.05 * len(diffs))], 4), round(diffs[int(0.95 * len(diffs)) - 1], 4)]
            if diffs else None}


def questions(e15: list[dict], trials: dict, windows: tuple[str, ...]) -> dict:
    """The pre-registered report-only questions (separation of the filter, the cap, the early window) per window."""
    out: dict = {}
    for side in SIDES:
        pop = trials[f"T-2757|{side}|CS_OFF"][0]
        for name, limit in CS_RULES.items():
            if limit is None:
                continue
            ok = [x for x in pop if x["cost_share_pct"] is not None and x["cost_share_pct"] <= limit]
            bad = [x for x in pop if not (x["cost_share_pct"] is not None and x["cost_share_pct"] <= limit)]
            out[f"T-2757|{side}|{name} failing minus passing"] = {
                w: boot_diff([x for x in bad if x["part"] in w.split("+")], [x for x in ok if x["part"] in w.split("+")],
                             BOOT_SEEDS["T-2757"]) for w in windows}
        taken, held = trials[f"T-2914|{side}|CAP3"][0], trials[f"T-2914|{side}|HELD3"][0]
        out[f"T-2914|{side}|CAP3 taken minus held"] = {
            w: boot_diff([x for x in taken if x["part"] in w.split("+")], [x for x in held if x["part"] in w.split("+")],
                         BOOT_SEEDS["T-2914"]) for w in windows}
        early, late = trials[f"T-1726|{side}|EARLY"][0], trials[f"T-1726|{side}|NOT_EARLY"][0]
        out[f"T-1726|{side}|EARLY minus NOT_EARLY"] = {
            w: boot_diff([x for x in early if x["part"] in w.split("+")], [x for x in late if x["part"] in w.split("+")],
                         BOOT_SEEDS["T-1726"]) for w in windows}
        mine = trials[f"T-2914|{side}|NOCAP"][0]
        for w in windows:
            sums = {k: defaultdict(float) for k in ("NOCAP", "CAP3")}
            for x in mine:
                if x["part"] in w.split("+"):
                    sums["NOCAP"][x["session"]] += x["net_r"]
            for x in taken:
                if x["part"] in w.split("+"):
                    sums["CAP3"][x["session"]] += x["net_r"]
            spread = {}
            for k, v in sums.items():
                vals = list(v.values())
                if len(vals) > 1:
                    mu = sum(vals) / len(vals)
                    spread[k] = {"sessions": len(vals), "mean_r_per_session": round(mu, 3),
                                 "sd_r_per_session": round(math.sqrt(sum((y - mu) ** 2 for y in vals) / (len(vals) - 1)), 3),
                                 "worst_session_r": round(min(vals), 2), "trades_per_session": round(
                                     sum(1 for x in (mine if k == "NOCAP" else taken) if x["part"] in w.split("+"))
                                     / len(vals), 2)}
            out.setdefault(f"T-2914|{side}|session spread", {})[w] = spread
    # cost_share check: the stamped live verdict vs the recomputed share at 15 %
    stamped = [x for x in e15 if x["family"] in STAGED_FAMILIES and not x["index"]]
    out["cost_share_consistency"] = {
        "rows": len(stamped),
        "stamped_fail_recomputed_pass": sum(1 for x in stamped if "cost_share" in x["failed"]
                                            and x["cost_share_pct"] is not None and x["cost_share_pct"] <= 15),
        "stamped_pass_recomputed_fail": sum(1 for x in stamped if "cost_share" not in x["failed"]
                                            and not (x["cost_share_pct"] is not None and x["cost_share_pct"] <= 15))}
    return out


def session_bootstrap_ci(trades, samples: int = 2000, seed: int = 7):
    """``strategy_lab.stats.bootstrap_ci`` from per-session sums: the same seeded picks (one ``choice`` per session per
    resample, sessions in first-seen order) and the same pooled mean, without building each resample's trade list
    (that list made one metrics call of a 150k-trade population take minutes). Used for this study's runs only."""
    sums: dict = {}
    for t in trades:
        v = sums.setdefault(t.session, [0.0, 0])
        v[0] += t.r
        v[1] += 1
    keys = list(sums)
    if len(keys) < 2:
        return None, None
    rnd = random.Random(seed)
    means = []
    for _ in range(samples):
        total = n = 0
        for k in (rnd.choice(keys) for _ in keys):
            s_, c_ = sums[k]
            total += s_
            n += c_
        means.append(total / n)
    means.sort()
    return round(means[int(0.025 * samples)], 4), round(means[int(0.975 * samples) - 1], 4)


def breakdown(rows: list[dict]) -> dict:
    g: dict = defaultdict(list)
    for x in rows:
        g[("INDEX" if x.get("index") else "STOCK") + "|" + x.get("family", "")].append(x)
    return {k: vs._mean(v) for k, v in sorted(g.items())}


# ── Part B: NIFTY BANK on the T-2954 walk ─────────────────────────────────────────────────────────────────────
def b_parse(name: str) -> tuple[str, sm.Variant, tuple]:
    """'NIFTY BANK|ORB(90)|15m|WITHSELF|WIDE' -> (kind ORB / STAGED, Variant, modifiers)."""
    parts = name.split("|")
    fam, tf, mods = parts[1], parts[2], tuple(parts[3:])
    if fam == "STAGED":
        return "STAGED", sm.Variant("STAGED", tf), mods
    return "ORB", sm.Variant("ORB", tf, (int(fam[4:-1]),)), mods


def b_params(p: dict, tf: str, mods: tuple) -> dict:
    if "WIDE" not in mods:
        return p
    lo, hi = p["risk_clip_pct"][tf]
    return {**p, "risk_clip_pct": {**p["risk_clip_pct"], tf: [lo * WIDE_FACTOR, hi * WIDE_FACTOR]}}


def b_keep(d, sig, mod: str, q: dict, nifty_ref: dict, self_ref: dict) -> bool:
    if mod == "WITHSELF":
        return vs.with_nifty(d, sig, self_ref, q)
    if mod == "BOTHDAY":
        return vs.with_nifty(d, sig, nifty_ref, q) and vs.with_nifty(d, sig, self_ref, q)
    if mod == "CHOP_ER":
        return vs.chop_er(d, sig, q)
    return True                                               # WIDE changes the stop only


def b_rows(d, name: str, p: dict, q: dict, times: dict, pricer, nifty_ref: dict, self_ref: dict,
           entries: list) -> list[dict]:
    kind, v, mods = b_parse(name)
    sigs = vs.staged_signals(d, entries, p) if kind == "STAGED" else sm.signals(d, v, p)
    sigs = [s for s in sigs if all(b_keep(d, s, m, q, nifty_ref, self_ref) for m in mods)]
    return sm.walk_rows(d, v, sigs, b_params(p, v.tf, mods), times, pricer, None, None)


def b_base(name: str) -> str:
    return B_REFS["STAGED"] if "|STAGED|" in name else B_REFS["ORB"]


def part_b(holdout: bool, trades: Path = vs.DEFAULT_TRADES) -> tuple[dict, dict, dict]:
    """(name -> rows of every Part B trial and reference, gaps, the window sets)."""
    from backtest.core import data_root, engine, load_config
    from backtest.core.data import Cache
    from backtest.splits import embargoed_split
    from backtest.tools.index_study_common import INSTRUMENTS, development_windows
    tm, pre = sm.load_prereg(), vs.load_prereg()
    p, q = tm["params"], pre["params"]
    config = load_config()
    cache = Cache(data_root(config), config)
    ctx = engine.Context(config, cache)
    regime = engine.regime_labeller(ctx)
    entry_from, entry_until, exit_by = sm.session_times()
    times = {"from": sm.hm(entry_from), "until": sm.hm(entry_until), "exit_by": sm.hm(exit_by),
             "cut": sm.hm(p["owner"]["last_entry"])}
    built, sessions, wins = {}, set(), {}
    for symbol, underlying in INSTRUMENTS.items():
        bars5 = cache.bars("5minute", symbol)
        all_s = sorted({b.ts.date().isoformat() for b in bars5})
        windows = development_windows(all_s)
        hold = set(embargoed_split(all_s)["holdout"]) if holdout else set()
        keep = windows["development"] | hold
        d = sm.build_data(bars5, keep, tm["data"]["min_session_bars"])
        _, vix = engine.iv_inputs(ctx, d.days[-1] + timedelta(days=1))
        sm.daily_context(d, p, vix, regime)
        built[symbol] = (underlying, d, sm.Pricer(ctx, underlying, symbol), vs.open_gaps(d))
        sessions |= keep
        if symbol == BANK:
            wins = {"selection": windows["selection"], "oos": windows["oos"], "holdout": hold}
    nifty_ref = vs.day_moves(built[q["with_day_reference"]][1])
    underlying, d, pricer, gaps = built[BANK]
    self_ref = vs.day_moves(d)
    entries = sm.live_entries(Path(trades), set(vs.STAGED_FAMILIES), sessions).get(underlying, [])
    out = {}
    for name in list(B_REFS.values()) + trial_names()["T-2961"]:
        rows = b_rows(d, name, p, q, times, pricer, nifty_ref, self_ref, entries)
        for x in rows:
            x["regime"] = regime(date.fromisoformat(x["session"]))
            x["gap_open_pct"] = round(gaps[x["session"]], 3) if x["session"] in gaps else None
            x["part"] = ("holdout" if x["session"] in wins["holdout"] else
                         "selection" if x["session"] <= sm_selection_end() else "oos")
            x["index"], x["family"] = True, name
        out[name] = rows
    return out, gaps, wins


# ── scoring ───────────────────────────────────────────────────────────────────────────────────────────────────
def dev_entry(rows: list[dict], base: list[dict] | None, gaps: dict) -> dict:
    from backtest.baseline import expectancy_interval, expectancy_p_value
    dev = [x for x in rows if x["part"] in ("selection", "oos")]
    br = [x for x in base if x["part"] in ("selection", "oos")] if base is not None else None
    s = sm.summarize(dev, {})
    whole = expectancy_interval([x["net_r"] for x in dev], [x["session"] for x in dev], ci_level=0.90)
    pair = None
    if br is not None:
        wins = {w: {x["session"] for x in dev + br if x["part"] == w} for w in ("selection", "oos")}
        pair = {w: op.paired(dev, br, wins[w]) for w in ("selection", "oos")}
    sel, oos = s["selection"], s["oos"]
    return {"selection": sel, "oos": oos, "development": sm.metrics(dev), "positive_years": s["positive_years"],
            "walk_forward_years": s["walk_forward_years"], "whole_development": whole,
            "p_value": expectancy_p_value([x["net_r"] for x in dev], [x["session"] for x in dev]),
            "paired_vs_base": pair, "stress": vs.stress(dev, gaps), "by_kind": breakdown(dev),
            "status": op.verdict(sel, oos, (whole.get("ci") or [None])[0], s["positive_years"], pair),
            "_session_r_selection": s["_session_r_selection"], "_months": s["_months"]}


def hold_entry(rows: list[dict], base: list[dict] | None, gaps: dict, split_weekly: bool) -> dict:
    from backtest.baseline import expectancy_p_value
    hr = [x for x in rows if x["part"] == "holdout"]
    m = sm.metrics(hr)
    e = {"holdout": m, "status": op.holdout_verdict(m), "stress": vs.stress(hr, gaps), "by_kind": breakdown(hr),
         "p_value": expectancy_p_value([x["net_r"] for x in hr], [x["session"] for x in hr]),
         "paired_vs_base": (op.paired(hr, [x for x in base if x["part"] == "holdout"],
                                      {x["session"] for x in hr} | {x["session"] for x in base if x["part"] == "holdout"})
                            if base is not None else None)}
    if split_weekly:
        e["weekly_era"] = {"to_2024-11-13": vs._mean([x for x in hr if x["session"] <= WEEKLY_LAST]),
                           "after": vs._mean([x for x in hr if x["session"] > WEEKLY_LAST])}
    return e


def run(out: Path, holdout: bool = False, trades: Path = vs.DEFAULT_TRADES) -> dict:
    from backtest.core.certify import bh_adjusted
    from backtest.core.holdout_once import marker as spent_marker
    import strategy_lab.stats
    from strategy_lab.stats import deflated_sharpe_from_returns, pbo_cscv
    strategy_lab.stats.bootstrap_ci = session_bootstrap_ci        # the same interval, from session sums (this run)
    key = digest()
    marker = spent_marker(PREREG, out)
    if holdout:
        if marker.exists():
            return {"status": "REFUSED_SPENT_HOLDOUT", "prereg": key}
        if not (out / "research_batch_report.json").exists():
            return {"status": "REFUSED_NO_DEVELOPMENT_REPORT", "prereg": key}
    e15 = read_engine(out / "engine_E15.jsonl.gz", holdout)
    e10 = read_engine(out / "engine_E10.jsonl.gz", holdout)
    a = part_a_trials(e15, e10)
    b_all, gaps, _ = part_b(holdout, trades)
    trials = {**a, **{n: (b_all[n], b_all[b_base(n)]) for n in trial_names()["T-2961"]}}
    report = {"label": LABEL, "prereg": PREREG.name, "prereg_digest": key, "holdout": holdout, "variants": {},
              "engine_rows": {"E15": len(e15), "E10": len(e10)},
              "references": {}, "equity_layer_rows": "not replayed: no EQUITY rows before 15 Oct 2026"}
    windows = ("holdout",) if holdout else ("selection", "oos", "selection+oos")
    report["questions"] = questions(e15, a, windows)
    for ref in B_REFS.values():
        rows = b_all[ref]
        report["references"][ref] = (hold_entry(rows, None, gaps, True) if holdout else
                                     {k: v for k, v in dev_entry(rows, None, gaps).items() if not k.startswith("_")})
    for ticket, names in trial_names().items():
        for n in names:
            rows, base = trials[n]
            entry = {"ticket": ticket}
            entry.update(hold_entry(rows, base, gaps if ticket == "T-2961" else {}, ticket == "T-2961") if holdout
                         else dev_entry(rows, base, gaps if ticket == "T-2961" else {}))
            report["variants"][n] = entry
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
        n_trials = len(read_rows(STUDY_REGISTER))
        for n in names:
            rep = report["variants"][n]
            sr = rep.pop("_session_r_selection")
            rep["dsr"] = deflated_sharpe_from_returns(sr, n_trials, var) if var > 0 and len(sr) > 2 else None
        months = {n: report["variants"][n].pop("_months") for n in names}
        report["pbo"] = pbo_cscv({n: m for n, m in months.items() if m}, 10) if len(months) > 1 else None
        adj = bh_adjusted({n: report["variants"][n]["p_value"] for n in names})
        for n in names:
            report["variants"][n]["bh_p"] = adj[n]
        report["fdr_q"] = op.load_validation_fdr() or 0.10
        report["dsr_trials"] = n_trials
    (out / ("research_batch_holdout.json" if holdout else "research_batch_report.json")).write_text(
        json.dumps(report, indent=1, default=str), encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out")
    parser.add_argument("--engine", choices=sorted(ENGINE_RUNS), help="re-run the replay engine with these overrides")
    parser.add_argument("--symbols", nargs="*", help="with --engine: a subset (a smoke run only)")
    parser.add_argument("--workers", type=int)
    parser.add_argument("--trades", default=str(vs.DEFAULT_TRADES), help="the nightly backtest trades (staged signals)")
    parser.add_argument("--holdout", action="store_true", help="score the holdout ONCE for every trial")
    parser.add_argument("--final", action="store_true", help="write the judged, ranked table from the two reports")
    parser.add_argument("--register", metavar="YYYY-MM-DD", help="register every trial (before the development run)")
    args = parser.parse_args(argv)
    if args.register:
        from backtest import trial_ledger
        from backtest.core import gate_store
        version = gate_store.gate_config_version()
        n = sum(trial_ledger.register(trial_ledger.study_rows_for(
            ticket, "backtest.tools.research_batch_study", ["MODELLED"], args.register, version, FAMILY, names))
            for ticket, names in trial_names().items())
        print(f"{n} research batch trials registered")
        return 0
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.engine:
        print(json.dumps(engine_run(args.engine, out, args.symbols, args.workers), indent=1, default=str))
        return 0
    if args.final:
        dev = json.loads((out / "research_batch_report.json").read_text(encoding="utf-8"))
        hold = json.loads((out / "research_batch_holdout.json").read_text(encoding="utf-8"))
        rows = vs.judged(dev, hold)
        (out / "research_batch_ranked.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
        (out / "research_batch_ranked.txt").write_text(vs.table_text(rows) + "\n", encoding="utf-8")
        print(vs.table_text(rows))
        return 0
    report = run(out, args.holdout, Path(args.trades))
    print(json.dumps({k: v.get("status") for k, v in report.get("variants", {}).items()} or report, indent=0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
