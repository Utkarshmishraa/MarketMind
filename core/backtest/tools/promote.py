"""Parameter promotion gate (T-187, with the T-052 holdout). Never edits config — promotion is the user's decision.

A candidate parameter set is compared with the current ``config/ideas.yaml`` on the same sessions, labels and
costs (backtest/outcomes.py, config/costs.yaml):

1. sessions are split chronologically (backtest/splits.py): the most recent ``split.holdout_fraction`` are the
   untouched holdout; walk-forward folds use development sessions only;
2. development: net expectancy per trade and max drawdown (rupees, 1 lot) of the candidate vs current over all
   development sessions, plus the share of walk-forward test folds where the candidate is not worse;
3. holdout: one final check of the same two measures;
4. minimum samples from ``config/validation.yaml``.

Verdict: PROMOTE_CANDIDATE (every check passes), REJECT (a check fails), INSUFFICIENT_SAMPLE (too few sessions
or trades to judge). Writes ``promotion_<name>.json`` and ``.md`` under the reports home (backtest.paths.reports_dir).

Results come as two precomputed trade ledgers (scoreboard JSON or a list of {session, entry_at, net_rupees, outcome}):

    python -m backtest.tools.promote --baseline base.json --candidate cand.json --name stop044
"""
from __future__ import annotations

import argparse
import copy
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from backtest.paths import reports_dir
from backtest.splits import calibration_sessions, embargo_sessions, embargoed_split, load_validation, walk_forward
from backtest.tools.scoreboard import IST, equity_stats, load_configs

LABELLED = {"T1_BEFORE_STOP", "STOP_FIRST", "NEITHER"}
VERDICTS = ("PROMOTE_CANDIDATE", "REJECT", "INSUFFICIENT_SAMPLE")


# ── ledgers ───────────────────────────────────────────────────────────────────────────────────────────────────

def ledger_from(payload: Any, population: str = "notified") -> list[dict]:
    """Normalise a scoreboard report or a plain list into [{session, entry_at, net_rupees}] (labelled trades)."""
    rows = payload.get("trades", []) if isinstance(payload, dict) else payload
    out = []
    for t in rows:
        if t.get("system", "MIA") != "MIA" or t.get("outcome") not in LABELLED or t.get("net_rupees") is None:
            continue
        if population == "notified" and not t.get("notified", True):
            continue
        out.append({"session": str(t["session"]), "entry_at": str(t.get("entry_at") or t["session"]),
                    "net_rupees": float(t["net_rupees"])})
    return sorted(out, key=lambda t: t["entry_at"])


def _stats(ledger: list[dict], sessions: set[str]) -> dict:
    return equity_stats([t["net_rupees"] for t in ledger if t["session"] in sessions])


# ── verdict (pure) ────────────────────────────────────────────────────────────────────────────────────────────

def _better(cand: dict, base: dict, promo: dict) -> list[str]:
    """Reasons the candidate is worse than the baseline (empty = not worse)."""
    reasons = []
    gain = float(promo.get("min_expectancy_gain_rupees", 0.0))
    if cand["expectancy_rupees"] is None or base["expectancy_rupees"] is None:
        return ["no trades to compare"]
    if cand["expectancy_rupees"] < base["expectancy_rupees"] + gain:
        reasons.append(f"expectancy {cand['expectancy_rupees']} < current {base['expectancy_rupees']} + {gain}")
    tol = float(promo.get("max_drawdown_tolerance_rupees", 0.0))
    if cand["max_drawdown_rupees"] > base["max_drawdown_rupees"] + tol:
        reasons.append(f"max drawdown {cand['max_drawdown_rupees']} > current {base['max_drawdown_rupees']} + {tol}")
    return reasons


def evaluate(sessions: list[str], baseline: list[dict], candidate: list[dict], validation: dict) -> dict:
    """Split, walk-forward and holdout comparison with the verdict. Pure: no I/O."""
    split, minimum, promo = validation["split"], validation["minimum_sample"], validation["promotion"]
    split_result = embargoed_split(sessions, float(split["holdout_fraction"]), calibration_sessions(validation),
                                   embargo_sessions(validation))
    dev, gap, holdout = (split_result["development"], split_result["embargo"], split_result["holdout"])
    folds = walk_forward(dev, int(split["walk_forward_min_train"]), int(split["walk_forward_step"]),
                         exclude_holdout=False, embargo=split_result["embargo_sessions"])
    fold_rows = []
    for train, test in folds:
        b, c = _stats(baseline, set(test)), _stats(candidate, set(test))
        worse = _better(c, b, promo) if b["trades"] and c["trades"] else ["no trades in fold"]
        fold_rows.append({"train": [train[0], train[-1]], "test": test, "current": b, "candidate": c,
                          "candidate_not_worse": not worse, "reasons": worse})
    judged = [f for f in fold_rows if f["reasons"] != ["no trades in fold"]]
    win_share = round(sum(f["candidate_not_worse"] for f in judged) / len(judged), 3) if judged else None
    dev_b, dev_c = _stats(baseline, set(dev)), _stats(candidate, set(dev))
    hold_b, hold_c = _stats(baseline, set(holdout)), _stats(candidate, set(holdout))

    sample = []
    if len(sessions) < int(minimum["sessions"]):
        sample.append(f"{len(sessions)} sessions < minimum {minimum['sessions']}")
    for name, s in (("development current", dev_b), ("development candidate", dev_c)):
        if s["trades"] < int(minimum["development_trades"]):
            sample.append(f"{name}: {s['trades']} trades < {minimum['development_trades']}")
    for name, s in (("holdout current", hold_b), ("holdout candidate", hold_c)):
        if s["trades"] < int(minimum["holdout_trades"]):
            sample.append(f"{name}: {s['trades']} trades < {minimum['holdout_trades']}")
    if not judged:
        sample.append("no walk-forward fold with trades on both sides")

    reject = [f"development: {r}" for r in _better(dev_c, dev_b, promo)]
    reject += [f"holdout: {r}" for r in _better(hold_c, hold_b, promo)]
    if win_share is not None and win_share < float(promo["min_fold_win_share"]):
        reject.append(f"walk-forward: candidate not worse in {win_share} of folds < {promo['min_fold_win_share']}")
    verdict = "INSUFFICIENT_SAMPLE" if sample else ("REJECT" if reject else "PROMOTE_CANDIDATE")
    return {"verdict": verdict, "insufficient": sample, "reasons": reject,
            "split_rule": split_result["rule"], "embargo_sessions": gap,
            "embargo_length": split_result["embargo_sessions"],
            "development_sessions": dev, "holdout_sessions": holdout,
            "development": {"current": dev_b, "candidate": dev_c}, "holdout": {"current": hold_b, "candidate": hold_c},
            "walk_forward": {"folds": fold_rows, "candidate_not_worse_share": win_share}}


# ── overrides ──────────────────────────────────────────────────────────────────────────────

def deep_merge(base: dict, overrides: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (overrides or {}).items():
        out[key] = deep_merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


# ── report ────────────────────────────────────────────────────────────────────────────────────────────────────

def render(report: dict) -> str:
    r = report["result"]
    lines = [f"# Promotion check — {report['name']}", "",
             f"**Verdict: {r['verdict']}** — advisory only; config is never edited. Promotion is a manual user decision "
             "(LIQUIDE_PLAN.md principle 3).", "",
             f"- Mode: {report['mode']} · population: {report['population']} · sessions {len(report['sessions'])} "
             f"(development {len(r['development_sessions'])}, holdout {len(r['holdout_sessions'])})",
             f"- Holdout (untouched, T-052): {', '.join(r['holdout_sessions']) or 'none'}",
             f"- Config versions: {report['config_versions']}", ""]
    if r["insufficient"]:
        lines += ["Insufficient sample:"] + [f"- {x}" for x in r["insufficient"]] + [""]
    if r["reasons"]:
        lines += ["Candidate worse on:"] + [f"- {x}" for x in r["reasons"]] + [""]
    lines += ["| Period | Config | Trades | Net ₹ | Expectancy ₹ | Worst trade ₹ | Max DD ₹ |", "|---|---|---|---|---|---|---|"]
    for period in ("development", "holdout"):
        for who in ("current", "candidate"):
            s = r[period][who]
            lines.append(f"| {period} | {who} | {s['trades']} | {s['net_rupees']} | {s['expectancy_rupees']} | "
                         f"{s['worst_trade_rupees']} | {s['max_drawdown_rupees']} |")
    wf = r["walk_forward"]
    lines += ["", f"Walk-forward folds: {len(wf['folds'])} · candidate not worse in {wf['candidate_not_worse_share']} of judged folds"]
    if report.get("gaps"):
        lines += ["", "Gaps:"] + [f"- {g}" for g in report["gaps"]]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--name", default=None)
    parser.add_argument("--baseline", help="ledger/scoreboard JSON for the current config (mode A)")
    parser.add_argument("--candidate", help="ledger/scoreboard JSON for the candidate (mode A)")
    parser.add_argument("--sessions", nargs="*", help="sessions to judge (default: all sessions in the ledgers)")
    parser.add_argument("--population", choices=["notified", "all"], default="notified")
    parser.add_argument("--out", default=str(reports_dir()), help="default: backtest.paths.reports_dir()")
    args = parser.parse_args()
    cfg = load_configs()
    validation = load_validation()
    gaps: list[str] = []
    if not args.baseline or not args.candidate:
        parser.error("give --baseline and --candidate ledgers")
    baseline = ledger_from(json.loads(Path(args.baseline).read_text(encoding="utf-8")), args.population)
    candidate = ledger_from(json.loads(Path(args.candidate).read_text(encoding="utf-8")), args.population)
    sessions = sorted(set(args.sessions or []) or {t["session"] for t in baseline + candidate})
    mode = "ledgers"
    name = args.name or datetime.now(IST).strftime("%Y%m%d_%H%M")
    report = {"name": name, "generated_at": datetime.now(IST).isoformat(), "mode": mode, "population": args.population,
              "sessions": sessions, "config_versions": cfg["versions"], "validation": validation,
              "gaps": gaps,
              "result": evaluate(sessions, baseline, candidate, validation)}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"promotion_{name}.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    (out / f"promotion_{name}.md").write_text(render(report), encoding="utf-8")
    print(f"{report['result']['verdict']} — written {out / f'promotion_{name}'}.json and .md")


if __name__ == "__main__":
    main()
