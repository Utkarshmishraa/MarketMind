"""T-3360 (board review 12 Nov 2026, options trader F3): do the options lane's afternoon entries lose? SIMULATED.

The 19-day replay of 12 Nov (local-data/reviews/2026-11-12-lane-replay-all-days.md, NEW setting, stress model) showed
alerts fired from 12:00 losing (38 alerts, Rs -27,967) while the morning ones made money (78 alerts, Rs +47,031). That
split was found by looking at those days, so it describes them and proves nothing. The test is pre-registered in
``core/backtest/studies/t3360_lane_entry_cutoff_preregistration.json``: one cut-off (minutes after the session's F&O
open, from shared.session, so a special session keeps its own clock), one pass rule, judged ONLY on sessions after the
registration day as the nightly lane scorecard records them (backtest.research.scorecard: each alert's stress result
per lot, ask in, bid out, measured spread, 2 ticks slippage a side, late entry).

* ``describe``: the in-sample reading of the 19 replayed days (development: it formed the idea, never a verdict);
* ``verdict``: the forward reading: INSUFFICIENT until the pre-registered sessions and alerts exist, then PASS / FAIL.

A PASS is a proposal to the owner (an entry-window change is the owner's decision); nothing here changes the lane, an
alert or a setting. D-013: no alert is blocked for a backtest reason. No Kite, no order.

    python -m backtest.tools.lane_entry_cutoff_study --replay local-data/reviews/2026-11-12-lane-replay-all-days.result.json
    python -m backtest.tools.lane_entry_cutoff_study --scorecards $MIA_SCORECARD_DIR
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

PREREG = Path(__file__).resolve().parents[1] / "studies" / "t3360_lane_entry_cutoff_preregistration.json"
REPLAY_ARM = "NEW (develop)"
LABEL = ("SIMULATED: options-lane alerts judged under the stress execution model (ask in, bid out, p90 spread, 2 ticks "
         "slippage a side, late entry), 1 lot each, after costs. Decision support only, no order.")
INSUFFICIENT, PASS, FAIL = "INSUFFICIENT", "PASS", "FAIL"


def load_prereg(path: Path = PREREG) -> dict:
    """The pre-registration's numbers: {first_forward, cutoff_minutes, min_sessions, min_alerts, min_t}."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    rule = raw["pass_rule"]
    return {"first_forward": date.fromisoformat(raw["first_forward_session"]),"cutoff_minutes": int(raw["rule"]["cutoff_minutes_after_open"]),
            "min_sessions": int(rule["min_forward_sessions"]), "min_alerts": int(rule["min_alerts_each_side"]),
            "min_t": float(rule["min_t"])}


def minutes_after_open(fired_at: str, schedule=None) -> int | None:
    """Whole minutes from the session's F&O open (shared.session) to the alert; None on a day the calendar cannot say."""
    import shared.session
    when = datetime.fromisoformat(str(fired_at))
    sched = schedule or shared.session.load()
    day = when.date()
    opened = sched.at(day, sched.open_time(day, "FO", any_day=True))
    if opened is None:
        return None
    return int((when - opened).total_seconds() // 60)


def stress_net(row: dict) -> float | None:
    """One alert's stress result per lot after costs: a replay result row (``stress_net``) or a scorecard row."""
    v = row.get("stress_net") if "stress_net" in row else (row.get("stress") or {}).get("net")
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def rows_from_replay(path: Path, arm: str = REPLAY_ARM) -> list[dict]:
    """The alerts of one arm of the 19-day replay result (each with ``session`` and ``fired_at``)."""
    return list(json.loads(Path(path).read_text(encoding="utf-8"))["alerts"][arm])


def rows_from_scorecards(folder: Path, first: date) -> list[dict]:
    """Every alert row of the nightly scorecards (``<session>.json``) of sessions from ``first`` on, each with its session."""
    out = []
    for path in sorted(Path(folder).glob("????-??-??.json")):
        day = date.fromisoformat(path.stem)
        if day < first:
            continue
        card = json.loads(path.read_text(encoding="utf-8"))
        out += [{**r, "session": card.get("session") or path.stem} for r in card.get("rows") or []]
    return out


def _se(values: list[float], days: list[str]) -> float | None:
    from backtest.research_rules import clustered_se
    return clustered_se(values, days)


def block(rows: list[dict]) -> dict:
    """Alerts, sessions, winners (stress > 0), total and mean stress net, the day-clustered standard error of the mean."""
    judged = [(stress_net(r), str(r["session"])) for r in rows if stress_net(r) is not None]
    vals, days = [v for v, _ in judged], [d for _, d in judged]
    return {"alerts": len(rows), "judged": len(vals), "sessions": len(set(days)),
            "winners": sum(1 for v in vals if v > 0), "net": round(sum(vals), 2) if vals else 0.0,
            "mean": round(sum(vals) / len(vals), 2) if vals else None, "se": _se(vals, days)}


def split(rows: list[dict], cutoff: int, schedule=None) -> dict:
    """{before, after, unknown_clock, difference_t}: alerts fired before the cut-off (minutes after the open) and at or
    after it, and the Welch t of (before mean - after mean) on the two day-clustered errors."""
    groups: dict[str, list] = defaultdict(list)
    for r in rows:
        m = minutes_after_open(r["fired_at"], schedule)
        groups["unknown_clock" if m is None else "before" if m < cutoff else "after"].append(r)
    b, a = block(groups["before"]), block(groups["after"])
    t = None
    if b["mean"] is not None and a["mean"] is not None and b["se"] and a["se"]:
        t = round((b["mean"] - a["mean"]) / math.sqrt(b["se"] ** 2 + a["se"] ** 2), 2)
    return {"cutoff_minutes": cutoff, "before": b, "after": a, "unknown_clock": len(groups["unknown_clock"]),
            "difference_t": t}


def verdict(rows: list[dict], prereg: dict, schedule=None) -> dict:
    """The pre-registered forward verdict over ``rows`` (sessions from the first forward session only; earlier rows
    are dropped here too, whatever the caller passed)."""
    fwd = [r for r in rows if date.fromisoformat(str(r["session"])[:10]) >= prereg["first_forward"]]
    got = split(fwd, prereg["cutoff_minutes"], schedule)
    sessions = len({str(r["session"]) for r in fwd})
    short = []
    if sessions < prereg["min_sessions"]:
        short.append(f"{sessions} of {prereg['min_sessions']} forward sessions")
    for side in ("before", "after"):
        if got[side]["judged"] < prereg["min_alerts"]:
            short.append(f"{got[side]['judged']} of {prereg['min_alerts']} judged alerts {side} the cut-off")
    if short:
        return {**got, "state": INSUFFICIENT, "why": short, "forward_sessions": sessions}
    checks = {"afternoon mean below zero": (got["after"]["mean"] or 0) < 0,
              f"morning beats afternoon with t >= {prereg['min_t']:g}": got["difference_t"] is not None
              and got["difference_t"] >= prereg["min_t"]}
    return {**got, "state": PASS if all(checks.values()) else FAIL, "checks": checks, "forward_sessions": sessions}


def describe(rows: list[dict], cutoffs: tuple[int, ...], schedule=None) -> dict:
    """The in-sample reading at each of ``cutoffs`` (development: describes the days that formed the idea)."""
    return {"label": f"DEVELOPMENT (in-sample, formed the idea, not evidence). {LABEL}",
            "readings": [split(rows, c, schedule) for c in cutoffs]}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="T-3360 afternoon-entry cut-off study (SIMULATED; no orders).")
    parser.add_argument("--replay", help="the 19-day replay result JSON: in-sample description")
    parser.add_argument("--scorecards", help="the nightly scorecard folder: the pre-registered forward verdict")
    args = parser.parse_args(argv)
    prereg = load_prereg()
    if args.replay:
        print(json.dumps(describe(rows_from_replay(Path(args.replay)), (165, prereg["cutoff_minutes"])), indent=1))
    if args.scorecards:
        out = verdict(rows_from_scorecards(Path(args.scorecards), prereg["first_forward"]), prereg)
        print(json.dumps({"label": f"FORWARD (sessions from {prereg['first_forward']}). {LABEL}", **out}, indent=1))
    return 0 if (args.replay or args.scorecards) else 2


if __name__ == "__main__":
    sys.exit(main())
