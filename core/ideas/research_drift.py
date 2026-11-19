"""The research loop's drift step (split from ideas.research_loop, T-4133): live paper results against what the
research promised, per family, side and regime, with session-clustered means, a two-sided gap test and a
false-discovery control. RESEARCH / SIMULATED; logic role: pure functions of the units the caller passes, no I/O."""
from __future__ import annotations

import math
from statistics import NormalDist


def _r(value, digits=4):
    return None if value is None else round(value, digits)


# ── step 2: drift (live paper against what the research promised) ───────────────────────────────────────────────────
def cluster_mean(values: list[tuple[str, float]]) -> dict | None:
    """Mean per idea with a session-clustered standard error (CR1: k/(k-1) small-sample factor); se None under 2
    sessions."""
    n = len(values)
    if not n:
        return None
    mean = sum(v for _, v in values) / n
    resid: dict[str, float] = {}
    for s, v in values:
        resid[s] = resid.get(s, 0.0) + (v - mean)
    k = len(resid)
    se = math.sqrt(k / (k - 1) * sum(x * x for x in resid.values())) / n if k >= 2 else None
    return {"n": n, "sessions": k, "mean": round(mean, 4), "se": _r(se, 6)}


def gap_test(paper: dict, ref_mean: float, ref_se: float | None) -> dict:
    """Two-sided z test of paper mean - reference mean (independent samples, variances added)."""
    var = (paper["se"] or 0.0) ** 2 + (ref_se or 0.0) ** 2
    gap = paper["mean"] - ref_mean
    if var <= 0:
        return {"gap": round(gap, 4), "z": None, "p": None}
    z = gap / math.sqrt(var)
    return {"gap": round(gap, 4), "z": round(z, 3), "p": round(2 * (1 - NormalDist().cdf(abs(z))), 6)}


def _words(family: str, side: str, regime: str) -> str:
    name = f"{family.replace('_', ' ').lower().capitalize()} {side}"
    return name if regime == "ALL" else f"{name} in {regime.replace('_', ' ').lower()} markets"


def _amount(value: float, unit: str) -> str:
    from shared.contracts.money import rupees
    return f"{value:+.2f} R" if unit == "R" else rupees(value, signed=True)


def drift(paper_units: list[dict], replay_units: list[dict], backtest: dict, min_n: int, q: float,
          ci_level: float = 0.95) -> dict:
    """Per (family, side, regime) and (family, side, ALL): the paper record against the REPLAY of the same sessions
    (R) when it has ``min_n`` ideas there, else the backtest (net rupees per lot; regime-matched when available)."""
    from backtest.core.certify import benjamini_hochberg
    closed = [u for u in paper_units if u.get("triggered") and u.get("net_r") is not None]
    groups: dict[tuple, list[dict]] = {}
    for u in closed:
        for regime in ("ALL", u.get("regime") or "UNAVAILABLE"):
            groups.setdefault((u["family"], u["side"], regime), []).append(u)
    replay = [u for u in replay_units if u.get("triggered") and u.get("net_r") is not None]
    bt = {(f["family"], f["side"]): f for f in backtest.get("families") or []}
    zc = NormalDist().inv_cdf(0.5 + ci_level / 2)
    rows, tested = [], {}
    for (family, side, regime), group in sorted(groups.items()):
        sessions = {u["session"] for u in group}
        row = {"family": family, "side": side, "regime": regime, "paper_n": len(group), "sessions": len(sessions)}
        if len(group) < min_n:
            rows.append({**row, "status": "INSUFFICIENT_SAMPLE",
                         "sentence": f"{_words(family, side, regime)}: {len(group)} closed paper ideas, too few to "
                                     f"judge (needs {min_n})."})
            continue
        same = [u for u in replay if (u["family"], u["side"]) == (family, side) and u["session"] in sessions
                and (regime == "ALL" or (u.get("regime") or "UNAVAILABLE") == regime)]
        if len(same) >= min_n:
            unit, basis = "R", "REPLAY_SAME_SESSIONS"
            paper = cluster_mean([(u["session"], u["net_r"]) for u in group])
            ref = cluster_mean([(u["session"], u["net_r"]) for u in same])
            ref_mean, ref_se, ref_words = ref["mean"], ref["se"], f"the replay of the same {len(sessions)} sessions"
            ref_n = ref["n"]
        else:
            f = bt.get((family, side))
            rupees = [(u["session"], u["net_rupees"]) for u in group if u.get("net_rupees") is not None]
            if not f or f.get("expectancy_rs") is None or len(rupees) < min_n:
                rows.append({**row, "status": "NO_REFERENCE", "sentence":
                             f"{_words(family, side, regime)}: no replay of the same days and no backtest figure "
                             "to compare with."})
                continue
            unit = "rupees"
            paper = cluster_mean(rupees)
            ci = f.get("expectancy_ci")
            fam_se = (ci[1] - ci[0]) / (2 * zc) if ci and len(ci) == 2 and None not in ci else None
            reg = next((x for x in f.get("by_regime") or [] if x.get("regime") == regime), None)
            if regime != "ALL" and reg and reg.get("expectancy_rs") is not None and reg.get("trades"):
                basis, ref_mean, ref_n = "BACKTEST_REGIME", float(reg["expectancy_rs"]), int(reg["trades"])
                # the regime's own range is not stored: the family range scaled by sqrt(N_family / N_regime)
                ref_se = fam_se * math.sqrt(int(f["trades"]) / ref_n) if fam_se and f.get("trades") else None
                ref_words = "the backtest in the same market type"
            else:
                basis, ref_mean, ref_se, ref_n = "BACKTEST_FAMILY", float(f["expectancy_rs"]), fam_se, f.get("trades")
                ref_words = "the family's backtest" + ("" if regime == "ALL" else " (all market types)")
        test = gap_test(paper, ref_mean, ref_se)
        key = (family, side, regime)
        tested[key] = test["p"]
        rows.append({**row, "status": "TESTED", "basis": basis, "unit": unit, "paper": paper,
                     "reference": {"mean": round(ref_mean, 4), "se": _r(ref_se, 6), "n": ref_n, "words": ref_words},
                     **test, "reference_range_known": ref_se is not None, "_words": ref_words})
    significant = benjamini_hochberg(tested, q) if tested else set()
    for row in rows:
        if row["status"] != "TESTED":
            continue
        key = (row["family"], row["side"], row["regime"])
        row["significant"] = key in significant
        row["direction"] = "worse" if row["gap"] < 0 else "better" if row["gap"] > 0 else "same"
        unit, words = row["unit"], row.pop("_words")
        verdict = ("larger than chance explains" if row["significant"] else "within what chance explains")
        p = "p unknown" if row["p"] is None else f"p={row['p']:.3f}"
        note = "" if row["reference_range_known"] else " (the backtest's range is unknown: only the paper spread counted)"
        row["sentence"] = (f"{_words(row['family'], row['side'], row['regime'])}: live paper "
                           f"{_amount(row['paper']['mean'], unit)} per idea over {row['paper']['n']} ideas; {words} "
                           f"{_amount(row['reference']['mean'], unit)}. The gap ({_amount(row['gap'], unit)}) is "
                           f"{verdict} ({p}, {len(tested)} groups tested together){note}.")
    flagged = [r for r in rows if r.get("significant")]
    return {"rows": sorted(rows, key=lambda r: (not r.get("significant"), r["status"] != "TESTED", r["family"],
                                                r["side"], r["regime"] != "ALL", r["regime"])),
            "flagged": len(flagged), "tested": len(tested), "fdr_q": q, "min_n": min_n,
            "basis": ("live paper (PAPER_LIVE outcome records) against the REPLAY of the same sessions (rule version "
                      "current) when it has enough ideas there, else the modelled backtest (development sessions); "
                      "session-clustered errors, two-sided z, Benjamini-Hochberg across every group tested"),
            "headline": (f"{len(flagged)} idea group(s) live differ from what the research promised by more than "
                         "chance explains." if flagged else
                         "No idea group's live paper record differs from the research by more than chance explains."
                         if tested else "Not enough closed paper ideas in any group to compare yet.")}
