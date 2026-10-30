"""T-859 stop slippage replay (REPLAY ONLY, report only: nothing here changes a live rule, idea or database).

Question (16 Oct 2026 session outcomes): option ideas showed adverse excursions of 1.02-1.18 R at the stop. Would each
family's own premium-stop floor (config/ideas.yaml min_risk_pct: options 17.5, staged 12.0), or a stop triggered on the
recorded BID instead of the candle low, change how far beyond the planned stop a stop exit fills?

For every ACTIVATED option idea of one recorded session (read from a COPY of the orchestrator database):
  * candle replay: the real Kite 1-minute premium bars of the idea's contract (backtest cache, options_minute) after the
    activation bar, stepped with orchestrator.ideas.lifecycle.step_option until the plan exit (resolved per session by
    orchestrator.session_outcomes.plan_exit_time through market_schedule). Stop = min(the IDEA stop, entry x (1 - floor
    / 100)) for floor 12.0 and 17.5 (the floor only widens a stop, as staged.py / options.py apply it). For each stop
    exit: the fill (the stop, or the bar open on a gap; audit Q-008) and the stop bar's low, both in R beyond the stop.
  * bid stop: the session's quote tapes (quote_tape files: what Insight fetched and what the Desk gate used). The first
    taped quote after activation whose bid is at or below the stop exits at that bid. The tapes are sparse (gate and
    card moments only), so most ideas have NO_TAPE after activation; the count is reported, never filled in.

    python -m replay_lab.tools.stop_slippage_study --db <copy of orchestrator.sqlite3> --session 2026-10-16 \\
        --tapes <live_sessions root> [--json out.json]

Kite is never contacted (cache and tape files only). R is on the premium risk (entry - stop) of the variant's stop.
"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta
from pathlib import Path

from orchestrator.ideas.lifecycle import PLAN_EXIT_REASON, Idea, step_option
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.staged import nice_premium

FLOORS = (12.0, 17.5)        # config/ideas.yaml staged.min_risk_pct / options.min_risk_pct (repo values, 17 Oct 2026)
LABEL = "REPLAY ONLY (T-859): report, no rule change"


def _at(value) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo is not None else None


def floor_stop(entry: float, stop: float, floor_pct: float) -> float:
    """The stop with a premium floor: never tighter than ``floor_pct`` below entry, never tighter than the IDEA stop."""
    return min(stop, nice_premium(entry * (1 - floor_pct / 100), round_down=True))


def window(bars: list[Bar], activated_at: datetime, plan_exit_at: datetime) -> list[Bar]:
    return [b for b in bars if b.ts + timedelta(minutes=1) > activated_at and b.ts + timedelta(minutes=1) <= plan_exit_at]


def candle_stop(entry: float, stop: float, targets: list[float], bars: list[Bar], activated_at: datetime,
                params: dict, symbol: str = "X") -> dict:
    """step_option over ``bars`` (already the exit window): how the idea ends and, for an initial-stop exit, the fill and
    the stop bar's low in R beyond the stop."""
    idea = Idea(idea_id=f"T859:{symbol}", kind="OPTION", symbol=symbol, side="BUY", family="STAGED", horizon="OPTION",
                entry=entry, entry_at=activated_at, stop=stop, targets=list(targets), reasons=[],
                opened_session=activated_at.astimezone(IST).date(), contract={"option_type": "CE"}, status="ACTIVE",
                leg_entry=entry)
    risk = entry - stop
    for bar in bars:
        step_option(idea, bar, 1, params)
        if idea.status != "ACTIVE":
            last = idea.events[-1]
            # T-2348: the lifecycle itself closes at the plan exit (TIME_EXIT, reason PLAN_EXIT): the study's own name
            kind = "PLAN_EXIT" if last.type == "TIME_EXIT" and last.detail.get("reason") == PLAN_EXIT_REASON else last.type
            out = {"exit": kind, "exit_at": last.at.isoformat(), "fill": last.price,
                   "r": round((last.price - entry) / risk, 3)}
            if last.type == "STOP_HIT":
                out.update(r_beyond_fill=round((stop - last.price) / risk, 3) + 0.0,
                           r_beyond_bar_low=round(max(stop - bar.low, 0.0) / risk, 3) + 0.0)
            return out
    close = bars[-1].close if bars else entry
    return {"exit": "PLAN_EXIT", "exit_at": bars[-1].ts.isoformat() if bars else None, "fill": close,
            "r": round((close - entry) / risk, 3)}


def load_tapes(folder: Path) -> dict[str, list[tuple[datetime, dict]]]:
    """tradingsymbol -> [(received_at, leg)] sorted, from every quote_tape file of one session folder (read only)."""
    from quote_tape import TAPE_FILES
    out: dict[str, list[tuple[datetime, dict]]] = {}
    for name in TAPE_FILES:
        path = folder / name
        if not path.exists():
            continue
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                    out.setdefault(row["q"]["tradingsymbol"], []).append((datetime.fromisoformat(row["r"]),
                                                                          row["q"].get("leg") or {}))
                except (ValueError, KeyError, TypeError):
                    continue   # a torn line is skipped, never guessed
    for rows in out.values():
        rows.sort(key=lambda r: r[0])
    return out


def bid_stop(entry: float, stop: float, quotes: list[tuple[datetime, dict]], activated_at: datetime,
             plan_exit_at: datetime) -> dict:
    after = [(t, leg) for t, leg in quotes if activated_at <= t <= plan_exit_at]
    if not after:
        return {"state": "NO_TAPE", "quotes": 0}
    risk = entry - stop
    for t, leg in after:
        bid = leg.get("bidprice")
        if isinstance(bid, (int, float)) and 0 < bid <= stop:
            return {"state": "STOPPED", "quotes": len(after), "at": t.isoformat(), "fill": bid,
                    "r_beyond_fill": round((stop - bid) / risk, 3) + 0.0}
    return {"state": "NOT_STOPPED_ON_TAPE", "quotes": len(after)}


def _agg(rows: list[dict], key: str) -> dict:
    values = [r[key] for r in rows if r.get(key) is not None]
    return {"n": len(values), "mean": round(sum(values) / len(values), 3) if values else None,
            "max": max(values) if values else None}


def study(ideas: list[dict], bars_for, tapes: dict, plan_exit_at, params: dict) -> dict:
    """Pure given its inputs: ``bars_for(tradingsymbol)`` -> 1-minute premium bars, ``plan_exit_at(day)`` -> datetime."""
    rows, skipped = [], {}
    for idea in ideas:
        events = [e for e in idea.get("events") or [] if not e.get("void_reason")]
        plan = next((e for e in events if e["type"] == "IDEA"), None)
        act = next((e for e in events if e["type"] == "ACTIVATED"), None)
        contract = idea.get("contract") or {}
        if idea.get("kind") != "OPTION" or act is None or not contract.get("tradingsymbol"):
            continue
        entry = float(act.get("price") or idea.get("entry"))
        stop = float(((plan or act).get("detail") or {}).get("stop") or idea.get("stop"))
        targets = list(((plan or act).get("detail") or {}).get("targets") or idea.get("targets") or [])
        activated_at = _at(act["at"])
        if not targets or stop >= entry or activated_at is None:
            skipped["levels"] = skipped.get("levels", 0) + 1
            continue
        end = plan_exit_at(activated_at.astimezone(IST).date())
        bars = window(bars_for(contract["tradingsymbol"]), activated_at, end)
        if not bars:
            skipped["no premium bars"] = skipped.get("no premium bars", 0) + 1
            continue
        row = {"family": idea.get("family"), "tradingsymbol": contract["tradingsymbol"], "entry": entry,
               "stop": stop, "stop_pct_below_entry": round((entry - stop) / entry * 100, 1),
               "activated_at": act["at"], "variants": {}}
        for floor in FLOORS:
            s = floor_stop(entry, stop, floor)
            res = candle_stop(entry, s, targets, bars, activated_at, params, contract["tradingsymbol"])
            res["stop"] = s
            res["floor_binding"] = s < stop
            res["bid_stop"] = bid_stop(entry, s, tapes.get(contract["tradingsymbol"], []), activated_at, end)
            row["variants"][f"floor {floor:g}"] = res
        rows.append(row)
    families: dict[str, dict] = {}
    for row in rows:
        fam = families.setdefault(row["family"] or "UNKNOWN", {})
        for name, res in row["variants"].items():
            fam.setdefault(name, []).append(res)
    summary: dict = {}
    for fam, by_variant in sorted(families.items()):
        for name, results in by_variant.items():
            stops = [r for r in results if r["exit"] == "STOP_HIT"]
            bids = [r["bid_stop"] for r in results]
            summary.setdefault(fam, {})[name] = {
                "activated": len(results), "stop_exits": len(stops),
                "floor_binding": sum(1 for r in results if r["floor_binding"]),
                "r_beyond_fill": _agg(stops, "r_beyond_fill"), "r_beyond_bar_low": _agg(stops, "r_beyond_bar_low"),
                "r_sum_gross": round(sum(r["r"] for r in results), 3),
                "bid_stop": {"with_tape": sum(1 for b in bids if b["state"] != "NO_TAPE"),
                             "stopped_on_bid": sum(1 for b in bids if b["state"] == "STOPPED"),
                             "r_beyond_fill": _agg([b for b in bids if b["state"] == "STOPPED"], "r_beyond_fill")}}
    for fam in summary:
        pcts = [r["stop_pct_below_entry"] for r in rows if (r["family"] or "UNKNOWN") == fam]
        summary[fam]["stop_pct_below_entry"] = {"min": min(pcts), "max": max(pcts)}
    return {"label": LABEL, "floors": list(FLOORS), "summary": summary, "skipped": skipped, "rows": rows}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", required=True, type=Path, help="a COPY of orchestrator.sqlite3 (read only)")
    ap.add_argument("--session", required=True, type=date.fromisoformat)
    ap.add_argument("--tapes", required=True, type=Path, help="the live_sessions root (<root>/<YYYY-MM-DD>/*.ndjson)")
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    from orchestrator.ideas.params import load_params
    from orchestrator.ideas.store import IdeaStore
    from orchestrator.session_outcomes import plan_exit_time
    from replay_lab.backtest import data_root, load_config
    from replay_lab.backtest.data import Cache
    config = load_config()
    cache = Cache(Path(data_root(config)), config)
    ideas = IdeaStore(args.db, "live").ideas(session=args.session.isoformat(), limit=2000, events="full")

    def plan_exit_at(day: date) -> datetime:
        exit_t, why = plan_exit_time(day)
        if exit_t is None:
            raise SystemExit(f"plan exit not resolved: {why}")
        return datetime.combine(day, exit_t, IST)
    report = study(ideas, cache.option_minutes, load_tapes(args.tapes / args.session.isoformat()), plan_exit_at,
                   load_params()["staged"])
    report["session"] = args.session.isoformat()
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=1))
    if args.json:
        args.json.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
