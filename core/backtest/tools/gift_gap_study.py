"""T-2908 (owner 5 Nov 2026): how well GIFT NIFTY predicts NIFTY's open gap, up AND down, and the pre-registered tuning.

    python -m backtest.tools.gift_gap_study fetch [--from 2023-06-01] [--to YYYY-MM-DD]
    python -m backtest.tools.gift_gap_study study --out DIR [--holdout]

``fetch``: GIFT NIFTY (the NSEIX index row Kite lists, resolved by shared.contracts.gift_nifty.resolve_contract) minute
bars through market-data's shared, rate-limited Kite history read (the bulk lane; chunks of the one per-request cap,
config/kite_limits.yaml history_max_days.minute; never inside the Kite blackout, config/backtest.yaml). One day-bar
probe first says where the history starts; chunks already stored are not asked again (the last one is refreshed).
Read only: no order, no login.

``study``: one row per NSE session S (previous session P) from the stored GIFT bars and NIFTY / BANKNIFTY / FINNIFTY /
MIDCPNIFTY day bars (the backtest daily cache). Every implied open and error comes from shared.contracts.gift_nifty
(shared.contracts.gift_nifty score_history: the same implied_open / score as the live scorer; no formula here). Reported per read slot: error by
gap side (up / down / flat), size, weekday, holiday gap, roll candidates, the gap-down asymmetry (bootstrap interval),
and the index mapping. The tuning rule is the pre-registration (backtest/studies/t2908_gift_gap_preregistration.json,
committed before any history was read). Holdout rows are dropped unless ``--holdout``, which works ONCE per
pre-registration digest (holdout_spent_<digest>.json in --out). RESEARCH: a measured statistic, never a gate.
"""
from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import random
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median

import shared.session
from shared.contracts import gift_nifty as g
from shared.contracts.kite_names import index_spot_name
from shared.contracts.kite_history import HISTORY_MAX_DAYS
from shared.data_dirs import BACKTEST_DATA_DIR

IST = g.IST
PREREG = Path(__file__).resolve().parents[1] / "studies" / "t2908_gift_gap_preregistration.json"
GIFT_DIR = BACKTEST_DATA_DIR / "gift_nifty"
STUDY_ROOTS = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")   # the spot names come from kite_names (T-905)
INDICES = {root: index_spot_name(root) for root in STUDY_ROOTS}
REFUSED_SPENT_HOLDOUT = "REFUSED_SPENT_HOLDOUT"
# T-3189: refused with the read NOT spent: nothing to score (a default --root with no GIFT bars), or no ledger to record it in
REFUSED_NO_SCORED_SESSIONS = "REFUSED_NO_SCORED_SESSIONS"
REFUSED_LEDGER_NOT_WRITABLE = "REFUSED_LEDGER_NOT_WRITABLE"
REFUSALS = (REFUSED_SPENT_HOLDOUT, REFUSED_NO_SCORED_SESSIONS, REFUSED_LEDGER_NOT_WRITABLE)


def digest(path: Path) -> str:
    from backtest.core.holdout_once import digest as normalised   # T-2968: one digest, line endings normalised
    return normalised(path)


# ── fetch ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def chunks(start: date, end: date, days: int) -> list[tuple[date, date]]:
    out, day = [], start
    while day <= end:
        last = min(end, day + timedelta(days=days - 1))
        out.append((day, last))
        day = last + timedelta(days=1)
    return out


def _chunk_path(root: Path, a: date, b: date) -> Path:
    return root / "minute" / f"{a.isoformat()}_{b.isoformat()}.json.gz"


async def fetch(root: Path, start: date, end: date, now: datetime, client=None) -> dict:
    """GIFT NIFTY day probe + minute chunks into ``root``; returns what was asked and held."""
    import httpx
    from backtest.core import load_config
    from backtest.core.data import in_blackout
    from shared.contracts.market_data_client import historical, instruments
    if in_blackout(now, load_config()):
        return {"status": "BLACKOUT", "detail": "inside the Kite blackout (config/backtest.yaml): nothing asked"}
    cfg = g.load_config()
    own = client is None
    client = client or httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0))
    try:
        contract = g.resolve_contract(await instruments(client, cfg["instrument"]["exchange"]), now.date(), cfg)
        token = contract["instrument_token"]
        day_bars = await historical(client, token, "day", datetime.combine(start, datetime.min.time()),
                                    datetime.combine(end, datetime.max.time().replace(microsecond=0)))
        root.mkdir(parents=True, exist_ok=True)
        (root / "day.json").write_text(json.dumps({"token": token, "candles": day_bars}), encoding="utf-8")
        if not day_bars:
            return {"status": "NO_HISTORY", "token": token, "detail": "Kite returned no GIFT NIFTY day bars"}
        first = g.bar_time(day_bars[0][0]).date()
        asked, held = 0, 0
        spans = chunks(max(start, first), end, int(HISTORY_MAX_DAYS["minute"]))
        for i, (a, b) in enumerate(spans):
            path = _chunk_path(root, a, b)
            if path.is_file() and i < len(spans) - 1:
                held += 1
                continue
            candles = await historical(client, token, "minute", datetime.combine(a, datetime.min.time()),
                                       datetime.combine(b, datetime.max.time().replace(microsecond=0)))
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(gzip.compress(json.dumps({"token": token, "candles": candles}).encode()))
            tmp.replace(path)
            asked += 1
        return {"status": "OK", "token": token, "first_day_bar": first.isoformat(), "day_bars": len(day_bars),
                "minute_chunks_asked": asked, "minute_chunks_held": held}
    finally:
        if own:
            await client.aclose()


def load_minutes(root: Path) -> list[list]:
    """Every stored GIFT minute bar once, in time order, its time parsed once (a datetime in place of Kite's text)."""
    seen: dict[datetime, list] = {}
    for path in sorted((root / "minute").glob("*.json.gz")):
        for c in json.loads(gzip.decompress(path.read_bytes())).get("candles") or []:
            t = g.bar_time(c[0])
            if t is not None:
                seen[t] = [t, *c[1:]]
    return [seen[k] for k in sorted(seen)]


# ── rows ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def day_table(bars) -> dict[date, tuple[float, float]]:
    """{session: (open, close)} from backtest Bar objects."""
    return {b.session: (b.open, b.close) for b in bars}


def by_day(candles: list[list]) -> dict[date, list[list]]:
    out = defaultdict(list)
    for c in candles:
        t = g.bar_time(c[0])
        if t is not None:
            out[t.astimezone(IST).date()].append(c)
    return out


def session_rows(minutes: list[list], days: dict[str, dict[date, tuple[float, float]]], prereg: dict, cfg: dict,
                 schedule=None) -> list[dict]:
    """One row per session S with S's previous session P held in NIFTY's day bars: every slot scored for every basis
    candidate by gift_nifty.score_history, plus the buckets. Special sessions and pairs around them are skipped."""
    sched = schedule or shared.session.load()
    slots = {**g.read_slots(), **{k: tuple(v) for k, v in prereg["study_reads"].items()}}
    grouped = by_day(minutes)
    nifty = days["NIFTY"]
    start = date.fromisoformat(prereg["window_start"])
    out = []
    for s in sorted(nifty):
        if s < start:
            continue
        p = shared.session.previous_session(s, schedule=sched)
        if p not in nifty or sched.special_session(s) or sched.special_session(p):
            continue
        lo = shared.session.session_open_at(p, "CM_CAS", sched, any_day=True)   # P's bars from its open on
        hi = g.estimate_cutoff(s, sched)
        if lo is None or hi is None:
            continue
        bars = [c for k in range((s - p).days + 1) for c in grouped.get(p + timedelta(days=k), ())
                if lo <= g.bar_time(c[0]) <= hi]
        p_close, s_open = nifty[p][1], nifty[s][0]
        row = {"session": s.isoformat(), "previous": p.isoformat(), "weekday": s.strftime("%a"),
               "actual_gap_pct": round((s_open / p_close - 1) * 100, 3),
               "holiday_gap": any(shared.session.is_holiday(p + timedelta(days=k), schedule=sched)
                                  for k in range(1, (s - p).days)),
               "bars": len(bars), "by_basis": {}}
        row["actual_side"] = g.gap_side(row["actual_gap_pct"], cfg)
        for spec in prereg["basis_candidates"]:
            res = g.score_history(bars, p, s, p_close, s_open, cfg, slots, sched, basis_spec=spec)
            row["by_basis"][spec] = {"basis": (res["basis"] or {}).get("basis"),
                                     "slots": {r["slot"]: r for r in res["rows"]}}
        for name in ("BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"):
            t = days.get(name) or {}
            if p in t and s in t:
                row[f"{name}_gap_pct"] = round((t[s][0] / t[p][1] - 1) * 100, 3)
        out.append(row)
    return out


# ── statistics ───────────────────────────────────────────────────────────────────────────────────────────────────────
def quantile(xs: list[float], q: float) -> float | None:
    xs = sorted(xs)
    if not xs:
        return None
    pos = (len(xs) - 1) * q
    lo, hi = int(pos), min(int(pos) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def boot_median(xs: list[float], samples: int, seed: int, level: float = 0.90) -> tuple[float, float] | None:
    if len(xs) < 5:
        return None
    rng = random.Random(seed)
    meds = sorted(median(rng.choices(xs, k=len(xs))) for _ in range(samples))
    return round(quantile(meds, (1 - level) / 2), 3), round(quantile(meds, 1 - (1 - level) / 2), 3)


def slope(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3:
        return None
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    return round(sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx, 3) if sxx else None


def describe(rows: list[dict], prereg: dict) -> dict:
    """n, bias (mean / median signed error), mean |error|, p10/p90, hit rate, slope of actual on implied."""
    errs = [r["error_pct"] for r in rows]
    if not errs:
        return {"n": 0}
    b = prereg["bootstrap"]
    return {"n": len(errs), "mean_error_pct": round(sum(errs) / len(errs), 3), "median_error_pct": round(median(errs), 3),
            "median_error_interval_90": boot_median(errs, b["samples"], b["seed"]),
            "mean_abs_error_pct": round(sum(abs(e) for e in errs) / len(errs), 3),
            "error_p10_pct": round(quantile(errs, 0.10), 3), "error_p90_pct": round(quantile(errs, 0.90), 3),
            "direction_hit_rate": round(sum(r["direction_hit"] for r in rows) / len(rows), 3),
            "slope_actual_on_implied": slope([r["implied_gap_pct"] for r in rows], [r["actual_gap_pct"] for r in rows])}


def size_bucket(gap: float, edges: list[float]) -> str:
    a = abs(gap)
    for lo, hi in zip([0.0, *edges], [*edges, None]):
        if hi is None or a < hi:
            return f"{lo:g}-{hi:g}%" if hi is not None else f">={lo:g}%"
    return "?"


def scored(rows: list[dict], basis: str, slot: str) -> list[dict]:
    out = []
    for r in rows:
        cell = r["by_basis"][basis]["slots"].get(slot) or {}
        if cell.get("status") == g.SCORED:
            out.append({**cell, "row": r})
    return out


def tables(rows: list[dict], basis: str, prereg: dict, cfg: dict) -> dict:
    slots = sorted({s for r in rows for s in r["by_basis"][basis]["slots"]})
    out = {}
    for slot in slots:
        cells = scored(rows, basis, slot)
        group = lambda key: {k: describe([c for c in cells if key(c) == k], prereg)   # noqa: E731
                             for k in sorted({key(c) for c in cells})}
        out[slot] = {"all": describe(cells, prereg),
                     "unscored": sum(1 for r in rows if (r["by_basis"][basis]["slots"].get(slot) or {}).get("status")
                                     != g.SCORED),
                     "by_implied_side": group(lambda c: g.gap_side(c["implied_gap_pct"], cfg)),
                     "by_actual_side": group(lambda c: c["row"]["actual_side"]),
                     "by_size": group(lambda c: size_bucket(c["actual_gap_pct"], prereg["size_buckets_pct"])),
                     "by_weekday": group(lambda c: c["row"]["weekday"]),
                     "by_holiday_gap": group(lambda c: "holiday gap" if c["row"]["holiday_gap"] else "normal"),
                     "by_roll": group(lambda c: "roll candidate" if c["row"].get("roll") else "normal")}
    return out


def mark_rolls(rows: list[dict], basis: str, prereg: dict) -> list[str]:
    """Roll candidates: the basis jumps by more than roll_rule x its median absolute day-to-day change."""
    series = [(r["session"], r["by_basis"][basis]["basis"]) for r in rows if r["by_basis"][basis]["basis"] is not None]
    changes = [abs(b - a) for (_, a), (_, b) in zip(series, series[1:])]
    if not changes:
        return []
    limit = float(prereg["roll_rule"]["basis_jump_vs_median_abs_change"]) * (median(changes) or 1.0)
    jumps = {s for (s, b), (_, a) in zip(series[1:], series) if abs(b - a) > limit}
    for r in rows:   # the session estimated with the jumped basis is the one after the jump day
        r["roll"] = r["previous"] in jumps
    return sorted(jumps)


def asymmetry(cells: list[dict], prereg: dict, cfg: dict) -> dict:
    """Down-side minus up-side median signed error and slope (by implied side), session bootstrap 90 % interval."""
    up = [c for c in cells if g.gap_side(c["implied_gap_pct"], cfg) == "UP"]
    down = [c for c in cells if g.gap_side(c["implied_gap_pct"], cfg) == "DOWN"]
    if len(up) < 5 or len(down) < 5:
        return {"n_up": len(up), "n_down": len(down), "detail": "too few sessions on a side"}
    rng, b = random.Random(prereg["bootstrap"]["seed"]), prereg["bootstrap"]
    diffs, sdiffs = [], []
    for _ in range(b["samples"]):
        u, d = rng.choices(up, k=len(up)), rng.choices(down, k=len(down))
        diffs.append(median(c["error_pct"] for c in d) - median(c["error_pct"] for c in u))
        su = slope([c["implied_gap_pct"] for c in u], [c["actual_gap_pct"] for c in u])
        sd = slope([c["implied_gap_pct"] for c in d], [c["actual_gap_pct"] for c in d])
        if su is not None and sd is not None:
            sdiffs.append(sd - su)
    point = median(c["error_pct"] for c in down) - median(c["error_pct"] for c in up)
    return {"n_up": len(up), "n_down": len(down), "median_error_down_minus_up_pct": round(point, 3),
            "interval_90": [round(quantile(diffs, 0.05), 3), round(quantile(diffs, 0.95), 3)],
            "slope_down_minus_up": (round(slope([c["implied_gap_pct"] for c in down], [c["actual_gap_pct"] for c in down])
                                          - slope([c["implied_gap_pct"] for c in up], [c["actual_gap_pct"] for c in up]), 3)),
            "slope_interval_90": [round(quantile(sdiffs, 0.05), 3), round(quantile(sdiffs, 0.95), 3)] if sdiffs else None}


def index_mapping(cells: list[dict], prereg: dict, cfg: dict) -> dict:
    """GIFT-implied NIFTY gap x beta vs each index's actual gap: the combined error the index band must carry."""
    out = {}
    for name in ("BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"):
        beta = float(prereg["index_betas"][INDICES[name]])
        errs = [(c["implied_gap_pct"] * beta - c["row"][f"{name}_gap_pct"], g.gap_side(c["implied_gap_pct"], cfg))
                for c in cells if f"{name}_gap_pct" in c["row"]]
        out[name] = {"beta": beta, **{side: {"n": len(e), "median_error_pct": round(median(e), 3) if e else None,
                                             "p10": round(quantile(e, 0.1), 3) if e else None,
                                             "p90": round(quantile(e, 0.9), 3) if e else None}
                                      for side in ("UP", "DOWN", "FLAT")
                                      for e in [[x for x, s in errs if s == side]]}}
    return out


# ── the pre-registered split and tuning ─────────────────────────────────────────────────────────────────────────────
def split(rows: list[dict], prereg: dict) -> tuple[list[dict], list[dict]]:
    late = prereg["late_history_rule"]
    if rows and rows[0]["session"] > late["if_history_starts_after"]:
        cut = max(int(round(len(rows) * (1 - late["holdout_fraction"]))), 0)
        cut = min(cut, max(len(rows) - int(late["holdout_min_sessions"]), 0))
        return rows[:cut], rows[cut:]
    return ([r for r in rows if r["session"] <= prereg["development_to"]],
            [r for r in rows if r["session"] >= prereg["holdout_from"]])


def choose_basis(dev: list[dict], prereg: dict) -> str:
    def score_of(spec):
        errs = [abs(c["error_pct"]) for c in scored(dev, spec, "preopen")]
        return (median(errs) if errs else float("inf"), spec)
    return min(prereg["basis_candidates"], key=score_of)


def _walk_forward_gain(cells: list[dict], side: str, cfg: dict) -> float | None:
    """Yearly folds: each year's mean |error| with the bias of the years before it vs without; the mean gain (pp)."""
    years = sorted({c["session"][:4] for c in cells})
    gains = []
    for i, year in enumerate(years[1:], 1):
        train = [c["error_pct"] for c in cells if c["session"][:4] < year and g.gap_side(c["implied_gap_pct"], cfg) == side]
        test = [c["error_pct"] for c in cells if c["session"][:4] == year and g.gap_side(c["implied_gap_pct"], cfg) == side]
        if len(train) < 5 or not test:
            continue
        bias = median(train)
        gains.append(sum(abs(e) for e in test) / len(test) - sum(abs(e - bias) for e in test) / len(test))
    return round(sum(gains) / len(gains), 3) if gains else None


def tune(dev: list[dict], basis: str, prereg: dict, cfg: dict) -> dict:
    """The pre-registered bias and band per slot and implied side (section 5 of the plan)."""
    rule, out = prereg["bias_rule"], {}
    for slot in prereg["slots_tuned"]:
        cells = scored(dev, basis, slot)
        out[slot] = {}
        for side in ("UP", "DOWN", "FLAT"):
            errs = [c["error_pct"] for c in cells if g.gap_side(c["implied_gap_pct"], cfg) == side]
            if len(errs) < int(prereg["range_cell_min_sessions"]):
                out[slot][side] = {"n": len(errs), "status": "TOO_FEW"}
                continue
            interval = boot_median(errs, prereg["bootstrap"]["samples"], prereg["bootstrap"]["seed"], rule["interval"])
            gain = _walk_forward_gain(cells, side, cfg)
            keep = bool(interval and (interval[0] > 0 or interval[1] < 0) and gain is not None
                        and gain >= rule["min_walk_forward_mae_gain_pp"])
            bias = round(median(errs), 3) if keep else 0.0
            after = [e - bias for e in errs]
            out[slot][side] = {"n": len(errs), "bias_pct": bias, "bias_kept": keep, "median_interval_90": interval,
                               "walk_forward_gain_pp": gain,
                               "error_p10_pct": round(quantile(after, prereg["range_rule"]["lower_quantile"]), 3),
                               "error_p90_pct": round(quantile(after, prereg["range_rule"]["upper_quantile"]), 3)}
    return out


def check_holdout(hold: list[dict], basis: str, tuned: dict, prereg: dict, cfg: dict) -> dict:
    bar, out, passed = prereg["success_bar"], {}, True
    for slot, sides in tuned.items():
        cells = scored(hold, basis, slot)
        raw = [abs(c["error_pct"]) for c in cells]
        adj = []
        res = {"n": len(cells), "sides": {}}
        for c in cells:
            cell = sides.get(g.gap_side(c["implied_gap_pct"], cfg)) or {}
            adj.append(abs(c["error_pct"] - float(cell.get("bias_pct") or 0.0)))
        res["mean_abs_error_raw_pct"] = round(sum(raw) / len(raw), 3) if raw else None
        res["mean_abs_error_tuned_pct"] = round(sum(adj) / len(adj), 3) if adj else None
        ok = bool(raw) and res["mean_abs_error_tuned_pct"] <= res["mean_abs_error_raw_pct"]
        for side, cell in sides.items():
            if "bias_pct" not in cell:
                continue
            errs = [c["error_pct"] for c in cells if g.gap_side(c["implied_gap_pct"], cfg) == side]
            inside = [e for e in errs if cell["error_p10_pct"] <= e - cell["bias_pct"] <= cell["error_p90_pct"]]
            cov = round(len(inside) / len(errs), 3) if errs else None
            drift_ok = True
            if errs and cell["median_interval_90"]:
                lo, hi = cell["median_interval_90"]
                m = median(errs)
                drift_ok = lo - bar["max_median_drift_outside_dev_interval_pp"] <= m <= \
                    hi + bar["max_median_drift_outside_dev_interval_pp"]
            cov_ok = len(errs) < bar["coverage_min_sessions_per_side"] or \
                (cov is not None and bar["coverage_band"][0] <= cov <= bar["coverage_band"][1])
            res["sides"][side] = {"n": len(errs), "coverage": cov, "coverage_ok": cov_ok, "median_drift_ok": drift_ok,
                                  "median_error_pct": round(median(errs), 3) if errs else None}
            ok = ok and cov_ok and drift_ok
        res["passed"] = ok
        passed = passed and ok
        out[slot] = res
    return {"passed": passed, "slots": out}


def calibration_block(tuned: dict, prereg_path: Path, window: tuple[str, str]) -> dict:
    """The gift_nifty.yaml estimate.side_calibration value (only written there by hand after a passed holdout)."""
    return {"status": "MEASURED", "study": f"T-2908 gift_gap_study {digest(prereg_path)}",
            "window": list(window),
            "slots": {slot: {side: {k: cell[k] for k in ("bias_pct", "error_p10_pct", "error_p90_pct", "n")}
                             for side, cell in sides.items() if "bias_pct" in cell}
                      for slot, sides in tuned.items()}}


def study(rows: list[dict], prereg: dict, prereg_path: Path, out: Path, holdout: bool, cfg: dict) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    from backtest.core.holdout_once import LedgerNotWritable
    from backtest.core.holdout_once import marker as spent_marker   # T-2968: also the committed ledger
    marker = spent_marker(prereg_path, out)
    if holdout and marker.is_file():
        return {"status": REFUSED_SPENT_HOLDOUT, "detail": f"the holdout of this pre-registration was read ({marker})"}
    if holdout:
        try:
            marker.ensure_writable()
        except LedgerNotWritable as exc:
            return {"status": REFUSED_LEDGER_NOT_WRITABLE, "detail": str(exc)}
    dev, hold = split(rows, prereg)
    basis = choose_basis(dev, prereg)
    rolls = mark_rolls(rows, basis, prereg)
    if holdout and not any(scored([r for r in hold if not r.get("roll")], basis, slot) for slot in prereg["slots_tuned"]):
        return {"status": REFUSED_NO_SCORED_SESSIONS, "sessions": len(rows), "holdout_sessions_held_back": len(hold),
                "detail": "no holdout session could be scored (no GIFT bars under --root?), so the read was not spent"}
    result = {"ticket": "T-2908", "label": "RESEARCH", "prereg_digest": digest(prereg_path),
              "sessions": len(rows), "development": [dev[0]["session"], dev[-1]["session"]] if dev else None,
              "development_sessions": len(dev), "holdout_sessions_held_back": len(hold), "basis_time": basis,
              "basis_compare": {spec: describe(scored(dev, spec, "preopen"), prereg) for spec in prereg["basis_candidates"]},
              "roll_candidates": rolls, "development_tables": tables(dev, basis, prereg, cfg),
              "asymmetry": {slot: asymmetry(scored(dev, basis, slot), prereg, cfg) for slot in prereg["slots_tuned"]},
              "index_mapping_preopen": index_mapping(scored(dev, basis, "preopen"), prereg, cfg),
              "tail_sessions_preopen": sorted(({"session": c["session"], "error_pct": c["error_pct"],
                                                 "actual_gap_pct": c["actual_gap_pct"]}
                                                for c in scored(dev, basis, "preopen")),
                                               key=lambda x: -abs(x["error_pct"]))[:15]}
    tuned = tune([r for r in dev if not r.get("roll")], basis, prereg, cfg)
    result["tuning"] = tuned
    if holdout:
        result["holdout"] = check_holdout([r for r in hold if not r.get("roll")], basis, tuned, prereg, cfg)
        result["holdout_tables"] = tables(hold, basis, prereg, cfg)
        if result["holdout"]["passed"] and dev:
            result["side_calibration"] = calibration_block(tuned, prereg_path, (dev[0]["session"], dev[-1]["session"]))
        marker.write_text(json.dumps({"read_at": datetime.now(IST).isoformat(timespec="seconds"),
                                      "passed": result["holdout"]["passed"]}), encoding="utf-8")
    (out / ("result_holdout.json" if holdout else "result_development.json")).write_text(
        json.dumps(result, indent=1, default=str), encoding="utf-8")
    return result


def _load_days() -> dict[str, dict[date, tuple[float, float]]]:
    from backtest.core import data_root, load_config
    from backtest.core.data import Cache
    config = load_config()
    cache = Cache(data_root(config), config)
    return {key: day_table(cache.daily(symbol)) for key, symbol in INDICES.items()}


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - process entry; the functions carry the logic
    parser = argparse.ArgumentParser(prog="backtest.tools.gift_gap_study")
    sub = parser.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--from", dest="start", default="2023-06-01")
    f.add_argument("--to", dest="end", default=None)
    f.add_argument("--root", default=str(GIFT_DIR))
    s = sub.add_parser("study")
    s.add_argument("--root", default=str(GIFT_DIR))
    s.add_argument("--out", required=True)
    s.add_argument("--holdout", action="store_true")
    args = parser.parse_args(argv)
    now = datetime.now(IST)
    if args.cmd == "fetch":
        end = date.fromisoformat(args.end) if args.end else now.date()
        print(json.dumps(asyncio.run(fetch(Path(args.root), date.fromisoformat(args.start), end, now))), flush=True)
        return 0
    prereg = json.loads(PREREG.read_text(encoding="utf-8"))
    rows = session_rows(load_minutes(Path(args.root)), _load_days(), prereg, g.load_config())
    res = study(rows, prereg, PREREG, Path(args.out), args.holdout, g.load_config())
    print(json.dumps({k: res.get(k) for k in ("status", "detail", "sessions", "development_sessions",
                                              "holdout_sessions_held_back", "basis_time")}), flush=True)
    return 2 if res.get("status") in REFUSALS else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
