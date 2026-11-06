"""T-1023 step 2: pre-registered calibration fits of UNCALIBRATED market thresholds (RESEARCH, 6 Nov 2026).

1. ``rules.costs_slippage`` ``fallback_pct_of_premium_per_side`` (0.5): the half-spread % per side of recorded index
   option chain quotes, by class (index ATM / OTM / near expiry); stock option quotes are not recorded (data gap).
2. ``VOLUME_PACE_EXPONENT_DEFAULT`` (0.7, = ideas.yaml ``equity.volume_pace_exponent``): the exponent b of the
   intraday cumulative-volume share (elapsed / session) ** b of ``ideas.ideas.equity.expected_volume_share``, on the
   cached 5-minute stock bars (index bars carry no volume: data gap), pooled and by liquidity third.

The method is fixed in ``core/backtest/studies/t1023_calibration_fits_preregistration.json`` (committed first): the
validation.yaml split (``backtest.splits.embargoed_split``), grids, losses, a session bootstrap of the fitted value,
the holdout read once (``backtest.core.holdout_once``) with a paired session-bootstrap test and Holm across all fits.
It also re-costs the backtest's option trades with each scenario slippage (effect only).

Fits #3-#5 (second pre-registration ``t1023_calibration_fits_2_preregistration.json``, ``--fits liquidity_chase_age``):
3. ``rules.strike_liquidity`` cuts (spread %, OI lots, premium ticks) against the fill 5 minutes later on the recorded
   option quote tape; 4. ``rules.max_premium_chase_pct`` and 5. ``alerts.max_entry_age`` on the recorded option ideas
   priced at the tape ask of their alert time, after costs (``option_charges``).

T-3014 (``t3014_stock_option_slippage_preregistration.json``, ``--fits stock_slippage``): the stock option half-spread
per side on the same tape, on the first 40 sessions, against 0.5 (live planning) and 0.9 (backtest, paper).

Read-only inputs (a nightly volume copy); writes only ``--out``. No Kite call, no setting, registry or config change.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import sys
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np

CORE = Path(__file__).resolve().parents[2]
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))

from backtest.tools.kite_archive import _ro   # noqa: E402  the one read-only SQLite opener of the backtest tools

PREREG = CORE / "backtest" / "studies" / "t1023_calibration_fits_preregistration.json"
SLIP_GRID = np.round(np.arange(1, 61) * 0.05, 2)            # 0.05 .. 3.00 % per side
VOL_GRID = np.round(np.arange(30, 121) * 0.01, 2)            # 0.30 .. 1.20
SLIP_CURRENT, VOL_CURRENT = 0.5, 0.7
BACKTEST_SLIP_PCT = 0.9      # what the trades were charged (paper_costs/2 via option_charges.backtest_costs)
BOOT, SEED, ALPHA = 2000, 1023, 0.05
SNAP_AFTER_OPEN_MIN, SNAP_BEFORE_CLOSE_MIN = 5, 30           # pre-registered quote minutes: 09:20-15:10 in the 2026 FO era
MIN_MID = 1.0
ATM_BAND, OTM_MAX, NEAR_EXPIRY_DAYS = 0.015, 0.05, 2
SLIP_CLASSES = ("SLIP_INDEX_ATM", "SLIP_INDEX_OTM", "SLIP_INDEX_NEAR_EXPIRY")
VOL_CLASSES = ("VOL_STOCK_ALL", "VOL_STOCK_LIQ1", "VOL_STOCK_LIQ2", "VOL_STOCK_LIQ3")
BAR_MINUTES = 5


# ---------------------------------------------------------------- slippage: one quote

def half_spread_pct(bid, ask) -> float | None:
    """Half the quoted spread as % of mid (the fallback's unit), None for an unusable quote."""
    if bid is None or ask is None or not (bid > 0 and ask > bid):
        return None
    mid = (bid + ask) / 2.0
    if mid < MIN_MID:
        return None
    return (ask - bid) / 2.0 / mid * 100.0


def moneyness(side: str, strike: float, spot: float) -> float | None:
    """ln(K/S) for a call, ln(S/K) for a put: out of the money > 0."""
    if not (strike and spot and strike > 0 and spot > 0):
        return None
    m = math.log(strike / spot)
    return m if side == "CE" else -m


def slip_class(m: float | None, dte: int) -> str | None:
    if m is None or dte < 0:
        return None
    if dte <= NEAR_EXPIRY_DAYS:
        return "SLIP_INDEX_NEAR_EXPIRY" if m <= OTM_MAX and m >= -ATM_BAND else None
    if abs(m) <= ATM_BAND:
        return "SLIP_INDEX_ATM"
    if ATM_BAND < m <= OTM_MAX:
        return "SLIP_INDEX_OTM"
    return None


def abs_loss_row(values, grid=SLIP_GRID) -> np.ndarray:
    """Sum over quotes of |h - f| for every grid value f (one session's row of the loss table)."""
    v = np.asarray(values, dtype=float)
    if v.size == 0:
        return np.zeros(len(grid))
    return np.abs(v[:, None] - grid[None, :]).sum(axis=0)


# ---------------------------------------------------------------- volume: one stock-session

def volume_session_stats(volumes, session_minutes: int, bar_minutes: int = BAR_MINUTES):
    """(Sxx, Sxy, Syy, n) of the log-log fit ln s_k = b ln(k * bar / session) for k = 1 .. N-1, or None when the
    session is not complete (bar count != session / bar) or has no volume."""
    v = np.asarray(volumes, dtype=float)
    n_bars = session_minutes // bar_minutes
    if session_minutes % bar_minutes or len(v) != n_bars or n_bars < 2:
        return None
    total = v.sum()
    if not total > 0:
        return None
    share = np.cumsum(v)[:-1] / total
    k = np.arange(1, n_bars)
    keep = share > 0
    if not keep.any():
        return None
    x = np.log(k[keep] * bar_minutes / session_minutes)
    y = np.log(share[keep])
    return float((x * x).sum()), float((x * y).sum()), float((y * y).sum()), int(keep.sum())


def sq_loss_row(stats, grid=VOL_GRID) -> np.ndarray:
    sxx, sxy, syy, _n = stats
    return syy - 2.0 * grid * sxy + grid * grid * sxx


# ---------------------------------------------------------------- fit, interval, holdout, Holm

def fit_index(table: np.ndarray, counts: np.ndarray) -> int:
    """Grid index of the lowest pooled loss sum(table) / sum(counts)."""
    return int(np.argmin(table.sum(axis=0) / max(counts.sum(), 1)))


def bootstrap_interval(table: np.ndarray, counts: np.ndarray, grid, rng, draws: int = BOOT):
    """95 % session-bootstrap interval of the fitted grid value (sessions resampled with replacement)."""
    s = table.shape[0]
    w = rng.multinomial(s, np.full(s, 1.0 / s), size=draws).astype(float)
    pooled = (w @ table) / np.maximum(w @ counts, 1.0)[:, None]
    picks = grid[np.argmin(pooled, axis=1)]
    return float(np.percentile(picks, 2.5)), float(np.percentile(picks, 97.5))


def holdout_test(table: np.ndarray, counts: np.ndarray, i_fit: int, i_cur: int, rng, draws: int = BOOT) -> dict:
    """Holdout error of the fitted vs the current value and the one-sided paired session-bootstrap p of 'fit not better'."""
    n = max(counts.sum(), 1)
    err_fit, err_cur = table[:, i_fit].sum() / n, table[:, i_cur].sum() / n
    d = table[:, i_fit] - table[:, i_cur]
    s = table.shape[0]
    w = rng.multinomial(s, np.full(s, 1.0 / s), size=draws).astype(float)
    mean_d = (w @ d) / np.maximum(w @ counts, 1.0)
    p = (1 + int((mean_d >= 0).sum())) / (draws + 1)
    if i_fit == i_cur:
        p = 1.0
    return {"error_fit": float(err_fit), "error_current": float(err_cur), "p_one_sided": float(p)}


def holm(pvalues: dict, alpha: float = ALPHA) -> dict:
    """Holm step-down: {name: (adjusted p, rejected)}."""
    order = sorted(pvalues, key=lambda k: pvalues[k])
    m, out, running, stop = len(order), {}, 0.0, False
    for i, name in enumerate(order):
        adj = min(1.0, (m - i) * pvalues[name])
        running = max(running, adj)
        rejected = (not stop) and pvalues[name] <= alpha / (m - i)
        if not rejected:
            stop = True
        out[name] = (running, rejected)
    return out


def decide(err_fit: float, err_cur: float, interval, current: float, holm_rejected: bool) -> str:
    lo, hi = interval
    if err_fit < err_cur and not (lo <= current <= hi) and holm_rejected:
        return "RECOMMENDED"
    return "KEEP_CURRENT"


# ---------------------------------------------------------------- re-cost

def tick_for(row: dict) -> float:
    sym = str(row.get("symbol") or "")
    if sym.startswith(("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX")):
        return 0.05
    return 0.05 if float(row.get("strike") or 0) >= 250 else 0.01


def recost_net(row: dict, pct: float, base_pct: float = BACKTEST_SLIP_PCT) -> float | None:
    """The trade's net with the slippage rescaled from ``base_pct`` to ``pct`` % per side (never below one tick per
    side); None when the row has no slippage / net."""
    slip, net, qty = row.get("slippage_rupees"), row.get("net_rupees"), row.get("quantity")
    if slip is None or net is None or not qty:
        return None
    floor = 2 * tick_for(row) * float(qty)
    new = max(float(slip) * pct / base_pct, floor)
    return float(net) + float(slip) - new


def is_index(symbol: str) -> bool:
    return str(symbol).startswith(("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX"))


# ---------------------------------------------------------------- loaders

def split_sessions(sessions: list[str]) -> dict:
    from backtest.splits import embargoed_split
    return embargoed_split(sorted(sessions))


def quote_sessions(db: Path) -> list[str]:
    with _ro(db) as conn:
        rows = conn.execute("select distinct substr(captured_at, 1, 10) from chain_snapshots where source = 'KITE_LIVE'")
        return sorted(r[0] for r in rows)


def quote_window(day: date) -> tuple[time, time]:
    """The quote minutes of a session from the one session owner (shared.session FO): open + 5 min to close - 30 min
    (09:20-15:10 IST on every recorded chain session, 15 Oct - 5 Nov 2026)."""
    import shared.session
    sched = shared.session.load()
    start = datetime.combine(day, sched.open_time(day, "FO", any_day=True)) + timedelta(minutes=SNAP_AFTER_OPEN_MIN)
    return start.time(), sched.minutes_before_close(day, "FO", SNAP_BEFORE_CLOSE_MIN, any_day=True)


def quote_tables(db: Path, sessions: list[str]) -> dict:
    """{class: {"table": S x G, "counts": S, "sum_h": S, "values": [...]}} for the given sessions only."""
    out = {c: {"table": [], "counts": [], "sum_h": [], "values": []} for c in SLIP_CLASSES}
    with _ro(db) as conn:
        for day in sessions:
            q = ("select s.captured_at, s.expiry, s.spot, r.strike, r.side, r.bid, r.ask from chain_snapshots s "
                 "join chain_rows r on r.snapshot_id = s.id where s.source = 'KITE_LIVE' and s.captured_at >= ? "
                 "and s.captured_at < ?")
            nxt = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
            per = defaultdict(list)
            d0 = date.fromisoformat(day)
            snap_from, snap_to = quote_window(d0)
            for captured, expiry, spot, strike, side, bid, ask in conn.execute(q, (day, nxt)):
                ts = datetime.fromisoformat(captured)
                if ts.minute % 5 or not (snap_from <= ts.time().replace(second=0) <= snap_to):
                    continue
                h = half_spread_pct(bid, ask)
                if h is None:
                    continue
                cls = slip_class(moneyness(side, strike, spot), (date.fromisoformat(expiry[:10]) - d0).days)
                if cls:
                    per[cls].append(h)
            for c in SLIP_CLASSES:
                vals = per.get(c, [])
                out[c]["table"].append(abs_loss_row(vals))
                out[c]["counts"].append(len(vals))
                out[c]["sum_h"].append(float(np.sum(vals)) if vals else 0.0)
                out[c]["values"].extend(vals)
    for c in SLIP_CLASSES:
        out[c]["table"] = np.array(out[c]["table"]).reshape(len(sessions), len(SLIP_GRID))
        out[c]["counts"] = np.array(out[c]["counts"], dtype=float)
    return out


def volume_stats(cache: Path, log=print) -> dict:
    """One pass over the 5-minute cache: {symbol: {date_iso: (stats, turnover)}} plus skip counts."""
    import shared.session
    sched = shared.session.load()
    minutes_cache: dict = {}

    def window(d: date):
        if d not in minutes_cache:
            mins = sched.session_minutes(d, "CM_CAS", any_day=True)
            start = sched.open_time(d, "CM_CAS", any_day=True)
            minutes_cache[d] = (mins, start)
        return minutes_cache[d]

    per_symbol, skipped, index_bars, index_volume = {}, defaultdict(int), 0, 0.0
    folders = sorted(p for p in cache.iterdir() if p.is_dir())
    for i, folder in enumerate(folders):
        index = folder.name.startswith("NIFTY")
        days = defaultdict(list)
        for f in sorted(folder.glob("*.json.gz")):
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                for c in json.load(fh).get("candles") or []:
                    days[c[0][:10]].append(c)
        if index:
            for rows in days.values():
                index_bars += len(rows)
                index_volume += sum(float(r[5] or 0) for r in rows)
            continue
        out = {}
        for day, rows in days.items():
            d = date.fromisoformat(day)
            mins, start = window(d)
            if not mins or start is None:
                skipped["no schedule era"] += 1
                continue
            t0 = datetime.combine(d, start)
            a, b = t0.strftime("%H:%M"), (t0 + timedelta(minutes=mins)).strftime("%H:%M")
            inside = sorted((r for r in rows if a <= r[0][11:16] < b), key=lambda r: r[0])
            st = volume_session_stats([float(r[5] or 0) for r in inside], mins)
            if st is None:
                skipped["incomplete or zero-volume stock-session"] += 1
                continue
            out[day] = (st, float(sum(float(r[5] or 0) * float(r[4]) for r in inside)))
        per_symbol[folder.name] = out
        if (i + 1) % 100 == 0:
            log(f"  volume: {i + 1}/{len(folders)} folders")
    return {"per_symbol": per_symbol, "skipped": dict(skipped), "index_bars": index_bars, "index_volume": index_volume}


def liquidity_classes(per_symbol: dict, dev: set) -> dict:
    med = {s: float(np.median([t for d, (_st, t) in days.items() if d in dev]))
           for s, days in per_symbol.items() if any(d in dev for d in days)}
    ranked = sorted(med, key=lambda s: med[s])
    n = len(ranked)
    return {s: f"VOL_STOCK_LIQ{1 + min(2, (3 * i) // max(n, 1))}" for i, s in enumerate(ranked)}


def volume_tables(per_symbol: dict, classes: dict, sessions: list[str]) -> dict:
    idx = {d: i for i, d in enumerate(sessions)}
    acc = {c: np.zeros((len(sessions), 4)) for c in VOL_CLASSES}
    for sym, days in per_symbol.items():
        cls = classes.get(sym)
        for d, (st, _t) in days.items():
            if d not in idx:
                continue
            for c in ("VOL_STOCK_ALL", cls):
                if c:
                    acc[c][idx[d]] += st
    out = {}
    for c, a in acc.items():
        table = np.stack([sq_loss_row(row) for row in a]) if len(a) else np.zeros((0, len(VOL_GRID)))
        out[c] = {"table": table, "counts": a[:, 3].copy()}
    return out


# ---------------------------------------------------------------- run

def fit_block(name: str, tab: dict, grid, current: float, rng) -> dict:
    counts = tab["counts"]
    if counts.sum() == 0:
        return {"fit": name, "status": "NOT_FITTED", "reason": "no development observations"}
    i = fit_index(tab["table"], counts)
    lo, hi = bootstrap_interval(tab["table"], counts, grid, rng)
    n = counts.sum()
    i_cur = int(np.argmin(np.abs(grid - current)))
    res = {"fit": name, "current": current, "fitted": float(grid[i]), "interval95": [lo, hi],
           "dev_error_fit": float(tab["table"][:, i].sum() / n), "dev_error_current": float(tab["table"][:, i_cur].sum() / n),
           "dev_observations": int(n), "dev_sessions_with_data": int((counts > 0).sum())}
    if "values" in tab and tab["values"]:
        v = np.asarray(tab["values"])
        res.update({"dev_median": float(np.median(v)), "dev_mean": float(v.mean()),
                    "dev_p10": float(np.percentile(v, 10)), "dev_p90": float(np.percentile(v, 90))})
    return res


def recost_summary(trades: Path, scenarios: dict) -> dict:
    sums = defaultdict(lambda: defaultdict(float))
    counts = defaultdict(int)
    skipped = 0
    with trades.open(encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            if r.get("layer") not in ("REAL_OPTION", "MODELLED"):
                continue
            keys = [f"{r['layer']}|ALL", f"{r['layer']}|{r.get('family')}",
                    f"{r['layer']}|{r.get('family')}|{'INDEX' if is_index(r.get('symbol')) else 'STOCK'}"]
            base = r.get("net_rupees")
            vals = {name: recost_net(r, pct) for name, pct in scenarios.items()}
            if base is None or any(v is None for v in vals.values()):
                skipped += 1
                continue
            for k in keys:
                counts[k] += 1
                sums[k]["charged_0.9"] += float(base)
                for name, v in vals.items():
                    sums[k][name] += v
    return {"rows": {k: {"n": counts[k], **{n: round(v) for n, v in sums[k].items()}} for k in sorted(sums)},
            "skipped": skipped}


def run(data_root: Path, quotes_db: Path, out: Path, prereg: Path = PREREG, holdout: bool = True,
        log=print) -> dict:
    from backtest.core import holdout_once
    out.mkdir(parents=True, exist_ok=True)
    db = quotes_db   # the recorded index option chain store (a read-only copy), given by path
    cache = data_root / "replay-data" / "data" / "backtest" / "5minute"
    trades = data_root / "replay-data" / "data" / "backtest" / "trades.jsonl"
    report = {"prereg": str(prereg.name), "prereg_digest": holdout_once.digest(prereg), "label": "RESEARCH",
              "fits": {}, "data_gaps": []}
    rng = np.random.default_rng(SEED)

    # slippage: development sessions only
    q_split = split_sessions(quote_sessions(db))
    report["slippage_split"] = {k: q_split[k] for k in ("development", "embargo", "holdout")}
    log(f"slippage: dev {len(q_split['development'])} sessions, holdout {len(q_split['holdout'])}")
    q_dev = quote_tables(db, q_split["development"])
    for c in SLIP_CLASSES:
        report["fits"][c] = fit_block(c, q_dev[c], SLIP_GRID, SLIP_CURRENT, rng)
    # T-2999: stock option bid/ask IS recorded, on the quote tape of live_sessions (TAPE_FILES, measured 3-5 Nov: 147-183
    # thousand two-sided stock option quotes a day, 471-556 contracts, 156-185 underlyings, 93-121 MB). This fit reads
    # only the chain store, so the class is its gap, not the data's; the fit on the tape is T-3014.
    report["data_gaps"].append("stock option quotes are on the quote tape, not in the chain store this fit reads; "
                               "the stock-option fallback is not fitted here")

    # volume: one pass, holdout statistics kept apart until the development fit is frozen
    log("volume: reading the 5-minute cache")
    vs = volume_stats(cache, log=log)
    report["volume_skipped"] = vs["skipped"]
    if vs["index_volume"] == 0:
        report["data_gaps"].append(f"index 5-minute bars: volume 0 on all {vs['index_bars']:,} bars; the index class "
                                   "is not fitted")
    v_sessions = sorted({d for days in vs["per_symbol"].values() for d in days})
    v_split = split_sessions(v_sessions)
    report["volume_split"] = {"development": [v_split["development"][0], v_split["development"][-1],
                                              len(v_split["development"])],
                              "embargo": v_split["embargo"],
                              "holdout": [v_split["holdout"][0], v_split["holdout"][-1], len(v_split["holdout"])]}
    classes = liquidity_classes(vs["per_symbol"], set(v_split["development"]))
    report["volume_class_sizes"] = {c: sum(1 for v in classes.values() if v == c) for c in VOL_CLASSES[1:]}
    v_dev = volume_tables(vs["per_symbol"], classes, v_split["development"])
    for c in VOL_CLASSES:
        report["fits"][c] = fit_block(c, v_dev[c], VOL_GRID, VOL_CURRENT, rng)
    (out / "development.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    log("development fits frozen and written")

    if holdout:
        marker = holdout_once.marker(prereg, out)
        if marker.exists():
            raise SystemExit(f"holdout already spent for {prereg.name} ({marker.key}); refused")
        q_hold = quote_tables(db, q_split["holdout"])
        v_hold = volume_tables(vs["per_symbol"], classes, v_split["holdout"])
        tests = {}
        for c in SLIP_CLASSES + VOL_CLASSES:
            f = report["fits"][c]
            if f.get("status") == "NOT_FITTED":
                continue
            grid, tab = (SLIP_GRID, q_hold[c]) if c in SLIP_CLASSES else (VOL_GRID, v_hold[c])
            if tab["counts"].sum() == 0:
                f["holdout"] = {"status": "NO_HOLDOUT_DATA"}
                continue
            i_fit = int(np.argmin(np.abs(grid - f["fitted"])))
            i_cur = int(np.argmin(np.abs(grid - f["current"])))
            f["holdout"] = holdout_test(tab["table"], tab["counts"], i_fit, i_cur, rng)
            f["holdout"]["observations"] = int(tab["counts"].sum())
            if c in SLIP_CLASSES and q_hold[c]["values"]:
                f["holdout"]["median"] = float(np.median(q_hold[c]["values"]))
                f["holdout"]["mean"] = float(np.mean(q_hold[c]["values"]))
            tests[c] = f["holdout"]["p_one_sided"]
        adj = holm(tests)
        for c, (p_adj, rej) in adj.items():
            f = report["fits"][c]
            f["holdout"]["p_holm"], f["holdout"]["holm_rejected"] = p_adj, rej
            f["decision"] = decide(f["holdout"]["error_fit"], f["holdout"]["error_current"], f["interval95"],
                                   f["current"], rej)
        marker.write_text(json.dumps({"study": "T-1023 step 2 calibration fits", "fits": sorted(tests)}))
        report["holdout_spent"] = marker.key

    scen = {"costs_yaml_0.5": SLIP_CURRENT}
    for c in SLIP_CLASSES:
        if report["fits"][c].get("fitted") is not None:
            scen[f"{c}_{report['fits'][c]['fitted']:g}"] = report["fits"][c]["fitted"]
    report["recost"] = recost_summary(trades, scen)
    (out / "calibration_fits.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


# ================================================================ fits #3-#5 (second pre-registration, 6 Nov 2026)
# #3 rules.strike_liquidity (max_spread_pct / min_oi_lots / min_premium_ticks) on the recorded option quote tape,
# #4 rules.max_premium_chase_pct and #5 alerts.max_entry_age on the recorded option ideas priced at the tape quote of
# their alert time. Same split, bootstrap, holdout_once, holdout test and Holm as fits #1-#2; method fixed in
# core/backtest/studies/t1023_calibration_fits_2_preregistration.json (committed first).

PREREG_2 = CORE / "backtest" / "studies" / "t1023_calibration_fits_2_preregistration.json"
LIQ_SPREAD_GRID = np.round(np.arange(1, 21) * 0.25, 2)                       # 0.25 .. 5.00 % of mid
LIQ_OI_GRID = np.array([0, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000], dtype=float)
LIQ_TICKS_GRID = np.array([0, 10, 25, 50, 100, 200, 500, 1000, 2000], dtype=float)
CHASE_GRID = np.round(np.arange(0, 31) * 0.5, 1)                              # 0.0 .. 15.0 %
AGE_GRID = np.arange(1, 31, dtype=float)                                      # 1 .. 30 minutes
LIQ_CURRENT = {"LIQ_MAX_SPREAD": 1.5, "LIQ_MIN_OI_LOTS": 500.0, "LIQ_MIN_PREMIUM_TICKS": 100.0}
CHASE_CURRENT, AGE_CURRENT = 5.0, 5.0
LIQ_FITS = {"LIQ_MAX_SPREAD": ("spread_pct", LIQ_SPREAD_GRID, "max"),
            "LIQ_MIN_OI_LOTS": ("oi_lots", LIQ_OI_GRID, "min"),
            "LIQ_MIN_PREMIUM_TICKS": ("ticks", LIQ_TICKS_GRID, "min")}
IDEA_FITS = {"CHASE_MAX_PCT": ("chase_pct", CHASE_GRID, CHASE_CURRENT),
             "ENTRY_MAX_AGE_MIN": ("age_min", AGE_GRID, AGE_CURRENT)}
TAPE_SOURCES = ("KITE_LIVE", "KITE_WS_LIVE")
TAPE_FILES = ("option_quotes.ndjson", "desk_quotes.ndjson")
BAD_FILL_FACTOR = 1.5          # the registry fit plan: realised slippage above the cost model by > 50 %
FILL_AFTER_MIN = 5             # the fill 5 minutes after selection
QUOTE_MATCH_S = 60             # rules.approval_quote max_quote_age_seconds
MIN_SESSIONS_FALLBACK = 40     # validation.yaml minimum_sample.sessions (read from the file at run time)


def _num(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def tape_quote(line: str) -> dict | None:
    """One tape record -> {ts, tsym, bid, ask, oi, lot, strike, index}, or None (not a live Kite quote)."""
    try:
        rec = json.loads(line)
    except ValueError:
        return None
    q = rec.get("q") or {}
    if q.get("source") not in TAPE_SOURCES:
        return None
    leg = q.get("leg") or {}
    tsym = q.get("tradingsymbol") or leg.get("tradingsymbol")
    try:
        ts = datetime.fromisoformat(rec["r"]).replace(tzinfo=None)
    except (KeyError, TypeError, ValueError):
        return None
    if not tsym:
        return None
    return {"ts": ts, "tsym": tsym, "bid": _num(leg.get("bidprice")), "ask": _num(leg.get("askPrice")),
            "oi": _num(leg.get("openInterest")), "lot": _num(q.get("lot_size")), "strike": _num(q.get("strike")),
            "index": is_index(tsym), "quoted_at": q.get("timestamp"), "expiry": q.get("expiry")}


def tape_sessions(live_root: Path) -> list[str]:
    return sorted(d.name for d in live_root.iterdir()
                  if d.is_dir() and any((d / f).is_file() for f in TAPE_FILES))


def tape_day(live_root: Path, day: str) -> dict:
    """{tradingsymbol: [quote, ...] sorted by time} of one recorded session."""
    per = defaultdict(list)
    for f in TAPE_FILES:
        path = live_root / day / f
        if not path.is_file():
            continue
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                q = tape_quote(line)
                if q:
                    per[q["tsym"]].append(q)
    for v in per.values():
        v.sort(key=lambda q: q["ts"])
    return per


def _first_in(quotes: list, start: datetime, end: datetime, keys: list | None = None) -> dict | None:
    """The first quote with start <= time < end (``keys``: the quotes' times, precomputed)."""
    import bisect
    keys = keys if keys is not None else [q["ts"] for q in quotes]
    i = bisect.bisect_left(keys, start)
    return quotes[i] if i < len(quotes) and quotes[i]["ts"] < end else None


def nearest_quote(quotes: list, at: datetime, within_s: float = QUOTE_MATCH_S) -> dict | None:
    """The usable quote (bid > 0, ask > bid) nearest to ``at`` within +-``within_s`` seconds."""
    best, gap = None, None
    for q in quotes:
        d = abs((q["ts"] - at).total_seconds())
        if d <= within_s and q["bid"] and q["ask"] and q["bid"] > 0 and q["ask"] > q["bid"] and (gap is None or d < gap):
            best, gap = q, d
    return best


def liquidity_features(q: dict) -> dict | None:
    """Selection-time features of one usable quote (bid > 0, ask > bid, mid >= Rs 1), else None."""
    h = half_spread_pct(q.get("bid"), q.get("ask"))
    if h is None:
        return None
    mid = (q["bid"] + q["ask"]) / 2.0
    tick = 0.05 if q.get("index") else (0.05 if (q.get("strike") or 0) >= 250 else 0.01)
    oi, lot = q.get("oi"), q.get("lot")
    return {"spread_pct": 2.0 * h, "oi_lots": (oi / lot) if (oi is not None and lot) else None,
            "ticks": mid / tick, "index": bool(q.get("index"))}


def bad_fill(q: dict, fallback_pct: float = SLIP_CURRENT, factor: float = BAD_FILL_FACTOR) -> bool:
    """The later fill is BAD: one-sided book, or half-spread % above factor x the cost model's fallback."""
    if not (q.get("bid") and q.get("ask") and q["bid"] > 0 and q["ask"] > q["bid"]):
        return True
    mid = (q["bid"] + q["ask"]) / 2.0
    return (q["ask"] - q["bid"]) / 2.0 / mid * 100.0 > factor * fallback_pct


def liquidity_observations(per: dict, day: date) -> tuple[list, int]:
    """[(features, bad)] of one session at the pre-registered 5-minute minutes, and the count dropped (no later quote)."""
    start, end = quote_window(day)
    minutes, t = [], datetime.combine(day, start)
    while t.time() <= end:
        minutes.append(t)
        t += timedelta(minutes=5)
    obs, dropped = [], 0
    for quotes in per.values():
        keys = [q["ts"] for q in quotes]
        for m in minutes:
            q0 = _first_in(quotes, m, m + timedelta(seconds=60), keys)
            if not q0:
                continue
            f = liquidity_features(q0)
            if f is None:
                continue
            later = m + timedelta(minutes=FILL_AFTER_MIN)
            q1 = _first_in(quotes, later, later + timedelta(seconds=60), keys)
            if q1 is None:
                dropped += 1
                continue
            obs.append((f, bad_fill(q1)))
    return obs, dropped


def cut_loss_row(values, bads, grid, kind: str) -> np.ndarray:
    """Misclassifications of a single-feature cut for every grid value: 'max' predicts good when value <= c, 'min'
    when value >= c (a missing value predicts bad)."""
    v = np.array([np.nan if x is None else x for x in values], dtype=float)
    b = np.asarray(bads, dtype=bool)
    if v.size == 0:
        return np.zeros(len(grid))
    with np.errstate(invalid="ignore"):
        good = (v[:, None] <= grid[None, :]) if kind == "max" else (v[:, None] >= grid[None, :])
    good &= ~np.isnan(v)[:, None]
    return (good & b[:, None]).sum(axis=0) + (~good & ~b[:, None]).sum(axis=0)


def take_loss_row(values, net_r, grid) -> np.ndarray:
    """Minus the summed net R of the ideas a cut takes (value <= c) for every grid value."""
    v, n = np.asarray(values, dtype=float), np.asarray(net_r, dtype=float)
    if v.size == 0:
        return np.zeros(len(grid))
    return -((v[:, None] <= grid[None, :]) * n[:, None]).sum(axis=0)


def idea_net_r(idea: dict, q: dict, costs: dict) -> dict | None:
    """Chase % and the after-cost R of buying the idea at the alert-time ask (pre-registered idea_method), or None."""
    import option_charges
    entry, risk, rr = _num(idea.get("entry_price")), _num(idea.get("risk_points")), _num(idea.get("realised_r"))
    lot = _num(q.get("lot"))
    if not (entry and entry > 0 and risk and risk > 0 and rr is not None and lot and lot > 0):
        return None
    ask = q["ask"]
    exit_price = _num(idea.get("exit_price"))
    if exit_price is None:
        exit_price = entry + rr * risk
    tick = 0.05 if q.get("index") else (0.05 if (q.get("strike") or 0) >= 250 else 0.01)
    slip = option_charges.slippage_per_unit(exit_price, None, costs, tick, idea.get("tradingsymbol") or idea.get("symbol"))
    charges = option_charges.round_trip(ask, exit_price, lot, costs, "NFO")
    if slip is None or charges is None:
        return None
    net = rr - (ask - entry) / risk - (slip + charges / lot) / risk
    return {"chase_pct": (ask - entry) / entry * 100.0, "net_r": net}


def load_option_ideas(db: Path) -> list[dict]:
    q = ("select idea_id, session, family, tradingsymbol, entry_detected_at, entry_latency_s, entry_price, risk_points, "
         "realised_r, exit_price from idea_outcomes where mode = 'LIVE' and tradingsymbol is not null "
         "and realised_r is not null")
    with _ro(db) as conn:
        cols = ["idea_id", "session", "family", "tradingsymbol", "entry_detected_at", "entry_latency_s", "entry_price",
                "risk_points", "realised_r", "exit_price"]
        return [dict(zip(cols, r)) for r in conn.execute(q)]


def _ist_naive(stamp: str) -> datetime | None:
    try:
        t = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return None
    if t.tzinfo is not None:
        import shared.session
        t = t.astimezone(shared.session.IST).replace(tzinfo=None)
    return t


def priced_ideas(ideas: list[dict], tapes: dict, costs: dict) -> tuple[list[dict], dict]:
    """Ideas priced at the alert-time tape quote; and the drop counts."""
    out, drops = [], defaultdict(int)
    for i in ideas:
        per = tapes.get(i["session"])
        if per is None:
            drops["no_tape_session"] += 1
            continue
        at = _ist_naive(i["entry_detected_at"])
        q = nearest_quote(per.get(i["tradingsymbol"], []), at) if at else None
        if q is None:
            drops["no_quote_within_60s"] += 1
            continue
        nr = idea_net_r(i, q, costs)
        if nr is None:
            drops["costs_or_fields_unavailable"] += 1
            continue
        out.append({"session": i["session"], "family": i["family"], "index": q["index"],
                    "age_min": float(i["entry_latency_s"] or 0.0) / 60.0, **nr})
    return out, dict(drops)


def idea_tables(rows: list[dict], sessions: list[str], key: str, grid) -> dict:
    by = defaultdict(list)
    for r in rows:
        by[r["session"]].append(r)
    table = np.array([take_loss_row([r[key] for r in by.get(s, [])], [r["net_r"] for r in by.get(s, [])], grid)
                      for s in sessions]).reshape(len(sessions), len(grid))
    return {"table": table, "counts": np.array([len(by.get(s, [])) for s in sessions], dtype=float)}


def liq_tables(obs_by_day: dict, sessions: list[str], feature: str, grid, kind: str) -> dict:
    rows, counts = [], []
    for s in sessions:
        obs = obs_by_day.get(s, [])
        rows.append(cut_loss_row([f[feature] for f, _b in obs], [b for _f, b in obs], grid, kind))
        counts.append(len(obs))
    return {"table": np.array(rows).reshape(len(sessions), len(grid)), "counts": np.array(counts, dtype=float)}


def bucket_summary(rows: list[dict], key: str, edges) -> list[dict]:
    out = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        sel = [r["net_r"] for r in rows if lo <= r[key] < hi]
        out.append({"bucket": f"{lo:g}..{hi:g}", "n": len(sel),
                    "mean_net_r": round(float(np.mean(sel)), 3) if sel else None,
                    "win_share": round(float(np.mean([x > 0 for x in sel])), 3) if sel else None,
                    "sum_net_r": round(float(np.sum(sel)), 2) if sel else None})
    return out


def liq_bucket_summary(obs: list, feature: str, edges) -> list[dict]:
    out = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        sel = [b for f, b in obs if f[feature] is not None and lo <= f[feature] < hi]
        out.append({"bucket": f"{lo:g}..{hi:g}", "n": len(sel),
                    "bad_share": round(float(np.mean(sel)), 3) if sel else None})
    return out


def min_sessions() -> int:
    from backtest.splits import load_validation
    try:
        return int(load_validation()["minimum_sample"]["sessions"])
    except (KeyError, TypeError, ValueError):
        return MIN_SESSIONS_FALLBACK


def decide_2(n_sessions: int, need: int, err_fit: float, err_cur: float, interval, current: float,
             holm_rejected: bool) -> str:
    if n_sessions < need:
        return "INSUFFICIENT"
    return decide(err_fit, err_cur, interval, current, holm_rejected)


def run_2(data_root: Path, ideas_db: Path, out: Path, prereg: Path = PREREG_2, holdout: bool = True,
          log=print) -> dict:
    """Fits #3-#5 (second pre-registration). ``ideas_db``: a read-only copy of the ideas store, given by path."""
    import option_charges
    from backtest.core import holdout_once
    out.mkdir(parents=True, exist_ok=True)
    live_root = data_root / "replay-data" / "data" / "live_sessions"
    costs = option_charges.load_costs()
    need = min_sessions()
    report = {"prereg": prereg.name, "prereg_digest": holdout_once.digest(prereg), "label": "RESEARCH",
              "minimum_sessions": need, "fits": {}, "data": {}}
    rng = np.random.default_rng(SEED)

    days = tape_sessions(live_root)
    log(f"tape sessions: {len(days)}")
    tapes, obs_by_day, dropped = {}, {}, 0
    for d in days:
        tapes[d] = tape_day(live_root, d)
        obs_by_day[d], k = liquidity_observations(tapes[d], date.fromisoformat(d))
        dropped += k
    report["data"]["tape_sessions"] = days
    report["data"]["liquidity_observations"] = sum(len(v) for v in obs_by_day.values())
    report["data"]["liquidity_dropped_no_later_quote"] = dropped
    all_obs = [o for v in obs_by_day.values() for o in v]
    report["data"]["liquidity_index_share"] = round(float(np.mean([f["index"] for f, _ in all_obs])), 3) if all_obs else None
    report["data"]["liquidity_oi_zero_or_missing_share"] = (
        round(float(np.mean([not f["oi_lots"] for f, _ in all_obs])), 3) if all_obs else None)
    ideas, drops = priced_ideas(load_option_ideas(ideas_db), tapes, costs)
    report["data"]["ideas_priced"] = len(ideas)
    report["data"]["ideas_dropped"] = drops
    tapes.clear()

    splits, tabs = {}, {}
    for name, (feature, grid, kind) in LIQ_FITS.items():
        s = sorted(d for d, v in obs_by_day.items() if v)
        splits[name] = split_sessions(s)
        tabs[name] = lambda sess, f=feature, g=grid, k=kind: liq_tables(obs_by_day, sess, f, g, k)
    for name, (key, grid, _cur) in IDEA_FITS.items():
        s = sorted({r["session"] for r in ideas})
        splits[name] = split_sessions(s)
        tabs[name] = lambda sess, k=key, g=grid: idea_tables(ideas, sess, k, g)
    grids = {**{n: v[1] for n, v in LIQ_FITS.items()}, **{n: v[1] for n, v in IDEA_FITS.items()}}
    current = {**LIQ_CURRENT, **{n: v[2] for n, v in IDEA_FITS.items()}}

    for name in grids:
        sp = splits[name]
        f = fit_block(name, tabs[name](sp["development"]), grids[name], current[name], rng)
        f["sessions_total"] = len(sp["development"]) + len(sp["embargo"]) + len(sp["holdout"])
        f["split"] = {k: sp[k] for k in ("development", "embargo", "holdout")}
        report["fits"][name] = f
    dev_set = {n: set(splits[n]["development"]) for n in splits}
    report["information"] = {
        "liquidity_dev_bad_share_by_spread_pct": liq_bucket_summary(
            [o for d, v in obs_by_day.items() if d in dev_set["LIQ_MAX_SPREAD"] for o in v], "spread_pct",
            [0, 0.5, 1, 1.5, 2, 3, 5, 1e9]),
        "liquidity_dev_bad_share_by_oi_lots": liq_bucket_summary(
            [o for d, v in obs_by_day.items() if d in dev_set["LIQ_MIN_OI_LOTS"] for o in v], "oi_lots",
            [0, 1, 50, 100, 250, 500, 1000, 5000, 1e12]),
        "liquidity_dev_bad_share_by_ticks": liq_bucket_summary(
            [o for d, v in obs_by_day.items() if d in dev_set["LIQ_MIN_PREMIUM_TICKS"] for o in v], "ticks",
            [0, 25, 50, 100, 200, 500, 1000, 1e12]),
        "ideas_dev_by_chase_pct": bucket_summary([r for r in ideas if r["session"] in dev_set["CHASE_MAX_PCT"]],
                                                 "chase_pct", [-1e9, 0, 2, 5, 10, 15, 1e9]),
        "ideas_dev_by_age_min": bucket_summary([r for r in ideas if r["session"] in dev_set["ENTRY_MAX_AGE_MIN"]],
                                               "age_min", [0, 1, 2, 5, 10, 30, 1e9]),
    }
    (out / "development.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    log("development fits frozen and written")

    if holdout:
        marker = holdout_once.marker(prereg, out)
        if marker.exists():
            raise SystemExit(f"holdout already spent for {prereg.name} ({marker.key}); refused")
        tests = {}
        for name, f in report["fits"].items():
            if f.get("status") == "NOT_FITTED":
                continue
            tab = tabs[name](splits[name]["holdout"])
            if tab["counts"].sum() == 0:
                f["holdout"] = {"status": "NO_HOLDOUT_DATA"}
                continue
            g = grids[name]
            i_fit, i_cur = int(np.argmin(np.abs(g - f["fitted"]))), int(np.argmin(np.abs(g - f["current"])))
            f["holdout"] = holdout_test(tab["table"], tab["counts"], i_fit, i_cur, rng)
            f["holdout"]["observations"] = int(tab["counts"].sum())
            tests[name] = f["holdout"]["p_one_sided"]
        for name, (p_adj, rej) in holm(tests).items():
            f = report["fits"][name]
            f["holdout"]["p_holm"], f["holdout"]["holm_rejected"] = p_adj, rej
            f["decision"] = decide_2(f["sessions_total"], need, f["holdout"]["error_fit"],
                                     f["holdout"]["error_current"], f["interval95"], f["current"], rej)
        for f in report["fits"].values():
            f.setdefault("decision", "INSUFFICIENT" if f.get("sessions_total", 0) < need else "KEEP_CURRENT")
        report["information"]["ideas_holdout_by_chase_pct"] = bucket_summary(
            [r for r in ideas if r["session"] in set(splits["CHASE_MAX_PCT"]["holdout"])], "chase_pct",
            [-1e9, 0, 2, 5, 10, 15, 1e9])
        report["information"]["ideas_holdout_by_age_min"] = bucket_summary(
            [r for r in ideas if r["session"] in set(splits["ENTRY_MAX_AGE_MIN"]["holdout"])], "age_min",
            [0, 1, 2, 5, 10, 30, 1e9])
        marker.write_text(json.dumps({"study": "T-1023 step 2 calibration fits #3-#5", "fits": sorted(tests)}))
        report["holdout_spent"] = marker.key
    (out / "calibration_fits_2.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    return report


# ================================================================ T-3014: stock option slippage on the quote tape
# Method fixed in core/backtest/studies/t3014_stock_option_slippage_preregistration.json (committed first).

PREREG_3 = CORE / "backtest" / "studies" / "t3014_stock_option_slippage_preregistration.json"
PREREG_3_DIGEST = "a243176a1c1422b6"     # holdout_once.digest of the committed file: another text is another study
STOCK_SLIP_POPS = ("SLIP_STOCK_ALL", "SLIP_STOCK_SELECTABLE")
STOCK_SLIP_CURRENT = {"LIVE_FALLBACK_0.5": SLIP_CURRENT, "PAPER_BACKTEST_0.9": BACKTEST_SLIP_PCT}
STOCK_SLIP_SEED = 3014
LAST_SEEN_SESSION = "2026-11-05"         # T-1023 reported this tape's spreads up to here: never holdout
STOCK_SLIP_MIN_DEV_OBS, STOCK_SLIP_MIN_HOLD_OBS = 1000, 300
PREMIUM_BANDS = (0, 20, 50, 150, 1e12)
DTE_BANDS = ((0, 2), (3, 6), (7, 13), (14, 29), (30, 10 ** 6))


def _quote_stale(q: dict) -> bool:
    """The quote's own time is more than the allowed age older than its record time (a missing time is not stale)."""
    at = _ist_naive(q.get("quoted_at")) if q.get("quoted_at") else None
    return at is not None and (q["ts"] - at).total_seconds() > QUOTE_MATCH_S


def _passes_live_cuts(f: dict) -> bool:
    return (f["spread_pct"] <= LIQ_CURRENT["LIQ_MAX_SPREAD"] and (f["oi_lots"] or 0) >= LIQ_CURRENT["LIQ_MIN_OI_LOTS"]
            and f["ticks"] >= LIQ_CURRENT["LIQ_MIN_PREMIUM_TICKS"])


def _slip_row(q: dict, day: date) -> tuple | None:
    """(half-spread %, mid, calendar days to expiry) of a usable quote, else None."""
    h = half_spread_pct(q.get("bid"), q.get("ask"))
    if h is None:
        return None
    exp = str(q.get("expiry") or "")[:10]
    return h, (q["bid"] + q["ask"]) / 2.0, (date.fromisoformat(exp) - day).days if exp else None


def stock_slippage_day(per: dict, day: date) -> dict:
    """One session: {population: [_slip_row]} and the counts of grid quotes seen, one-sided and stale."""
    start, end = quote_window(day)
    minutes, t = [], datetime.combine(day, start)
    while t.time() <= end:
        minutes.append(t)
        t += timedelta(minutes=5)
    out = {"SLIP_STOCK_ALL": [], "SLIP_STOCK_SELECTABLE": [], "one_sided": 0, "stale": 0, "seen": 0}
    for quotes in per.values():
        if not quotes or quotes[0].get("index"):
            continue
        keys = [q["ts"] for q in quotes]
        for m in minutes:
            q0 = _first_in(quotes, m, m + timedelta(seconds=60), keys)
            if not q0:
                continue
            out["seen"] += 1
            if _quote_stale(q0):
                out["stale"] += 1
                continue
            r0 = _slip_row(q0, day)
            if r0 is None:
                out["one_sided"] += 1
                continue
            out["SLIP_STOCK_ALL"].append(r0)
            f = liquidity_features(q0)
            if not (f and _passes_live_cuts(f)):
                continue
            later = m + timedelta(minutes=FILL_AFTER_MIN)
            q1 = _first_in(quotes, later, later + timedelta(seconds=60), keys)
            r1 = _slip_row(q1, day) if q1 and not _quote_stale(q1) else None
            if r1 is not None:
                out["SLIP_STOCK_SELECTABLE"].append(r1)
    return out


def stock_slip_table(days: dict, sessions: list[str], pop: str) -> dict:
    vals = [[r[0] for r in days[s][pop]] for s in sessions]
    return {"table": np.array([abs_loss_row(v) for v in vals]).reshape(len(sessions), len(SLIP_GRID)),
            "counts": np.array([len(v) for v in vals], dtype=float), "values": [x for v in vals for x in v]}


def _median_cell(values: list) -> dict:
    return {"n": len(values), "median": round(float(np.median(values)), 3) if values else None}


def stock_slip_information(days: dict, sessions: list[str]) -> dict:
    """Development only, not judged: the means a cost sums to, and the median by premium band and days to expiry."""
    info = {}
    for pop in STOCK_SLIP_POPS:
        rows = [r for s in sessions for r in days[s][pop]]
        if not rows:
            continue
        h, mid = np.array([r[0] for r in rows]), np.array([r[1] for r in rows])
        info[pop] = {"n": len(rows), "mean_half_spread_pct": round(float(h.mean()), 3),
                     "rupee_weighted_half_spread_pct": round(float((h * mid).sum() / mid.sum()), 3),
                     "median_by_premium_band": {f"{lo:g}..{hi:g}": _median_cell([r[0] for r in rows if lo <= r[1] < hi])
                                                for lo, hi in zip(PREMIUM_BANDS, PREMIUM_BANDS[1:])},
                     "median_by_days_to_expiry": {f"{lo}-{hi}": _median_cell([r[0] for r in rows if r[2] is not None
                                                                              and lo <= r[2] <= hi])
                                                  for lo, hi in DTE_BANDS}}
    seen = max(sum(days[s]["seen"] for s in sessions), 1)
    info["one_sided_share"] = round(sum(days[s]["one_sided"] for s in sessions) / seen, 4)
    info["stale_share"] = round(sum(days[s]["stale"] for s in sessions) / seen, 4)
    return info


def _development_size(need: int) -> int:
    """How many of the first ``need`` sessions the validation.yaml split keeps as development (dates play no part)."""
    return len(split_sessions([(date(2000, 1, 1) + timedelta(days=i)).isoformat() for i in range(need)])["development"])


def run_3(data_root: Path, out: Path, prereg: Path = PREREG_3, digest: str = PREREG_3_DIGEST, holdout: bool = True,
          log=print) -> dict:
    """T-3014. Below the minimum sessions only sessions that will be development are read, labelled INSUFFICIENT, and
    nothing is spent. A session after the first ``need`` is never read."""
    from backtest.core import holdout_once
    if holdout_once.digest(prereg) != digest:
        raise SystemExit(f"{prereg.name} is not the committed pre-registration ({digest}); refused")
    out.mkdir(parents=True, exist_ok=True)
    live_root = data_root / "replay-data" / "data" / "live_sessions"
    need = min_sessions()
    rng = np.random.default_rng(STOCK_SLIP_SEED)
    report = {"prereg": prereg.name, "prereg_digest": digest, "label": "RESEARCH", "minimum_sessions": need, "fits": {}}
    dev_size = _development_size(need)
    days, used = {}, []
    for d in tape_sessions(live_root):       # the holdout's tables stay unused until the fit is frozen and written
        if len(used) == need:
            break
        got = stock_slippage_day(tape_day(live_root, d), date.fromisoformat(d))
        if got["SLIP_STOCK_ALL"]:
            days[d] = got
            used.append(d)
    enough = len(used) >= need
    report["sessions_available"], report["sessions"] = len(used), used
    if enough:
        sp = split_sessions(used)
        dev, embargo, hold = sp["development"], sp["embargo"], sp["holdout"]
        if hold and hold[0] <= LAST_SEEN_SESSION:
            raise SystemExit(f"holdout session {hold[0]} was already looked at (<= {LAST_SEEN_SESSION}); refused")
    else:
        dev, embargo, hold = used[:dev_size], [], []
    report["split"] = {"development": dev, "embargo": embargo, "holdout": hold}
    report["observations_per_session"] = {d: len(days[d]["SLIP_STOCK_ALL"]) for d in dev}
    for pop in STOCK_SLIP_POPS:
        tab = stock_slip_table(days, dev, pop)
        if tab["counts"].sum() < STOCK_SLIP_MIN_DEV_OBS:
            report["fits"][pop] = {"fit": pop, "status": "NOT_FITTED", "reason": "fewer development observations than "
                                   f"{STOCK_SLIP_MIN_DEV_OBS}", "dev_observations": int(tab["counts"].sum())}
            continue
        f = fit_block(pop, tab, SLIP_GRID, SLIP_CURRENT, rng)
        f["dev_error_current_0.9"] = float(tab["table"][:, int(np.argmin(np.abs(SLIP_GRID - BACKTEST_SLIP_PCT)))].sum()
                                           / tab["counts"].sum())
        f["dev_error_current_0.5"] = f.pop("dev_error_current")
        f.pop("current")
        report["fits"][pop] = f
    report["information"] = stock_slip_information(days, dev)
    report["decision"] = "INSUFFICIENT" if not enough else "PENDING_HOLDOUT"
    (out / "development.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    log(f"development frozen on {len(dev)} sessions ({len(used)} of {need} needed)")

    if holdout and enough:
        marker = holdout_once.marker(prereg, out)
        if marker.exists():
            raise SystemExit(f"holdout already spent for {prereg.name} ({marker.key}); refused")
        tests, cells = {}, {}
        for pop, f in report["fits"].items():
            if f.get("status") == "NOT_FITTED":
                continue
            tab = stock_slip_table(days, hold, pop)
            if tab["counts"].sum() < STOCK_SLIP_MIN_HOLD_OBS:
                f.update(status="NOT_FITTED", reason=f"fewer holdout observations than {STOCK_SLIP_MIN_HOLD_OBS}")
                continue
            i_fit = int(np.argmin(np.abs(SLIP_GRID - f["fitted"])))
            for label, current in STOCK_SLIP_CURRENT.items():
                i_cur = int(np.argmin(np.abs(SLIP_GRID - current)))
                cells[f"{pop}|{label}"] = (pop, current, holdout_test(tab["table"], tab["counts"], i_fit, i_cur, rng))
                tests[f"{pop}|{label}"] = cells[f"{pop}|{label}"][2]["p_one_sided"]
        report["comparisons"] = {}
        for name, (p_adj, rej) in holm(tests).items():
            pop, current, h = cells[name]
            report["comparisons"][name] = {**h, "p_holm": p_adj, "holm_rejected": rej, "decision": decide_2(
                len(used), need, h["error_fit"], h["error_current"], report["fits"][pop]["interval95"], current, rej)}
        report["decision"] = "SEE_COMPARISONS"
        marker.write_text(json.dumps({"study": "T-3014 stock option slippage", "ticket": "T-3014",
                                      "comparisons": sorted(tests)}))
        report["holdout_spent"] = marker.key
    (out / "calibration_fits_t3014.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", required=True, type=Path, help="a volume-backup day folder (read-only)")
    ap.add_argument("--quotes-db", type=Path, help="read-only copy of the recorded index option chain store (fits #1-#2)")
    ap.add_argument("--ideas-db", type=Path, help="read-only copy of the recorded ideas store (fits #3-#5)")
    ap.add_argument("--fits", choices=("slippage_volume", "liquidity_chase_age", "stock_slippage"),
                    default="slippage_volume")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--no-holdout", action="store_true")
    a = ap.parse_args(argv)
    if a.fits == "stock_slippage":
        run_3(a.data, a.out, holdout=not a.no_holdout)
    elif a.fits == "liquidity_chase_age":
        if a.ideas_db is None:
            ap.error("--ideas-db is required for the liquidity / chase / age fits")
        run_2(a.data, a.ideas_db, a.out, holdout=not a.no_holdout)
    else:
        if a.quotes_db is None:
            ap.error("--quotes-db is required for the slippage / volume fits")
        run(a.data, a.quotes_db, a.out, holdout=not a.no_holdout)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
