"""The implied-volatility surface of one root at one instant from recorded quotes: IV by strike and expiry, skew and
term-structure numbers, IV rank and percentile, and a small cache (owner 16 Nov 2026, pricing model). MODEL research
output only: never a gate, a size or an approval (D-006).

* Quotes: mid = (bid + ask) / 2. A quote enters the smile only when both sides are positive (NO_QUOTE otherwise), the
  mid is above two ticks (TICK_FLOOR), the spread is at most ``max_rel_spread`` of the mid (WIDE_SPREAD) and the open
  interest is at least ``min_oi`` units (LOW_OI). Both thresholds are UNCALIBRATED house values (arguments).
  End-of-day bhavcopy rows have no bid / ask: ``eod_quotes`` turns a close into a zero-width quote, kept only with
  ``MIN_CONTRACTS`` traded (the same rule as backtest.tools.fo_iv), labelled "last trade, no bid/ask".
* Forward: put-call parity on European options, F = K + e^(rT) (C - P), median over the ``PARITY_STRIKES`` strikes
  where the call and put mids are closest (the at-the-money pairs); the spread of those values is reported. The
  same-expiry future is used instead when the caller passes one (end of day). Never the spot with a rate: that leaves
  out dividends and the futures basis (see the pricing report for the measured gap).
* IV: Black-76 on the mid through the one solver (shared.contracts.option_facts.black76_implied_vol), on the
  out-of-the-money side only (calls at k = ln(K / F) >= 0, puts below), inside |k| <= ``Z_MAX`` x ATM IV x sqrt(T).
* Smile fit: weighted least squares of IV on k, a polynomial (the "practitioner Black-Scholes" ad-hoc smile of Dumas,
  Fleming and Whaley 1998, "Implied volatility functions: empirical tests", J. Finance 53(6):2059-2106, here of degree
  SMILE_DEGREE, the quadratic on a thin chain), one per expiry, each residual times vega / half-spread (a residual of
  1 = the half-spread in price). ``smile_iv`` returns None outside the fitted k range: never extrapolated.
* Skew: the 25-delta risk reversal RR25 = IV(25-delta call) - IV(25-delta put) and butterfly BF25 = the mean of the two
  minus the ATM IV, the strikes found on the fitted smile with the forward (undiscounted) Black delta N(d1); None when
  the liquid chain does not reach 25 delta. Term: ATM IV per expiry, the slope between the two nearest expiries in
  vol points per 30 days, and a 30-day constant-maturity ATM IV (linear in total variance) when two expiries bracket it.
* IV rank = (today - low) / (high - low) and IV percentile = share of days below today, over the last ``window``
  stored days; NOT ENOUGH DATA under ``min_days``.
* Cache: one gzip JSON per (day, root) under <data root>/backtest/quant_surface/<day>/<ROOT>.json.gz, written atomically
  (no database).
"""
from __future__ import annotations

import gzip
import json
import math
import os
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np

from shared.contracts import option_facts as of

LABEL = "MODEL"
TICK = 0.05                 # MARKET_FACT: NSE option tick (Rs); also backtest.tools.fo_iv.TICK
MIN_CONTRACTS = 10          # UNCALIBRATED: the fo_iv THIN rule for end-of-day closes
PARITY_STRIKES = 3          # the at-the-money pairs whose median gives the forward (as market_data.options)
Z_MAX = 4.0                 # UNCALIBRATED: smile points within 4 ATM standard deviations of the forward
MIN_POINTS = 5              # UNCALIBRATED: fewer clean smile points = NOT ENOUGH DATA (3 parameters)
SMILE_DEGREE = 4            # UNCALIBRATED: polynomial degree of the smile in k (quartic; pricing report 17 Nov 2026:
                            # in-sample median error 1.0 half-spread against 3.0 for the quadratic, same out of sample)
RICH_POINTS = 10            # below this many points the smile falls back to the quadratic (Dumas, Fleming, Whaley 1998)
FORMAT = "quant_surface/1"


# ── quotes ──────────────────────────────────────────────────────────────────────────────────────────────────────
def quote_flags(q: dict, *, max_rel_spread: float, min_oi: float) -> list[str]:
    flags = []
    bid, ask = q.get("bid"), q.get("ask")
    if not (bid and ask and bid > 0 and ask >= bid):
        return ["NO_QUOTE"]
    mid = 0.5 * (bid + ask)
    if mid <= 2 * TICK:
        flags.append("TICK_FLOOR")
    if ask - bid > max(max_rel_spread * mid, TICK + 1e-9):
        flags.append("WIDE_SPREAD")
    if min_oi and (q.get("oi") or 0) < min_oi:
        flags.append("LOW_OI")
    return flags


def clean_quotes(quotes: Iterable[dict], *, max_rel_spread: float = 0.10, min_oi: float = 500) -> tuple[list[dict], dict]:
    """(clean quotes with ``mid``, {flag: count})."""
    keep, counts = [], defaultdict(int)
    for q in quotes:
        flags = quote_flags(q, max_rel_spread=max_rel_spread, min_oi=min_oi)
        for f in flags:
            counts[f] += 1
        if not flags:
            keep.append({**q, "mid": 0.5 * (q["bid"] + q["ask"])})
    return keep, dict(counts)


def eod_quotes(rows: Iterable[dict]) -> list[dict]:
    """fo_eod option rows -> zero-width quotes at the close (contracts >= MIN_CONTRACTS, close above two ticks)."""
    out = []
    for r in rows:
        c = r.get("close")
        if (r.get("instrument") or "").startswith("OPT") and c and c > 2 * TICK and (r.get("contracts") or 0) >= MIN_CONTRACTS:
            out.append({"strike": float(r["strike"]), "side": r["option_type"], "bid": float(c), "ask": float(c),
                        "mid": float(c), "oi": r.get("open_interest"), "contracts": r.get("contracts")})
    return out


def parity_forward(quotes: Sequence[dict], years: float, rate: float) -> dict | None:
    """{forward, dispersion, pairs} from the clean call/put mids (see module text); None with no pair."""
    by_k: dict = defaultdict(dict)
    for q in quotes:
        by_k[q["strike"]][q["side"]] = q["mid"]
    pairs = sorted(((abs(v["CE"] - v["PE"]), k, v["CE"] - v["PE"]) for k, v in by_k.items() if "CE" in v and "PE" in v))
    if not pairs or years <= 0:
        return None
    vals = sorted(k + math.exp(rate * years) * gap for _, k, gap in pairs[:PARITY_STRIKES])
    mid = len(vals) // 2
    f = vals[mid] if len(vals) % 2 else 0.5 * (vals[mid - 1] + vals[mid])
    return {"forward": f, "dispersion": vals[-1] - vals[0], "pairs": len(vals), "basis": "PARITY"}


# ── smile ───────────────────────────────────────────────────────────────────────────────────────────────────────
def smile_points(quotes: Sequence[dict], forward: float, years: float, rate: float) -> list[dict]:
    """OTM points {k, iv, strike, side, mid, vega, half}: IV solved on the mid by the one Black-76 solver."""
    out = []
    disc = math.exp(-rate * years)
    for q in quotes:
        k = math.log(q["strike"] / forward)
        if (q["side"] == "CE") != (k >= 0):
            continue
        iv = of.black76_implied_vol(q["mid"], forward, q["strike"], years, rate, q["side"])
        if iv is None:
            continue
        vega = disc * of.bs_vega(forward, q["strike"], years, iv, 0.0)
        out.append({"k": k, "iv": iv, "strike": q["strike"], "side": q["side"], "mid": q["mid"], "vega": vega,
                    "half": max(0.5 * (q["ask"] - q["bid"]), 0.5 * TICK)})
    return sorted(out, key=lambda p: p["k"])


def fit_smile(points: Sequence[dict], years: float, degree: int = SMILE_DEGREE) -> dict:
    """Weighted polynomial IV(k) of ``degree`` inside |k| <= Z_MAX x ATM IV x sqrt(T), each residual times vega /
    half-spread (the price error in half-spreads); fewer than RICH_POINTS points: the quadratic. ``coef`` ascending in k,
    a / b / c its first three terms. NOT ENOUGH
    DATA under MIN_POINTS or when the points do not straddle the forward."""
    if not points:
        return {"state": "NOT ENOUGH DATA", "points": 0}
    near = min(points, key=lambda p: abs(p["k"]))["iv"]
    reach = Z_MAX * near * math.sqrt(years)
    pts = [p for p in points if abs(p["k"]) <= reach]
    if len(pts) < MIN_POINTS or not (pts[0]["k"] < 0 < pts[-1]["k"]):
        return {"state": "NOT ENOUGH DATA", "points": len(pts)}
    if len(pts) < RICH_POINTS:
        degree = min(degree, 2)
    k = np.asarray([p["k"] for p in pts])
    v = np.asarray([p["iv"] for p in pts])
    w = np.asarray([p["vega"] / p["half"] for p in pts])
    w = w / w.max()
    coef = np.polynomial.Polynomial.fit(k, v, degree, w=w).convert().coef
    coef = np.concatenate([coef, np.zeros(max(0, 3 - len(coef)))])
    resid = v - np.polynomial.polynomial.polyval(k, coef)
    return {"state": "OK", "degree": degree, "coef": [float(c) for c in coef], "a": float(coef[0]), "b": float(coef[1]),
            "c": float(coef[2]), "k_min": float(k[0]), "k_max": float(k[-1]), "points": int(len(pts)),
            "rmse_vol_points": float(100 * np.sqrt(np.mean(resid ** 2))),
            "weighted_rmse_vol_points": float(100 * np.sqrt(np.average(resid ** 2, weights=w * w))), "years": years}


def smile_iv(fit: dict, k: float) -> float | None:
    if fit.get("state") != "OK" or not (fit["k_min"] <= k <= fit["k_max"]):
        return None
    v = float(np.polynomial.polynomial.polyval(k, fit["coef"]))
    return v if v > 0 else None


def _fwd_delta(k: float, iv: float, years: float) -> float:
    root = iv * math.sqrt(years)
    return of.norm_cdf((-k + 0.5 * iv * iv * years) / root)


def delta_k(fit: dict, target: float) -> float | None:
    """The k where the forward call delta N(d1) on the fitted smile equals ``target`` (0.25 = 25-delta call; 0.75 =
    the 25-delta put, since put delta = N(d1) - 1). None when the fitted range does not reach it."""
    if fit.get("state") != "OK":
        return None
    t = fit["years"]
    lo, hi = fit["k_min"], fit["k_max"]

    def f(k):
        iv = smile_iv(fit, k)
        return None if iv is None else _fwd_delta(k, iv, t) - target
    flo, fhi = f(lo), f(hi)
    if flo is None or fhi is None or flo < 0 or fhi > 0:      # delta falls with k: need f(lo) >= 0 >= f(hi)
        return None
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        fm = f(mid)
        if fm is None:
            return None
        if fm > 0:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def skew(fit: dict) -> dict:
    atm = smile_iv(fit, 0.0)
    kc, kp = delta_k(fit, 0.25), delta_k(fit, 0.75)
    c = smile_iv(fit, kc) if kc is not None else None
    p = smile_iv(fit, kp) if kp is not None else None
    return {"atm_iv": atm, "iv_25d_call": c, "iv_25d_put": p,
            "rr25": None if c is None or p is None else c - p,
            "bf25": None if c is None or p is None or atm is None else 0.5 * (c + p) - atm}


def expiry_surface(quotes: Sequence[dict], *, years: float, rate: float, future: float | None = None,
                   max_rel_spread: float = 0.10, min_oi: float = 500, clean: bool = True) -> dict:
    """One expiry at one instant: forward, smile fit, skew numbers and the quote flags."""
    if clean:
        good, flags = clean_quotes(quotes, max_rel_spread=max_rel_spread, min_oi=min_oi)
    else:
        good, flags = list(quotes), {}
    par = parity_forward(good, years, rate)
    if future and future > 0:
        fwd = {"forward": float(future), "basis": "FUTURE", "parity": par["forward"] if par else None}
    elif par:
        fwd = par
    else:
        return {"state": "NOT ENOUGH DATA", "reason": "no call/put pair for the forward", "quotes": len(good),
                "flags": flags}
    pts = smile_points(good, fwd["forward"], years, rate)
    fit = fit_smile(pts, years)
    out = {"state": fit["state"], "years": years, "forward": fwd, "quotes": len(good), "flags": flags,
           "points": [{"k": round(p["k"], 6), "iv": round(p["iv"], 6), "strike": p["strike"], "side": p["side"]}
                      for p in pts], "fit": fit}
    if fit["state"] == "OK":
        out.update(skew(fit))
    return out


def term_structure(expiries: dict) -> dict:
    """ATM IV per expiry (nearest first), the slope of the two nearest in vol points per 30 days and the 30-day
    constant-maturity ATM IV when two expiries bracket 30 days."""
    rows = sorted((e["years"], name, e.get("atm_iv")) for name, e in expiries.items()
                  if e.get("state") == "OK" and e.get("atm_iv"))
    out = {"atm": [{"expiry": n, "days": round(t * 365, 2), "atm_iv": v} for t, n, v in rows], "slope_per_30d": None,
           "cm30_atm_iv": None}
    if len(rows) >= 2:
        (t1, _, v1), (t2, _, v2) = rows[0], rows[1]
        if t2 > t1:
            out["slope_per_30d"] = 100 * (v2 - v1) / (t2 - t1) * (30 / 365)
    target = 30 / 365
    for (t1, _, v1), (t2, _, v2) in zip(rows, rows[1:]):
        if t1 <= target <= t2 and t2 > t1:
            w1, w2 = v1 * v1 * t1, v2 * v2 * t2
            out["cm30_atm_iv"] = math.sqrt((w1 + (w2 - w1) * (target - t1) / (t2 - t1)) / target)
    return out


def iv_rank(series: Sequence[float], *, window: int = 252, min_days: int = 60) -> dict:
    """IV rank and percentile of the LAST value against the ``window`` values before it (oldest first)."""
    x = [float(v) for v in series if v is not None and math.isfinite(float(v))]
    if len(x) < min_days + 1:
        return {"state": "NOT ENOUGH DATA", "days": max(len(x) - 1, 0), "needed": min_days}
    cur, hist = x[-1], x[-window - 1:-1]
    lo, hi = min(hist), max(hist)
    return {"state": "OK", "current": cur, "rank": (cur - lo) / (hi - lo) if hi > lo else None,
            "percentile": sum(v < cur for v in hist) / len(hist), "days": len(hist), "low": lo, "high": hi}


# ── recorded chain snapshots (market-data's daily archive) ──────────────────────────────────────────────────────
def years_to_expiry(at: datetime, expiry: date, *, index: bool, schedule=None) -> float | None:
    """Calendar years from ``at`` to the session owner's expiry instant (as market_data.options.years_to_expiry);
    None when the schedule does not state it."""
    import shared.session
    try:
        close = shared.session.option_expiry_at(expiry, schedule, index=index)
    except shared.session.ScheduleError:
        return None
    return max((close - at).total_seconds(), 60.0) / (365.0 * 24 * 3600)


def _jsonl(path: Path):
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)


def load_archive(folder: str | Path, symbol: str) -> dict:
    """{captured_at: {expiry: {"spot", "quote_time", "source", "quotes": [{strike, side, bid, ask, ltp, oi, volume}]}}}
    for one symbol from a day folder of market-data's archive (chain_snapshots / chain_rows .jsonl[.gz])."""
    folder = Path(folder)
    pick = lambda stem: next((p for p in (folder / f"{stem}.jsonl.gz", folder / f"{stem}.jsonl") if p.exists()), None)
    snaps = {}
    for s in _jsonl(pick("chain_snapshots")):
        if s.get("symbol") == symbol:
            snaps[s["snapshot_id"]] = s
    out: dict = defaultdict(dict)
    for sid, s in snaps.items():
        out[s["captured_at"]][s["expiry"]] = {"spot": s.get("spot"), "quote_time": s.get("quote_time"),
                                               "source": s.get("source"), "quotes": []}
    for r in _jsonl(pick("chain_rows")):
        s = snaps.get(r.get("snapshot_id"))
        if s is None:
            continue
        out[s["captured_at"]][s["expiry"]]["quotes"].append(
            {"strike": float(r["strike"]), "side": r["side"], "bid": r.get("bid"), "ask": r.get("ask"),
             "ltp": r.get("ltp"), "oi": r.get("oi"), "volume": r.get("volume")})
    return dict(out)


def snapshot_surface(chain: dict, at: datetime, *, rate: float, index: bool = True, schedule=None,
                     max_rel_spread: float = 0.10, min_oi: float = 500) -> dict:
    """The surface of one captured instant ({expiry: {"spot", "quotes"}}): per expiry and the term structure."""
    exps = {}
    for expiry, e in chain.items():
        t = years_to_expiry(at, date.fromisoformat(expiry), index=index, schedule=schedule)
        if t is None:
            exps[expiry] = {"state": "NOT ENOUGH DATA", "reason": "no expiry instant in the session schedule"}
            continue
        exps[expiry] = {**expiry_surface(e["quotes"], years=t, rate=rate, max_rel_spread=max_rel_spread,
                                         min_oi=min_oi), "spot": e.get("spot"), "source": e.get("source")}
    return {"label": LABEL, "at": at.isoformat(), "rate": rate, "expiries": exps, "term": term_structure(exps)}


# ── cache ───────────────────────────────────────────────────────────────────────────────────────────────────────
def cache_path(data_root: str | Path, day: str, symbol: str) -> Path:
    return Path(data_root) / "backtest" / "quant_surface" / day / f"{symbol}.json.gz"


def write_cache(data_root: str | Path, day: str, symbol: str, payload: dict) -> Path:
    """Write one (day, root) surface record atomically (temp file + replace); points are kept, raw quotes are not."""
    path = cache_path(data_root, day, symbol)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump({"format": FORMAT, "label": LABEL, "day": day, "symbol": symbol, **payload}, fh, default=str,
                  separators=(",", ":"))
    os.replace(tmp, path)
    return path


def read_cache(data_root: str | Path, day: str, symbol: str) -> dict | None:
    path = cache_path(data_root, day, symbol)
    if not path.exists():
        return None
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        data = json.load(fh)
    return data if data.get("format") == FORMAT else None
