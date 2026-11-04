"""The pieces every pre-registered index study shares (EMA crossover study 4 Nov, T-2642 strategy matrix 5 Nov): the
instruments, the development windows (S2 holdout + embargo dropped, selection / out-of-sample cut), the plan window
from shared.session, and the one metric set. RESEARCH ONLY; imports no live service module and no user-strategy
module, so any offline study can use it. (backtest.tools.study_common is the older option-study scoring: Holm, paired
bootstrap, run_layer.)"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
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


def development_windows(sessions: list[str]) -> dict:
    """S2 development (holdout + embargo dropped), cut into the selection and out-of-sample windows."""
    from backtest.splits import embargoed_split
    split = embargoed_split(sessions)
    dev = sorted(split["development"])
    return {"development": set(dev), "range": [dev[0], dev[-1]] if dev else None,
            "holdout_from": (sorted(split["holdout"]) or [None])[0], "embargo": len(split.get("embargo") or []),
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
