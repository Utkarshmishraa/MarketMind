"""T-4333 (owner 21 Nov 2026: "pre-register neighbour readings for the rules that lack them so the grader can grade them"): the live My strategies whose
rows of the research rule library declare ONE reading, given pre-registered neighbour readings. RESEARCH ONLY: no Kite call, no idea, no alert, no order,
and the live strategy file is never changed.

Why: the library's SMALL EDGE needs "most neighbour readings above zero", so a row with no neighbours can never be graded above NO EDGE
(``grader_power``: a rule with no declared neighbour readings can never reach SMALL EDGE). A neighbour is the same rule with ONE setting moved a little
(Bailey and Lopez de Prado 2014; Harvey, Liu and Zhu 2016: a result must survive its neighbourhood). The set is DERIVED from each strategy's own settings
by one fixed rule, here, before any neighbour result was read (pre-registered 21 Nov 2026, ``t4333_my_neighbours_preregistration.json``):

  ema_down / ema_up        the average pair moved by one fast step and two slow steps (fast -1 / slow -2, fast +1 / slow +2), when the cross is used
  timeframe_short / _long  the candle one step down / up the allowed list (5, 10, 15, 30, 45, 60 minutes)
  window_early / _late     the time-of-day window moved 30 minutes (its end when it opens with the session, else the whole window, its width kept)
  adx_looser / _tighter    the ADX minimum moved by 5, when ADX is used
  rsi_looser / _tighter    the RSI minimum moved by 5 (the lower bound), when RSI is used

Each is a counted try. The PRIMARY reading is the live setup itself, byte for byte the generic detector's (``my_strategy_rules.live_signals``): its
figure, its forward record since 8 Nov 2026 and its tries are unchanged. The library's own ``tier_of`` reads the readings.
"""
from __future__ import annotations

import hashlib
import json

from backtest import research_rules as rr
from backtest.tools import my_strategy_rules as msr
from backtest.tools.my_late_day_rule import moved
from shared.contracts.setup_evaluator import TIMEFRAMES

PREREG_FILE = "t4333_my_neighbours_preregistration.json"
LINE = msr.LINE
WINDOW_STEP, ADX_STEP, RSI_STEP = 30, 5, 5
# row name -> the live strategy id: the rows that declared no neighbour readings (grader_power: NO_NEIGHBOURS) and that the library found positive with t >= 2
ROWS = {
    "MY_STRONG_RUNNING_TREND": "strong-running-trend",
    "MY_INDEX_BREAKOUT_EMA_45": "index-breakout-ema-45",
    "MY_INDEX_EMA_9_20_45_BREAKOUT": "index-ema-9-20-45-breakout",
    "MY_OTHER_INDEX_BREAKDOWN_DEMA_45": "other-index-breakdown-dema-45",
    "MY_BANKNIFTY_BREAKDOWN_DEMA_15": "banknifty-breakdown-dema-15",
    "MY_NIFTY_TREND_CALLS_2_SESSIONS": "nifty-trend-calls-2-sessions",
    "MY_STOCK_BREAKDOWN_EMA_30": "stock-breakdown-ema-30",
}


def derive(cfg: dict) -> dict[str, tuple[tuple[str, ...], object]]:
    """{neighbour name: (path, value)} from one strategy's effective config, by the fixed rule of the module docstring."""
    out: dict[str, tuple[tuple[str, ...], object]] = {}
    ema = cfg.get("ema") or {}
    if ema.get("mode") != "off" and ema.get("fast") and ema.get("slow"):
        out["ema_down"] = (("ema",), {"fast": int(ema["fast"]) - 1, "slow": int(ema["slow"]) - 2})
        out["ema_up"] = (("ema",), {"fast": int(ema["fast"]) + 1, "slow": int(ema["slow"]) + 2})
    tf = int(cfg["timeframe_minutes"])
    steps = list(TIMEFRAMES)
    if tf in steps:
        i = steps.index(tf)
        if i > 0:
            out["timeframe_short"] = (("timeframe_minutes",), steps[i - 1])
        if i + 1 < len(steps):
            out["timeframe_long"] = (("timeframe_minutes",), steps[i + 1])
    window = (cfg.get("extras") or {}).get("time_window") or {}
    if window.get("enabled"):
        lo, hi = int(window.get("from_minutes_after_open") or 0), int(window["to_minutes_after_open"])
        if lo == 0:   # a window that opens with the session: its end moves
            out["window_early"] = (("extras", "time_window"), {"to_minutes_after_open": hi - WINDOW_STEP})
            out["window_late"] = (("extras", "time_window"), {"to_minutes_after_open": hi + WINDOW_STEP})
        else:         # a window that starts later: the whole window moves, its width kept
            out["window_early"] = (("extras", "time_window"), {"from_minutes_after_open": lo - WINDOW_STEP, "to_minutes_after_open": hi - WINDOW_STEP})
            out["window_late"] = (("extras", "time_window"), {"from_minutes_after_open": lo + WINDOW_STEP, "to_minutes_after_open": hi + WINDOW_STEP})
    adx = (cfg.get("extras") or {}).get("adx") or {}
    if adx.get("enabled"):
        out["adx_looser"] = (("extras", "adx", "min"), float(adx["min"]) - ADX_STEP)
        out["adx_tighter"] = (("extras", "adx", "min"), float(adx["min"]) + ADX_STEP)
    rsi = (cfg.get("extras") or {}).get("rsi") or {}
    if rsi.get("enabled"):
        out["rsi_looser"] = (("extras", "rsi", "min"), float(rsi["min"]) - RSI_STEP)
        out["rsi_tighter"] = (("extras", "rsi", "min"), float(rsi["min"]) + RSI_STEP)
    return out


def neighbours_of(strategy_id: str) -> dict:
    _settings, strategy = msr.strategy_of(strategy_id)
    return derive(strategy.config)


def _rule(strategy_id: str):
    """The detector of one row: the primary reading and each derived neighbour, one event per live signal on the row's own plan."""
    names = list(neighbours_of(strategy_id))

    def research_rule(inp: rr.RuleInput) -> list[dict]:
        settings, strategy = msr.strategy_of(inp.params["my_strategy"])
        if not inp.intraday or not inp.bar_minutes:
            return []
        exits = msr.exit_series(strategy.config["hold"]["horizon"], inp.intraday, msr._route_params(), inp.bar_minutes)
        out = [ev for _, _, _, ev in msr.live_signals(inp, settings, strategy, exits)]
        for name, (path, value) in derive(strategy.config).items():
            if not inp.wants(name):   # the forward run reads the primary only
                continue
            near = moved(strategy, path, value)
            out += [{**ev, "reading": name} for _, _, _, ev in msr.live_signals(inp, settings, near, exits)]
        return out

    research_rule.tries = [(LINE, rr.PRIMARY), *[(LINE, n) for n in names]]
    return research_rule


strong_running_trend = _rule("strong-running-trend")
index_breakout_ema_45 = _rule("index-breakout-ema-45")
index_ema_9_20_45_breakout = _rule("index-ema-9-20-45-breakout")
other_index_breakdown_dema_45 = _rule("other-index-breakdown-dema-45")
banknifty_breakdown_dema_15 = _rule("banknifty-breakdown-dema-15")
nifty_trend_calls_2_sessions = _rule("nifty-trend-calls-2-sessions")
stock_breakdown_ema_30 = _rule("stock-breakdown-ema-30")


def version_of(row: dict) -> str:
    """The row's strategy as configured is part of the rule: a change of its settings is a new version (and new tries)."""
    _settings, strategy = msr.strategy_of(row["params"]["my_strategy"])
    return hashlib.sha256(json.dumps(strategy.config, sort_keys=True, default=str).encode()).hexdigest()[:12]


def check_row(row: dict) -> None:
    if row.get("name") not in ROWS or row.get("preregistration") != PREREG_FILE:
        raise ValueError(f"not a row of {PREREG_FILE}")
    msr.strategy_of(row["params"]["my_strategy"])


def grade(lines: dict, bh_q: float | None, forward: dict | None = None) -> dict:
    """The library's own tier (``research_rules.tier_of``) of one row from its development re-run: ``lines`` {reading: {n, mean, t, first, second}} (the
    primary and each neighbour, as ``run_row`` stores them) and the stored whole-search correction's q for the primary line (the 38 new tries move it a
    little; the nightly run recomputes it, this is the best figure held now). Nothing here relabels: a missing check says so."""
    def block(x: dict) -> dict:
        return {"n": x.get("n"), "mean": x.get("mean"), "t": x.get("t")}

    prim = lines[rr.PRIMARY]
    line = {"all": block(prim), "halves": {"first": {"n": prim.get("first_n") or 0, "mean": prim.get("first")}, "second": {"n": prim.get("second_n") or 0, "mean": prim.get("second")}}}
    neighbours = [block(v) for k, v in lines.items() if k != rr.PRIMARY]
    return rr.tier_of(line, neighbours, None, bh_q, forward)


def register(evaluated_at: str, path=None) -> int:
    """Add the neighbour readings of the seven rows to the study register (research_trials.jsonl) as counted tries (the primary readings are already counted)."""
    from backtest import trial_ledger
    rows = []
    for name, sid in ROWS.items():
        rows += trial_ledger.study_rows_for("T-4333", "backtest.tools.my_strategy_neighbours", ["MODELLED_OPTION"], evaluated_at, version_of({"params": {"my_strategy": sid}}),
                                            name, [f"neighbour {n}" for n in neighbours_of(sid)])
    return trial_ledger.register(rows, path or trial_ledger.STUDY_REGISTER)


if __name__ == "__main__":   # python -m backtest.tools.my_strategy_neighbours <evaluated-at>
    import sys
    print(register(sys.argv[1]), "tries registered")
