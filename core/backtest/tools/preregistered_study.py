"""T-2736: score a PRE-REGISTERED backtest study: development folds for every registered rule set, the holdout ONCE.

The pre-registration (a JSON file written and committed BEFORE any holdout row is read; T-1155) fixes: the families,
the layer, the rule sets (each a trades file produced by the engine re-run with that exact configuration), the
development window and the holdout start, the walk-forward fold size and embargo, the objective, the prior trial count
and Sharpe variance for the Deflated Sharpe Ratio, and the success bar. This tool only reads trades files; no engine,
no setting, no live value. Holdout rows are dropped while reading unless ``--holdout`` is given, and ``--holdout``
works ONCE per pre-registration digest (``<out>/holdout_spent_<digest>.json``; a second call is REFUSED_SPENT_HOLDOUT).

Per family and rule set it reports: trades, T1 rate (the same-day T1-or-stop label), mean net R per trade after costs
(the certified managed exit, validation.yaml labelling.certify_exit; the t1_or_stop label next to it), mean net R per
SESSION (the honest unit: a session's trades are one correlated bet), the yearly walk-forward test folds (per-trade and
per-session R, positive share, worst fold), the session-clustered t, the Deflated Sharpe Ratio (Bailey & Lopez de
Prado 2014, strategy_lab.stats) with every trial counted, and the PBO (CSCV) across the registered rule sets.

    python -m backtest.tools.preregistered_study --prereg P.json --trades NAME=FILE ... --out OUT [--holdout]
    python -m backtest.tools.preregistered_study --prereg P.json --register <ticket> --evaluated-at <day> [--digest K]
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import NormalDist

REFUSED_SPENT_HOLDOUT = "REFUSED_SPENT_HOLDOUT"


def digest(path: Path) -> str:
    from backtest.core.holdout_once import digest as normalised   # T-2968: one digest, line endings normalised
    return normalised(path)


def r_of(row: dict, exit_policy: str) -> float | None:
    """Net R after costs of one trade under ``exit_policy`` (managed_exit | t1_or_stop)."""
    if exit_policy == "managed_exit":
        return (row.get("managed_exit") or {}).get("net_r_multiple")
    net, risk = row.get("net_rupees"), row.get("risk_rupees")
    return net / risk if net is not None and risk else None


def read_rows(path: Path, prereg: dict, holdout: bool) -> tuple[list[dict], int]:
    """The registered layer's rows of the registered families inside development (and the holdout when asked).
    Returns (rows, holdout rows dropped)."""
    layer, interval = prereg["layer"].split("|")
    families = {(f, s) for f, s in prereg["families"]}
    dev_from, dev_to, hold_from = prereg["development"][0], prereg["development"][1], prereg["holdout_from"]
    rows, dropped = [], 0
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            r = json.loads(line)
            if (r.get("layer"), r.get("interval")) != (layer, interval) or (r.get("family"), r.get("side")) not in families:
                continue
            day = r["session"]
            if day >= hold_from:
                if not holdout:
                    dropped += 1
                    continue
                r["_part"] = "holdout"
            elif dev_from <= day <= dev_to:
                r["_part"] = "development"
            else:
                continue
            rows.append(r)
    return rows, dropped


def folds(dev_sessions: list[str], fold_sessions: int, embargo: int) -> dict[str, str]:
    from backtest.tools.param_search import folds_of
    return folds_of(dev_sessions, fold_sessions, embargo)


def session_t(series: list[float]) -> dict:
    from backtest.tools.param_search import moments
    m = moments(series)
    sharpe = m["mean"] / m["sd"] if m.get("sd") else None
    t = sharpe * math.sqrt(m["n"]) if sharpe is not None else None
    return {**m, "sharpe": sharpe, "t": round(t, 2) if t is not None else None,
            "p": round(1 - NormalDist().cdf(t), 5) if t is not None else None}


def summarise(rows: list[dict], policy: str) -> dict:
    """n, T1 rate, mean R per trade (policy and t1_or_stop), mean R per session, session t."""
    rs = [(r, r_of(r, policy)) for r in rows]
    rs = [(r, x) for r, x in rs if x is not None]
    if not rs:
        return {"n": 0}
    by_session: dict[str, list[float]] = defaultdict(list)
    for r, x in rs:
        by_session[r["session"]].append(x)
    series = [sum(v) / len(v) for _, v in sorted(by_session.items())]
    simple = [x for x in (r_of(r, "t1_or_stop") for r, _ in rs) if x is not None]
    return {"n": len(rs), "sessions": len(series),
            "t1_rate": round(sum(1 for r, _ in rs if r.get("outcome") == "T1_BEFORE_STOP") / len(rs), 4),
            "mean_r_trade": round(sum(x for _, x in rs) / len(rs), 4),
            "mean_r_trade_t1_or_stop": round(sum(simple) / len(simple), 4) if simple else None,
            "mean_r_session": round(sum(series) / len(series), 4),
            "session_t": session_t(series)}


def score(prereg_path: Path, trades: dict[str, Path], out: Path, holdout: bool = False) -> dict:
    from strategy_lab.stats import deflated_sharpe, pbo_cscv
    prereg = json.loads(Path(prereg_path).read_text(encoding="utf-8"))
    key = digest(prereg_path)
    out.mkdir(parents=True, exist_ok=True)
    from backtest.core.holdout_once import marker as spent_marker   # T-2968: also the committed ledger
    marker = spent_marker(prereg_path, out)
    if holdout and marker.exists():
        return {"status": REFUSED_SPENT_HOLDOUT, "prereg": key, "spent": json.loads(marker.read_text(encoding="utf-8"))}
    registered = set(prereg["rule_sets"])
    missing = registered - set(trades)
    if missing:
        raise ValueError(f"every registered rule set needs its trades file: missing {sorted(missing)}")
    policy = prereg["objective"]["exit_policy"]
    data, dropped = {}, {}
    for name, path in trades.items():
        data[name], dropped[name] = read_rows(path, prereg, holdout and name in registered)
    dev_sessions = sorted({r["session"] for rows in data.values() for r in rows if r["_part"] == "development"})
    block = folds(dev_sessions, int(prereg["folds"]["fold_sessions"]), int(prereg["folds"]["embargo_sessions"]))
    trials = int(prereg["prior_trials"]) + len(registered)
    report = {"prereg": key, "prereg_file": str(prereg_path), "generated_at": datetime.now(timezone.utc).isoformat(),
              "holdout_scored": holdout, "holdout_rows_dropped": dropped, "trials_counted": trials, "families": {}}
    for family, side in prereg["families"]:
        fam = {}
        matrix = {}
        for name, rows in data.items():
            mine = [r for r in rows if (r["family"], r["side"]) == (family, side)]
            dev = [r for r in mine if r["_part"] == "development"]
            per_fold: dict[str, list[float]] = defaultdict(list)
            per_fold_session: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
            test_series: dict[str, list[float]] = defaultdict(list)
            for r in dev:
                x = r_of(r, policy)
                b = block.get(r["session"], "gap")
                if x is None or not b.startswith("f"):
                    continue
                per_fold[b].append(x)
                per_fold_session[b][r["session"]].append(x)
                test_series[r["session"]].append(x)
            fold_r = {f: round(sum(v) / len(v), 4) for f, v in sorted(per_fold.items(), key=lambda kv: int(kv[0][1:]))}
            fold_s = {f: round(sum(sum(v) / len(v) for v in d.values()) / len(d), 4)
                      for f, d in sorted(per_fold_session.items(), key=lambda kv: int(kv[0][1:]))}
            fold_n = {f: len(v) for f, v in per_fold.items()}
            series = [sum(v) / len(v) for _, v in sorted(test_series.items())]
            st = session_t(series)
            variance = float(prereg["prior_sharpe_variance"][f"{family}|{side}"])
            dsr = (deflated_sharpe(st["sharpe"], st["n"], st["skew"], st["kurt"], trials, variance)
                   if st.get("sharpe") is not None and "skew" in st else {"state": "UNAVAILABLE"})
            vals = list(fold_s.values())
            entry = {"label": prereg["rule_sets"].get(name, {}).get("label", "NOT REGISTERED (reference only)"),
                     "development": summarise(dev, policy),
                     "folds": {"per_trade_r": fold_r, "per_session_r": fold_s, "n": fold_n,
                               "positive_share_sessions": round(sum(v > 0 for v in vals) / len(vals), 3) if vals else None,
                               "worst_fold_sessions": min(vals) if vals else None,
                               "test_session_t": st, "dsr": dsr}}
            if holdout and name in registered:
                entry["holdout"] = summarise([r for r in mine if r["_part"] == "holdout"], policy)
            fam[name] = entry
            if name in registered and fold_s:
                matrix[name] = fold_s
        names = sorted(block_name for block_name in set(block.values()) if block_name.startswith("f"))
        fam["_pbo_across_registered_rule_sets"] = (pbo_cscv(matrix, 6, names) if len(matrix) >= 2
                                                    else {"state": "UNAVAILABLE"})
        report["families"][f"{family}|{side}"] = fam
    if holdout:
        marker.write_text(json.dumps({"spent_at": report["generated_at"], "prereg": key,
                                      "rule_sets": sorted(registered)}, indent=2), encoding="utf-8")
    (out / f"study_{key}{'_holdout' if holdout else '_development'}.json").write_text(
        json.dumps(report, indent=2, default=str), encoding="utf-8")
    return report


def trial_rows(prereg: dict, key: str, ticket: str, evaluated_at: str) -> list[dict]:
    """T-2758: the study-register rows (backtest.trial_ledger) of a scored pre-registration: one per registered rule
    set x family, every rule set a trial (the DSR above counts them all: prior_trials + the rule sets; none of them is
    the baseline). ``key``: the pre-registration digest the study was scored under (its holdout marker), named as the
    row's config version since the rule sets differ in their configuration. Pure."""
    from backtest.trial_ledger import study_rows_for
    # T-3021: two families on one side are two trials: the variant then names its family, or one row would swallow the other
    sides = [side for _, side in prereg["families"]]
    families = {(f"{side}|{name}" if sides.count(side) == 1 else f"{family}|{side}|{name}"): family
                for family, side in prereg["families"] for name in prereg["rule_sets"]}
    variants = list(families)
    layer = str(prereg["layer"]).split("|", 1)[0]
    return [{**row, "family": families[row["variant"]], "prereg": key}
            for row in study_rows_for(ticket, "backtest.tools.preregistered_study", [layer], evaluated_at, key[:12],
                                      "STAGED", variants)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--prereg", required=True)
    parser.add_argument("--trades", nargs="+", help="NAME=FILE, one per rule set (and references)")
    parser.add_argument("--out")
    parser.add_argument("--holdout", action="store_true", help="score the holdout (once per pre-registration)")
    parser.add_argument("--register", metavar="TICKET",
                        help="T-2758: add the rule sets to backtest/research_trials.jsonl instead of scoring")
    parser.add_argument("--evaluated-at", help="with --register: the day the study was scored (YYYY-MM-DD)")
    parser.add_argument("--digest", help="with --register: the digest the study was scored under (default: the file's)")
    args = parser.parse_args(argv)
    if args.register:
        from backtest.trial_ledger import register
        if not args.evaluated_at:
            parser.error("--register needs --evaluated-at")
        prereg = json.loads(Path(args.prereg).read_text(encoding="utf-8"))
        added = register(trial_rows(prereg, args.digest or digest(Path(args.prereg)), args.register, args.evaluated_at))
        print(f"registered {added} new trial rows")
        return 0
    if not args.trades or not args.out:
        parser.error("scoring needs --trades and --out")
    trades = dict(item.split("=", 1) for item in args.trades)
    result = score(Path(args.prereg), {k: Path(v) for k, v in trades.items()}, Path(args.out), args.holdout)
    print(json.dumps(result, indent=2, default=str)[:20000])
    return 2 if result.get("status") == REFUSED_SPENT_HOLDOUT else 0


if __name__ == "__main__":
    raise SystemExit(main())
