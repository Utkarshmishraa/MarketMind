"""The stored backtest trades as R-multiple tables and their honest summary figures (option buying study, owner 19 Nov 2026). RESEARCH ONLY.

Everything here reads rows the backtest already stored (``trades.jsonl``, one row per trade with its net, gross and cost rupees and its
initial risk) and turns them into R multiples: ``net_r`` = net rupees / initial risk rupees, ``gross_r`` = gross / risk (before costs),
``cost_r`` = cost / risk. A row without a positive initial risk has no R (``NON_POSITIVE_RISK``, T-4125) and is counted apart, never booked.
One bar basis: a MODELLED trade stored twice (5-minute and 1-minute replay of the same signal, T-4124) is read once, on the 5-minute basis.

Every figure says on how many trades it was measured; a cell below ``MIN_N`` trades gets no verdict (the figures stay, labelled). Intervals are
the session-clustered stationary bootstrap of ``backtest.quant.resample`` (one bootstrap). The deflated Sharpe ratio is the repo's one copy
(``strategy_lab.stats``): per-session summed R, against N = 1 (not deflated) and the stated number of trials. UNCALIBRATED: the thresholds.
"""
from __future__ import annotations

import gzip
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np

from backtest.quant import resample
from strategy_lab.stats import deflated_sharpe_from_returns

MIN_N = 300           # UNCALIBRATED: below this trades no verdict
MIN_SESSIONS = 60     # UNCALIBRATED
REPS = 500
SEED = 20261119
TOP_SHARE = 0.05      # the tail: the best 5 % of trades
OPTION_LAYERS = ("MODELLED", "REAL_OPTION")
LABEL = "measured on N trades of the stored 18 Nov 2026 backtest build; UNCALIBRATED; a MODELLED premium is a Black-Scholes estimate, not a market price"


def read_rows(path: str | Path) -> list[dict]:
    """Rows of a jsonl file, gzip when the name ends in .gz."""
    path = Path(path)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def one_basis(rows: Iterable[dict]) -> list[dict]:
    """T-4124: a MODELLED signal replayed on both bar bases is stored twice; keep the 5-minute row only. Other layers are unchanged."""
    return [r for r in rows if not (r.get("layer") == "MODELLED" and r.get("interval") not in (None, "5minute"))]


def with_r(row: dict) -> dict | None:
    """``row`` plus ``net_r``, ``gross_r``, ``cost_r``, ``slip_r``; None for a row with no positive initial risk or no net."""
    risk, net = row.get("risk_rupees"), row.get("net_rupees")
    if not risk or risk <= 0 or net is None:
        return None
    gross, cost, slip = row.get("gross_rupees"), row.get("cost_rupees"), row.get("slippage_rupees")
    entry, qty = row.get("entry"), row.get("quantity")
    return {**row, "net_r": net / risk, "gross_r": (gross / risk if gross is not None else None),
            "cost_r": (cost / risk if cost is not None else None), "slip_r": (slip / risk if slip is not None else None),
            # the risk as a share of the premium paid: net % of the premium = net R x risk_frac x 100
            "risk_frac": (risk / (entry * qty) if entry and qty and entry > 0 and qty > 0 else None)}


def r_rows(rows: Iterable[dict]) -> tuple[list[dict], int]:
    """(rows with R, count of rows dropped for no positive risk)."""
    out, dropped = [], 0
    for r in rows:
        got = with_r(r)
        if got is None:
            dropped += 1
        else:
            out.append(got)
    return out, dropped


def cell_name(row: dict) -> str:
    return f"{row['family']}|{row['layer']}|{row['side']}"


def group(rows: Iterable[dict], key=cell_name) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        out[key(r)].append(r)
    return dict(out)


def _round(value, digits=4):
    return None if value is None or (isinstance(value, float) and not math.isfinite(value)) else round(float(value), digits)


def max_drawdown(values: Sequence[float]) -> float:
    """Largest peak-to-trough fall of the running sum of ``values`` (in R), the peak at least the start (0)."""
    peak = run = worst = 0.0
    for v in values:
        run += v
        peak = max(peak, run)
        worst = max(worst, peak - run)
    return worst


def ordered(rows: Sequence[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: (r.get("entry_at") or r.get("session") or "", r.get("symbol") or ""))


def mean_interval(values: Sequence[float], sessions: Sequence[str], reps: int = REPS, seed: int = SEED) -> tuple[float | None, float | None]:
    """95 % session-clustered bootstrap interval of the pooled mean."""
    if len(values) < 3:
        return None, None
    means, _ = resample.cluster_means(values, sessions, reps=reps, seed=seed)
    if not len(means):
        return None, None
    lo, hi = np.quantile(means, [0.025, 0.975])
    return float(lo), float(hi)


def tail_share(values: Sequence[float], share: float = TOP_SHARE) -> dict:
    """The asymmetric-payoff view: how much of the winning R the best ``share`` of trades make."""
    v = np.sort(np.asarray(values, dtype=float))[::-1]
    k = max(1, int(math.ceil(len(v) * share)))
    wins = float(v[v > 0].sum())
    top = float(v[:k].sum())
    net = float(v.sum())
    return {"top_k": k, "top_sum_r": _round(top), "net_sum_r": _round(net),
            "share_of_winning_r": _round(top / wins) if wins > 0 else None,
            "top_over_net": _round(top / net) if net > 0 else None,
            "net_without_top": _round(net - top)}


def distribution(values: Sequence[float]) -> dict:
    v = np.asarray(values, dtype=float)
    q = np.quantile(v, [0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99])
    return {"p01": _round(q[0]), "p05": _round(q[1]), "p25": _round(q[2]), "median": _round(q[3]), "p75": _round(q[4]),
            "p95": _round(q[5]), "p99": _round(q[6]), "min": _round(v.min()), "max": _round(v.max()),
            "skew": _round(float(((v - v.mean()) ** 3).mean() / (v.std() ** 3))) if v.std() > 0 else None}


def dsr(rows: Sequence[dict], trials: int) -> dict:
    """Deflated Sharpe of the per-session summed net R against ``trials`` tried (the null Sharpe variance 1/T, the unskilled trial's sampling
    variance, as certify.dsr_block uses when no trial Sharpes are known)."""
    by: dict[str, float] = defaultdict(float)
    for r in rows:
        by[r["session"]] += r["net_r"]
    series = [by[k] for k in sorted(by)]
    if len(series) < 3:
        return {"state": "UNAVAILABLE", "reason": f"{len(series)} sessions"}
    got = deflated_sharpe_from_returns(series, max(int(trials), 1), 1.0 / len(series))
    return {"state": got.get("state"), "dsr": got.get("dsr"), "sharpe_per_session": got.get("sharpe"), "sr0": got.get("sr0"),
            "trials": max(int(trials), 1), "sessions": len(series), "variance_basis": "null 1/T"}


def summarise(rows: Sequence[dict], *, trials: int = 1, reps: int = REPS, seed: int = SEED) -> dict:
    """The figures of one cell. ``rows`` carry ``net_r`` (see :func:`r_rows`)."""
    n = len(rows)
    out: dict = {"n": n, "label": LABEL}
    if n == 0:
        return {**out, "state": "EMPTY"}
    rows = ordered(rows)
    net = np.array([r["net_r"] for r in rows])
    sessions = [r["session"] for r in rows]
    n_sessions = len(set(sessions))
    out.update(sessions=n_sessions, first=rows[0]["session"], last=rows[-1]["session"])
    wins, losses = net[net > 0], net[net <= 0]
    lo, hi = mean_interval(net, sessions, reps, seed)
    out.update(mean_net_r=_round(net.mean()), ci_low=_round(lo), ci_high=_round(hi), median_net_r=_round(np.median(net)),
               win_pct=_round(100.0 * len(wins) / n, 2),
               profit_factor=_round(wins.sum() / -losses.sum()) if losses.sum() < 0 else None,
               avg_win_r=_round(wins.mean()) if len(wins) else None, avg_loss_r=_round(losses.mean()) if len(losses) else None,
               max_drawdown_r=_round(max_drawdown(net)), dsr_not_deflated=dsr(rows, 1), dsr_deflated=dsr(rows, trials))
    gross = [r["gross_r"] for r in rows if r.get("gross_r") is not None]
    cost = [r["cost_r"] for r in rows if r.get("cost_r") is not None]
    out["mean_gross_r"] = _round(np.mean(gross)) if gross else None
    out["mean_cost_r"] = _round(np.mean(cost)) if cost else None
    out["state"] = "OK" if n >= MIN_N and n_sessions >= MIN_SESSIONS else "INSUFFICIENT_SAMPLE"
    if out["state"] != "OK":
        out["reason"] = f"{n} trades over {n_sessions} sessions; minimum {MIN_N} trades over {MIN_SESSIONS} sessions: no verdict"
    return out


def split_at(rows: Sequence[dict], holdout_from: str) -> tuple[list[dict], list[dict]]:
    """(development, holdout) by session date; the stored build's global calendar split starts the holdout at 2024-08-29 (stats.json split)."""
    return [r for r in rows if r["session"] < holdout_from], [r for r in rows if r["session"] >= holdout_from]


def breakeven(rows: Sequence[dict]) -> dict:
    """The win rate that makes net R zero given the cell's own average win and loss (net and gross), against the win rate it has."""
    def one(key: str) -> dict:
        vals = np.array([r[key] for r in rows if r.get(key) is not None])
        if not len(vals):
            return {}
        win, loss = vals[vals > 0], vals[vals <= 0]
        if not len(win) or not len(loss) or loss.mean() >= 0:
            return {}
        return {"win_pct": _round(100.0 * len(win) / len(vals), 2), "avg_win_r": _round(win.mean()), "avg_loss_r": _round(loss.mean()),
                "breakeven_win_pct": _round(100.0 * -loss.mean() / (win.mean() - loss.mean()), 2)}
    return {"net": one("net_r"), "gross": one("gross_r")}


def cost_split(rows: Sequence[dict]) -> dict:
    """Signal quality versus cost drag per trade, in R: gross R (the signal before any cost), the cost per trade (slippage and the rest, both
    inside the stored cost), and the net. ``charges_r`` = cost - slippage (taxes, brokerage, exchange fees)."""
    ok = [r for r in rows if r.get("gross_r") is not None and r.get("cost_r") is not None]
    if not ok:
        return {"n": 0}
    g = np.array([r["gross_r"] for r in ok])
    c = np.array([r["cost_r"] for r in ok])
    s = np.array([r["slip_r"] if r.get("slip_r") is not None else 0.0 for r in ok])
    sessions = [r["session"] for r in ok]
    lo, hi = mean_interval(g, sessions)
    return {"n": len(ok), "gross_r": _round(g.mean()), "gross_ci_low": _round(lo), "gross_ci_high": _round(hi),
            "cost_r": _round(c.mean()), "slippage_r": _round(s.mean()), "charges_r": _round((c - s).mean()), "net_r": _round((g - c).mean()),
            "cost_share_of_gross_win": _round(float(c.mean() / g[g > 0].mean())) if (g > 0).any() else None}


def session_icc(rows: Sequence[dict], key: str = "net_r") -> dict:
    """How much of the variance of ``key`` is shared by the trades of one session (one-way ANOVA intra-class correlation) and the effective number
    of independent trades that leaves: trades of one day are not independent (one market move drives them), so ``n`` overstates the evidence.
    ``design_effect`` = 1 + (mean sessions size - 1) x ICC; ``effective_n`` = n / design_effect."""
    by: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        if r.get(key) is not None:
            by[r["session"]].append(float(r[key]))
    n = sum(len(v) for v in by.values())
    k = len(by)
    if k < 3 or n <= k:
        return {"n": n, "sessions": k, "icc": None}
    grand = sum(sum(v) for v in by.values()) / n
    ssb = sum(len(v) * (sum(v) / len(v) - grand) ** 2 for v in by.values())
    ssw = sum(sum((x - sum(v) / len(v)) ** 2 for x in v) for v in by.values())
    msb, msw = ssb / (k - 1), ssw / (n - k)
    n0 = (n - sum(len(v) ** 2 for v in by.values()) / n) / (k - 1)
    icc = (msb - msw) / (msb + (n0 - 1) * msw) if msb + (n0 - 1) * msw > 0 else None
    if icc is None:
        return {"n": n, "sessions": k, "icc": None}
    icc = max(icc, 0.0)
    deff = 1.0 + (n / k - 1.0) * icc
    return {"n": n, "sessions": k, "trades_per_session": _round(n / k, 2), "icc": _round(icc), "design_effect": _round(deff), "effective_n": _round(n / deff, 1)}
