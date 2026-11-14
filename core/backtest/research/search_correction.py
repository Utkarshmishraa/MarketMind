"""T-3446 (owner's 13 Nov 2026 external review, three independent answers agree): the research library's GLOBAL search correction and its
evidence tiers. RESEARCH ONLY: every figure here is a label beside the existing grade. It never changes D-014's PROVEN rule (12-month
forward record) or any grade, and never blocks an alert (D-013); the owner reviews. Pure functions, seeded.

* ``reality_check``: White's Reality Check and Hansen's test for Superior Predictive Ability over the WHOLE search: every try (rule x line
  x reading) whose daily net development series is on file, against the benchmark "no trade" (0 a day). The statistic is the studentized
  max-t, T = max(0, max_k sqrt(n) dbar_k / omega_k). Its null distribution comes from ONE synchronized stationary block bootstrap of the
  sessions: the same resampled session indices for every try in a replicate (White 2000 section 2; Hansen 2005 section 2), so the
  dependence between tries is kept and the max is taken over tries resampled together. omega_k is the bootstrap standard deviation of
  sqrt(n) dbar*_k (Hansen 2005 allows a bootstrap estimate). Re-centring:
    White's RC   mu_k = dbar_k (every try at the least favourable null; non-studentized max, White 2000);
    Hansen SPA_c mu_k = dbar_k * 1{ sqrt(n) dbar_k / omega_k >= -sqrt(2 log log n) } (the consistent p: a clearly poor try is left at its
                 own mean, so it cannot inflate the null; Hansen 2005);
    Hansen SPA_l mu_k = max(dbar_k, 0) (the liberal bound) and SPA_u mu_k = dbar_k studentized (the conservative bound), shown beside.
  Each try also gets the single-step max-t test (its own t against the (1 - alpha) quantile of the SPA_c bootstrap max-t): a try that
  clears it beats the whole search at family-wise level alpha.
* Stationary bootstrap (Politis and Romano 1994): blocks of geometric length with mean ``mean_block``. The papers fix only the conditions
  (mean block -> infinity, mean block / n -> 0); the rule here is the one ``backtest.research.inference`` already uses, max(hold,
  round(n^(1/3))), the n^(1/3) rate of Politis and White 2004 (automatic block length). The rule is a project choice: UNCALIBRATED.
* ``benjamini_yekutieli``: false discovery rate under ANY dependence (Benjamini and Yekutieli 2001, Theorem 1.3): BH with q / c(m),
  c(m) = sum 1/i. Applied across the families: every scored primary line of every rule family in one set, with every registered line
  counted in m (an unscored line at p = 1).
* ``evidence_tier``: RESEARCH -> CONFIRMED -> HOLDOUT-PASSED -> PAPER-VALIDATED -> ROBUST, each needing the one before (``LADDER``):
    RESEARCH         a scored line;
    CONFIRMED        the whole-search SPA_c p <= alpha, the line's try clears the search's max-t critical value, and its BY q <= fdr_q;
    HOLDOUT-PASSED   a holdout read recorded for the rule in ``backtest.core.holdout_once`` (detail ``rule``, ``holdout_mean`` > 0,
                     ``holdout_t`` >= 2); the library itself never reads a holdout;
    PAPER-VALIDATED  the forward (paper) record: n >= 30, mean > 0, t >= 2;
    ROBUST           both development halves > 0, every neighbour reading > 0, net >= 1.5x the round trip of the instrument alerted.

Sources (retrieved 14 Nov 2026 from the Crossref records):
  White, H. (2000) "A Reality Check for Data Snooping", Econometrica 68(5), 1097-1126. https://doi.org/10.1111/1468-0262.00152
  Hansen, P. R. (2005) "A Test for Superior Predictive Ability", J. Business & Economic Statistics 23(4), 365-380.
      https://doi.org/10.1198/073500105000000063
  Politis, D. N. and Romano, J. P. (1994) "The Stationary Bootstrap", JASA 89(428), 1303-1313. https://doi.org/10.1080/01621459.1994.10476870
  Politis, D. N. and White, H. (2004) "Automatic Block-Length Selection for the Dependent Bootstrap", Econometric Reviews 23(1), 53-70.
      https://doi.org/10.1081/ETC-120028836
  Benjamini, Y. and Yekutieli, D. (2001) "The control of the false discovery rate in multiple testing under dependency", Annals of
      Statistics 29(4), 1165-1188. https://doi.org/10.1214/aos/1013699998
"""
from __future__ import annotations

import hashlib
import json
import math
import time as _time
from pathlib import Path

RESEARCH, CONFIRMED, HOLDOUT_PASSED, PAPER_VALIDATED, ROBUST = "RESEARCH", "CONFIRMED", "HOLDOUT-PASSED", "PAPER-VALIDATED", "ROBUST"
LADDER = (RESEARCH, CONFIRMED, HOLDOUT_PASSED, PAPER_VALIDATED, ROBUST)
CHUNK = 100                     # replicates per matrix product (memory: CHUNK x sessions counts)
DEFAULTS = {"bootstrap_reps": 1000, "seed": 20261114, "mean_block": "auto", "alpha": 0.05, "fdr_q": 0.10, "max_seconds": 300,
            "min_reps": 200, "min_sessions": 30}
SOURCES = ("White 2000 Econometrica 68(5) doi:10.1111/1468-0262.00152; Hansen 2005 JBES 23(4) doi:10.1198/073500105000000063; "
           "Politis and Romano 1994 JASA 89(428) doi:10.1080/01621459.1994.10476870; Politis and White 2004 Econometric Reviews 23(1) "
           "doi:10.1081/ETC-120028836; Benjamini and Yekutieli 2001 Ann. Statist. 29(4) doi:10.1214/aos/1013699998 (retrieved 14 Nov 2026)")
BASIS = ("whole-search correction (T-3446): Hansen SPA (consistent) and White's Reality Check, studentized max-t over every try with a "
         "daily series on file, one synchronized stationary block bootstrap of the sessions (the same resampled days for every try), "
         "seeded; Benjamini-Yekutieli FDR across the rule families. A label beside the grade: it never changes PROVEN (D-014) and never "
         "blocks an alert (D-013).")


def settings(validation: dict | None = None) -> dict:
    """``validation.yaml search_correction`` over the defaults (settings registry ``ops.search_correction``)."""
    if validation is None:
        from backtest.splits import load_validation
        validation = load_validation()
    return {**DEFAULTS, **((validation or {}).get("search_correction") or {})}


def block_length(n: int, rule, hold: int = 1) -> float:
    """The stationary bootstrap's mean block: ``auto`` = max(hold, round(n^(1/3)), 1) (backtest.research.inference.default_block), or a
    number."""
    if rule in (None, "auto"):
        from backtest.research.inference import default_block
        return default_block(n, hold)
    return float(max(float(rule), 1.0))


def align(series: dict) -> tuple[list, list[str], "object"]:
    """{try: {day: net}} -> (tries, days, K x n matrix); a day a try did not trade is 0 (the benchmark: no trade)."""
    import numpy as np
    keys = sorted(series, key=str)
    days = sorted(set().union(*(set(series[k]) for k in keys))) if keys else []
    pos = {d: i for i, d in enumerate(days)}
    x = np.zeros((len(keys), len(days)), dtype=float)
    for r, k in enumerate(keys):
        for d, v in series[k].items():
            if v is not None and math.isfinite(float(v)):
                x[r, pos[d]] = float(v)
    return keys, days, x


def _counts(n: int, reps: int, block: float, seed: int):
    """reps x n: how often each session appears in each synchronized replicate (Politis-Romano index draws, seeded)."""
    import numpy as np
    from backtest.research.inference import stationary_index_matrix
    idx = stationary_index_matrix(n, reps, block, seed)
    out = np.zeros((reps, n), dtype=float)
    np.add.at(out, (np.repeat(np.arange(reps), n), idx.ravel()), 1.0)
    return out


def reality_check(series: dict, *, reps: int = DEFAULTS["bootstrap_reps"], seed: int = DEFAULTS["seed"], mean_block="auto",
                  alpha: float = DEFAULTS["alpha"], hold: int = 1, max_seconds: float | None = None, min_reps: int = DEFAULTS["min_reps"],
                  min_sessions: int = DEFAULTS["min_sessions"]) -> dict:
    """White's RC, Hansen's SPA (consistent, lower, upper bounds) and the per-try single-step max-t over ``series`` {try: {day: net}}.
    Replicates run in chunks; ``max_seconds`` stops early (the p-values then rest on the replicates done, said in ``reps_done``; fewer
    than ``min_reps`` gives state PARTIAL and no verdict)."""
    import numpy as np
    keys, days, x = align(series)
    k, n = x.shape
    base = {"trials": k, "sessions": n, "reps_asked": int(reps), "seed": int(seed), "alpha": alpha, "basis": BASIS, "sources": SOURCES}
    if k == 0 or n < max(3, int(min_sessions)):
        return {**base, "state": "UNAVAILABLE", "reason": f"{k} tries over {n} sessions: too few for the bootstrap"}
    block = block_length(n, mean_block, hold)
    dbar = x.mean(axis=1)
    started = _time.monotonic()
    boot = []                      # chunks of reps x K bootstrap means
    done, chunk_seed = 0, int(seed)
    while done < reps:
        size = min(CHUNK, reps - done)
        c = _counts(n, size, block, chunk_seed)
        boot.append(c @ x.T / n)
        done += size
        chunk_seed += 1            # each chunk its own seeded stream: the whole run is reproducible from ``seed``
        if max_seconds is not None and _time.monotonic() - started > max_seconds:
            break
    means = np.vstack(boot)
    sn = math.sqrt(n)
    omega = (means * sn).std(axis=0, ddof=1)
    ok = omega > 0
    omega_safe = np.where(ok, omega, np.inf)   # a try that never varies has t 0 in every replicate
    t = np.where(ok, sn * dbar / omega_safe, 0.0)
    a_n = math.sqrt(2 * math.log(math.log(n))) if n > 15 else 0.0
    mu = {"rc": dbar, "spa_c": dbar * (t >= -a_n), "spa_l": np.maximum(dbar, 0.0)}
    stat = max(0.0, float(t.max()))
    rc_stat = max(0.0, float((sn * dbar).max()))

    def p_of(centre, studentized=True):
        z = sn * (means - centre[None, :])
        z = z / omega_safe[None, :] if studentized else z
        mx = np.maximum(z.max(axis=1), 0.0)
        return mx, float((1 + (mx >= (stat if studentized else rc_stat)).sum()) / (1 + len(mx)))

    spa_c, p_c = p_of(mu["spa_c"])
    _, p_l = p_of(mu["spa_l"])
    _, p_u = p_of(mu["rc"])           # SPA_u: every try centred at 0, studentized (the conservative bound)
    _, p_rc = p_of(mu["rc"], studentized=False)
    crit = float(np.quantile(spa_c, 1 - alpha))
    best = int(np.argmax(t))
    naive_t = _naive_t(x)
    state = "OK" if done >= min_reps else "PARTIAL"
    per = {str(keys[i]): {"t": round(float(t[i]), 4), "beats_search": bool(state == "OK" and t[i] > crit)} for i in range(k)}
    return {**base, "state": state, "reps_done": done, "mean_block": block, "block_rule": "auto: max(hold, round(n^(1/3)))"
            if mean_block in (None, "auto") else "fixed", "max_t": round(stat, 4), "best": str(keys[best]),
            "best_naive_t": round(float(naive_t[best]), 4), "max_naive_t": round(float(naive_t.max()), 4),
            "spa_p": round(p_c, 6), "spa_lower_p": round(p_l, 6), "spa_upper_p": round(p_u, 6), "white_rc_p": round(p_rc, 6),
            "critical_t": round(crit, 4), "significant": bool(state == "OK" and p_c <= alpha), "per_try": per,
            "seconds": round(_time.monotonic() - started, 2), "threshold": round(a_n, 4)}


def _naive_t(x):
    """Each try's ordinary t of its daily mean (ddof 1), as a researcher reading one try alone would: the figure the search inflates."""
    import numpy as np
    n = x.shape[1]
    sd = x.std(axis=1, ddof=1)
    return np.where(sd > 0, x.mean(axis=1) / np.where(sd > 0, sd, 1.0) * math.sqrt(n), 0.0)


def benjamini_yekutieli(pvals: dict, m: int | None = None) -> dict:
    """{key: p} -> {key: BY-adjusted q} (Benjamini and Yekutieli 2001: BH with c(m) = sum_{i<=m} 1/i), valid under any dependence.
    ``m``: the number of hypotheses when larger than ``pvals`` (registered but unscored lines, each at p = 1). A key with p None is
    counted at p = 1."""
    items = sorted(pvals.items(), key=lambda kv: (1.0 if kv[1] is None else float(kv[1]), str(kv[0])))
    total = max(len(items), int(m or 0))
    if not items:
        return {}
    c = sum(1.0 / i for i in range(1, total + 1))
    out, running = {}, 1.0
    for rank in range(len(items), 0, -1):
        key, p = items[rank - 1]
        running = min(running, min(1.0, (1.0 if p is None else float(p)) * total * c / rank))
        out[key] = round(running, 6)
    return out


def holdout_result(rule: str, line: str | None, rows: list[dict]) -> dict | None:
    """The newest holdout read recorded for ``rule`` (and ``line`` when the row names one) in the holdout_once ledger rows: a row whose
    ``detail`` names ``rule`` and carries ``holdout_mean`` and ``holdout_t``."""
    hits = [r for r in rows if (r.get("detail") or {}).get("rule") == rule
            and (r.get("detail") or {}).get("line") in (None, line) and (r.get("detail") or {}).get("holdout_t") is not None]
    return (sorted(hits, key=lambda r: str(r.get("spent_at") or r.get("read_on") or ""))[-1].get("detail")) if hits else None


def evidence_tier(*, search: dict | None, line_try: str, by_q: float | None, fdr_q: float, holdout: dict | None, forward: dict | None,
                  halves_positive: bool, neighbours_positive: bool, cost_ok: bool, min_n: int = 30, t_min: float = 2.0) -> dict:
    """The evidence ladder of one scored line: {"evidence_tier", "evidence_reasons" (the first rung not met, in words), "evidence_rungs"}.
    A label only."""
    s = search or {}
    per = (s.get("per_try") or {}).get(line_try) or {}
    f = forward or {}
    rungs = [
        (CONFIRMED, s.get("state") == "OK" and bool(s.get("significant")) and bool(per.get("beats_search")) and by_q is not None
         and by_q <= fdr_q,
         "not confirmed by the whole-search correction: " + (
             f"search correction {s.get('state', 'not run')}" if s.get("state") != "OK" else
             f"SPA p {s.get('spa_p')} > {s.get('alpha')}" if not s.get("significant") else
             "this line's try is not in the bootstrap (no daily series on file)" if not per else
             f"its t {per.get('t')} is below the search's critical t {s.get('critical_t')}" if not per.get("beats_search") else
             f"its BY q {by_q} > {fdr_q:g}")),
        (HOLDOUT_PASSED, bool(holdout) and (holdout.get("holdout_mean") or 0) > 0 and float(holdout.get("holdout_t") or 0) >= t_min,
         "no holdout read recorded for this rule (backtest.core.holdout_once)" if not holdout else
         f"holdout mean {holdout.get('holdout_mean')} / t {holdout.get('holdout_t')} below t {t_min:g} with a positive mean"),
        (PAPER_VALIDATED, (f.get("n") or 0) >= min_n and (f.get("mean") or 0) > 0 and float(f.get("t") or 0) >= t_min,
         f"paper (forward) record n {f.get('n') or 0}, mean {f.get('mean')}, t {f.get('t')}: needs n >= {min_n}, mean > 0, t >= {t_min:g}"),
        (ROBUST, halves_positive and neighbours_positive and cost_ok,
         "not robust: " + ", ".join(w for ok, w in ((halves_positive, "a development half <= 0"), (neighbours_positive, "a neighbour reading <= 0"),
                                                    (cost_ok, "net below 1.5x the traded round trip")) if not ok)),
    ]
    tier, reasons = RESEARCH, []
    for name, ok, words in rungs:
        if not ok:
            reasons.append(words)
            break
        tier = name
    return {"evidence_tier": tier, "evidence_reasons": reasons, "evidence_ladder": list(LADDER)}


def search_digest(parts: list, cfg: dict) -> str:
    """The cache key of one whole-search run: every try's series digest (or the rule's cached development key) and the settings."""
    return hashlib.sha256(json.dumps([parts, sorted(cfg.items())], default=str, sort_keys=True).encode()).hexdigest()[:16]


def run_cached(series: dict, parts: list, cfg: dict, cache: Path | None, hold: int = 1) -> dict:
    """``reality_check`` of ``series`` with ``cfg``, reused from ``cache`` when its key (``search_digest`` of ``parts``) is unchanged: a
    night whose library did not change spends no replicate (incremental on the trial ledger's tries)."""
    key = search_digest(parts, {k: v for k, v in cfg.items() if k != "max_seconds"})   # the time cap is no input of the result
    if cache is not None:
        try:
            kept = json.loads(Path(cache).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            kept = None
        if isinstance(kept, dict) and kept.get("key") == key and kept.get("state") == "OK":
            return {**kept, "reused": True}
    got = reality_check(series, reps=int(cfg["bootstrap_reps"]), seed=int(cfg["seed"]), mean_block=cfg["mean_block"],
                        alpha=float(cfg["alpha"]), hold=hold, max_seconds=cfg.get("max_seconds"), min_reps=int(cfg["min_reps"]),
                        min_sessions=int(cfg["min_sessions"]))
    got = {**got, "key": key, "reused": False}
    if cache is not None:
        Path(cache).parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(cache).with_suffix(".tmp")
        tmp.write_text(json.dumps(got, sort_keys=True, default=str), encoding="utf-8")
        tmp.replace(cache)
    return got
