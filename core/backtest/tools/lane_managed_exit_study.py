"""T-3359 (board review 12 Nov 2026, options trader F2): the lane's exit (all out at T1, else held to the close) against
the pre-registered managed exit (half at T1, stop to entry, trail the rest, time stop), alert by alert. SIMULATED.

Pre-registration: ``core/backtest/studies/t3359_lane_managed_exit_preregistration.json``. Both exits are judged on the
same alert, the same contract bars (backtest.sandbox.ports.RecordedBars), the same execution model and the same end
(the session's F&O close, the lane's exit plan since 12 Nov 2026): the lane's through backtest.research.execution,
the managed one through backtest.research.managed_exit.

* ``--replay``: the 19 replayed days of 12 Nov (development: the idea was formed on them; described, never a verdict);
* ``--scorecards``: the forward verdict from the nightly lane scorecards (sessions from the first forward session):
  INSUFFICIENT until the pre-registered sample exists, then PASS / FAIL.

A PASS is a proposal to the owner; nothing here changes an alert, an exit or a setting. No Kite, no order.

    python -m backtest.tools.lane_managed_exit_study --data-dir R --replay local-data/reviews/2026-11-12-lane-replay-all-days.result.json
    python -m backtest.tools.lane_managed_exit_study --data-dir R --scorecards $MIA_SCORECARD_DIR
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

PREREG = Path(__file__).resolve().parents[1] / "studies" / "t3359_lane_managed_exit_preregistration.json"
LABEL = ("SIMULATED: each lane alert judged twice on its recorded 1-minute bars to the F&O close, the lane's exit and "
         "the managed exit, under the execution models (ask in, bid out, measured spread, slippage), per lot after "
         "costs. Decision support only, no order.")
INSUFFICIENT, PASS, FAIL = "INSUFFICIENT", "PASS", "FAIL"
MODELS = ("base", "stress")


def load_prereg(path: Path = PREREG) -> dict:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    rule = raw["pass_rule"]
    return {"first_forward": date.fromisoformat(raw["first_forward_session"]), "rule": raw["rule"]["managed_exit"],
            "min_sessions": int(rule["min_forward_sessions"]), "min_alerts": int(rule["min_judged_alerts"]),
            "min_t": float(rule["min_t"]), "min_win_loss": float(rule["min_avg_win_over_avg_loss"])}


def judge_day(alerts: list[dict], session: str, data_dir: Path, rule: dict, models=MODELS) -> list[dict]:
    """Each alert of one session with ``lane`` and ``managed``: {model: outcome}."""
    from backtest.research import costs as research_costs
    from backtest.research import execution, managed_exit
    from backtest.research.scorecard import tick_of
    from backtest.sandbox.lane_outcome import session_bars, session_exits
    from backtest.sandbox.ports import RecordedBars, ReplayCatalogue
    from option_charges import friction_for
    day = date.fromisoformat(session)
    bars = RecordedBars(Path(data_dir), day)
    master = {r["tradingsymbol"]: r for r in ReplayCatalogue(Path(data_dir), day).nfo()}
    costs, _ = research_costs.dated(session)
    _, close = session_exits(day)
    out = []
    for a in alerts:
        if not a.get("contract") or a.get("entry") is None or a.get("stop") is None:
            continue
        start = datetime.fromisoformat(a["fired_at"]).replace(second=0, microsecond=0) + timedelta(minutes=1)
        row = master.get(a["contract"]) or {}
        lot = _num(row.get("lot_size"))
        tick, _ = tick_of(a["contract"], a.get("symbol"), _num(row.get("tick_size")))
        minute = session_bars(bars, a["contract"], day)
        cell = friction_for(a["contract"], float(a["entry"]), a["fired_at"])
        kw = dict(ask=float(a["entry"]), stop=float(a["stop"]), target=_num(a.get("t1")), bars=minute, start=start,
                  exit_at=close, lot=lot, cell=cell, tick=tick, costs=costs, symbol=a["contract"])
        out.append({"session": session, "fired_at": a["fired_at"], "contract": a["contract"],
                    "lane": {m: execution.simulate(model=execution.MODELS[m], **kw) for m in models},
                    "managed": {m: managed_exit.simulate(model=execution.MODELS[m], rule=rule, **kw) for m in models}})
    return out


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def compare(judged: list[dict], model: str = "stress") -> dict:
    """Both exits over the alerts both could judge: totals, average win / average loss, and the paired difference
    (managed - lane) per alert with its day-clustered t."""
    from backtest.research_rules import clustered_se
    pairs = [(j["lane"][model].get("net"), j["managed"][model].get("net"), j["session"]) for j in judged]
    pairs = [(a, b, d) for a, b, d in pairs if a is not None and b is not None]

    def side(nets):
        wins, losses = [n for n in nets if n > 0], [-n for n in nets if n <= 0]
        wl = (sum(wins) / len(wins)) / (sum(losses) / len(losses)) if wins and losses and sum(losses) > 0 else None
        return {"net": round(sum(nets), 2), "winners": len(wins), "avg_win": round(sum(wins) / len(wins), 2) if wins else None,
                "avg_loss": round(sum(losses) / len(losses), 2) if losses else None,
                "win_over_loss": None if wl is None else round(wl, 2)}
    diffs, days = [b - a for a, b, _ in pairs], [d for _, _, d in pairs]
    se = clustered_se(diffs, days) if diffs else None
    mean = sum(diffs) / len(diffs) if diffs else None
    return {"model": model, "judged": len(pairs), "sessions": len(set(days)), "lane": side([a for a, _, _ in pairs]),
            "managed": side([b for _, b, _ in pairs]), "mean_difference": None if mean is None else round(mean, 2),
            "difference_t": round(mean / se, 2) if mean is not None and se else None}


def verdict(judged: list[dict], prereg: dict) -> dict:
    """The pre-registered forward verdict (stress model; sessions before the first forward session are dropped)."""
    fwd = [j for j in judged if date.fromisoformat(j["session"]) >= prereg["first_forward"]]
    got = compare(fwd, "stress")
    short = []
    if got["sessions"] < prereg["min_sessions"]:
        short.append(f"{got['sessions']} of {prereg['min_sessions']} forward sessions")
    if got["judged"] < prereg["min_alerts"]:
        short.append(f"{got['judged']} of {prereg['min_alerts']} judged alerts")
    if short:
        return {**got, "state": INSUFFICIENT, "why": short}
    checks = {f"managed beats the lane's exit with t >= {prereg['min_t']:g}": (got["difference_t"] or 0) >= prereg["min_t"],
              f"managed average win at least {prereg['min_win_loss']:g} x its average loss":
                  (got["managed"]["win_over_loss"] or 0) >= prereg["min_win_loss"]}
    return {**got, "state": PASS if all(checks.values()) else FAIL, "checks": checks}


def _by_session(rows: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list] = defaultdict(list)
    for r in rows:
        out[str(r["session"])[:10]].append(r)
    return out


def main(argv=None) -> int:
    from backtest.tools import lane_entry_cutoff_study as rows_of
    parser = argparse.ArgumentParser(description="T-3359 lane managed-exit study (SIMULATED; no orders).")
    parser.add_argument("--data-dir", required=True, help="the replay data root (MIA_BACKTEST_DATA_DIR)")
    parser.add_argument("--replay", help="the 19-day replay result JSON: in-sample description")
    parser.add_argument("--scorecards", help="the nightly scorecard folder: the forward verdict")
    args = parser.parse_args(argv)
    prereg = load_prereg()
    if args.replay:
        judged = [j for s, rows in sorted(_by_session(rows_of.rows_from_replay(Path(args.replay))).items())
                  for j in judge_day(rows, s, Path(args.data_dir), prereg["rule"])]
        print(json.dumps({"label": f"DEVELOPMENT (in-sample, formed the idea, not evidence). {LABEL}",
                          **{m: compare(judged, m) for m in MODELS}}, indent=1))
    if args.scorecards:
        rows = rows_of.rows_from_scorecards(Path(args.scorecards), prereg["first_forward"])
        judged = [j for s, r in sorted(_by_session(rows).items()) for j in judge_day(r, s, Path(args.data_dir), prereg["rule"])]
        print(json.dumps({"label": f"FORWARD (sessions from {prereg['first_forward']}). {LABEL}",
                          **verdict(judged, prereg)}, indent=1))
    return 0 if (args.replay or args.scorecards) else 2


if __name__ == "__main__":
    sys.exit(main())
