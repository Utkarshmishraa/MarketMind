"""T-1023 calibration study (pre-registered in docs/reviews/2026-10/t1023-preregistration.md).

Read-only: opens the snapshot database in read-only mode (point it at a COPY) and reads the NIFTY 5-minute yearly files.
Writes nothing but stdout (and, with --json, one result file the caller names).

    python scripts/t1023_calibration_study.py --snapshots /path/to/copy-of-snapshots.db \
        --bars /path/to/backtest/5minute/NIFTY_50 [--json out.json]

Every choice (sides, horizons, splits, grids, minimum evidence, decision rule) is frozen below and in the
pre-registration; do not change them after looking at a result.
"""
from __future__ import annotations

import argparse
import functools
import gzip
import json
import math
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

IST = timezone(timedelta(hours=5, minutes=30))
SEED = 1023
# ---- frozen choices (pre-registration) -------------------------------------------------------------------------------
A_BULL_GRID = (1.0, 1.1, 1.2, 1.3, 1.5)
A_BEAR_GRID = (0.5, 0.6, 0.7, 0.8, 0.9)
A_CURRENT = (1.2, 0.8)
A_HORIZONS = (30, 60)
A_MIN_DECISIVE_DEV = 20
A_MIN_HOLDOUT_SESSIONS, A_MIN_INDEPENDENT_WINDOWS = 20, 100
A_BLOCK = 6  # 6 samples of 5 minutes = 30-minute blocks
B_CONFIRM_GRID = (1, 2, 3, 4, 6)
B_BAND_GRID = (0.0, 0.5, 1.0, 1.5, 2.0)
B_CURRENT = (3, 1.0)
B_HORIZONS = (6, 12)  # bars of 5 minutes: 30 and 60 minutes
B_DEV_END, B_EMBARGO_END = "2022-12-31", "2023-01-31"
B_MIN_SIDE_SHARE = 0.30
B_BOOT = 10000
STRENGTH_VOTE = 0.2  # insight_signals.yaml trend.strength_vote


def holm(pvals: list[float], alpha: float = 0.05) -> list[bool]:
    order = sorted(range(len(pvals)), key=lambda i: pvals[i])
    ok = [False] * len(pvals)
    for rank, i in enumerate(order):
        if pvals[i] <= alpha / (len(pvals) - rank):
            ok[i] = True
        else:
            break
    return ok


@functools.lru_cache(maxsize=None)
def session_minutes(day: str) -> tuple[int, int]:
    """T-4121: (open, close) minutes of the day of ``day``'s regular stock session from the session owner
    (shared.session, CM_NONCAS continuous window of the date's era: 09:15-15:30 in every era so far), never a copied
    clock time; the frozen choices of the pre-registration stay as they were."""
    core = str(Path(__file__).resolve().parents[1] / "core")
    if core not in sys.path:
        sys.path.insert(0, core)
    import shared.session  # noqa: WPS433
    w = shared.session.load().window(date.fromisoformat(day), "CM_NONCAS", any_day=True)
    if w is None:
        raise SystemExit(f"no session schedule era covers {day}")
    return w[0].hour * 60 + w[0].minute, w[1].hour * 60 + w[1].minute


# ---- Study A ---------------------------------------------------------------------------------------------------------
def load_snapshots(path: str) -> dict[str, list[tuple[datetime, float, float]]]:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    rows = con.execute("SELECT captured_at, expiry, spot, pcr FROM chain_snapshots WHERE symbol='NIFTY' "
                       "AND spot IS NOT NULL AND pcr IS NOT NULL ORDER BY captured_at").fetchall()
    con.close()
    by_day: dict[str, dict[datetime, tuple[str, float, float]]] = {}
    for at, expiry, spot, pcr in rows:
        t = datetime.fromisoformat(at)
        day = t.date().isoformat()
        cur = by_day.setdefault(day, {}).get(t)
        if cur is None or expiry < cur[0]:  # nearest expiry wins
            by_day[day][t] = (expiry, float(spot), float(pcr))
    return {d: [(t, v[1], v[2]) for t, v in sorted(m.items())] for d, m in by_day.items()}


def a_samples(series, horizon: int):
    """(pcr, signed-free move in points) every 5th minute from 15 minutes after the open (09:30) with a full same-day
    forward window."""
    idx = {t: (s, p) for t, s, p in series}
    out = []
    for t, spot, pcr in series:
        if t.minute % 5 or t.hour * 60 + t.minute < session_minutes(t.date().isoformat())[0] + 15:
            continue
        end = idx.get(t + timedelta(minutes=horizon))
        if end is None:
            continue
        out.append((t, pcr, end[0] - spot))
    return out


def block_boot_hit(correct: np.ndarray, block: int, n_boot: int, rng) -> float:
    """One-sided p for hit rate > 0.5, moving-block bootstrap, centred on 0.5 (null)."""
    n = len(correct)
    if n < 2:
        return 1.0
    obs = correct.mean()
    centred = correct - obs + 0.5
    nb = max(1, math.ceil(n / block))
    starts = rng.integers(0, max(1, n - block + 1), size=(n_boot, nb))
    means = np.empty(n_boot)
    for k in range(n_boot):
        means[k] = np.concatenate([centred[s:s + block] for s in starts[k]])[:n].mean()
    return float((np.sum(means >= obs) + 1) / (n_boot + 1))


def study_a(path: str) -> dict:
    data = load_snapshots(path)
    days = sorted(data)
    out: dict = {"days": days, "sessions": len(days)}
    if len(days) < 2:
        out["error"] = "fewer than two sessions"
        return out
    dev_day, hold_days = days[0], days[1:]
    rng = np.random.default_rng(SEED)
    res = {"dev_day": dev_day, "holdout_days": hold_days, "horizons": {}}
    for h in A_HORIZONS:
        dev = a_samples(data[dev_day], h)
        hold = [s for d in hold_days for s in a_samples(data[d], h)]
        entry = {"n_dev_samples": len(dev), "n_hold_samples": len(hold),
                 "independent_windows_holdout": int(sum(len(a_samples(data[d], h)) for d in hold_days) * 5 // h)}
        for side, grid, cur in (("bull", A_BULL_GRID, A_CURRENT[0]), ("bear", A_BEAR_GRID, A_CURRENT[1])):
            def decisive(sample, thr):
                if side == "bull":
                    return [(p, m) for _, p, m in sample if p > thr and m != 0]
                return [(p, m) for _, p, m in sample if p < thr and m != 0]
            def hit(sel):
                return np.array([1.0 if (m > 0) == (side == "bull") else 0.0 for _, m in sel])
            dev_rows = []
            for thr in grid:
                sel = decisive(dev, thr)
                dev_rows.append({"threshold": thr, "n": len(sel), "hit": float(hit(sel).mean()) if sel else None})
            eligible = [r for r in dev_rows if r["n"] >= A_MIN_DECISIVE_DEV]
            pick = max(eligible, key=lambda r: r["hit"]) if eligible else None
            tests = {}
            for label, thr in (("current", cur), ("pick", pick["threshold"] if pick else None)):
                if thr is None:
                    continue
                sel = decisive(hold, thr)
                c = hit(sel)
                tests[label] = {"threshold": thr, "n": len(sel), "hit": float(c.mean()) if len(c) else None,
                                "mean_move_points_in_predicted_direction": float(np.mean([(m if side == "bull" else -m) for _, m in sel])) if sel else None,
                                "p_one_sided": block_boot_hit(c, A_BLOCK, 4000, rng) if len(c) else 1.0}
            entry[side] = {"dev_grid": dev_rows, "dev_pick": pick, "holdout": tests}
        res["horizons"][str(h)] = entry
    ps = []
    keys = []
    for h in A_HORIZONS:
        for side in ("bull", "bear"):
            keys.append((h, side))
            ps.append(res["horizons"][str(h)][side]["holdout"]["current"]["p_one_sided"])
    for (h, side), ok, p in zip(keys, holm(ps), ps):
        res["horizons"][str(h)][side]["holdout"]["current"]["holm_pass"] = ok
    windows = min(res["horizons"][str(h)]["independent_windows_holdout"] for h in A_HORIZONS)
    res["minimum_evidence"] = {"holdout_sessions": len(hold_days), "required_sessions": A_MIN_HOLDOUT_SESSIONS,
                               "required_windows": A_MIN_INDEPENDENT_WINDOWS,
                               "met": len(hold_days) >= A_MIN_HOLDOUT_SESSIONS and windows >= A_MIN_INDEPENDENT_WINDOWS}
    out.update(res)
    return out


# ---- Study B ---------------------------------------------------------------------------------------------------------
def load_bars(folder: str):
    days: dict[str, list[tuple[float, float, float, float]]] = {}
    for f in sorted(Path(folder).glob("*.json.gz")):
        if not f.name[:4].isdigit():
            continue
        for row in json.load(gzip.open(f))["candles"]:
            t = datetime.strptime(row[0], "%Y-%m-%dT%H:%M:%S%z")
            days.setdefault(t.date().isoformat(), []).append((t.hour * 60 + t.minute, float(row[2]), float(row[3]), float(row[4])))
    return days


def proxy_series(days: dict) -> dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """Per day: close, ATR14 (Wilder, continuous across days), side (+1 CALLS, -1 PUTS, 0 NONE) from tanh((c-EMA21)/ATR)."""
    ema, atr, prev_close = None, None, None
    trs: list[float] = []
    out = {}
    a_e = 2 / (21 + 1)
    for d in sorted(days):
        opened, closed = session_minutes(d)
        bars = [b for b in days[d] if opened <= b[0] <= closed - 5]   # the 5m bars from the open to the last one
        if len(bars) < 70:
            continue
        closes, atrs, sides = [], [], []
        for _, hi, lo, cl in bars:
            tr = hi - lo if prev_close is None else max(hi - lo, abs(hi - prev_close), abs(lo - prev_close))
            if atr is None:
                trs.append(tr)
                if len(trs) == 14:
                    atr = sum(trs) / 14
            else:
                atr = (atr * 13 + tr) / 14
            ema = cl if ema is None else ema + a_e * (cl - ema)
            prev_close = cl
            if atr is None or atr <= 0:
                closes.append(cl); atrs.append(float("nan")); sides.append(0)
                continue
            strength = math.tanh((cl - ema) / atr)
            closes.append(cl); atrs.append(atr)
            sides.append(1 if strength > STRENGTH_VOTE else -1 if strength < -STRENGTH_VOTE else 0)
        out[d] = (np.array(closes), np.array(atrs), np.array(sides))
    return out


def run_bias(closes, atrs, sides, confirm: int, band: float):
    """Incremental twin of ideas.desk_watch.stable_bias for an all-integrity-PASS day. Returns shown side per bar."""
    side, anchor, since = 0, None, False
    run_side, run = None, 0
    shown = np.zeros(len(closes), dtype=np.int8)
    changes = 0
    for i in range(len(closes)):
        c, a, rs = closes[i], atrs[i], int(sides[i])
        if not since:
            since, anchor = True, c
        if rs == side:
            run_side, run = None, 0
        else:
            run = run + 1 if rs == run_side else 1
            run_side = rs
            if rs == 0:
                band_ok = True
            elif math.isnan(a):
                band_ok = False
            else:
                band_ok = (c - anchor) * rs >= band * a
            if run >= confirm and band_ok:
                side, anchor, run_side, run = rs, c, None, 0
                changes += 1
        shown[i] = side
    return shown, changes


def equivalence_check(series: dict, n_days: int = 6) -> int:
    """Compare run_bias with the production stable_bias on real days; returns the number of bars compared."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
    from ideas.desk_watch import Reading, stable_bias, CALLS, PUTS, NONE  # noqa: WPS433
    names = {1: CALLS, -1: PUTS, 0: NONE}
    compared = 0
    for d in sorted(series)[-n_days:]:
        closes, atrs, sides = series[d]
        opened = session_minutes(d)[0]
        base = datetime.fromisoformat(f"{d}T{opened // 60:02d}:{opened % 60:02d}:00+05:30")
        reads = [Reading(at=base + timedelta(minutes=5 * (i + 1)), side=names[int(sides[i])], close=float(closes[i]),
                         atr=None if math.isnan(atrs[i]) else float(atrs[i]), ok=True, as_of=base + timedelta(minutes=5 * (i + 1)))
                 for i in range(len(closes))]
        for confirm, band in ((3, 1.0), (2, 0.5), (4, 0.0)):
            shown, _ = run_bias(closes, atrs, sides, confirm, band)
            for k in range(0, len(reads), 3):
                prod = stable_bias(reads[:k + 1], confirm, band)["side"]
                assert names[int(shown[k])] == prod, (d, confirm, band, k, names[int(shown[k])], prod)
                compared += 1
    return compared


def cell_stats(series: dict, dates: list[str], confirm: int, band: float):
    """Per session arrays: signed-move sums and counts for 30/60 minutes, bars with a side, bars, changes."""
    n = len(dates)
    s = {h: np.zeros(n) for h in B_HORIZONS}
    c = {h: np.zeros(n) for h in B_HORIZONS}
    side_bars, bars, chg = np.zeros(n), np.zeros(n), np.zeros(n)
    for j, d in enumerate(dates):
        closes, atrs, sides = series[d]
        shown, changes = run_bias(closes, atrs, sides, confirm, band)
        bars[j], chg[j], side_bars[j] = len(closes), changes, np.count_nonzero(shown)
        for h in B_HORIZONS:
            if len(closes) <= h:
                continue
            fwd = (closes[h:] / closes[:-h] - 1) * 1e4
            sg = shown[:-h]
            s[h][j] = float(np.sum(sg * fwd))
            c[h][j] = float(np.count_nonzero(sg))
    return {"sum": s, "cnt": c, "side_bars": side_bars, "bars": bars, "changes": chg}


def ratio_boot(sum_a, cnt_a, sum_b=None, cnt_b=None, n_boot=B_BOOT, seed=SEED):
    """Session-block bootstrap of mean = sum/count (or of the paired difference a - b). Returns (estimate, lo, hi, p_one_sided_gt0)."""
    rng = np.random.default_rng(seed)
    n = len(sum_a)
    est = sum_a.sum() / max(cnt_a.sum(), 1)
    if sum_b is not None:
        est -= sum_b.sum() / max(cnt_b.sum(), 1)
    idx = rng.integers(0, n, size=(n_boot, n))
    ma = sum_a[idx].sum(1) / np.maximum(cnt_a[idx].sum(1), 1)
    if sum_b is not None:
        ma = ma - sum_b[idx].sum(1) / np.maximum(cnt_b[idx].sum(1), 1)
    lo, hi = np.percentile(ma, [2.5, 97.5])
    # one-sided p for "mean > 0": share of bootstrap means at or below 0
    p = float((np.sum(ma <= 0) + 1) / (n_boot + 1))
    return float(est), float(lo), float(hi), p


def study_b(folder: str) -> dict:
    days = load_bars(folder)
    series = proxy_series(days)
    dates = sorted(series)
    dev = [d for d in dates if d <= B_DEV_END]
    hold = [d for d in dates if d > B_EMBARGO_END]
    out = {"sessions_total": len(dates), "dev_sessions": len(dev), "holdout_sessions": len(hold),
           "embargo_sessions": len(dates) - len(dev) - len(hold), "first": dates[0], "last": dates[-1]}
    out["equivalence_bars_compared"] = equivalence_check(series)
    grid = {}
    for cf in B_CONFIRM_GRID:
        for bd in B_BAND_GRID:
            st = cell_stats(series, dev, cf, bd)
            share = float(st["side_bars"].sum() / st["bars"].sum())
            m60 = float(st["sum"][12].sum() / max(st["cnt"][12].sum(), 1))
            m30 = float(st["sum"][6].sum() / max(st["cnt"][6].sum(), 1))
            grid[(cf, bd)] = {"confirm": cf, "band": bd, "side_share": share, "mean_bp_60": m60, "mean_bp_30": m30,
                              "flips_per_session": float(st["changes"].mean())}
    out["dev_grid"] = list(grid.values())
    eligible = [v for v in grid.values() if v["side_share"] >= B_MIN_SIDE_SHARE]
    pick = max(eligible, key=lambda v: v["mean_bp_60"])
    out["dev_pick"] = pick
    pk, cu = (pick["confirm"], pick["band"]), B_CURRENT
    hs = {"pick": cell_stats(series, hold, *pk), "current": cell_stats(series, hold, *cu)}
    # session-level baseline: unconditional mean 60-minute move (market drift) for context
    drift = []
    for d in hold:
        cl = series[d][0]
        if len(cl) > 12:
            drift.extend(((cl[12:] / cl[:-12] - 1) * 1e4).tolist())
    out["holdout_unconditional_mean_bp_60"] = float(np.mean(drift))
    tests, ps = [], []
    for name in ("pick", "current"):
        for h in B_HORIZONS:
            est, lo, hi, p = ratio_boot(hs[name]["sum"][h], hs[name]["cnt"][h])
            tests.append({"cell": name, "horizon_min": h * 5, "mean_signed_bp": est, "ci95": [lo, hi], "p_one_sided": p})
            ps.append(p)
    for t, ok in zip(tests, holm(ps)):
        t["holm_pass"] = ok
    out["holdout_tests"] = tests
    out["holdout_flips_per_session"] = {k: float(v["changes"].mean()) for k, v in hs.items()}
    out["holdout_side_share"] = {k: float(v["side_bars"].sum() / v["bars"].sum()) for k, v in hs.items()}
    pe = {}
    for h in B_HORIZONS:
        pe[str(h * 5)] = ratio_boot(hs["pick"]["sum"][h], hs["pick"]["cnt"][h], hs["current"]["sum"][h], hs["current"]["cnt"][h])
    out["paired_pick_minus_current"] = {k: {"est": v[0], "ci95": [v[1], v[2]], "p_one_sided": v[3]} for k, v in pe.items()}
    # every cell on the holdout, descriptive only (not used for any decision)
    cells = []
    for cf in B_CONFIRM_GRID:
        for bd in B_BAND_GRID:
            st = cell_stats(series, hold, cf, bd)
            cells.append({"confirm": cf, "band": bd, "mean_bp_60": float(st["sum"][12].sum() / max(st["cnt"][12].sum(), 1)),
                          "flips_per_session": float(st["changes"].mean()), "side_share": float(st["side_bars"].sum() / st["bars"].sum())})
    out["holdout_all_cells_descriptive"] = cells
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshots", required=True)
    ap.add_argument("--bars", required=True)
    ap.add_argument("--json")
    ap.add_argument("--only", choices=("a", "b"))
    args = ap.parse_args()
    result = {}
    if args.only in (None, "a"):
        result["study_a_pcr"] = study_a(args.snapshots)
    if args.only in (None, "b"):
        result["study_b_bias"] = study_b(args.bars)
    text = json.dumps(result, indent=1, default=str)
    print(text)
    if args.json:
        Path(args.json).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
