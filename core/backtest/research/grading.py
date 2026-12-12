"""T-3433 (owner 13 Nov 2026: "make the adjustment and proper backtesting ... not asking you to hack anything"): the pieces the research
library's grader (``backtest.research_rules.tiers``, the one grader) uses to grade the way sound practice does. RESEARCH ONLY: a grade is a
label, never a gate on an alert (D-013). Method audit: local-data/reviews/2026-11-13-backtest-method-audit.md section C.

* ``effective_trials``: how many INDEPENDENT tries a rule family holds. The tries (every line x reading the detector declares) are clustered by
  the correlation of their daily net results (a day with no trade counts 0): average linkage on the correlation, cut where the average
  correlation between two groups falls below ``CLUSTER_CUT`` (0.5). The number of clusters is the family's effective number of trials. This is
  the simple form of the clustering Lopez de Prado and Lewis use for the Deflated Sharpe Ratio's trial count ("Detection of false investment
  strategies using unsupervised learning methods", Quantitative Finance 19(9), 2019, ONC); the 0.5 cut is a project convention, UNCALIBRATED.
* ``deflated``: the Deflated Sharpe Ratio (Bailey and Lopez de Prado 2014, J. Portfolio Management 40(5), 94-107, doi:10.3905/jpm.2014.40.5.094),
  the probability that the line's Sharpe beats the best of N unskilled tries, through ``strategy_lab.stats.deflated_sharpe`` (the one copy).
* ``hierarchical_bh``: false discovery rate over families of hypotheses (Benjamini and Bogomolov 2014, "Selective inference on multiple
  families of hypotheses", J. Royal Statistical Society B 76(1), 297-318): a Simes p per family, Benjamini-Hochberg across the families at q,
  then BH within each selected family at q x R / M (R families selected of M tested). Only scored lines enter: a line not scored yet is
  NOT SCORED YET, never a p of 1 and never a grade. For scale, Harvey, Liu and Zhu (2016, "... and the Cross-Section of Expected Returns",
  Review of Financial Studies 29(1), 5-68) set t > 3.0 for a new factor across the whole literature.
* ``option_cost_pct``: one ATM option round trip as % of the underlying, the instrument the owner is alerted on (C4): charges
  (``option_charges.round_trip``, the one formula, the trade date's fee schedule), the measured half-spread both sides (the friction table, Kite
  quotes) and theta over the hold, all in premium points and turned into underlying points at delta 0.5. The premium is the Brenner and
  Subrahmanyam ATM approximation, 0.4 x vol x spot x sqrt(T) (Financial Analysts Journal 44(5), 1988). Vol, days to expiry, lot and delta
  are stated assumptions (``OPTION_MODEL``, UNCALIBRATED), named on every figure.
"""
from __future__ import annotations

import hashlib
import inspect
import math
from datetime import date

from backtest.core.certify import dsr_threshold

CLUSTER_CUT = 0.5          # UNCALIBRATED project convention: two groups of tries merge while their average daily correlation is >= 0.5
DSR_MIN = dsr_threshold()  # C1(a): the Deflated Sharpe probability a PROVEN line must reach (T-4127: validation.yaml dsr_min)
OOS_T, OOS_DAYS = 2.0, 365  # C1(b): one untouched confirmation: forward t >= 2 with the development sign, over at least 12 months
COST_MULTIPLE = 1.5        # C1(c): net mean per trade >= 1.5 x the round trip of the instrument traded (audit C: 1.5-2x)
SHARDS = 7                 # C2: the library is cut into 7 shards, one run first each night, so every rule is scored within a week

# C4: the option the owner is alerted on, as a stated model. UNCALIBRATED: vol and days to expiry are typical values, not a measurement of
# any trade; the lot is the exchange lot of Nov 2026; delta 0.5 is the ATM convention the audit used. Each figure names this model.
OPTION_MODEL = {
    "NIFTY": {"vol": 0.13, "days_to_expiry": 3.5, "lot": 65},       # weekly expiry: on average 3.5 calendar days left
    "BANKNIFTY": {"vol": 0.15, "days_to_expiry": 15.0, "lot": 30},  # monthly expiry only since Nov 2024: on average 15 days left
    "STOCK": {"vol": 0.30, "days_to_expiry": 15.0, "notional": 500_000.0},   # monthly; quantity = Rs 5 lakh of the stock
}
DELTA = 0.5
SESSION_YEARS = 1 / 365    # a session counts one calendar day of decay (setup_tuning.theta_cost_r's convention)
OPTION_BASIS = ("option round trip (the instrument alerted): charges on the trade date's schedule + the measured half-spread both sides "
                "(friction table, Kite quotes) + theta over the hold less the convexity the trade's own move earns (the ATM option repriced "
                "by Black-Scholes, so a loss never exceeds the premium), the move read at delta 0.5; premium = 0.4 x vol x spot x sqrt(T) "
                "(Brenner and Subrahmanyam 1988); vol, days to expiry and lot UNCALIBRATED; a model price, not a traded option")


# ------------------------------------------------------------------------------------------------- moments of a daily series

def moments(per_day: list[float]) -> dict:
    """Per-day Sharpe (mean / sd, ddof 1), skew and raw kurtosis (population moment ratios, as in the paper's PSR) of a line's per-day
    means; {} with fewer than 3 days or no spread."""
    from strategy_lab.stats import return_moments
    got = return_moments(per_day)
    if got is None:
        return {}
    return {"sr": round(got["sharpe"], 6), "skew": round(got["skew"], 4), "kurt": round(got["kurtosis"], 4)}


# ------------------------------------------------------------------------------------------------- C1(a): effective trials

def _corr(series: list[dict], days: list[str]) -> list[list[float]]:
    """Pearson correlation of the tries' daily series (0 for a try that never varies)."""
    import numpy as np
    m = np.array([[float(s.get(d, 0.0)) for d in days] for s in series], dtype=float)
    m -= m.mean(axis=1, keepdims=True)
    norm = np.sqrt((m * m).sum(axis=1))
    ok = norm > 0
    m[ok] /= norm[ok][:, None]
    m[~ok] = 0.0
    return (m @ m.T).tolist()


def effective_trials(series: dict, cut: float = CLUSTER_CUT) -> dict:
    """{key: {day: net}} of every try of one family -> {"tries", "effective", "clusters" (lists of keys), "method"}. A try that never traded
    is a cluster of its own (it was tried; nothing ties it to another). Average linkage: the two groups with the highest average pairwise
    correlation merge while that average is >= ``cut``."""
    keys = sorted(series, key=str)
    if not keys:
        return {"tries": 0, "effective": 0, "clusters": [], "method": method_words(cut)}
    days = sorted(set().union(*(set(series[k]) for k in keys)))
    if len(days) < 3:
        return {"tries": len(keys), "effective": len(keys), "clusters": [[k] for k in keys], "method": method_words(cut)}
    import numpy as np
    n = len(keys)
    total = np.array(_corr([series[k] for k in keys], days), dtype=float)   # sums of pairwise correlation between groups
    size = np.ones(n)
    alive = np.ones(n, dtype=bool)
    groups = [[i] for i in range(n)]
    while alive.sum() > 1:
        avg = total / np.outer(size, size)
        avg[~alive, :] = -np.inf
        avg[:, ~alive] = -np.inf
        np.fill_diagonal(avg, -np.inf)
        a, b = divmod(int(np.argmax(avg)), n)
        if avg[a, b] < cut:
            break
        total[a, :] += total[b, :]
        total[:, a] += total[:, b]
        size[a] += size[b]
        alive[b] = False
        groups[a] += groups[b]
    clusters = [[keys[i] for i in sorted(groups[g])] for g in range(n) if alive[g]]
    return {"tries": len(keys), "effective": len(clusters), "clusters": clusters, "method": method_words(cut)}


def method_words(cut: float = CLUSTER_CUT) -> str:
    return (f"tries clustered by the correlation of their daily net results (average linkage, groups merge while their average correlation "
            f">= {cut:g}; UNCALIBRATED cut); one cluster = one independent trial (Lopez de Prado and Lewis 2019)")


def sharpe_variance(srs: list[float]) -> float:
    """The variance of the tries' per-day Sharpe estimates (the DSR's V[SR]); 0 with fewer than two."""
    v = [float(x) for x in srs if x is not None and math.isfinite(float(x))]
    if len(v) < 2:
        return 0.0
    mu = sum(v) / len(v)
    return sum((x - mu) ** 2 for x in v) / (len(v) - 1)


def deflated(block: dict, trials: int, sr_var: float) -> dict:
    """The Deflated Sharpe Ratio of one line (its ``all`` block): SR per day = t / sqrt(days) when the block has no ``sr`` (a block scored
    before T-3433: normal moments, said in ``moments``)."""
    from strategy_lab.stats import deflated_sharpe
    days, t = block.get("days") or block.get("n") or 0, block.get("t")
    sr = block.get("sr")
    if sr is None and t is not None and days:
        sr = float(t) / math.sqrt(days)
    if sr is None or not days:
        return {"state": "UNAVAILABLE", "reason": "no daily results", "trials": trials}
    measured = block.get("skew") is not None and block.get("kurt") is not None
    skew, kurt = (float(block["skew"]), float(block["kurt"])) if measured else (0.0, 3.0)
    got = deflated_sharpe(float(sr), int(days), skew, kurt, max(int(trials), 1), float(sr_var))
    return {**got, "moments": "measured" if measured else "normal assumed (scored before T-3433)"}


# ------------------------------------------------------------------------------------------------- C2: hierarchical BH

def simes(ps: list[float]) -> float:
    """Simes' combined p of one family: min over ranks j of m p_(j) / j."""
    v = sorted(1.0 if p is None else float(p) for p in ps)
    m = len(v)
    return min(1.0, min(m * p / (j + 1) for j, p in enumerate(v))) if v else 1.0


def hierarchical_bh(families: dict, q: float) -> dict:
    """{family: {line_key: p}} of SCORED lines -> {line_key: {"q", "family_p", "family_q", "selected", "level", "families", "selected_n"}}.
    ``q`` per line is the value compared with ``q``: the larger of its family's BH q across families and its BH q within the family x M / R,
    so a line passes (q <= the level) exactly when its family is selected and the line is selected inside it (Benjamini-Bogomolov 2014)."""
    from backtest.core.certify import bh_adjusted
    fams = {f: lines for f, lines in families.items() if lines}
    if not fams:
        return {}
    fam_p = {f: simes(list(lines.values())) for f, lines in fams.items()}
    fam_q = bh_adjusted(fam_p)
    m_fam = len(fams)
    selected = [f for f in fams if fam_q[f] <= q]
    r = len(selected)
    out = {}
    for f, lines in fams.items():
        within = bh_adjusted(lines)
        for key in lines:
            scaled = min(1.0, within[key] * m_fam / r) if r else 1.0
            out[key] = {"q": round(max(fam_q[f], scaled), 6), "family_p": round(fam_p[f], 6), "family_q": fam_q[f], "selected": f in selected,
                        "level": round(q * r / m_fam, 6) if r else 0.0, "families": m_fam, "selected_n": r}
    return out


# ------------------------------------------------------------------------------------------------- C2: shards

def shard_of(name: str) -> int:
    return int(hashlib.sha256(str(name).encode()).hexdigest()[:8], 16) % SHARDS


def shard_tonight(session: date) -> int:
    return session.toordinal() % SHARDS


# ------------------------------------------------------------------------------------------------- C4: the instrument alerted

def option_class(symbol: str) -> str:
    from option_charges import option_class as cls
    got = cls(symbol)
    return got if got in OPTION_MODEL else "STOCK"


def option_model_digest() -> str:
    """sha256 (16 hex) of the option round-trip model's source and constants: a saved development figure checked against it reruns when
    either changes (this module is outside a rule's own code digest)."""
    text = inspect.getsource(option_cost_pct) + repr((OPTION_MODEL, DELTA, SESSION_YEARS, OPTION_BASIS))
    return hashlib.sha256(text.replace("\r\n", "\n").encode()).hexdigest()[:16]


def option_cost_pct(symbol: str, spot: float, day: date, sessions_held: float, costs: dict, memo: dict | None = None,
                    move_pct: float | None = None) -> tuple[float, dict]:
    """(one ATM option round trip as % of the underlying, its parts in underlying points with what each rests on). The spread part is 0 and
    says UNMEASURED when the friction table has no figure for the class; charges UNAVAILABLE give nan (the trade is then left out, as the
    futures path leaves a trade it cannot price).

    ``move_pct``: the trade's own move of the underlying (its gross %, positive when it went the trade's way). The trade's gross is read
    at delta 0.5, so the option is credited for that move by REPRICING the ATM option (``shared.contracts.option_facts.bs_price``, same vol,
    rate 0) instead of charging theta alone (in expectation the two cancel when the move matches the implied vol). A bought option never
    loses more than its premium and never gains more than the underlying moved: until 12 Dec 2026 the credit was 0.5 x gamma x move^2,
    which is unbounded and turned a large move AGAINST the trade into a profit."""
    base = _option_base(symbol, spot, day, sessions_held, costs, memo)
    pct, parts = base
    if move_pct is None or not math.isfinite(pct):
        return base
    from shared.contracts.option_facts import bs_price
    model, s, m = OPTION_MODEL[option_class(symbol)], float(spot), float(move_pct) / 100
    t0, vol = model["days_to_expiry"] / 365, model["vol"]
    premium = bs_price(s, s, t0, vol, 0.0, "CE")
    change = bs_price(s * max(1 + m, 1e-9), s, t0, vol, 0.0, "CE") - premium   # the price effect of the move alone
    theta = parts["theta_pts"] * DELTA
    pnl = max(change - theta, -premium)   # the option's own result before charges and spread: never below the premium paid
    credit = (pnl + theta) / DELTA - m * s
    return pct - credit / s * 100, {**parts, "gamma_credit_pts": round(credit, 3)}


def _option_base(symbol: str, spot: float, day: date, sessions_held: float, costs: dict, memo: dict | None) -> tuple[float, dict]:
    key = (option_class(symbol), round(float(spot), -1), day, round(float(sessions_held), 2))
    if memo is not None and key in memo:
        return memo[key]
    from option_charges import friction_for, round_trip
    from backtest.research.costs import dated
    cls, s = key[0], float(spot)
    model = OPTION_MODEL[cls]
    t0 = model["days_to_expiry"] / 365
    premium = 0.4 * model["vol"] * s * math.sqrt(t0)
    qty = model.get("lot") or max(int(model["notional"] // s), 1)
    fee = round_trip(premium, premium, qty, dated(day, costs)[0])
    charges = float("nan") if fee is None else fee / qty
    cell = friction_for(symbol if cls == "STOCK" else cls, premium)
    half = None if not cell else cell.get("pct")
    spread = 0.0 if half is None else 2 * float(half) / 100 * premium
    t1 = max(t0 - float(sessions_held) * SESSION_YEARS, 1e-6)
    theta = 0.4 * model["vol"] * s * (math.sqrt(t0) - math.sqrt(t1))
    premium_points = charges + spread + theta
    pct = premium_points / DELTA / s * 100
    parts = {"charges_pts": round(charges / DELTA, 3), "spread_pts": round(spread / DELTA, 3), "theta_pts": round(theta / DELTA, 3),
             "premium": round(premium, 2), "spread": "measured" if half is not None else "UNMEASURED (no friction figure: not counted)",
             "held_sessions": sessions_held}
    out = (pct, parts)
    if memo is not None:
        memo[key] = out
    return out
