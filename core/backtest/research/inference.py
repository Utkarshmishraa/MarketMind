"""T-3444 / T-3445 (13 Nov 2026 full research run follow-up): the research library's inference on DAILY results and its MAIN baseline, a
matched random-entry control. RESEARCH ONLY: every figure is a label, never a gate on an alert (D-013). Pure functions, seeded RNG.

* ``daily_series`` / ``daily_inference`` (T-3445): a strategy's trades are aggregated to one net figure per session (the mean of that day's
  trades by default, the scale of ``research_rules.day_mean``; ``agg="sum"`` gives the day's total) and the t is taken on that series with a
  Newey-West HAC standard error (Newey and West 1987, Econometrica 55(3), 703-708; Bartlett kernel, lag by Newey and West 1994's rule
  floor(4 (T/100)^(2/9)), raised to the hold in sessions minus 1 so overlapping holds are covered) and a stationary block bootstrap
  (Politis and Romano 1994, JASA 89(428), 1303-1313; geometric blocks, mean length max(hold, T^(1/3))). Lag 0 with the T/(T-1) factor is
  exactly the day-clustered t the library used before. Independent sessions are reported beside trades; the per-trade t (every trade
  independent) stays as a diagnostic only. 470 trades on 60 sessions carry about 60 independent observations, not 470.
* ``matched_control`` (T-3444): the main baseline. For each of the strategy's trades, random entries are drawn from a pool of no-signal
  entries with the same side, hold, underlying, time-of-day bucket, market-type cell and volatility bucket (``MATCH_FIELDS``), so every draw
  has the strategy's number of trades with its exact mix. Over >= 1,000 seeded draws it reports the control distribution of the mean, the
  strategy's percentile in it, and the signal-minus-control mean with a paired stationary block-bootstrap 95 % interval over sessions (each
  replicate resamples sessions and takes one control draw, so both the market's and the draw's noise are in the interval). A stratum with no
  pool entry is relaxed in the order of ``RELAX`` (volatility, then time of day, then market cell); side, hold and underlying are never
  relaxed: a trade with no such entry is left out of both sides and counted as unmatched.
"""
from __future__ import annotations

import math
from collections import defaultdict

DRAWS = 1000            # T-3444: at least 1,000 seeded control draws
BOOT = 2000             # stationary bootstrap replicates
SEED = 20261113
LEVEL = 0.95
MATCH_FIELDS = ("side", "hold", "symbol", "tod_bucket", "cell", "vol_bucket")
RELAX = ("vol_bucket", "tod_bucket", "cell")       # dropped one by one, in this order, only when a stratum has no pool entry
# Time-of-day buckets in IST minutes from midnight; "open" is everything before the morning edge (the session open itself
# is shared.session's). Project convention, UNCALIBRATED.
TOD_EDGES = ((0, "open"), (10 * 60, "morning"), (12 * 60, "midday"), (14 * 60, "late"))

DAILY_BASIS = ("t on the DAILY net series (one figure a session): Newey-West HAC standard error (Bartlett kernel, lag = max(floor(4 (T/100)^(2/9)), "
               "hold - 1)); a stationary block bootstrap beside it; per-trade t is a diagnostic only (trades on one day are not independent)")
CONTROL_BASIS = ("matched random-entry control: for each trade a no-signal entry with the same side, hold, underlying, time-of-day bucket, "
                 "market-type cell and volatility bucket; {draws} seeded draws; signal minus control with a paired stationary block-bootstrap "
                 "{level:.0%} interval over sessions")


# ------------------------------------------------------------------------------------------------- buckets

def tod_bucket(minute_of_day: int | None) -> str:
    """IST minutes from midnight -> "open" / "morning" / "midday" / "late"; "day" for a day-candle entry (None)."""
    if minute_of_day is None:
        return "day"
    label = TOD_EDGES[0][1]
    for start, name in TOD_EDGES:
        if minute_of_day >= start:
            label = name
    return label


def vol_edges(values: list[float], buckets: int = 3) -> list[float]:
    """The cut points (quantiles) that split a volatility measure (e.g. the underlying's ATR % at entry, over the POOL) into ``buckets``."""
    v = sorted(float(x) for x in values if x is not None and math.isfinite(float(x)))
    if not v:
        return []
    return [v[min(len(v) - 1, int(len(v) * i / buckets))] for i in range(1, buckets)]


def vol_bucket(value: float | None, edges: list[float]) -> str:
    """``value`` -> "v0" (calmest) .. "vN"; "v?" when unknown."""
    if value is None or not math.isfinite(float(value)):
        return "v?"
    return f"v{sum(1 for e in edges if float(value) >= e)}"


# ------------------------------------------------------------------------------------------------- T-3445: daily inference

def daily_series(trades: list[dict], value: str = "net_pct", day: str = "signal_day", agg: str = "mean",
                 sessions: list[str] | None = None) -> list[tuple[str, float]]:
    """[(day, net)] sorted by day: the mean (``agg="mean"``) or the total (``"sum"``) of each day's finite trade values. With ``sessions``
    every listed session appears and a session with no trade counts 0 (only meaningful with ``"sum"``: a flat day earns nothing)."""
    per: dict = defaultdict(list)
    for t in trades:
        v = t.get(value)
        if v is not None and math.isfinite(float(v)):
            per[str(t[day])].append(float(v))
    fold = (lambda xs: sum(xs) / len(xs)) if agg == "mean" else sum
    out = {d: fold(xs) for d, xs in per.items()}
    if sessions is not None:
        out = {**{str(s): 0.0 for s in sessions}, **out}
    return sorted(out.items())


def per_trade_t(values: list[float]) -> float | None:
    """The naive t (every trade independent): the DIAGNOSTIC kept beside the daily t."""
    v = [float(x) for x in values if x is not None and math.isfinite(float(x))]
    n = len(v)
    if n < 2:
        return None
    mu = sum(v) / n
    sd = math.sqrt(sum((x - mu) ** 2 for x in v) / (n - 1))
    return round(mu / (sd / math.sqrt(n)), 4) if sd > 0 else None


def nw_lags(n: int, hold: int = 1) -> int:
    """Newey and West (1994)'s automatic rule floor(4 (n/100)^(2/9)), at least the hold in sessions minus 1 (overlap), below n."""
    if n < 2:
        return 0
    return max(0, min(n - 1, max(int(math.floor(4 * (n / 100.0) ** (2 / 9))), int(hold) - 1)))


def newey_west(series: list[float], lags: int | None = None, hold: int = 1) -> dict:
    """{"mean", "se", "t", "lags", "n"} of a daily series with a Bartlett-kernel HAC standard error and the n/(n-1) small-sample factor
    (lag 0 = the ordinary standard error of the mean, ddof 1). t is None with fewer than 3 days or no spread."""
    x = [float(v) for v in series]
    n = len(x)
    if n < 3:
        return {"n": n, "mean": (sum(x) / n if n else None), "se": None, "t": None, "lags": 0}
    lags = nw_lags(n, hold) if lags is None else max(0, min(int(lags), n - 1))
    mu = sum(x) / n
    e = [v - mu for v in x]
    s = sum(v * v for v in e) / n
    for k in range(1, lags + 1):
        w = 1.0 - k / (lags + 1.0)
        s += 2.0 * w * sum(e[i] * e[i - k] for i in range(k, n)) / n
    var = max(s, 0.0) * n / (n - 1) / n
    se = math.sqrt(var)
    return {"n": n, "mean": mu, "se": se, "t": (mu / se if se > 0 else None), "lags": lags}


def stationary_index_matrix(n: int, reps: int, mean_block: float, seed: int):
    """``reps`` x ``n`` stationary-bootstrap position draws (Politis and Romano 1994), seeded; vectorised over replicates."""
    import numpy as np
    rng = np.random.default_rng(seed)
    p = 1.0 / max(float(mean_block), 1.0)
    start = rng.integers(0, n, size=(reps, n))
    new = rng.random((reps, n)) < p
    new[:, 0] = True
    idx = np.empty((reps, n), dtype=np.int64)
    cur = start[:, 0].copy()
    idx[:, 0] = cur
    for i in range(1, n):
        cur = np.where(new[:, i], start[:, i], (cur + 1) % n)
        idx[:, i] = cur
    return idx


def default_block(n: int, hold: int = 1) -> float:
    return float(max(int(hold), round(n ** (1 / 3)), 1))


def stationary_bootstrap(series: list[float], reps: int = BOOT, mean_block: float | None = None, seed: int = SEED, hold: int = 1,
                         level: float = LEVEL) -> dict:
    """The daily mean's stationary-bootstrap interval, its bootstrap t (mean / bootstrap sd) and the one-sided p of a mean <= 0 (the
    centred replicates at or above the observed mean, (1 + k) / (1 + reps))."""
    import numpy as np
    x = np.asarray([float(v) for v in series], dtype=float)
    n = len(x)
    if n < 3:
        return {"n": n, "reps": reps, "seed": seed, "lo": None, "hi": None, "t": None, "p": None, "mean_block": None}
    block = default_block(n, hold) if mean_block is None else float(mean_block)
    means = x[stationary_index_matrix(n, reps, block, seed)].mean(axis=1)
    mu = float(x.mean())
    sd = float(means.std(ddof=1))
    lo, hi = np.quantile(means, [(1 - level) / 2, (1 + level) / 2])
    p = (1 + int(((means - mu) >= mu).sum())) / (1 + reps)
    return {"n": n, "reps": reps, "seed": seed, "mean_block": block, "lo": float(lo), "hi": float(hi),
            "t": (mu / sd if sd > 0 else None), "p": p}


def daily_inference(trades: list[dict], value: str = "net_pct", day: str = "signal_day", hold: int = 1, agg: str = "mean",
                    sessions: list[str] | None = None, boot: int = BOOT, seed: int = SEED, lags: int | None = None) -> dict:
    """One line's inference on its daily net series. ``t`` (the one the grader reads) is the HAC t; ``t_cluster`` the lag-0 (day-clustered)
    t; ``t_boot`` / ``boot_lo`` / ``boot_hi`` / ``boot_p`` the stationary bootstrap's (``boot=0`` skips it); ``t_trade`` the per-trade
    diagnostic. ``trades`` and ``sessions`` (independent days) are both reported."""
    vals = [float(t[value]) for t in trades if t.get(value) is not None and math.isfinite(float(t[value]))]
    ser = [v for _, v in daily_series(trades, value, day, agg, sessions)]
    nw = newey_west(ser, lags=lags, hold=hold)
    cl = newey_west(ser, lags=0)
    out = {"trades": len(vals), "sessions": len(ser), "daily_mean": None if nw["mean"] is None else round(nw["mean"], 6),
           "se": None if nw["se"] is None else round(nw["se"], 6), "t": None if nw["t"] is None else round(nw["t"], 4), "lags": nw["lags"],
           "t_cluster": None if cl["t"] is None else round(cl["t"], 4), "t_trade": per_trade_t(vals), "agg": agg, "basis": DAILY_BASIS}
    if boot:
        b = stationary_bootstrap(ser, reps=boot, seed=seed, hold=hold)
        out.update({"t_boot": None if b["t"] is None else round(b["t"], 4), "boot_lo": b["lo"], "boot_hi": b["hi"], "boot_p": b["p"],
                    "boot_block": b["mean_block"], "boot_reps": boot, "seed": seed})
    return out


# ------------------------------------------------------------------------------------------------- T-3444: matched random-entry control

def _key(t: dict, fields: tuple) -> tuple:
    return tuple(t.get(f) for f in fields)


def _strata(pool: list[dict], fields: tuple, value: str) -> dict:
    out: dict = defaultdict(list)
    for p in pool:
        v = p.get(value)
        if v is not None and math.isfinite(float(v)):
            out[_key(p, fields)].append(float(v))
    return out


def match_pools(trades: list[dict], pool: list[dict], fields: tuple = MATCH_FIELDS, relax: tuple = RELAX, value: str = "net_pct") -> dict:
    """Each trade's pool of control net values: its full stratum, else the stratum with the ``relax`` fields dropped one by one. Returns
    {"pools": [list | None per trade], "level": [fields used per trade], "unmatched": n, "relaxed": {dropped field: n}}."""
    levels = [tuple(fields)]
    cur = list(fields)
    for f in relax:
        if f in cur:
            cur.remove(f)
            levels.append(tuple(cur))
    strata = [_strata(pool, lv, value) for lv in levels]
    pools, used, relaxed, unmatched = [], [], defaultdict(int), 0
    for t in trades:
        got = None
        for i, lv in enumerate(levels):
            got = strata[i].get(_key(t, lv))
            if got:
                used.append(lv)
                if i:
                    relaxed[relax[i - 1] if i - 1 < len(relax) else str(i)] += 1
                break
        if not got:
            got = None
            used.append(None)
            unmatched += 1
        pools.append(got)
    return {"pools": pools, "level": used, "unmatched": unmatched, "relaxed": dict(relaxed)}


def matched_control(trades: list[dict], pool: list[dict], draws: int = DRAWS, seed: int = SEED, boot: int = BOOT, hold: int = 1,
                    fields: tuple = MATCH_FIELDS, relax: tuple = RELAX, value: str = "net_pct", day: str = "signal_day",
                    level: float = LEVEL, chunk: int = 4096) -> dict:
    """The strategy's ``trades`` against ``draws`` seeded matched random-entry samples from ``pool`` (no-signal entries carrying the same
    ``fields`` and a ``value``). Every trade and pool entry is a dict with ``fields``, ``value`` (net % after costs) and, for trades,
    ``day`` (the session). Returns signal mean, control mean (over draws), ``edge`` = signal minus control (trade-weighted), the paired
    stationary block-bootstrap interval of the edge over sessions, the control distribution's quantiles and the strategy's percentile in it,
    ``p_control`` = (1 + draws with a mean >= the signal's) / (1 + draws), with the matched, unmatched and relaxed counts."""
    import numpy as np
    m = match_pools(trades, pool, fields, relax, value)
    keep = [i for i, p in enumerate(m["pools"]) if p is not None and trades[i].get(value) is not None
            and math.isfinite(float(trades[i][value]))]
    base = {"trades": len(trades), "matched": len(keep), "unmatched": len(trades) - len(keep), "relaxed": m["relaxed"], "draws": draws,
            "seed": seed, "fields": list(fields), "basis": CONTROL_BASIS.format(draws=draws, level=level)}
    if len(keep) < 2:
        return {**base, "state": "UNAVAILABLE", "reason": "fewer than 2 trades with a matching no-signal entry"}
    days = sorted({str(trades[i][day]) for i in keep})
    col = {d: j for j, d in enumerate(days)}
    k = len(days)
    sig = np.zeros(k)
    cnt = np.zeros(k)
    for i in keep:
        sig[col[str(trades[i][day])]] += float(trades[i][value])
        cnt[col[str(trades[i][day])]] += 1
    # Control daily sums per draw: C[draw, day]. Trades are grouped by their pool (one stratum) and drawn in chunks, in a fixed order.
    rng = np.random.default_rng(seed)
    groups: dict = defaultdict(list)
    for i in keep:
        groups[id(m["pools"][i])].append(i)
    order = sorted(groups.values(), key=lambda ix: ix[0])
    ctrl = np.zeros((draws, k))
    pool_mean = np.zeros(len(trades))
    for ix in order:
        arr = np.asarray(m["pools"][ix[0]], dtype=float)
        pool_mean[ix] = arr.mean()
        cols = np.asarray([col[str(trades[i][day])] for i in ix], dtype=np.int64)
        for s in range(0, len(ix), chunk):
            c = cols[s:s + chunk]
            vals = arr[rng.integers(0, len(arr), size=(draws, len(c)))]
            np.add.at(ctrl, (slice(None), c), vals)
    n = float(cnt.sum())
    sig_mean = float(sig.sum() / n)
    draw_means = ctrl.sum(axis=1) / n
    ctrl_mean = float(draw_means.mean())
    edge = sig_mean - ctrl_mean
    # Paired stationary block bootstrap over sessions: each replicate resamples sessions and takes one control draw.
    reps = int(boot)
    lo = hi = boot_p = None
    block = default_block(k, hold)
    if reps and k >= 3:
        idx = stationary_index_matrix(k, reps, block, seed + 1)
        pick = np.random.default_rng(seed + 2).integers(0, draws, size=reps)
        num = sig[idx].sum(axis=1) - np.take_along_axis(ctrl[pick], idx, axis=1).sum(axis=1)
        den = cnt[idx].sum(axis=1)
        edges = num / den
        lo, hi = (float(v) for v in np.quantile(edges, [(1 - level) / 2, (1 + level) / 2]))
        boot_p = (1 + int(((edges - edge) >= edge).sum())) / (1 + reps)
    q = np.quantile(draw_means, [0.025, 0.5, 0.975])
    below = float((draw_means < sig_mean).sum() + 0.5 * (draw_means == sig_mean).sum())
    return {**base, "state": "OK", "sessions": k, "signal_mean": round(sig_mean, 6), "control_mean": round(ctrl_mean, 6),
            "edge": round(edge, 6), "edge_lo": None if lo is None else round(lo, 6), "edge_hi": None if hi is None else round(hi, 6),
            "edge_boot_p": boot_p, "boot_reps": reps, "boot_block": block,
            "control_q025": round(float(q[0]), 6), "control_q50": round(float(q[1]), 6), "control_q975": round(float(q[2]), 6),
            "percentile": round(100.0 * below / draws, 2), "p_control": (1 + int((draw_means >= sig_mean).sum())) / (1 + draws),
            "expected_control_mean": round(float(pool_mean[keep].mean()), 6)}
