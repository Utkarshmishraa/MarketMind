"""T-1154: resumable, bounded parameter search on the backtest's own labelled trades (RESEARCH ONLY).

No new engine: every variant re-labels the nightly backtest's MODELLED|5minute trades of ONE family/side with the one
labeller (``backtest.outcomes.label_managed_exit``, the exit the gate certifies, flat by each trade's own plan exit) on
the engine's own premium model (``backtest.core.engine.premium_bars`` over the cached underlying 5-minute bars, the
trade's own IV proxy and contract). Variants either filter the trade population (entry window, chase, own-trend /
market-regime agreement, cost share) or move its exit levels (stop distance, T1 in R, runner, partial, time exit).

Discipline (Bailey & Lopez de Prado 2014; Harvey, Liu & Zhu 2016; Lopez de Prado 2018 ch. 7, 11-12):

* the split is the gate's own (``splits.embargoed_split`` over every trade session + ``widen_embargo``): holdout and
  embargo sessions are dropped while the trades file is read, so no holdout bar is ever loaded or labelled;
* folds are ``splits.walk_forward`` over development only (expanding train window, a purged gap, yearly test blocks);
  a variant's objective is the mean over test folds of the fold's mean net R after costs, only when every fold has
  ``min_fold_trades`` and the variant ``min_trades``; stability = share of positive folds and the worst fold;
* walk-forward SELECTION is scored honestly: at each fold the variant best on the folds before it is chosen and its
  NEXT fold is recorded (out-of-sample of the search itself), next to the rule in force;
* every attempt (DONE, FAILED, CANCELLED) is a T-1153 trial row (``backtest.core.manifest.experiment`` / ``trial``) in
  ``<out>/trials.jsonl``; the Deflated Sharpe Ratio uses every attempt as its trial count, Benjamini-Hochberg runs at
  ``backtest_gate.fdr_q`` over every variant's p-value and PBO (CSCV) over the fold matrix;
* resume: a variant with a DONE or FAILED row is never run again; CANCELLED rows are retried;
* bounds: only the declared SPACE varies; budgets (trials, minutes, free disk) and the change freeze
  (``shared.session.change_freeze``) stop the run with a CANCELLED row; one run per out folder (lock file);
* writes only ``--out`` (refused inside core/config or the data root); never a live setting. Results are
  CANDIDATES for owner review (UNCALIBRATED -> CANDIDATE), never applied.

    python -m backtest.tools.param_search run --trades trades.jsonl --root DATA --family STAGED_BREAKDOWN --side PE \
        --out OUT [--max-trials 120] [--max-minutes 90] [--seed 1154]
    python -m backtest.tools.param_search report --out OUT --family STAGED_BREAKDOWN --side PE
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import itertools
import json
import math
import os
import random
import shutil
import sys
import time as wallclock
from collections import defaultdict, namedtuple
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import NormalDist
from typing import Callable, Iterable

from backtest.core import manifest
from backtest.trial_ledger import append_jsonl, read_rows
from shared.contracts.option_contract import Contract
from shared.contracts.session_date import IST

RUNNER_VERSION = "param_search/1"
LAYER = ("MODELLED", "5minute")
PremiumBar = namedtuple("PremiumBar", "ts open high low close volume")
CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"

# The declared research parameters (T-1154: only these vary). The first value of each is the rule in force
# (the baseline variant); bounds for the experiment manifest are each grid's [min, max]. Codes:
#   t1_r 0 = the plan's own T1 (scaled with the stop); own_trend 0 any / 1 not AGAINST / 2 ALIGNED only;
#   market 0 any / 1 skip RANGE / 2 skip counter-trend / 3 with-trend only; time_exit_min 0 = the plan exit only;
#   latest_min 375 / chase_max_r 9 / cost_r_max 9 = no limit.
SPACE: dict[str, list[float]] = {
    "t1_r": [0, 0.6, 0.8, 1.0, 1.25, 1.5, 2.0],
    "stop_mult": [1.0, 0.75, 1.25, 1.5],
    "runner_mult": [2.0, 1.5, 3.0],
    "partial_at_t1": [0.5, 0.0, 1.0],
    "time_exit_min": [0, 60, 120, 180],
    "earliest_min": [0, 15, 30, 60],
    "latest_min": [375, 240, 285, 330],
    "chase_max_r": [9, 0.05, 0.15],
    "own_trend": [0, 1, 2],
    "market": [0, 1, 2, 3],
    "cost_r_max": [9, 0.1, 0.2],
}
BASELINE = {k: v[0] for k, v in SPACE.items()}
# T-4179: a test fold whose MEAN net R per trade is beyond this is not a result, it is a broken trade in the fold (the
# PE 44 EMA search averaged one at -2.67 trillion R: a stop at the entry makes the risk, and so R, unbounded). UNCALIBRATED:
# a trade cannot lose more than its stop plus modelled costs and no tested rule earns 25 times its risk on average.
MAX_FOLD_ABS_R = 25.0
TOUCHES_EXIT = ("t1_r", "stop_mult", "runner_mult", "partial_at_t1", "time_exit_min")


class Refused(RuntimeError):
    """The run may not start (freeze, lock, write scope, budget)."""


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:16]


# ── data: the gate's split, development trades only ───────────────────────────────────────────────────────────────

def read_split_trades(path: Path, family: str, side: str, validation: dict | None = None) -> dict:
    """Stream the trades file once: every trade's session decides the split (the gate's own rule over all trades);
    only this family/side's MODELLED|5minute rows in DEVELOPMENT sessions are kept. Holdout and embargo rows are
    dropped here and counted, never kept or returned."""
    from backtest.splits import (calibration_sessions, embargo_sessions, embargoed_split, horizon_embargo,
                                 load_validation, widen_embargo)
    validation = validation if validation is not None else load_validation()
    sessions, layer_rows, mine = set(), [], []
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            r = json.loads(line)
            sessions.add(r["session"])
            if (r.get("layer"), r.get("interval")) == LAYER:
                layer_rows.append({"horizon_sessions": r.get("horizon_sessions")})
                if r.get("family") == family and r.get("side") == side:
                    mine.append(r)
    base = embargoed_split(sorted(sessions), float(validation["split"]["holdout_fraction"]),
                           calibration_sessions(validation), embargo_sessions(validation))
    split = widen_embargo(base, horizon_embargo(layer_rows, validation))
    dev = set(split["development"])
    kept = [r for r in mine if r["session"] in dev]
    return {"rows": kept, "dev_sessions": sorted(dev), "embargo": split["embargo_sessions"],
            "holdout_from": (split["holdout"] or [None])[0], "dropped_not_development": len(mine) - len(kept)}


def contract_of(row: dict) -> Contract:
    """The trade's own (modelled) contract as the one contract type premium_bars / expiry_week_cut read (T-3862: a
    stand-in object drifted when the engine began to call ``contract.expiry_at()``; the real type cannot drift). The
    synthetic token is the engine's own rule for a modelled contract."""
    from backtest.core.engine import modelled_token
    return Contract(row["contract"], modelled_token(row["contract"], date.fromisoformat(row["session"])), row["symbol"],
                    date.fromisoformat(row["expiry"]), float(row["strike"]), row["side"], int(row["lot_size"]))


def cache_loader(root: Path, config: dict) -> Callable[[str], dict]:
    """symbol -> {session: [Bar]} from the backtest cache (the engine's own reader)."""
    from backtest.core.data import Cache, by_session, intraday_bars, nse_symbol
    cache = Cache(Path(root), config)

    def load(symbol: str) -> dict:
        raw, _ = intraday_bars(cache, "5minute", nse_symbol(symbol, config))
        return by_session(raw)
    return load


_PREP: dict = {}   # the fork pool's shared inputs (fork: nothing pickled in)


def _prepare_symbol(symbol: str) -> list[dict]:
    """One underlying's prepared trades (see ``prepare``); runs inline or in a forked worker."""
    from backtest.core.engine import expiry_week_cut, premium_bars
    items, load_bars, rate, minutes = _PREP["by_symbol"][symbol], _PREP["load"], _PREP["rate"], _PREP["minutes"]
    sessions = load_bars(symbol)
    out = []
    for r in items:
        day = date.fromisoformat(r["session"])
        bars = sessions.get(day) or []
        if not bars:
            continue
        c = contract_of(r)
        prem = premium_bars(bars, c, float(r["iv"]), rate, minutes)
        if r["family"].startswith("INTRADAY"):
            prem, _ = expiry_week_cut(prem, c, day, minutes)
        entry_at = datetime.fromisoformat(r["entry_at"])
        plan_exit = datetime.fromisoformat(r["managed_exit"]["plan_exit_at"])
        keep = [[int(b.ts.timestamp()), b.open, b.high, b.low, b.close] for b in prem
                if b.ts + timedelta(minutes=minutes) >= entry_at and b.ts < plan_exit]
        if keep:
            out.append({"key": f"{r['symbol']}|{r['entry_at']}|{r['contract']}", "row": slim(r), "bars": keep})
    return out


def prepare(rows: list[dict], load_bars: Callable[[str], dict], rate: float, minutes: int = 5,
            dev_sessions: Iterable[str] | None = None, workers: int = 1) -> list[dict]:
    """Per development trade: its entry session's premium path (engine model) up to its own plan exit, as compact
    [epoch, o, h, l, c] rows. Refuses a row outside ``dev_sessions`` (defence in depth: the reader already dropped
    them) and loads bars per symbol only for development trades. Owner 17 Nov 2026 22:25 (the research loop ran on one
    CPU of 16 for an hour): with ``workers`` > 1 the underlyings are prepared in a forked pool; the result is the same,
    in the same symbol order, and progress is printed as underlyings finish."""
    import multiprocessing
    allowed = set(dev_sessions) if dev_sessions is not None else None
    by_symbol: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if allowed is not None and r["session"] not in allowed:
            raise ValueError(f"prepare: {r['session']} is not a development session")
        if (r.get("managed_exit") or {}).get("plan_exit_at") and r.get("planned_entry") is not None:
            by_symbol[r["symbol"]].append(r)
    symbols = sorted(by_symbol)
    _PREP.update(by_symbol=by_symbol, load=load_bars, rate=rate, minutes=minutes)
    total, out = len(symbols), []
    use = max(1, min(int(workers or 1), total)) if "fork" in multiprocessing.get_all_start_methods() else 1
    print(f"prepare: {total} underlyings on {use} worker(s)", file=sys.stderr, flush=True)
    try:
        if use <= 1:
            parts = map(_prepare_symbol, symbols)
            pool = None
        else:
            from concurrent.futures import ProcessPoolExecutor
            pool = ProcessPoolExecutor(max_workers=use, mp_context=multiprocessing.get_context("fork"))
            parts = pool.map(_prepare_symbol, symbols, chunksize=4)
        for k, part in enumerate(parts, start=1):
            out.extend(part)
            if k % 25 == 0 or k == total:
                print(f"prepare {k}/{total} underlyings", file=sys.stderr, flush=True)
        if pool is not None:
            pool.shutdown()
    finally:
        _PREP.clear()
    return out


def slim(r: dict) -> dict:
    keep = ("symbol", "family", "side", "session", "entry_at", "entry", "planned_entry", "fill_basis", "stop", "t1",
            "lot_size", "contract", "risk_rupees", "cost_rupees", "net_rupees", "alignment", "market_trend")
    return {**{k: r.get(k) for k in keep}, "managed_exit": {k: (r.get("managed_exit") or {}).get(k)
                                                              for k in ("plan_exit_at", "net_rupees")}}


def bars_of(item: dict) -> list[PremiumBar]:
    return [PremiumBar(datetime.fromtimestamp(b[0], IST), b[1], b[2], b[3], b[4], 0) for b in item["bars"]]


# ── one variant ───────────────────────────────────────────────────────────────────────────────────────────────────

_OPEN: dict = {}


def minutes_after_open(entry_at: datetime) -> float:
    import shared.session
    day = entry_at.astimezone(IST).date()
    if day not in _OPEN:
        _OPEN[day] = shared.session.resolve_time("CM_CAS.open", day)
    o = _OPEN[day]
    if o is None:
        return float("nan")
    return (entry_at.astimezone(IST).replace(tzinfo=None) - datetime.combine(day, o)).total_seconds() / 60.0


def admitted(row: dict, v: dict) -> bool:
    """The population filters of variant ``v`` (all read the trade's own stored, point-in-time fields)."""
    at = datetime.fromisoformat(row["entry_at"])
    m = minutes_after_open(at)
    if not (m >= v["earliest_min"] and m < v["latest_min"]):
        return False
    plan, stop = float(row["planned_entry"]), float(row["stop"])
    risk = plan - stop
    if risk <= 0:
        return False
    if (float(row["entry"]) - plan) / risk > v["chase_max_r"]:
        return False
    align = row.get("alignment")
    if v["own_trend"] == 1 and align == "AGAINST" or v["own_trend"] == 2 and align != "ALIGNED":
        return False
    trend, up = row.get("market_trend"), row["side"] == "CE"
    with_trend = trend == ("TREND_UP" if up else "TREND_DOWN")
    counter = trend == ("TREND_DOWN" if up else "TREND_UP")
    if (v["market"] == 1 and trend == "RANGE" or v["market"] == 2 and counter
            or v["market"] == 3 and not with_trend):
        return False
    if row.get("risk_rupees") and row.get("cost_rupees") is not None:
        if float(row["cost_rupees"]) / float(row["risk_rupees"]) > v["cost_r_max"]:
            return False
    return True


def label(item: dict, v: dict, costs: dict, ambiguous_rule: str) -> float | None:
    """Net R of one trade under variant ``v`` (the one managed-exit labeller), None when it cannot be labelled."""
    from backtest.outcomes import MARKET, STOP, label_managed_exit
    row = item["row"]
    plan, stop0, t10 = float(row["planned_entry"]), float(row["stop"]), float(row["t1"])
    risk0 = plan - stop0
    stop = plan - v["stop_mult"] * risk0
    if stop <= 0.05:
        return None
    t1 = plan + (t10 - plan) * v["stop_mult"] if not v["t1_r"] else plan + v["t1_r"] * (plan - stop)
    entry_at = datetime.fromisoformat(row["entry_at"])
    until = datetime.fromisoformat(row["managed_exit"]["plan_exit_at"])
    if v["time_exit_min"]:
        until = min(until, entry_at + timedelta(minutes=v["time_exit_min"]))
    order = STOP if row.get("fill_basis") in ("TRIGGER", "GAP_OPEN") else MARKET
    rules = {"ambiguous_bar_rule": ambiguous_rule, "bar_interval_minutes": 5, "symbol": row["contract"],
             "entry_order": order}
    policy = {"partial_at_t1": v["partial_at_t1"], "runner_t1_multiple": v["runner_mult"]}
    out = label_managed_exit(plan, stop, [t1], int(row["lot_size"]), bars_of(item), entry_at, costs, rules, until,
                             policy)
    if out is None or out.get("net_r_multiple") is None:
        return None
    return float(out["net_r_multiple"])   # partial 1.0 = the whole position at T1; 0.0 = the whole position runs


def folds_of(dev_sessions: list[str], fold_sessions: int, embargo: int) -> dict[str, str]:
    """session -> block: "warmup" (train only) or "f<k>" (the k-th walk-forward test block, splits.walk_forward)."""
    from backtest.splits import walk_forward
    block = {s: "warmup" for s in dev_sessions}
    for k, (_, test) in enumerate(walk_forward(dev_sessions, fold_sessions, fold_sessions, exclude_holdout=False,
                                               embargo=embargo)):
        for s in test:
            block[s] = f"f{k}"
    gap = {s for s in dev_sessions if block[s] == "warmup"} - set(dev_sessions[:fold_sessions])
    for s in gap:
        block[s] = "gap"   # a purged session: neither train-only nor test
    return block


def evaluate(items: list[dict], v: dict, block: dict[str, str], costs: dict, ambiguous_rule: str) -> dict:
    """Per block: n, sum R; per session: mean R (test blocks only) -> moments for the t statistic and DSR."""
    blocks: dict[str, list[float]] = defaultdict(lambda: [0, 0.0])
    per_session: dict[str, list[float]] = defaultdict(list)
    unlabelled = 0
    for item in items:
        row = item["row"]
        if not admitted(row, v):
            continue
        r = label(item, v, costs, ambiguous_rule)
        if r is None:
            unlabelled += 1
            continue
        b = block.get(row["session"], "gap")
        blocks[b][0] += 1
        blocks[b][1] += r
        if b.startswith("f"):
            per_session[row["session"]].append(r)
    series = [sum(x) / len(x) for _, x in sorted(per_session.items())]
    return {"blocks": {k: [n, round(s, 4)] for k, (n, s) in sorted(blocks.items())}, "unlabelled": unlabelled,
            "moments": moments(series)}


def moments(series: list[float]) -> dict:
    n = len(series)
    if n < 3:
        return {"n": n}
    mu = sum(series) / n
    sd = math.sqrt(sum((x - mu) ** 2 for x in series) / (n - 1))
    m2 = sum((x - mu) ** 2 for x in series) / n
    if sd <= 0 or m2 <= 0:
        return {"n": n, "mean": mu}
    m3 = sum((x - mu) ** 3 for x in series) / n
    m4 = sum((x - mu) ** 4 for x in series) / n
    return {"n": n, "mean": round(mu, 6), "sd": round(sd, 6), "skew": round(m3 / m2 ** 1.5, 4),
            "kurt": round(m4 / m2 ** 2, 4)}


# ── search ────────────────────────────────────────────────────────────────────────────────────────────────────────

def variants(seed: int) -> list[dict]:
    """Deterministic order: the rule in force, every one-parameter change, then seeded random combinations."""
    out, seen = [dict(BASELINE)], {_hash(BASELINE)}
    for name, grid in SPACE.items():
        for value in grid[1:]:
            v = {**BASELINE, name: value}
            out.append(v)
            seen.add(_hash(v))
    rng = random.Random(seed)
    names = list(SPACE)
    for _ in range(20000):
        v = {n: rng.choice(SPACE[n]) for n in names}
        h = _hash(v)
        if h not in seen:
            seen.add(h)
            out.append(v)
    return out


def bounds() -> dict[str, list[float]]:
    return {k: [min(v), max(v)] for k, v in SPACE.items()}


def check_out_dir(out: Path, root: Path | None) -> None:
    """The worker writes only its out folder: never the config folder (risk, strategies, broker rules) or the live
    data root."""
    target = out.resolve()
    for forbidden in [CONFIG_DIR] + ([Path(root)] if root else []):
        f = Path(forbidden).resolve()
        if target == f or f in target.parents:
            raise Refused(f"--out {out} is inside {f}: the search writes only its own research folder")


class Lock:
    def __init__(self, out: Path) -> None:
        self.path = out / ".search.lock"

    def __enter__(self):
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise Refused(f"another search holds {self.path} (remove it only if no search is running)")
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return self

    def __exit__(self, *exc):
        self.path.unlink(missing_ok=True)


def freeze_held(now: datetime) -> bool:
    import shared.session
    return bool(shared.session.change_freeze(now)["held"])


def run_search(items: list[dict], meta: dict, out: Path, *, family: str, side: str, seed: int, max_trials: int,
               max_minutes: float, fold_sessions: int, costs: dict, ambiguous_rule: str, root: Path | None = None,
               now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
               held: Callable[[datetime], bool] = freeze_held, min_free_mb: int = 512, workers: int = 1) -> dict:
    """Run up to ``max_trials`` new DONE variants (resuming the ledger); returns counts. Every attempt is a row.
    Owner 17 Nov 2026 22:35 ("restart it with required power"): with ``workers`` > 1 the variants are evaluated a batch
    of ``workers`` at a time in a forked pool; the ledger gets the same rows in the same order (the stop checks run
    before each batch, so a time budget may be passed by at most one batch)."""
    check_out_dir(out, root)
    out.mkdir(parents=True, exist_ok=True)
    if held(now()):
        raise Refused("inside the change freeze (shared.session.change_freeze): heavy research waits for the close")
    exp = manifest.experiment({"runner": RUNNER_VERSION, "family": family, "side": side, "layer": "|".join(LAYER),
                               "trades_digest": meta["trades_digest"], "dev_from": meta["dev_sessions"][0],
                               "dev_to": meta["dev_sessions"][-1], "holdout_from": meta["holdout_from"],
                               "costs": _hash(costs), "ambiguous_rule": ambiguous_rule,
                               "fold_sessions": fold_sessions, "embargo": meta["embargo"]}, bounds(), seed)
    ledger = out / "trials.jsonl"
    block = folds_of(meta["dev_sessions"], fold_sessions, meta["embargo"])
    counts = {"done": 0, "failed": 0, "cancelled": 0, "skipped_resume": 0}
    with Lock(out):
        settled = {r.get("trial_id") for r in read_rows(ledger)
                   if r.get("experiment_id") == exp["experiment_id"] and r.get("status") in ("DONE", "FAILED")}
        (out / f"experiment_{exp['experiment_id']}.json").write_text(json.dumps(exp, indent=1), encoding="utf-8")
        started = wallclock.monotonic()
        pending = list(variants(seed))
        use = _search_workers(workers)
        pool = None
        if use > 1:
            import multiprocessing
            from concurrent.futures import ProcessPoolExecutor
            _SEARCH.update(items=items, block=block, costs=costs, rule=ambiguous_rule)
            pool = ProcessPoolExecutor(max_workers=use, mp_context=multiprocessing.get_context("fork"))
        try:
            i, full = 0, False
            while i < len(pending) and not full:
                batch = []
                while i < len(pending) and len(batch) < use:
                    v = pending[i]
                    if manifest.trial(exp, v, "DONE")["trial_id"] in settled:
                        counts["skipped_resume"] += 1
                        i += 1
                        continue
                    if counts["done"] + counts["failed"] + len(batch) >= max_trials:
                        full = True
                        break
                    batch.append(v)
                    i += 1
                if not batch:
                    break
                reason = None
                if (wallclock.monotonic() - started) / 60.0 > max_minutes:
                    reason = f"time budget {max_minutes} min used"
                elif shutil.disk_usage(out).free < min_free_mb * 1024 * 1024:
                    reason = f"less than {min_free_mb} MB free in {out}"
                elif held(now()):
                    reason = "change freeze began (shared.session.change_freeze)"
                elif (out / "STOP").exists():
                    reason = "STOP file in the out folder"
                base = {"family": family, "side": side, "evaluated_at": now().astimezone(IST).isoformat(),
                        "source": "PARAM_SEARCH", "scope": "RESEARCH", "ticket": "T-1154"}
                if reason:
                    append_jsonl(ledger, [{**manifest.trial(exp, batch[0], "CANCELLED", reason), **base}])
                    counts["cancelled"] += 1
                    break
                results = (list(pool.map(_evaluate_one, batch)) if pool is not None
                           else [_evaluate_inline(items, v, block, costs, ambiguous_rule) for v in batch])
                for v, (result, error) in zip(batch, results):
                    if error is None:
                        append_jsonl(ledger, [{**manifest.trial(exp, v, "DONE"), **base, "result": result}])
                        counts["done"] += 1
                    else:   # recorded, never silent: a FAILED trial still counts towards the trial count
                        append_jsonl(ledger, [{**manifest.trial(exp, v, "FAILED", error), **base}])
                        counts["failed"] += 1
        finally:
            if pool is not None:
                pool.shutdown()
            _SEARCH.clear()
    return {**counts, "experiment_id": exp["experiment_id"]}


_SEARCH: dict = {}   # the fork pool's shared inputs of run_search (nothing is pickled in but the variant)


def _search_workers(workers: int) -> int:
    import multiprocessing
    return max(1, int(workers or 1)) if "fork" in multiprocessing.get_all_start_methods() else 1


def _evaluate_inline(items, v, block, costs, rule) -> tuple[dict | None, str | None]:
    try:
        return evaluate(items, v, block, costs, rule), None
    except Exception as exc:  # noqa: BLE001 - recorded as a FAILED trial, never silent
        return None, f"{type(exc).__name__}: {exc}"


def _evaluate_one(v: dict) -> tuple[dict | None, str | None]:
    return _evaluate_inline(_SEARCH["items"], v, _SEARCH["block"], _SEARCH["costs"], _SEARCH["rule"])


# ── report ────────────────────────────────────────────────────────────────────────────────────────────────────────

def fold_names(rows: list[dict]) -> list[str]:
    names = {b for r in rows for b in (r.get("result") or {}).get("blocks", {}) if b.startswith("f")}
    return sorted(names, key=lambda b: int(b[1:]))


def score(result: dict, folds: list[str], min_trades: int, min_fold_trades: int) -> dict:
    b = result["blocks"]
    per = {f: (b[f][1] / b[f][0] if f in b and b[f][0] else None) for f in folds}
    degenerate = {f: x for f, x in per.items() if x is not None and not abs(x) <= MAX_FOLD_ABS_R}
    per = {f: (None if f in degenerate else x) for f, x in per.items()}   # a degenerate fold is named, never averaged in
    ns = {f: (b[f][0] if f in b else 0) for f in folds}
    total = sum(ns.values())
    eligible = total >= min_trades and all(n >= min_fold_trades for n in ns.values()) and bool(folds)
    vals = [x for x in per.values() if x is not None]
    return {"n_test": total, "fold_r": {f: (round(x, 4) if x is not None else None) for f, x in per.items()},
            "fold_n": ns, "eligible": eligible, "degenerate_folds": {f: round(x, 4) for f, x in degenerate.items()},
            "objective": round(sum(vals) / len(vals), 4) if eligible and vals else None,
            "positive_share": round(sum(x > 0 for x in vals) / len(vals), 3) if vals else None,
            "worst_fold": round(min(vals), 4) if vals else None}


def bh(pvalues: dict[str, float], q: float) -> set:
    from backtest.core.certify import benjamini_hochberg
    return benjamini_hochberg(pvalues, q)


def report(out: Path, family: str, side: str, min_trades: int = 300, min_fold_trades: int = 30,
           validation: dict | None = None) -> dict:
    from backtest.splits import load_validation
    from strategy_lab.stats import deflated_sharpe, pbo_cscv
    validation = validation if validation is not None else load_validation()
    gate = validation.get("backtest_gate") or {}
    q = float(gate.get("fdr_q", 0.10))
    rows = [r for r in read_rows(out / "trials.jsonl") if r.get("family") == family and r.get("side") == side]
    attempts = len(rows)
    done = [r for r in rows if r.get("status") == "DONE" and r.get("result")]
    folds = fold_names(done)
    scored = []
    for r in done:
        s = score(r["result"], folds, min_trades, min_fold_trades)
        m = r["result"]["moments"]
        sharpe = m["mean"] / m["sd"] if m.get("sd") else None
        t = sharpe * math.sqrt(m["n"]) if sharpe is not None else None
        p = 1 - NormalDist().cdf(t) if t is not None else None   # one-sided: mean session R > 0
        scored.append({"trial_id": r["trial_id"], "variant": r["variant"], **s, "sharpe": sharpe, "t": t, "p": p,
                       "m": m, "baseline": r["variant"] == BASELINE})
    sharpes = [x["sharpe"] for x in scored if x["sharpe"] is not None]
    var = (sum((s - sum(sharpes) / len(sharpes)) ** 2 for s in sharpes) / (len(sharpes) - 1)) if len(sharpes) > 1 else None
    significant = bh({x["trial_id"]: x["p"] for x in scored if x["p"] is not None}, q)
    base = next((x for x in scored if x["baseline"]), None)
    for x in scored:
        m = x["m"]
        x["dsr"] = (deflated_sharpe(x["sharpe"], m["n"], m["skew"], m["kurt"], attempts, var).get("dsr")
                    if x["sharpe"] is not None and var else None)
        x["fdr_pass"] = x["trial_id"] in significant
        x["status"] = ("CANDIDATE" if x["eligible"] and x["objective"] is not None and x["objective"] > 0
                       and (base is None or base["objective"] is None or x["objective"] > base["objective"])
                       and (x["positive_share"] or 0) >= float((validation.get("promotion") or {})
                                                                .get("min_fold_win_share", 0.5))
                       and x["fdr_pass"] else "NOT_PROVEN")
    ranked = sorted((x for x in scored if x["objective"] is not None), key=lambda x: -x["objective"])
    # walk-forward selection: at fold k pick the best variant on the blocks before k, record its fold k result
    wf = []
    for k, f in enumerate(folds):
        before = ["warmup"] + folds[:k]
        best, best_r = None, None
        for r in done:
            b = r["result"]["blocks"]
            n = sum(b[x][0] for x in before if x in b)
            if n < min_trades:
                continue
            ins = sum(b[x][1] for x in before if x in b) / n
            if best_r is None or ins > best_r:
                best, best_r = r, ins
        if best is None:
            continue
        b = best["result"]["blocks"].get(f)
        bb = (next((r for r in done if r["variant"] == BASELINE), None) or {}).get("result", {}).get("blocks", {}).get(f)
        wf.append({"fold": f, "chosen": best["trial_id"], "in_sample_r": round(best_r, 4),
                   "oos_r": round(b[1] / b[0], 4) if b and b[0] else None, "oos_n": b[0] if b else 0,
                   "baseline_oos_r": round(bb[1] / bb[0], 4) if bb and bb[0] else None})
    degenerate = []   # T-4179: a fold beyond MAX_FOLD_ABS_R is named here and left out of both means
    for w in wf:
        for key, who in (("oos_r", "the chosen variant"), ("baseline_oos_r", "the rule in force")):
            if w[key] is not None and not abs(w[key]) <= MAX_FOLD_ABS_R:
                degenerate.append({"fold": w["fold"], "of": who, "mean_r": w[key],
                                   "reason": f"mean net R per trade beyond +-{MAX_FOLD_ABS_R:g}: a broken trade in the "
                                             "fold, left out of the average"})
                w[key] = None
    oos = [w["oos_r"] for w in wf if w["oos_r"] is not None]
    bos = [w["baseline_oos_r"] for w in wf if w["baseline_oos_r"] is not None]
    matrix = {x["trial_id"]: {f: x["fold_r"][f] for f in folds if x["fold_r"].get(f) is not None} for x in scored}
    pbo = pbo_cscv(matrix, int(gate.get("pbo_max_groups", 8)), folds) if len(folds) >= 2 else {"state": "UNAVAILABLE"}
    return {"family": family, "side": side, "mode": "RESEARCH - candidates for owner review, never applied",
            "attempts": attempts, "done": len(done), "statuses": _count(r.get("status") for r in rows),
            "folds": folds, "fdr_q": q, "sharpe_variance": var, "baseline": _brief(base),
            "walk_forward_selection": {"folds": wf, "mean_oos_r": round(sum(oos) / len(oos), 4) if oos else None,
                                       "baseline_mean_oos_r": round(sum(bos) / len(bos), 4) if bos else None,
                                       "degenerate_folds": degenerate},
            "pbo": pbo, "top": [_brief(x) for x in ranked[:12]],
            "candidates": [_brief(x) for x in ranked if x["status"] == "CANDIDATE"]}


def _count(values) -> dict:
    out: dict = defaultdict(int)
    for v in values:
        out[v] += 1
    return dict(out)


def _brief(x: dict | None) -> dict | None:
    if not x:
        return None
    changed = {k: v for k, v in x["variant"].items() if BASELINE.get(k) != v}
    return {"trial_id": x["trial_id"], "changed": changed or "BASELINE (rule in force)", "objective_r": x["objective"],
            "n_test": x["n_test"], "positive_share": x["positive_share"], "worst_fold": x["worst_fold"],
            "fold_r": x["fold_r"], "t": round(x["t"], 2) if x["t"] is not None else None,
            "dsr": x.get("dsr"), "fdr_pass": x.get("fdr_pass"), "status": x.get("status")}


# ── CLI ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def prepare_search(args, config: dict) -> tuple[list[dict], dict]:
    """The prepared development trades, cached in the out folder (resume reuses them; holdout is never in it)."""
    path = args.out / f"prep_{args.family}_{args.side}.json.gz"
    if path.is_file():
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            blob = json.load(handle)
        return blob["items"], blob["meta"]
    from backtest.core.engine import modelled_settings
    import market_rates
    split = read_split_trades(args.trades, args.family, args.side)
    rate = float(modelled_settings(config).get("risk_free_rate", market_rates.risk_free_rate()))
    from backtest.core.incremental import worker_count
    workers = worker_count(config) if config else 1   # the backtest's own count: container CPUs and memory (owner 17 Nov)
    items = prepare(split["rows"], cache_loader(args.root, config), rate, dev_sessions=split["dev_sessions"],
                    workers=workers)
    meta = {"dev_sessions": split["dev_sessions"], "embargo": split["embargo"], "holdout_from": split["holdout_from"],
            "dropped_not_development": split["dropped_not_development"], "rate": rate,
            "trades_digest": _hash(sorted(i["key"] for i in items))}
    args.out.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump({"meta": meta, "items": items}, handle)
    return items, meta


def reproduction(items: list[dict], costs: dict, rule: str, limit: int = 3000) -> dict:
    """The rule in force re-labelled here against the backtest's stored managed exit (fidelity check)."""
    same = tried = 0
    for item in items[:limit]:
        stored = item["row"]["managed_exit"].get("net_rupees")
        if stored is None:
            continue
        from backtest.outcomes import MARKET, STOP, label_managed_exit
        row = item["row"]
        order = STOP if row.get("fill_basis") in ("TRIGGER", "GAP_OPEN") else MARKET
        out = label_managed_exit(float(row["planned_entry"]), float(row["stop"]), [float(row["t1"])],
                                 int(row["lot_size"]), bars_of(item), datetime.fromisoformat(row["entry_at"]), costs,
                                 {"ambiguous_bar_rule": rule, "bar_interval_minutes": 5, "symbol": row["contract"],
                                  "entry_order": order}, datetime.fromisoformat(row["managed_exit"]["plan_exit_at"]),
                                 {"partial_at_t1": 0.5, "runner_t1_multiple": 2.0})
        tried += 1
        same += out is not None and abs(float(out["net_rupees"]) - float(stored)) <= 1.0
    return {"checked": tried, "match_within_Rs1": same}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m backtest.tools.param_search", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("run", "report"):
        s = sub.add_parser(name)
        s.add_argument("--out", type=Path, required=True)
        s.add_argument("--family", required=True)
        s.add_argument("--side", required=True, choices=("CE", "PE"))
        s.add_argument("--min-trades", type=int, default=300)
        s.add_argument("--min-fold-trades", type=int, default=30)
    r = sub.choices["run"]
    r.add_argument("--trades", type=Path, required=True)
    r.add_argument("--root", type=Path, required=True)
    r.add_argument("--seed", type=int, default=1154)
    r.add_argument("--max-trials", type=int, default=120)
    r.add_argument("--max-minutes", type=float, default=90.0)
    r.add_argument("--fold-sessions", type=int, default=245)
    args = p.parse_args(argv)
    from backtest.splits import load_validation
    rule = (load_validation().get("labelling") or {}).get("ambiguous_bar_rule", "stop_first")
    if args.cmd == "run":
        from backtest.core import load_config
        from option_charges import load_costs
        check_out_dir(args.out, args.root)
        costs = load_costs()
        items, meta = prepare_search(args, load_config())
        print(json.dumps({"dev_trades": len(items), "dev_from": meta["dev_sessions"][0],
                          "dev_to": meta["dev_sessions"][-1], "holdout_from": meta["holdout_from"],
                          "reproduction": reproduction(items, costs, rule)}), file=sys.stderr, flush=True)
        try:
            got = run_search(items, meta, args.out, family=args.family, side=args.side, seed=args.seed,
                             max_trials=args.max_trials, max_minutes=args.max_minutes,
                             fold_sessions=args.fold_sessions, costs=costs, ambiguous_rule=rule, root=args.root)
        except Refused as exc:
            print(f"REFUSED: {exc}", file=sys.stderr)
            return 3
        print(json.dumps(got), file=sys.stderr)
    rep = report(args.out, args.family, args.side, args.min_trades, args.min_fold_trades)
    path = args.out / f"report_{args.family}_{args.side}.json"
    path.write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
    print(f"written {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
