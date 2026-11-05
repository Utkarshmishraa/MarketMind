"""T-1023 step 2: two pre-registered calibration fits of UNCALIBRATED market thresholds (RESEARCH, 6 Nov 2026).

1. ``rules.costs_slippage`` ``fallback_pct_of_premium_per_side`` (0.5): the half-spread % per side of recorded index
   option chain quotes, by class (index ATM / OTM / near expiry); stock option quotes are not recorded (data gap).
2. ``VOLUME_PACE_EXPONENT_DEFAULT`` (0.7, = ideas.yaml ``equity.volume_pace_exponent``): the exponent b of the
   intraday cumulative-volume share (elapsed / session) ** b of ``ideas.ideas.equity.expected_volume_share``, on the
   cached 5-minute stock bars (index bars carry no volume: data gap), pooled and by liquidity third.

The method is fixed in ``core/backtest/studies/t1023_calibration_fits_preregistration.json`` (committed first): the
validation.yaml split (``backtest.splits.embargoed_split``), grids, losses, a session bootstrap of the fitted value,
the holdout read once (``backtest.core.holdout_once``) with a paired session-bootstrap test and Holm across all fits.
It also re-costs the backtest's option trades with each scenario slippage (effect only).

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
    report["data_gaps"].append("stock option quotes: none recorded on disk (the chain store holds indices only); "
                               "the stock-option fallback is not fitted")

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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", required=True, type=Path, help="a volume-backup day folder (read-only)")
    ap.add_argument("--quotes-db", required=True, type=Path, help="read-only copy of the recorded index option chain store")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--no-holdout", action="store_true")
    a = ap.parse_args(argv)
    run(a.data, a.quotes_db, a.out, holdout=not a.no_holdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
