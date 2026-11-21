"""T-4333 PCR study (owner 21 Nov 2026: "last few sessions PCR has been 1.2 or more and rising; when PCR goes down puts usually win. Is there an edge?").
RESEARCH / SIMULATED, NOT CERTIFIED. Today PCR is only a context vote (config/insight_signals.yaml pcr_bullish_above 1.2 / pcr_bearish_below 0.8, UNCALIBRATED); it
was never backtested. This is the pre-registered test (backtest/studies/t4333_pcr_study_preregistration.json).

    python -m backtest.research.pcr_study run --root <data root> --out <result.json>

Data: the stored real NSE F&O end-of-day chains (``fo_eod``, T-3449) give, per index and trade date D, the open interest and the contracts traded of
every listed option: the OI put-call ratio (sum of put OI over sum of call OI, every expiry, NSE's own definition), the volume PCR (the same on
contracts traded) and the near-expiry OI PCR (the nearest expiry only). They are known at the CLOSE of day D; the outcome is read from the OPEN of D + 1
(no look-ahead): the index's D+1 open-to-close move (next day) and its D+1 open to D+3 close move (three days). A long signal is an index call or
future bought, a short signal an index put or future sold. Net = the position's move less one index futures round trip (the library's fee schedule); for
NIFTY and BANKNIFTY also less the library's option round trip model (``grading.option_cost_pct``: charges, measured spread, theta net of the move's
convexity: a stated approximation).

The indexes drift up, so every figure is also shown as an EXCESS over the unconditional move of the same horizon in the same window (position x (move
minus the window's average move over all days)): a long signal that merely rides the drift has no excess.

Signals (``RULES``; each one a counted try, on each index, each PCR measure and each horizon, both readings):
  level      PCR at or above 1.2 / at or below 0.8 (the repo's own context-vote bands)
  change     the k-day change of PCR (k = 1, 3, 5) rising or falling by at least 5 percent of its value
  cross      PCR crosses down or up through 1.2 or 0.8 at the close of D
  extreme    PCR in the top or bottom 10 percent of its last 250 days (causal)
and two readings of each: SUPPORT (a high or rising PCR is bullish: puts are hedges, support) and CONTRARIAN (a high or rising PCR is bearish: crowded
puts / call writers). The owner's case, "PCR goes down, puts win", is SUPPORT on a falling PCR and on a cross down through a band.

Walk-forward, never the holdout: SELECTION to 31 Dec 2021, CONFIRMATION 1 Jan 2022 to 24 Apr 2024. A try is POSITIVE only when its net mean AND its excess are above
zero in both windows (at least 30 signal days in each) and its confirmation excess passes Benjamini-Hochberg (q 0.10) over every try; PROMISING when it is positive
in both windows but does not pass; nothing is relabelled. Sessions from 25 Apr 2024 are never read. Intraday PCR (OI by strike through the day) is not in the replay data
for these years: the collector's option-chain archive holds only recent days, so an intraday PCR cannot be tested; what to start recording is said in the result.
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
from bisect import bisect_right
from datetime import date
from pathlib import Path

import numpy as np

TICKET = "T-4333"
MODULE = "backtest.research.pcr_study"
SELECTION_END = "2021-12-31"
CONFIRM_FROM, CONFIRM_TO = "2022-01-01", "2024-04-24"
INDEXES = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
MEASURES = ("oi", "volume", "oi_near")
HORIZONS = (1, 3)
BANDS = (1.2, 0.8)
CHANGE_DAYS = (1, 3, 5)
CHANGE_MIN = 0.05
PCT_WINDOW, PCT_HIGH, PCT_LOW = 250, 0.90, 0.10
MIN_DAYS = 30
EPS = 1e-9   # an excess below this is zero (floating point), never a positive
LAST_BAR = "2024-04-29"   # the last session before the pinned research holdout (30 Apr 2024); the D+3 close of the last confirmation day
PREREG = Path(__file__).resolve().parents[1] / "studies" / "t4333_pcr_study_preregistration.json"
LABEL = "RESEARCH · SIMULATED · NOT CERTIFIED · sessions from 2024-04-25 never read"


def pcr_series(db: sqlite3.Connection, symbol: str) -> dict[str, dict[str, float]]:
    """{trade date: {"oi", "volume", "oi_near"}} of an index from the stored chains (option rows of the symbol, every expiry; the nearest expiry on or
    after the date for ``oi_near``). A date with no call rows has no PCR."""
    rows = db.execute("SELECT trade_date, expiry, option_type, SUM(open_interest), SUM(contracts) FROM fo_eod WHERE symbol = ? AND option_type IN ('CE','PE') "
                      "AND instrument LIKE 'OPTIDX%' AND trade_date <= ? GROUP BY trade_date, expiry, option_type ORDER BY trade_date, expiry",
                      (symbol, CONFIRM_TO)).fetchall()
    by_day: dict[str, dict[str, dict[str, list[float]]]] = {}
    for d, expiry, kind, oi, vol in rows:
        by_day.setdefault(d, {}).setdefault(expiry, {})[kind] = [float(oi or 0), float(vol or 0)]
    out: dict[str, dict[str, float]] = {}
    for d, expiries in by_day.items():
        ce_oi = sum(v.get("CE", [0, 0])[0] for v in expiries.values())
        pe_oi = sum(v.get("PE", [0, 0])[0] for v in expiries.values())
        ce_v = sum(v.get("CE", [0, 0])[1] for v in expiries.values())
        pe_v = sum(v.get("PE", [0, 0])[1] for v in expiries.values())
        near = next((expiries[e] for e in sorted(expiries) if e >= d), None)
        row = {}
        if ce_oi > 0:
            row["oi"] = pe_oi / ce_oi
        if ce_v > 0:
            row["volume"] = pe_v / ce_v
        if near and near.get("CE", [0])[0] > 0:
            row["oi_near"] = near.get("PE", [0, 0])[0] / near["CE"][0]
        if row:
            out[d] = row
    return out


def moves(daily: list, dates: list[str]) -> dict[str, dict[int, float]]:
    """For each PCR date D with at least ``max(HORIZONS)`` later sessions: {h: % move from the open of D+1 to the close of D+h}."""
    days = [b.session.isoformat() for b in daily]
    out: dict[str, dict[int, float]] = {}
    for d in dates:
        i = bisect_right(days, d) - 1
        if i < 0 or days[i] != d:
            continue
        got = {}
        for h in HORIZONS:
            if i + h < len(daily) and daily[i + 1].open > 0:
                got[h] = (daily[i + h].close / daily[i + 1].open - 1.0) * 100.0
        if got:
            out[d] = got
    return out


def window_of(day: str) -> str | None:
    if day <= SELECTION_END:
        return "selection"
    return "confirmation" if CONFIRM_FROM <= day <= CONFIRM_TO else None


def signals(series: dict[str, float], days: list[str]) -> dict[str, dict[str, int]]:
    """{rule name: {date: +1 / -1}} of the SUPPORT reading (+1: a high or rising PCR; positions are the sign of the move the reading expects). The
    CONTRARIAN reading is the same signal days with the position reversed (applied by the caller)."""
    out: dict[str, dict[str, int]] = {}

    def put(name: str, d: str, pos: int) -> None:
        out.setdefault(name, {})[d] = pos
    vals = [series.get(d) for d in days]
    for i, d in enumerate(days):
        v = vals[i]
        if v is None:
            continue
        hi, lo = BANDS
        if v >= hi:
            put(f"level>={hi}", d, +1)
        if v <= lo:
            put(f"level<={lo}", d, -1)
        for k in CHANGE_DAYS:
            if i - k >= 0 and vals[i - k]:
                ch = v / vals[i - k] - 1.0
                if ch >= CHANGE_MIN:
                    put(f"rising_{k}d", d, +1)
                elif ch <= -CHANGE_MIN:
                    put(f"falling_{k}d", d, -1)
        if i >= 1 and vals[i - 1] is not None:
            p = vals[i - 1]
            for band in BANDS:
                if p >= band > v:
                    put(f"cross_down_{band}", d, -1)
                elif p < band <= v:
                    put(f"cross_up_{band}", d, +1)
        past = [x for x in vals[max(0, i - PCT_WINDOW):i] if x is not None]
        if len(past) >= 100:
            share = sum(1 for x in past if x <= v) / len(past)
            if share >= PCT_HIGH:
                put("top_10pct_of_250d", d, +1)
            elif share <= PCT_LOW:
                put("bottom_10pct_of_250d", d, -1)
    return out


def nw_t(x: np.ndarray, lag: int) -> float | None:
    """Newey-West t of the mean of ``x`` (Bartlett weights, ``lag``)."""
    n = len(x)
    if n < MIN_DAYS:
        return None
    e = x - x.mean()
    s = float((e * e).sum()) / n
    for k in range(1, min(lag, n - 1) + 1):
        s += 2.0 * (1.0 - k / (lag + 1.0)) * float((e[k:] * e[:-k]).sum()) / n
    return float(x.mean() / math.sqrt(s / n)) if s > 0 else None


def one_sided_p(t: float | None) -> float | None:
    return None if t is None else 0.5 * math.erfc(t / math.sqrt(2.0))


def judge(rows: list[dict], q: float = 0.10) -> dict:
    """Benjamini-Hochberg over every try's confirmation excess p; positive / promising by the pre-registered rule."""
    from backtest.core.certify import benjamini_hochberg
    p = {r["key"]: r["confirmation"].get("p_excess") for r in rows}
    kept = benjamini_hochberg(p, q)
    pos = prom = 0
    for r in rows:
        both = all((r[w].get("mean_net") or 0) > 0 and (r[w].get("mean_excess") or 0) > EPS and r[w].get("n", 0) >= MIN_DAYS for w in ("selection", "confirmation"))
        r["positive_both_windows"] = bool(both)
        r["passes_correction"] = r["key"] in kept
        r["verdict"] = "POSITIVE" if both and r["key"] in kept else "PROMISING" if both else "NO EDGE"
        pos += r["verdict"] == "POSITIVE"
        prom += r["verdict"] == "PROMISING"
    return {"tries": len(rows), "bh_q": q, "passing_correction": len(kept), "positive": pos, "promising": prom}


def analyse(symbol: str, pcr: dict[str, dict[str, float]], daily: list, fee_pct_of, option_pct_of=None) -> list[dict]:
    """Every try of one index: measure x rule x reading x horizon."""
    mv = moves(daily, sorted(pcr))
    days = sorted(d for d in pcr if d in mv and window_of(d))
    mu = {(w, h): float(np.mean([mv[d][h] for d in days if window_of(d) == w and h in mv[d]])) for w in ("selection", "confirmation") for h in HORIZONS
          if any(window_of(d) == w and h in mv[d] for d in days)}
    rows = []
    for measure in MEASURES:
        series = {d: pcr[d][measure] for d in days if measure in pcr[d]}
        sdays = [d for d in days if d in series]
        for rule, hits in signals(series, sdays).items():
            for reading, flip in (("SUPPORT", 1), ("CONTRARIAN", -1)):
                for h in HORIZONS:
                    fig = {}
                    for w in ("selection", "confirmation"):
                        ds = [d for d in hits if window_of(d) == w and h in mv[d]]
                        pos = np.array([flip * hits[d] for d in ds], dtype=float)
                        mvv = np.array([mv[d][h] for d in ds], dtype=float)
                        gross = pos * mvv
                        net = gross - np.array([fee_pct_of(d) for d in ds])
                        excess = pos * (mvv - mu.get((w, h), 0.0))
                        row = {"n": len(ds), "mean_gross": float(gross.mean()) if len(ds) else None, "mean_net": float(net.mean()) if len(ds) else None,
                               "mean_excess": float(excess.mean()) if len(ds) else None, "win_pct": float(100 * (net > 0).mean()) if len(ds) else None,
                               "t_excess": nw_t(excess, h) if len(ds) >= MIN_DAYS else None}
                        row["p_excess"] = one_sided_p(row["t_excess"]) if (row["mean_excess"] or 0) > 0 else (None if row["t_excess"] is None else 1.0 - one_sided_p(row["t_excess"]))
                        if option_pct_of is not None and len(ds):
                            onet = gross - np.array([option_pct_of(d, h, g) for d, g in zip(ds, gross)])
                            row["mean_net_option"] = float(np.nanmean(onet))
                        fig[w] = row
                    rows.append({"key": f"{symbol}|{measure}|{rule}|{reading}|{h}d", "index": symbol, "measure": measure, "rule": rule, "reading": reading,
                                 "horizon_days": h, **fig})
    return rows


def run(root: Path, store: Path | None = None, log=print) -> dict:
    from backtest.core import load_config
    from backtest.core.data import Cache
    from backtest.research import grading
    from backtest.tools.tomorrow_watchlist_stretch_study import fee_pct
    from option_charges import load_costs
    from shared.contracts.kite_names import index_spot_name
    root = Path(root)
    path = Path(store) if store else root / "fo_eod" / "fo_eod.sqlite3"   # a working copy of the store may sit elsewhere (a backup holds it gzipped)
    if not path.is_file():
        raise FileNotFoundError(f"the F&O end-of-day store is missing: {path}")
    config, costs = load_config(), load_costs()
    cache = Cache(root, config)
    from shared.observability.sqlite_pool import pooled_connection
    fee_memo: dict = {}
    fee = lambda d: fee_memo.setdefault(d, fee_pct(costs, date.fromisoformat(d)))   # noqa: E731
    rows, coverage = [], {}
    for symbol in INDEXES:
        with pooled_connection(path) as db:   # the one connection rule (a working copy of the store is read; nothing is written)
            pcr = pcr_series(db, symbol)
        if not pcr:
            coverage[symbol] = {"state": "NOT STORED", "days": 0}
            continue
        daily = [b for b in cache.daily(index_spot_name(symbol)) if b.session.isoformat() <= LAST_BAR]   # the pinned holdout starts 2024-04-30: a later bar is never kept
        coverage[symbol] = {"state": "OK", "days": len(pcr), "from": min(pcr), "to": max(pcr)}
        opt = None
        if symbol in ("NIFTY", "BANKNIFTY"):
            spot = {b.session.isoformat(): b.close for b in daily}
            opt_memo: dict = {}
            opt = lambda d, h, g, s=symbol, sp=spot: grading.option_cost_pct(s, sp.get(d, 0.0), date.fromisoformat(d), float(h), costs, opt_memo, g)[0]   # noqa: E731
        got = analyse(symbol, pcr, daily, fee, opt)
        log(f"{symbol}: {len(pcr)} PCR days, {len(got)} tries")
        rows += got
    verdict = judge(rows)
    return {"label": LABEL, "ticket": TICKET, "windows": {"selection_to": SELECTION_END, "confirmation": [CONFIRM_FROM, CONFIRM_TO]}, "coverage": coverage,
            "measures": MEASURES, "horizons": HORIZONS, **verdict, "rows": rows,
            "intraday_pcr": "NOT TESTABLE: the replay data holds no option open interest by strike through the day for these years (the collector's option-chain archive holds only the "
                            "most recent sessions). To test intraday PCR the collector must keep the option chain's OI and volume by strike every 5 minutes for the NIFTY and "
                            "BANKNIFTY near expiries for several months; nothing is started by this study."}


def clean(o):
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if hasattr(o, "item") and not isinstance(o, (str, bytes)):
        o = o.item()
    return None if isinstance(o, float) and not math.isfinite(o) else o


def register(evaluated_at: str, path: Path | None = None) -> int:
    import hashlib
    from backtest import trial_ledger
    version = hashlib.sha256(PREREG.read_bytes()).hexdigest()[:12]
    names = [f"{m}|{r}|{rd}|{h}d" for m in MEASURES for r in _rule_names() for rd in ("SUPPORT", "CONTRARIAN") for h in HORIZONS]
    rows = trial_ledger.study_rows_for(TICKET, MODULE, [f"PCR|{s}" for s in INDEXES], evaluated_at, version, "PCR_STUDY", names)
    return trial_ledger.register(rows, path or trial_ledger.STUDY_REGISTER)


def _rule_names() -> list[str]:
    names = [f"level>={BANDS[0]}", f"level<={BANDS[1]}"]
    names += [f"{s}_{k}d" for k in CHANGE_DAYS for s in ("rising", "falling")]
    names += [f"cross_{d}_{b}" for b in BANDS for d in ("down", "up")]
    return names + ["top_10pct_of_250d", "bottom_10pct_of_250d"]


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - process entry
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--root", type=Path, required=True)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--fo-store", type=Path, help="the F&O end-of-day store file when it is not <root>/fo_eod/fo_eod.sqlite3")
    g = sub.add_parser("register")
    g.add_argument("--evaluated-at", required=True)
    g.add_argument("--path", type=Path)
    a = ap.parse_args(argv)
    if a.cmd == "register":
        print(f"registered {register(a.evaluated_at, a.path)} tries")
        return 0
    body = clean(run(a.root, a.fo_store))
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(body, indent=1, allow_nan=False), encoding="utf-8")
    print(json.dumps({k: body[k] for k in ("tries", "passing_correction", "positive", "promising", "coverage")}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
