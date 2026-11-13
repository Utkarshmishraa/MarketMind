"""The pieces every pre-registered index study shares (EMA crossover study 4 Nov, T-2642 strategy matrix 5 Nov): the
instruments, the development windows (S2 holdout + embargo dropped, selection / out-of-sample cut), the plan window
from shared.session, and the one metric set. RESEARCH ONLY; imports no live service module and no user-strategy
module, so any offline study can use it. (backtest.tools.study_common is the older option-study scoring: Holm, paired
bootstrap, run_layer.)"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median
from types import SimpleNamespace

from shared.contracts.kite_names import INDEX_SPOT_NAMES

ROOTS = ("NIFTY", "BANKNIFTY")
INSTRUMENTS = {INDEX_SPOT_NAMES[root]: root for root in ROOTS}   # spot index name -> option root (kite_names)
LAST_ENTRY_BEFORE_EXIT = timedelta(minutes=45)   # the last signal bar closes this long before the exit time
SELECTION_END, OOS_FROM = "2021-12-31", "2022-01-01"


def plan_window(entry_from: str) -> tuple[str, str, str]:
    """(entry_from, entry_until, exit_by): today's plan exit (early_exit.yaml through shared.session, applied to every
    replayed session so all variants and eras share one exit) and LAST_ENTRY_BEFORE_EXIT before it."""
    import shared.session
    from backtest.core import engine
    from shared.contracts.session_date import ist_today
    today = ist_today()
    exit_at = shared.session.resolve_time(engine.load_params()["plan_exit"]["spec"], today)
    until = (datetime.combine(today, exit_at) - LAST_ENTRY_BEFORE_EXIT).time()
    return entry_from, until.strftime("%H:%M"), exit_at.strftime("%H:%M")


RESEARCH_CONFIG = Path(__file__).resolve().parents[2] / "config" / "backtest.yaml"
RESEARCH_SPLIT_RULE = "fixed_research_holdout_v1"   # T-3317


def research_holdout_from() -> str:
    """T-3317: the one research holdout start (backtest.yaml ``research_split.holdout_from``, settings registry
    backtest.research_holdout_from). A fixed date, so the boundary never moves when the stored history grows. A missing
    or malformed value raises: no study runs on a guessed split."""
    from config_cache import parse_yaml
    data = parse_yaml(RESEARCH_CONFIG.read_bytes(), str(RESEARCH_CONFIG)) or {}
    value = (data.get("research_split") or {}).get("holdout_from")
    return date.fromisoformat(str(value)).isoformat()


def research_history_from() -> str:
    """Owner 13 Nov 2026: the first session a research study tests (backtest.yaml ``history_from``, settings registry
    backtest.history_from; the same date the nightly backtest scores from). Sessions before it are in no set of
    ``research_split``; a study may still read their bars as indicator warm-up. Missing or malformed raises."""
    from backtest.core import history_from
    from config_cache import parse_yaml
    return history_from(parse_yaml(RESEARCH_CONFIG.read_bytes(), str(RESEARCH_CONFIG)) or {}).isoformat()


def research_embargo_from(holdout_from: str | None = None) -> str:
    """The first embargo session: the validation.yaml embargo width (``splits.embargo_sessions``) of trading sessions
    before the holdout start, counted on the market calendar (shared.session), never on the data a copy holds."""
    import shared.session
    from backtest.splits import embargo_sessions
    day = date.fromisoformat(holdout_from or research_holdout_from())
    for _ in range(embargo_sessions()):
        day = shared.session.previous_session(day)
    return day.isoformat()


def research_split(sessions) -> dict:
    """T-3317: the one development / embargo / holdout split of every research tool over stored history. Sessions
    from history_from (owner 13 Nov 2026) and before the embargo are development, the embargo sessions are read by
    nobody, sessions from the pinned holdout start are holdout; the validation.yaml calibration sessions (already looked
    at) and the sessions before history_from (warm-up bars only) are in no set."""
    from backtest.splits import calibration_sessions
    hold_from = research_holdout_from()
    gap_from = research_embargo_from(hold_from)
    first = research_history_from()
    seen = set(calibration_sessions())
    ordered = sorted({str(s)[:10] for s in sessions} - seen)
    return {"rule": RESEARCH_SPLIT_RULE, "history_from": first, "holdout_from": hold_from, "embargo_from": gap_from,
            "before_history": sum(1 for s in ordered if s < first),
            "development": [s for s in ordered if first <= s < gap_from],
            "embargo": [s for s in ordered if gap_from <= s < hold_from],
            "holdout": [s for s in ordered if s >= hold_from]}


def development_windows(sessions: list[str]) -> dict:
    """Research development (research_split: holdout + embargo dropped), cut into the selection and out-of-sample
    windows."""
    split = research_split(sessions)
    dev = split["development"]
    return {"development": set(dev), "range": [dev[0], dev[-1]] if dev else None,
            "history_from": split["history_from"], "holdout_from": split["holdout_from"], "embargo": len(split["embargo"]),
            "selection": {s for s in dev if s <= SELECTION_END}, "oos": {s for s in dev if s >= OOS_FROM}}


def metrics(rows: list[dict]) -> dict:
    """Every number the study reports show, from labelled rows (net_r / net_rupees after costs)."""
    from strategy_lab.stats import bootstrap_ci
    if not rows:
        return {"trades": 0}
    rows = sorted(rows, key=lambda r: r["entry_at"])
    r = [x["net_r"] for x in rows]
    wins, losses = [x for x in r if x > 0], [x for x in r if x <= 0]
    avg_w = sum(wins) / len(wins) if wins else 0.0
    avg_l = -sum(losses) / len(losses) if losses else 0.0
    rupees = [x["net_rupees"] for x in rows]
    peak = cum = dd = 0.0
    streak = longest = 0
    for x in rupees:
        cum += x
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
        streak = streak + 1 if x <= 0 else 0
        longest = max(longest, streak)
    pos, neg = sum(x for x in rupees if x > 0), -sum(x for x in rupees if x <= 0)
    lo, hi = bootstrap_ci([SimpleNamespace(session=x["session"], r=x["net_r"]) for x in rows])
    by_session: dict = defaultdict(list)
    for x in rows:
        by_session[x["session"]].append(x["net_r"])
    hold = [(datetime.fromisoformat(x["exit_at"]) - datetime.fromisoformat(x["entry_at"])).total_seconds() / 60
            for x in rows]
    return {"trades": len(rows), "sessions": len(by_session), "win_rate": round(len(wins) / len(r), 4),
            "breakeven_win_rate": round(avg_l / (avg_w + avg_l), 4) if avg_w + avg_l > 0 else None,
            "avg_win_r": round(avg_w, 4), "avg_loss_r": round(-avg_l, 4),
            "mean_net_r": round(sum(r) / len(r), 4), "total_net_r": round(sum(r), 2),
            "mean_net_r_ci95": [lo, hi], "net_rupees_total": round(sum(rupees)), "net_rupees_mean": round(sum(rupees) / len(rupees)),
            "profit_factor": round(pos / neg, 3) if neg > 0 else None, "max_drawdown_rupees": round(dd),
            "longest_losing_streak": longest, "holding_minutes_median": round(median(hold), 1),
            "cost_per_trade_rupees": round(sum(x["cost_rupees"] for x in rows) / len(rows), 1),
            "cost_per_trade_r": round(sum(x["cost_r"] for x in rows) / len(rows), 4),
            "mfe_r_mean": round(sum(x["mfe_r"] for x in rows) / len(rows), 3),
            "mae_r_mean": round(sum(x["mae_r"] for x in rows) / len(rows), 3),
            "underlying_gross_r_mean": round(sum(x["underlying_r"] for x in rows) / len(rows), 4),
            "outcomes": {o: sum(1 for x in rows if x["outcome"] == o) for o in ("TARGET", "STOP", "TIME")}}
