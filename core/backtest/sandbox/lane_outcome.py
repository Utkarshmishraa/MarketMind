"""The outcome of every options-lane alert of a Test-a-day replay (T-3291, owner 10 Nov 2026: "check whether the output
reaching the desk is reduced and whether better results reach the desk"). SIMULATED.

Each ALERTED decision of a run's ``lane.jsonl`` is walked on its contract's 1-minute bars (backtest.sandbox.ports.
RecordedBars: the recorded bars, else those fetched after the session) from the first minute after the alert:

* ``T1``: the first target reached before the stop (the alert's own T1);
* ``STOP``: the stop reached first; a bar touching both is resolved by the one rule (backtest.outcomes.first_in_bar: the
  recorded trades inside it when the day's tick tape has them, else ideas.yaml ``ambiguous_bar_rule`` stop_first),
  flagged ``ambiguous`` with ``net_target_first``, the result had T1 come first (a report's sensitivity line);
* ``TIME``: neither by the lane's exit plan (owner 12 Nov 2026, option_lane.exit_plan: ``close`` = the F&O close from
  shared.session; ``plan`` = lifecycle.plan_exit_time, else the session's last bar): out at that bar's close;
* ``NO_BARS``: no bar of the contract after the alert (not counted in the win rate or R).

Entry = the alert's entry (the ask it was priced from). Per 1 lot after costs: (exit - entry) x lot size minus the round
trip's charges (option_charges.round_trip, config/costs.yaml); R = (exit - entry) / (entry - stop). A My strategy that
holds overnight is judged on the same day only (said in the label). No look-ahead into the decision: the walk starts
after the alert and reads only what happened next, as an outcome must.

    python -m backtest.sandbox.lane_outcome --before DIR --after DIR --days 2026-10-23,2026-10-26

compares two lane_check folders (the same inputs, before and after a change): alerts reaching the Desk, win rate,
average R, after-cost result and the alerts the change dropped (good ones: T1, or a positive result after costs).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from shared.session import IST

OUTCOME_FILE = "lane_outcomes.json"
T1, STOP, TIME, NO_BARS = "T1", "STOP", "TIME", "NO_BARS"
LABEL = "SIMULATED: replay outcomes on recorded or after-session 1-minute bars; same-day judge; in-sample"


def walk(entry: float, stop: float, target: float | None, bars: list, start: datetime, exit_at: datetime | None,
         ticks_of=None) -> dict:
    """The outcome of one alert on ``bars`` (ideas.candles.Candle, oldest first) opened at or after ``start`` and
    before ``exit_at`` (None: every bar). A bar touching both the stop and T1 is resolved by the one rule
    (backtest.outcomes.first_in_bar): the trades inside it when ``ticks_of(bar)`` gives them, else the configured
    ambiguous_bar_rule (stop_first), flagged ``ambiguous`` so a report can price the target-first reading too."""
    from backtest.outcomes import first_in_bar
    held = [b for b in bars if b.open_time >= start and (exit_at is None or b.open_time < exit_at)]
    if not held:
        return {"result": NO_BARS, "exit": None, "exit_at": None}
    for b in held:
        hit_stop, hit_t1 = b.low <= stop, target is not None and b.high >= target
        if hit_stop and hit_t1:
            first, ambiguous = first_in_bar(b, stop, target, ticks_of(b) if ticks_of else None)
            hit_stop = first == "stop"
            if hit_stop:
                return {"result": STOP, "exit": float(stop), "exit_at": b.open_time.astimezone(IST).isoformat(),
                        "ambiguous": ambiguous}
            return {"result": T1, "exit": float(target), "exit_at": b.open_time.astimezone(IST).isoformat(),
                    "ambiguous": ambiguous}
        if hit_stop:
            return {"result": STOP, "exit": float(stop), "exit_at": b.open_time.astimezone(IST).isoformat(),
                    "ambiguous": False}
        if hit_t1:
            return {"result": T1, "exit": float(target), "exit_at": b.open_time.astimezone(IST).isoformat(),
                    "ambiguous": False}
    last = held[-1]
    return {"result": TIME, "exit": float(last.close), "exit_at": last.open_time.astimezone(IST).isoformat(),
            "ambiguous": False}


def session_exits(session: date) -> tuple[datetime | None, datetime]:
    """(the plan exit of ``session``: the live flat time, None when the plan carries; the F&O session close, exclusive)
    from the owner's lifecycle rule and shared.session (the one place a research tool reads them)."""
    from ideas.ideas.lifecycle import plan_exit_time
    from shared.contracts.ideas_params import load_params
    import shared.session
    sched = shared.session.load()
    exit_t = plan_exit_time(load_params(), session)
    plan = sched.at(session, exit_t) if exit_t is not None else None
    return plan, sched.at(session, sched.last_bar_open(session, "FO")) + timedelta(minutes=1)


def lane_exit_variant(params: dict | None = None) -> str:
    """Owner 12 Nov 2026: the lane's exit plan (config/ideas.yaml option_lane.exit_plan, ideas' own reading
    option_lane.check.exit_plan) as a research.execution exit variant: "close" (hold to the F&O close) or "plan"."""
    from ideas.ideas.option_lane.check import exit_plan
    from shared.contracts.ideas_params import load_params
    return exit_plan(load_params() if params is None else params)


# the first session option_lane.exit_plan close could apply to (owner decision 12 Nov 2026); an alert of an earlier
# session that recorded no time exit was managed by the default plan exit
EXIT_CLOSE_SINCE = date(2026, 11, 12)


def recorded_exit_variant(time_exit: dict | None, session: date, params: dict | None = None) -> str:
    """The exit plan in force for one alert, from what its lane log row recorded (levels_json ``time_exit``, written with
    every baseline alert since 11 Nov 2026): "close" when it recorded hold to the session close (audit.HOLD_TO_CLOSE_RULE),
    "plan" for any other recorded rule (the plan exit; before 12 Nov the row said "the F&O close" while the idea was in
    fact closed at the plan exit; a My strategy's own hold plan is judged on its entry day at the plan exit). Nothing
    recorded: "plan" for a session before EXIT_CLOSE_SINCE, else today's config (lane_exit_variant)."""
    from ideas.ideas.option_lane.audit import HOLD_TO_CLOSE_RULE
    rule = (time_exit or {}).get("rule") if isinstance(time_exit, dict) else None
    if rule:
        return "close" if rule == HOLD_TO_CLOSE_RULE else "plan"
    return "plan" if session < EXIT_CLOSE_SINCE else lane_exit_variant(params)


HOLD_PENDING = "HOLD_PENDING"   # T-3361: an overnight hold whose later sessions have no recorded bars yet


def hold_plan(time_exit: dict | None, family: str | None, session: date, strategies=None) -> dict | None:
    """T-3361: {hold, until, basis} of an alert whose My strategy holds overnight, None for a same-day alert. From what
    the alert recorded (audit.hold_exit, since 13 Nov 2026); an older row that recorded only the hold-plan rule takes
    its setup's current plan (my_strategies, said in ``basis``); none found: ``until`` None (not scored)."""
    from ideas.ideas.option_lane.audit import HOLD_PLAN_RULE, NEXT_OPEN, SESSIONS
    te = time_exit if isinstance(time_exit, dict) else {}
    if te.get("rule") != HOLD_PLAN_RULE:
        return None
    if te.get("until") and te.get("hold") in (NEXT_OPEN, SESSIONS):
        return {"hold": te["hold"], "until": date.fromisoformat(str(te["until"])), "basis": "the plan the alert recorded"}
    try:
        from ideas.ideas import my_strategies
        mine = strategies if strategies is not None else my_strategies.load().strategies
        s = next((s for s in mine if s.family == family and s.holds_overnight), None)
    except Exception:  # noqa: BLE001 - no plan readable: the hold is not scored, said on the row
        s = None
    if s is None:
        return {"hold": None, "until": None, "basis": "the hold plan was not recorded and the setup has none now"}
    return {"hold": NEXT_OPEN if s.holds_to_next_open else SESSIONS, "until": s.exit_session(session),
            "basis": "the setup's current hold plan (the alert recorded none)"}


def hold_span(data_dir: Path, contract: str, session: date, plan: dict, bars_of=None) -> dict:
    """T-3361: the bars and end of a whole overnight hold: {bars, exit_at} or {pending: reason}. The entry session's
    bars, every later session's up to ``plan['until']``: a NEXT_OPEN hold ends at the open of the next session's first
    bar (lifecycle.plan_exit: the open, gap and all), a SESSIONS hold at the plan exit of its last session (else that
    session's close). A session with no recorded bar of the contract is pending, never judged on fewer days.
    ``bars_of(day)`` -> the contract's 1-minute candles of that day (default: RecordedBars of the replay data)."""
    from types import SimpleNamespace
    import shared.session
    from ideas.ideas.option_lane.audit import NEXT_OPEN
    if bars_of is None:
        from backtest.sandbox.ports import RecordedBars

        def bars_of(day):
            return session_bars(RecordedBars(Path(data_dir), day), contract, day)
    until = plan.get("until")
    if until is None:
        return {"pending": plan.get("basis") or "no hold plan"}
    held, day = list(bars_of(session)), session
    while day < until:
        day = shared.session.next_session(day)
        got = sorted(bars_of(day), key=lambda b: b.open_time)
        if not got:
            return {"pending": f"held until {until.isoformat()}: no recorded bar of {contract} on {day.isoformat()} yet"}
        if plan["hold"] == NEXT_OPEN:
            first = got[0]
            held.append(SimpleNamespace(open_time=first.open_time, open=first.open, high=first.open, low=first.open,
                                        close=first.open))
            return {"bars": held, "exit_at": first.open_time + timedelta(minutes=1)}
        held += got
    plan_at, close_at = session_exits(until)
    return {"bars": held, "exit_at": plan_at or close_at}


def session_bars(bars, contract: str, session: date) -> list:
    """The contract's 1-minute candles of ``session`` only (IST date), from a RecordedBars."""
    return [c for c in bars.minute(contract) if c.open_time.astimezone(IST).date() == session]


def score(row: dict, outcome: dict, lot: float | None, costs: dict) -> dict:
    """R and the after-cost result per 1 lot of one walked alert (None where it cannot be said)."""
    from option_charges import round_trip
    entry, stop, exit_price = row.get("entry"), row.get("stop"), outcome.get("exit")
    out = {**outcome, "r": None, "net_per_lot": None, "lot_size": lot}
    if exit_price is None or entry is None or stop is None or entry <= stop:
        return out
    out["r"] = round((exit_price - entry) / (entry - stop), 3)
    if lot:
        charges = round_trip(entry, exit_price, lot, costs, "NFO", row.get("contract"))
        if charges is not None:
            out["net_per_lot"] = round((exit_price - entry) * lot - charges, 2)
        out["net_target_first"] = out["net_per_lot"]   # the same unless a bar touched both (then: out at T1)
        target = outcome.get("target")
        if outcome.get("ambiguous") and target is not None:
            charges = round_trip(entry, float(target), lot, costs, "NFO", row.get("contract"))
            out["net_target_first"] = None if charges is None else round((float(target) - entry) * lot - charges, 2)
    return out


def run_exit_plan(run_dir: Path) -> str:
    """The exit plan a run was replayed with: its own config copy (run_day ``--override`` writes ``ideas.override.yaml``
    into the run folder), else the checkout's config/ideas.yaml (owner 12 Nov 2026: a run replayed with the plan exit is
    judged with the plan exit, never with the checkout's)."""
    from backtest.sandbox.run_day import OVERRIDE_FILE
    from shared.contracts.ideas_params import load_params
    own = Path(run_dir) / OVERRIDE_FILE
    return lane_exit_variant(load_params(own) if own.is_file() else None)


def run_outcomes(run_dir: Path, write: bool = False, models: tuple = ("base", "stress"),
                 exit_plan: str | None = None) -> list[dict]:
    """Every ALERTED decision of one run folder with its outcome; ``write``: also to its ``lane_outcomes.json``.
    ``exit_plan`` ("plan" or "close"): judge with it; None = the run's own (``run_exit_plan``).

    Each alert also carries ``execution``: {model: the execution-aware outcome} (backtest.research.execution: fills at
    the bid / ask from the measured spread, slippage, stop gaps, T1 only on a trade-through; MM-MVP-024) for each of
    ``models``, beside the matrix's own touch-and-exit figure above. Charges use the session's dated fee schedule; each contract's slippage tick is its own
    (research.scorecard.tick_of: the instrument master's, else NSE/FAOP/70382 from the strike, else 0.05)."""
    from backtest.research import costs as research_costs
    from backtest.research import execution
    from backtest.sandbox.lane_pass import read_lane
    from backtest.research.scorecard import tick_of
    from backtest.sandbox.ports import RecordedBars, ReplayCatalogue
    from option_charges import friction_for
    run_dir = Path(run_dir)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    session = date.fromisoformat(manifest["session"])
    data_dir = Path(manifest["inputs"]["data_dir"])
    bars = RecordedBars(data_dir, session)
    master = {r["tradingsymbol"]: r for r in ReplayCatalogue(data_dir, session).nfo()}
    lots = {name: r.get("lot_size") for name, r in master.items()}
    costs, _ = research_costs.dated(session)
    plan_at, close_at = session_exits(session)
    variant = exit_plan or run_exit_plan(run_dir)
    exit_at = close_at if variant == "close" else plan_at   # the touch walk's end (None: every bar of the session)
    out = []
    for row in read_lane(run_dir):
        if row.get("state") != "ALERTED" or not row.get("contract"):
            continue
        fired = datetime.fromisoformat(row["fired_at"])
        start = fired.replace(second=0, microsecond=0) + timedelta(minutes=1)
        target = (row.get("targets") or [None])[0]
        minute = session_bars(bars, row["contract"], session)
        ticks_of = tape_ticks(data_dir, session, row["contract"])   # finer data for a bar touching both levels
        walked = walk(float(row["entry"]), float(row["stop"]), float(target) if target is not None else None,
                      minute, start, exit_at, ticks_of)
        walked["target"] = target
        lot = lots.get(row["contract"])
        cell = friction_for(row["contract"], float(row["entry"]), row["fired_at"])
        tick, _ = tick_of(row["contract"], row["symbol"], _tick((master.get(row["contract"]) or {}).get("tick_size")))
        executed = {m: execution.simulate(ask=float(row["entry"]), stop=float(row["stop"]),
                                          target=float(target) if target is not None else None, bars=minute,
                                          start=start, exit_at=execution.exit_time(variant, start, plan_at, close_at),
                                          lot=float(lot) if lot else None, model=execution.MODELS[m], cell=cell,
                                          tick=tick, costs=costs, symbol=row["contract"],
                                          bar_close=execution.bar_close(row.get("quote")), ticks_of=ticks_of)
                    for m in models}
        out.append({"trigger_id": row.get("trigger_id"), "idea_id": row.get("idea_id"), "event_id": row.get("event_id"),
                    "symbol": row["symbol"], "side": row["side"], "family": row["family"], "source": row["source"],
                    "bar_close_at": row["bar_close_at"], "contract": row["contract"], "entry": row["entry"],
                    "stop": row["stop"], "t1": target, "tape": row.get("tape"),
                    **score(row, walked, float(lot) if lot else None, costs), "execution": executed})
    if write:
        (run_dir / OUTCOME_FILE).write_text(json.dumps({"label": LABEL, "session": session.isoformat(), "alerts": out},
                                                       indent=1, default=str), encoding="utf-8")
    return out


def tape_ticks(data_dir: Path, session: date, contract: str):
    """``ticks_of(bar)`` for the one ambiguous-bar resolver: the contract's recorded trades (the tick tape,
    ports.tape_minutes) inside a 1-minute bar as (exchange time, price), oldest first; [] when the day has no tape of
    it. The tape is read only when a bar touching both levels asks (once per contract)."""
    from datetime import timezone
    cache: dict = {}

    def ticks_of(bar) -> list:
        if "tape" not in cache:
            from backtest.sandbox.ports import tape_minutes
            day = tape_minutes(data_dir, session, contract)
            cache["tape"] = [((t.ts_exchange if t.ts_exchange.tzinfo else t.ts_exchange.replace(tzinfo=timezone.utc)),
                              float(t.ltp)) for t in (day or {}).get("tape") or [] if t.ts_exchange is not None]
        return [(at, px) for at, px in cache["tape"] if bar.open_time <= at < bar.close_time]
    return ticks_of


def _tick(value) -> float | None:
    """A catalogue tick_size ("" when the recorded master has none) as a number, else None."""
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def summary(rows: list[dict]) -> dict:
    """Alerts, judged (bars after the alert), wins (T1), win rate, average R and the after-cost total per 1 lot, with
    the outcomes apart (MM-MVP-024): T1, stop, time exits positive / negative / near-flat after costs, unjudged (no bar
    after the alert) and no lot size (contract missing from the catalogue: no ₹ figure)."""
    from backtest.research.execution import NEAR_FLAT_R
    judged = [r for r in rows if r["result"] != NO_BARS and r["r"] is not None]
    wins = sum(1 for r in judged if r["result"] == T1)
    nets = [r["net_per_lot"] for r in judged if r["net_per_lot"] is not None]
    timed = [r for r in judged if r["result"] == TIME]

    def flat(r):   # within NEAR_FLAT_R of zero after costs, in R of 1 lot (entry - stop) x lot size
        if r.get("entry") is None or r.get("stop") is None:
            return False
        risk = (float(r["entry"]) - float(r["stop"])) * float(r.get("lot_size") or 0)
        return r["net_per_lot"] is not None and risk > 0 and abs(r["net_per_lot"] / risk) < NEAR_FLAT_R
    return {"alerts": len(rows), "judged": len(judged), "t1": wins,
            "stop": sum(1 for r in judged if r["result"] == STOP), "time": len(timed),
            "time_positive": sum(1 for r in timed if not flat(r) and (r["net_per_lot"] or 0) > 0),
            "time_negative": sum(1 for r in timed if not flat(r) and (r["net_per_lot"] or 0) <= 0),
            "time_flat": sum(1 for r in timed if flat(r)),
            "unjudged": sum(1 for r in rows if r["result"] == NO_BARS or r["r"] is None),
            "no_lot": sum(1 for r in rows if r["result"] != NO_BARS and r.get("lot_size") is None),
            "win_rate": round(wins / len(judged), 3) if judged else None,
            "avg_r": round(sum(r["r"] for r in judged) / len(judged), 3) if judged else None,
            "net_per_lot": round(sum(nets), 2) if nets else None, "net_judged": len(nets)}


def good(row: dict) -> bool:
    """A good alert: it reached T1, or it ended above its costs."""
    return row["result"] == T1 or (row.get("net_per_lot") is not None and row["net_per_lot"] > 0)


def compare(before: list[dict], after: list[dict]) -> dict:
    """Before and after on one day, joined on the trigger id: what reached, what the change dropped (and how many of
    those were good)."""
    kept = {r["trigger_id"] for r in after}
    dropped = [r for r in before if r["trigger_id"] not in kept]
    return {"before": summary(before), "after": summary(after), "dropped": len(dropped),
            "dropped_good": sum(1 for r in dropped if good(r)),
            "dropped_judged": sum(1 for r in dropped if r["result"] != NO_BARS),
            "new_in_after": sum(1 for r in after if r["trigger_id"] not in {b["trigger_id"] for b in before})}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Outcomes of the options lane's alerts in two replay folders "
                                                 "(SIMULATED; no Kite, no orders).")
    parser.add_argument("--before", required=True)
    parser.add_argument("--after", required=True)
    parser.add_argument("--days", required=True)
    args = parser.parse_args(argv)
    report = {"label": LABEL, "days": {}}
    for day in [d.strip() for d in args.days.split(",") if d.strip()]:
        b = with_ids(Path(args.before) / day)
        a = with_ids(Path(args.after) / day, write=True)
        report["days"][day] = compare(b, a)
        c = report["days"][day]
        print(f"{day} alerts {c['before']['alerts']} -> {c['after']['alerts']} | win rate {c['before']['win_rate']} -> "
              f"{c['after']['win_rate']} | avg R {c['before']['avg_r']} -> {c['after']['avg_r']} | after costs per lot "
              f"{c['before']['net_per_lot']} -> {c['after']['net_per_lot']} | dropped {c['dropped']} "
              f"(good {c['dropped_good']}, judged {c['dropped_judged']})")
    print(json.dumps(report, indent=1, default=str))
    return 0


def with_ids(run_dir: Path, write: bool = False) -> list[dict]:
    """``run_outcomes`` with each alert's trigger id from the run's lane log (the join key between two runs)."""
    from backtest.sandbox.run_day import _repository, SANDBOX_DB
    rows = run_outcomes(run_dir, write)
    with _repository(Path(run_dir) / SANDBOX_DB).connect() as conn:
        ids = {r["idea_id"]: r["trigger_id"] for r in conn.execute(
            "SELECT idea_id, trigger_id FROM option_lane_log WHERE state='ALERTED' AND idea_id IS NOT NULL")}
    for r in rows:
        r["trigger_id"] = r.get("trigger_id") or ids.get(r.get("idea_id"))
    return rows


if __name__ == "__main__":
    sys.exit(main())
