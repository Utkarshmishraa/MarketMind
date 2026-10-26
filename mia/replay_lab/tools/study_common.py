"""Shared scoring for the pre-registered staged-option variant studies (T-1224, T-1228; REPLAY ONLY, report only).

A study names its variants (name -> function(candidate) -> trade row dict or a skip reason) BEFORE any run. This module
scores them on the target_exit_study candidates of each layer (REAL_OPTION and MODELLED never mixed):

* the development / held-out split is target_exit_study.split_for (config/validation.yaml holdout_fraction, looked-at
  sessions never held out). Held-out candidates are COUNTED only: no variant is run on them (the holdout stays
  untouched for a later promotion check);
* per variant on development: n, sessions, skipped, expectancy net Rs per lot with a session-bootstrap 95 % interval,
  net R, win rate, worst trade, total, max drawdown;
* paired against the first variant (the baseline) per baseline idea, a skipped idea counting as no trade (0): mean
  difference per idea with a session-bootstrap interval and a two-sided bootstrap p-value, Holm-adjusted across the
  other variants (T-1228: a filter or a cap is judged on what it skips too); the mean difference on the trades both
  made is shown beside it;
* for each variant, the baseline result of the trades it skips (what the skip avoided or missed);
* walk-forward: the development sessions in expanding-window folds (replay_lab.splits.walk_forward, min_train and the
  embargo from validation.yaml, the test windows cut into at most FOLDS blocks); no variant is fitted, so each fold
  is an out-of-sample test window and the report counts the folds where a variant beat the baseline.
"""
from __future__ import annotations

import random
from collections.abc import Callable

from replay_lab.tools.target_exit_study import (BOOTSTRAP, SEED, iter_candidates, max_drawdown, scan, session_bootstrap,
                                                split_for)

FOLDS = 4            # walk-forward test windows reported (descriptive, not tuned)


def _paired_bootstrap(diffs: dict[str, list[float]], samples: int = BOOTSTRAP, seed: int = SEED):
    """(mean, 95 % interval, two-sided p) of the per-trade difference, resampling whole sessions."""
    groups = [(sum(v), len(v)) for v in diffs.values() if v]
    n = sum(c for _, c in groups)
    if not n:
        return None, None, None
    mean = sum(s for s, _ in groups) / n
    if len(groups) < 2 or all(x == 0 for v in diffs.values() for x in v):
        return round(mean, 2), None, None     # T-1228: no difference at all has no interval or p (was p 0)
    rng, means = random.Random(seed), []
    for _ in range(samples):
        total = count = 0
        for _ in groups:
            s, c = groups[rng.randrange(len(groups))]
            total += s
            count += c
        means.append(total / count)
    means.sort()
    below, above = sum(1 for m in means if m <= 0) / samples, sum(1 for m in means if m >= 0) / samples
    p = min(1.0, 2 * min(below, above))
    return round(mean, 2), (round(means[int(0.025 * samples)], 2), round(means[int(0.975 * samples) - 1], 2)), round(p, 4)


def holm(pvalues: dict[str, float | None], prior: int = 0) -> dict[str, float | None]:
    """Holm step-down adjusted p-values (None stays None). ``prior`` (R-113): earlier trials of the same families whose
    p-values are not stored; they count in m and rank after these (none of them was significant)."""
    known = sorted((p, k) for k, p in pvalues.items() if p is not None)
    out: dict[str, float | None] = {k: None for k in pvalues}
    running, m = 0.0, len(known) + prior
    for i, (p, k) in enumerate(known):
        running = max(running, min(1.0, (m - i) * p))
        out[k] = round(running, 4)
    return out


def summary(rows: list[dict], skipped: dict[str, int]) -> dict:
    out = {"n": len(rows), "sessions": len({r["session"] for r in rows}), "skipped": dict(skipped)}
    if not rows:
        return out
    nets = [r["net"] for r in rows]
    ordered = [r["net"] for r in sorted(rows, key=lambda r: r["activated_at"])]
    out.update(exp_net=round(sum(nets) / len(nets), 1), ci_net=session_bootstrap(rows), exp_net_r=round(
        sum(r["net_r"] for r in rows) / len(rows), 3), win_rate=round(sum(n > 0 for n in nets) / len(nets), 3),
        worst=round(min(nets), 1), best=round(max(nets), 1), total=round(sum(nets), 1), max_dd=max_drawdown(ordered))
    wins, losses = [n for n in nets if n > 0], [-n for n in nets if n <= 0]
    mean_win = sum(wins) / len(wins) if wins else None
    mean_loss = sum(losses) / len(losses) if losses else None
    # T-1590: the win rate at which this payoff shape breaks even after costs (mean loss / (mean win + mean loss))
    out.update(mean_win=None if mean_win is None else round(mean_win, 1),
               mean_loss=None if mean_loss is None else round(mean_loss, 1),
               breakeven_win=round(mean_loss / (mean_win + mean_loss), 3) if mean_win and mean_loss is not None
               and mean_win + mean_loss > 0 else None)
    return out


def fold_blocks(dev: list[str]) -> list[list[str]]:
    """Test windows of the walk-forward folds over the development sessions, merged into at most FOLDS blocks."""
    from replay_lab.splits import load_validation, walk_forward
    split = load_validation()["split"]
    folds = walk_forward(dev, int(split["walk_forward_min_train"]), int(split.get("walk_forward_step", 1)),
                         exclude_holdout=False)
    tests = [s for _, test in folds for s in test]
    if not tests:
        return []
    size, extra = divmod(len(tests), FOLDS)     # sessions per block (a block size, not a percentile)
    size += bool(extra)
    return [tests[i:i + size] for i in range(0, len(tests), size)]


def run_layer(path, variants: dict[str, Callable]) -> dict:
    """Every variant on the development candidates of one layer file; held-out candidates only counted."""
    info = scan(path)
    dev, hold = split_for(info["sessions"])
    dev_set, hold_set = set(dev), set(hold)
    rows = {name: [] for name in variants}
    skipped = {name: {} for name in variants}
    skipped_keys = {name: [] for name in variants}
    held = 0
    for c in iter_candidates(path):
        session = c.session.isoformat()
        if session in hold_set:
            held += 1
            continue
        if session not in dev_set:
            continue
        for name, fn in variants.items():
            got = fn(c)
            key = f"{c.contract.tradingsymbol}|{c.activated_at.isoformat()}"
            if isinstance(got, str):
                skipped[name][got] = skipped[name].get(got, 0) + 1
                skipped_keys[name].append(key)
            else:
                rows[name].append({**got, "key": key})
    base_name = next(iter(variants))
    base = {r["key"]: r for r in rows[base_name]}
    blocks = fold_blocks(dev)
    result = {"layer": info["layer"], "candidates": info["n"], "development": dev, "held_out": hold,
              "held_out_candidates_not_run": held, "variants": {}}
    pvals = {}
    for name in variants:
        s = summary(rows[name], skipped[name])
        avoided = [base[k]["net"] for k in skipped_keys[name] if k in base]
        s.update(skipped_base_n=len(avoided), skipped_base_mean=round(sum(avoided) / len(avoided), 1) if avoided else None)
        if name != base_name:
            # per baseline idea: the variant's net, 0 when it skips the idea (no trade), minus the baseline's net
            mine = {r["key"]: r["net"] for r in rows[name]}
            diffs: dict[str, list[float]] = {}
            for key, b in base.items():
                diffs.setdefault(b["session"], []).append(mine.get(key, 0.0) - b["net"])
            mean, ci, p = _paired_bootstrap(diffs)
            common = [mine[k] - b["net"] for k, b in base.items() if k in mine]
            s.update(common_n=len(common), common_diff=round(sum(common) / len(common), 1) if common else None)
            per_fold = []
            for block in blocks:
                d = [x for sess in block for x in diffs.get(sess, [])]
                per_fold.append(round(sum(d) / len(d), 1) if d else None)
            s.update(paired_n=sum(len(v) for v in diffs.values()), diff=mean, diff_ci=ci, diff_p=p, folds=per_fold,
                     folds_better=sum(1 for x in per_fold if x is not None and x > 0),
                     folds_known=sum(1 for x in per_fold if x is not None))
            pvals[name] = p
        result["variants"][name] = s
    for name, p in holm(pvals).items():
        result["variants"][name]["diff_p_holm"] = p
    result["dev_candidates"] = len(rows[base_name]) + sum(skipped[base_name].values())
    result["folds"] = [[b[0], b[-1], len(b)] for b in blocks]
    return result


def _p(p) -> str:
    """A bootstrap p-value; 0 means none of the BOOTSTRAP resamples crossed zero."""
    return "-" if p is None else f"< {1 / BOOTSTRAP:.4f}" if p == 0 else f"{p:.3f}"


def _ci(ci) -> str:
    return f"{ci[0]:,.0f} to {ci[1]:,.0f}" if ci else "n/a"


def markdown(result: dict) -> str:
    """One layer's development table and paired-difference table."""
    v = result["variants"]
    base = next(iter(v))
    lines = [f"### {result['layer']}: development {result['development'][0]}..{result['development'][-1]} "
             f"({len(result['development'])} sessions, {result['dev_candidates']} candidates); held-out "
             f"{len(result['held_out'])} sessions ({result['held_out_candidates_not_run']} candidates, not run)", "",
             "| Variant | n | Sessions | Skipped | Skipped trades' baseline Rs/lot | Net Rs/lot [session 95 %] | Net R | "
             "Win rate | Worst Rs | Total Rs | Max DD Rs |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, s in v.items():
        if not s["n"]:
            lines.append(f"| {name} | 0 | 0 | {sum(s['skipped'].values())} |" + " - |" * 7)
            continue
        avoided = "-" if s["skipped_base_mean"] is None else f"{s['skipped_base_mean']:,.0f} ({s['skipped_base_n']})"
        lines.append(f"| {name} | {s['n']} | {s['sessions']} | {sum(s['skipped'].values())} | {avoided} | {s['exp_net']:,.0f} "
                     f"[{_ci(s['ci_net'])}] | {s['exp_net_r']:+.3f} | {s['win_rate'] * 100:.1f} % | {s['worst']:,.0f} | "
                     f"{s['total']:,.0f} | {s['max_dd']:,.0f} |")
    folds = ", ".join(f"{a}..{b} ({n})" for a, b, n in result["folds"]) or "none (too few sessions)"
    lines += ["", f"Paired against **{base}** per baseline idea (net Rs per lot; an idea the variant skips counts as no "
              f"trade, 0). Walk-forward test windows: {folds}.", "",
              "| Variant | Ideas | Difference Rs/idea [session 95 %] | p | p (Holm) | Per fold | Folds better | "
              "On trades both made (n) |",
              "|---|---|---|---|---|---|---|---|"]
    for name, s in v.items():
        if name == base or not s.get("paired_n"):
            continue
        per = ", ".join("-" if x is None else f"{x:+,.0f}" for x in s["folds"])
        both = "-" if s["common_diff"] is None else f"{s['common_diff']:+,.1f} ({s['common_n']})"
        lines.append(f"| {name} | {s['paired_n']} | {s['diff']:+,.1f} [{_ci(s['diff_ci'])}] | "
                     f"{_p(s['diff_p'])} | {_p(s['diff_p_holm'])} | "
                     f"{per} | {s['folds_better']} / {s['folds_known']} | {both} |")
    return "\n".join(lines)
