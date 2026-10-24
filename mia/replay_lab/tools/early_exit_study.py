"""T-331 (R-096) early-exit study: how often would a warning have come BEFORE the stop, and what did it cost in false alarms.

Replays the cached sessions through the staged engine (same data and idea engine as exit_experiments.py), then walks every
activated idea bar by bar (5-minute closes) through orchestrator/ideas/early_exit.evaluate with the UNCALIBRATED defaults of
config/early_exit.yaml. REPORT ONLY: nothing here tunes a threshold, changes a stop or writes to a database.

    python -m replay_lab.tools.early_exit_study --sessions 2026-09-29 2026-09-30 2026-10-01 \
        --out ../docs/reviews/2026-10/14-early-exit-study.md

Groups (by the idea's recorded outcome, first-hit wins):
  STOPPED   a STOP_HIT / TRAILING_STOP_HIT with no target reached first  -> was there a warning before it, and the R saved
  TARGET    a target (T1 or later) was reached                           -> warnings before the first target are FALSE ALARMS
  OTHER     time / expiry exit or still open                             -> counted, not scored
R saved = (price at the warning - stop-out price) in R of the initial risk (what exiting at the warning would have saved
versus the stop fill). R given up = (first target - price at the warning) in R. Both gross of costs, premium points only.
Wilson 95 % intervals on every proportion; baseline = a naive rule that warns once the premium is down BASELINE_R of the
risk on a closed bar, evaluated on the same trades. Small n: read the intervals, not the point estimates.
"""
from __future__ import annotations

import argparse
import math
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from market_contracts.event_kinds import STOP_HIT_KINDS
from orchestrator.ideas import early_exit as ee
from orchestrator.ideas.series import IST, Bar

BASELINE_R = 0.5
STEP = timedelta(minutes=5)


def wilson(successes: int, n: int, z: float = 1.96) -> list[float] | None:
    """Wilson score interval for a proportion (None when n == 0)."""
    if n <= 0:
        return None
    p = successes / n
    denominator = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return [round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)]


def aggregate_5m(minutes: list[Bar]) -> list[Bar]:
    """Closed 5-minute bars from 1-minute bars (open time floored to the 5-minute mark)."""
    buckets: dict[datetime, list[Bar]] = defaultdict(list)
    for bar in sorted(minutes, key=lambda b: b.ts):
        local = bar.ts.astimezone(IST)
        buckets[local.replace(minute=local.minute - local.minute % 5, second=0, microsecond=0)].append(bar)
    return [Bar(ts, rows[0].open, max(r.high for r in rows), min(r.low for r in rows), rows[-1].close,
                sum(r.volume for r in rows)) for ts, rows in sorted(buckets.items())]


def price_at(minutes: list[Bar], at: datetime) -> float | None:
    """The close of the last 1-minute bar that had closed by ``at``."""
    last = None
    for bar in minutes:
        if bar.ts + timedelta(minutes=1) <= at:
            last = bar.close
        else:
            break
    return last


def classify(idea) -> dict:
    """{group, end, exit_price, first_target_at} from the idea's recorded events."""
    targets = [e for e in idea.events if e.type.startswith("TARGET_") and e.type != "TARGET_HIT"]
    stop = next((e for e in idea.events if e.type in STOP_HIT_KINDS), None)
    final = next((e for e in idea.events if e.type in {"TIME_EXIT", "EXPIRY_EXIT", "TARGET_HIT"}
                  or (e.type.startswith("TARGET_") and e.detail.get("final"))), None)
    first_target = min(targets, key=lambda e: e.at) if targets else None
    if first_target is not None or (final is not None and final.type == "TARGET_HIT"):
        pivot = first_target or final
        return {"group": "TARGET", "end": pivot.at, "exit_price": pivot.price, "first_target_at": pivot.at}
    if stop is not None:
        return {"group": "STOPPED", "end": stop.at, "exit_price": stop.price, "first_target_at": None}
    return {"group": "OTHER", "end": None, "exit_price": None, "first_target_at": None}


def initial_stop(idea) -> float:
    """T-335: the stop in force at entry. ``idea.stop`` of a simulated idea is its FINAL (trailed to cost / a target) stop,
    which made risk 0 or negative for every trade that reached a target."""
    entry = next((e for e in idea.events if e.type in ("ACTIVATED", "NEW_IDEA")), None)
    recorded = (entry.detail.get("stop") if entry is not None else None)
    return float(recorded if recorded is not None else (idea.exit_state or {}).get("initial_stop", idea.stop))


def idea_subject(idea) -> dict:
    return {"idea_id": idea.idea_id, "side": idea.side, "entry": idea.entry, "stop": initial_stop(idea), "entry_at": idea.entry_at,
            "symbol": idea.symbol, "underlying_invalidation": idea.underlying_invalidation,
            "contract": dict(idea.contract or {}), "ltp": None}


def walk(idea, option_minutes: list[Bar], underlying_minutes: list[Bar], index_minutes: list[Bar], end: datetime,
         cfg: dict, quiet=None) -> dict:
    """First firing (time, price, R) of every cause, and of the naive baseline, from entry to ``end`` (exclusive).

    The stop used is the idea's initial stop (no trailing), the position is judged on closed 5-minute bars only, and each
    step sees only data that had closed by then (no look-ahead)."""
    subject = idea_subject(idea)
    option5, under5, index5 = aggregate_5m(option_minutes), aggregate_5m(underlying_minutes), aggregate_5m(index_minutes)
    stop = initial_stop(idea)
    risk = abs(idea.entry - stop)
    first: dict[str, dict] = {}
    baseline = None
    now = idea.entry_at.astimezone(IST).replace(second=0, microsecond=0)
    now += STEP - timedelta(minutes=now.minute % 5)   # the first 5-minute mark after the entry
    while now < end:
        price = price_at(option_minutes, now)
        if price is not None and risk > 0 and (price - stop) * (1 if idea.side != "SELL" else -1) > 0:
            warnings, _ = ee.evaluate_detailed(
                {**subject, "ltp": price}, option5,
                {"now": now, "cfg": cfg, "underlying_bars": under5, "index_bars": index5,
                 **({"quiet": quiet(now)} if quiet else {})})
            for warning in warnings:
                first.setdefault(warning["id"], {"at": now, "price": price, "r_now": warning["r_now"]})
            if baseline is None and (idea.entry - price) >= BASELINE_R * risk:
                baseline = {"at": now, "price": price, "r_now": round((price - idea.entry) / risk, 2)}
        now += STEP
    return {"causes": first, "baseline": baseline, "any": min(first.values(), key=lambda w: w["at"], default=None)}


def score(rows: list[dict]) -> dict:
    """Aggregate walk results. rows: {group, risk, exit_price, target1, walk}. Report-only statistics."""
    out: dict = {"n": {g: sum(r["group"] == g for r in rows) for g in ("STOPPED", "TARGET", "OTHER")}}
    for label, pick in (("warning", lambda w: w["any"]), ("baseline", lambda w: w["baseline"])):
        stopped = [r for r in rows if r["group"] == "STOPPED"]
        target = [r for r in rows if r["group"] == "TARGET"]
        warned_stop = [r for r in stopped if pick(r["walk"])]
        warned_target = [r for r in target if pick(r["walk"])]
        saved = [(pick(r["walk"])["price"] - r["exit_price"]) / r["risk"] for r in warned_stop]
        given_up = [(r["target1"] - pick(r["walk"])["price"]) / r["risk"] for r in warned_target if r["target1"] is not None]
        flagged = len(warned_stop) + len(warned_target)
        out[label] = {
            "stopped_warned": len(warned_stop), "stopped_n": len(stopped),
            "stopped_warned_ci": wilson(len(warned_stop), len(stopped)),
            "target_warned": len(warned_target), "target_n": len(target),
            "false_alarm_ci": wilson(len(warned_target), len(target)),
            "precision": None if not flagged else round(len(warned_stop) / flagged, 3),
            "precision_ci": wilson(len(warned_stop), flagged), "flagged": flagged,
            "r_saved_total": round(sum(saved), 2), "r_saved_mean": round(sum(saved) / len(saved), 2) if saved else None,
            "r_saved_negative": sum(s < 0 for s in saved),
            "r_given_up_total": round(sum(given_up), 2),
            "r_given_up_mean": round(sum(given_up) / len(given_up), 2) if given_up else None,
            "net_r": round(sum(saved) - sum(given_up), 2),
        }
    by_cause = {}
    for cause in ee.CAUSES:
        stopped = [r for r in rows if r["group"] == "STOPPED"]
        target = [r for r in rows if r["group"] == "TARGET"]
        hit_stop = sum(cause in r["walk"]["causes"] for r in stopped)
        hit_target = sum(cause in r["walk"]["causes"] for r in target)
        by_cause[cause] = {"stopped_warned": hit_stop, "stopped_n": len(stopped), "stopped_ci": wilson(hit_stop, len(stopped)),
                           "target_warned": hit_target, "target_n": len(target), "target_ci": wilson(hit_target, len(target))}
    out["by_cause"] = by_cause
    base_rate_n = out["n"]["STOPPED"] + out["n"]["TARGET"]
    out["base_rate"] = {"stopped": out["n"]["STOPPED"], "scored": base_rate_n,
                        "ci": wilson(out["n"]["STOPPED"], base_rate_n)}
    return out


def fmt_ci(ci) -> str:
    return "n/a" if ci is None else f"{ci[0]:.0%}-{ci[1]:.0%}"


def report(result: dict, meta: dict) -> str:
    w, b, n = result["warning"], result["baseline"], result["n"]
    lines = [
        "# 14 - Early-exit warning study (T-331 / R-096)", "",
        f"Generated by `replay_lab/tools/early_exit_study.py` on {meta['when']}. Report only: no threshold, stop or rule was "
        "tuned from these numbers; the warning thresholds are the uncalibrated defaults of `mia/config/early_exit.yaml`.", "",
        f"Data: {meta['data']} · sessions {', '.join(meta['sessions'])} · {meta['symbols']} symbols · config "
        f"{meta['config']} · trades {sum(n.values())} (STOPPED {n['STOPPED']}, TARGET {n['TARGET']}, OTHER {n['OTHER']}, "
        "not scored).", "",
        "Method: each activated idea is walked bar by bar on closed 5-minute bars from entry to its recorded stop (STOPPED) or "
        "first target (TARGET) with only the data closed by then. The initial stop is used (no trailing). R saved = (price at "
        "the first warning - stop-out price) / initial risk; R given up = (first target - price at the first warning) / "
        "initial risk. Premium points, gross of costs. Proportions carry Wilson 95 % intervals.", "",
        "## Headline", "",
        "| Rule | Stopped trades warned before the stop | False alarms (target trades warned) | Precision (flagged that were stopped) | R saved (stopped) | R given up (targets) | Net R |",
        "|---|---|---|---|---|---|---|"]
    for label, r in (("Early-exit warning (any cause)", w), (f"Baseline: premium down {BASELINE_R:g}R", b)):
        precision = 'n/a' if r['precision'] is None else f"{r['precision']:.0%}"
        lines.append(
            f"| {label} | {r['stopped_warned']}/{r['stopped_n']} ({fmt_ci(r['stopped_warned_ci'])}) | "
            f"{r['target_warned']}/{r['target_n']} ({fmt_ci(r['false_alarm_ci'])}) | "
            f"{precision} ({fmt_ci(r['precision_ci'])}, n={r['flagged']}) | "
            f"{r['r_saved_total']:+.2f} (mean {r['r_saved_mean']}, {r['r_saved_negative']} negative) | "
            f"{r['r_given_up_total']:+.2f} (mean {r['r_given_up_mean']}) | {r['net_r']:+.2f} |")
    base = result["base_rate"]
    lines += ["", f"Base rate: {base['stopped']}/{base['scored']} scored trades were stopped ({fmt_ci(base['ci'])}). A warning "
              "rule is only informative if its precision is clearly above this base rate and its false-alarm share is small.",
              "", "## By cause", "", "| Cause | Stopped trades where it fired | Target trades where it fired (false alarm) |",
              "|---|---|---|"]
    for cause, c in result["by_cause"].items():
        lines.append(f"| {cause} | {c['stopped_warned']}/{c['stopped_n']} ({fmt_ci(c['stopped_ci'])}) | "
                     f"{c['target_warned']}/{c['target_n']} ({fmt_ci(c['target_ci'])}) |")
    lines += ["", "## Limits", "",
              "- Few sessions and few stopped trades: the intervals are wide and the result cannot justify tuning or enabling "
              "anything beyond a warning.", "- Index and underlying bars come from the same cached minute files; a trade whose "
              "option minutes are missing is skipped (counted under `skipped`).",
              "- A warning that fires and is followed by a recovery to target is a false alarm here even though the user may "
              "rightly have chosen to hold; the R given up is the cost of acting on every warning.", "- Premium points only; "
              "costs, slippage and the trailing rule are not modelled.", f"- Skipped trades: {meta['skipped']}.", ""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sessions", nargs="+", required=True)
    parser.add_argument("--symbols", nargs="*", help="default: NIFTY 50 + every cached F&O underlying")
    parser.add_argument("--data", type=Path, help="replay data directory (default: repo cache, else deployed cache)")
    parser.add_argument("--out", type=Path, help="write the markdown report here")
    args = parser.parse_args()
    from orchestrator.ideas.level_check import levels_issue
    from orchestrator.ideas.params import load_params
    from replay_lab import staged_replay
    from replay_lab.tools import exit_experiments as lab
    from replay_lab.tools.catalogue import option_underlyings
    data = args.data or (staged_replay.DATA if (staged_replay.DATA / "universe" / "minute").exists() else lab.DEPLOYED_DATA)
    lab.use_data_dir(data)
    sessions = [date.fromisoformat(s) for s in args.sessions]
    symbols = args.symbols or (["NIFTY 50"] + sorted(p.stem for p in (data / "universe" / "minute").glob("*.json")
                                                     if p.stem in option_underlyings()))
    options = staged_replay.OptionMinutes(min(sessions), max(sessions) + timedelta(days=1), fetch=False)   # never Kite
    params = load_params()
    ideas, _ = staged_replay.run(sessions, symbols, lab.apply_overrides(params["staged"], {}), options)
    cfg = ee.load_config()
    from orchestrator import alert_budget
    try:
        acfg = alert_budget.load_config()
        quiet = lambda at: alert_budget.in_quiet_window(at, acfg)   # noqa: E731
    except alert_budget.AlertConfigError:
        quiet = None
    index_cache: dict[date, list[Bar]] = {}
    rows, skipped, invalid_levels = [], 0, 0
    for idea in ideas:
        if not any(e.type == "ACTIVATED" for e in idea.events):
            continue
        if levels_issue(idea.side, idea.entry, initial_stop(idea), idea.targets):   # T-335: never scored
            invalid_levels += 1
            continue
        outcome = classify(idea)
        option_minutes = [b for b in options.memory.get(idea.contract["tradingsymbol"]) or []
                          if b.session == idea.entry_at.astimezone(IST).date()]
        if outcome["group"] == "OTHER" or not option_minutes:
            skipped += outcome["group"] != "OTHER"
            rows.append({"group": "OTHER", "walk": {"causes": {}, "baseline": None, "any": None}, "risk": 1,
                         "exit_price": None, "target1": None})
            continue
        session = idea.entry_at.astimezone(IST).date()
        if session not in index_cache:
            index_cache[session] = [b for b in staged_replay.underlying_minutes("NIFTY 50") if b.session == session]
        under = [b for b in staged_replay.underlying_minutes(idea.symbol) if b.session == session]
        result = walk(idea, option_minutes, under, index_cache[session], outcome["end"], cfg, quiet)
        rows.append({"group": outcome["group"], "walk": result, "risk": abs(idea.entry - initial_stop(idea)),
                     "exit_price": outcome["exit_price"], "target1": idea.targets[0] if idea.targets else None})
    summary = score(rows)
    text = report(summary, {"when": datetime.now(IST).strftime("%Y-%m-%d %H:%M IST"), "data": str(data),
                            "sessions": args.sessions, "symbols": len(symbols), "config": params["config_version"],
                            "skipped": f"{skipped} scored-group trades without cached option minutes; "
                                       f"{invalid_levels} activated ideas with invalid levels not scored (T-335)"})
    print(text)
    if args.out:
        args.out.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
