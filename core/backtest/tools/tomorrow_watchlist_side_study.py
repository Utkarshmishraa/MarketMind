"""T-3215 (owner, 7 Nov 2026: the list for Sun 8 Nov had 8 PE / 4 CE picks on a day NIFTY rose 2.01 %, and HAL named a put and
a stock buy at once): does (a) one side per pick and (b) weighing the market's side improve Tomorrow's watchlist on the next
session, after costs, against today's list? RESEARCH only: nothing here changes a live rule, database or service, and nothing
calls Kite.

Only three stored lists exist (5, 6 and 8 Nov 2026), so the past lists are RECONSTRUCTED from the stored day candles, label
RECONSTRUCTED, through the one scoring (ideas.tomorrow_watchlist.score_day with its ``prefer``, market_way, market_order), each
session from its own and earlier bars, exactly as the T-3183 study (backtest/tools/tomorrow_watchlist_stretch_study.py, whose
trade, cost, session and universe rules are reused here, never copied). What a reconstruction cannot have: the next session's
results and expiries, the F&O list of the day (survivors), and option prices: every figure is the share's move after futures
fees, NOT an option result.

Fixed before any outcome was computed (PREREG, its digest is the config version in the research record):
* Sessions, trade (the pick's first named level, entry at the level or the open past it, exit at the next close H1 / 3 closes
  on H3), costs and the per-slot metric: the T-3183 rules.
* Control: today's list (prefer None: the option side follows the day, a setup keeps its own side; the market not weighed).
* Variants: PREFERS (setup, day, or none) x MARKETS (none, or trend / nifty_day x downrank / drop) minus the control: 14 tries.
* The market's side for session d's list: NIFTY 50's closed day and week EMA 9/20 read for the next session (trend: the owner's
  index rule, config/my_strategies.yaml nifty-trend-* extras.day_week_trend, through shared.contracts.setup_evaluator.closed_day_week_trend),
  or the sign of NIFTY's day move of at least 0.5 % (nifty_day: ideas.tomorrow_watchlist.market_way).
* A variant passes only with ALL of: H1 mean difference against the control > 0 and t >= MIN_T, > 0 under the stress cost, > 0
  in each half of development, > 0 in at least MIN_YEARS_POSITIVE of its years, and, for a drop variant, against the placebo
  (as many picks removed at random, in expectation) mean > 0 with t >= MIN_PLACEBO_T. The passing variant with the highest t
  is the answer; none: the measurement does not support it, and the report says so.
* Also reported, not a test: the list's put / call make-up on sessions the market's trend is up, and on sessions NIFTY rose
  1.5 % or more, under the control and each variant; and how many control picks named both sides.

    python -m backtest.tools.tomorrow_watchlist_side_study run --data <replay data>/backtest/day --out r.json --workers 6
    python -m backtest.tools.tomorrow_watchlist_side_study register --evaluated-at YYYY-MM-DD
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from datetime import date
from multiprocessing import Pool
from pathlib import Path
from statistics import mean
from typing import Mapping

from shared.contracts.setup_evaluator import closed_day_week_trend   # the owner's index rule (T-3165), the one reading of it
from backtest.tools import study_resources
from backtest.tools import tomorrow_watchlist_stretch_study as base

TICKET = "T-3215"
FAMILY = "TOMORROW_WATCHLIST_SIDE"
LAYER = base.LAYER
PREFERS = (None, "setup", "day")
MARKETS = (None, "trend|downrank", "trend|drop", "nifty_day|downrank", "nifty_day|drop")
UP_DAY_PCT = 1.5
PREREG = {"ticket": TICKET, "base": base.PREREG, "prefers": [str(p) for p in PREFERS], "markets": [str(m) for m in MARKETS],
          "trend": {"average": "EMA", "fast": 9, "slow": 20}, "nifty_day_min_pct": 0.5, "up_day_pct": UP_DAY_PCT,
          "primary": "H1 net per slot, session paired against today's list (prefer None, market not weighed)"}
VARIANTS = [f"{p}|{m}" for p in PREFERS for m in MARKETS]
CONTROL = "None|None"


def config_version() -> str:
    return hashlib.sha256(json.dumps(PREREG, sort_keys=True).encode()).hexdigest()[:12]


# ── pure ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def listed(candidates: list[dict], market: int | None, mode: str | None, top_n: int) -> list[dict]:
    """The list of one session under a market mode (candidates best first): the live market_order, then the top ``top_n``."""
    from ideas.tomorrow_watchlist import market_order
    return market_order(candidates, market, mode)[:top_n]


def placebo(candidates: list[dict], market: int | None, top_n: int, horizon: int) -> float:
    """A drop variant against removing as many of the top ``top_n`` at random: kept net minus all net x kept / all, per slot
    (the T-3183 placebo; the places freed are left empty, as that one)."""
    from ideas.tomorrow_watchlist import against_market
    top = candidates[:top_n]
    kept = [c for c in top if not against_market(c, market)]
    if not top:
        return 0.0
    return base.slot_net(kept, top_n, horizon) - base.slot_net(top, top_n, horizon) * len(kept) / len(top)


def verdict(diff: Mapping[str, float], stress: Mapping[str, float], plc: Mapping[str, float] | None) -> dict:
    """The pre-registered bar (T-3183's), the placebo only for a drop variant."""
    out = base.verdict(diff, stress, plc if plc is not None else {d: 1.0 for d in diff})
    if plc is None:
        out["placebo_mean_pct"], out["placebo_t"] = None, None
        out["passes"] = bool(out["mean_diff_pct"] > 0 and out["t"] >= base.MIN_T and out["stress_mean_diff_pct"] > 0
                             and out["first_half_mean"] > 0 and out["second_half_mean"] > 0
                             and out["years_positive"] >= base.MIN_YEARS_POSITIVE)
    return out


def make_up(picks: list[dict]) -> dict:
    """Calls / puts / both among a list's picks (by the sides each names)."""
    from ideas.tomorrow_watchlist_result import ways
    named = [ways(p) for p in picks]
    return {"calls": sum(1 for w in named if w == ["up"]), "puts": sum(1 for w in named if w == ["down"]),
            "both": sum(1 for w in named if len(w) > 1)}


def analyse(sessions: Mapping[str, Mapping], top_n: int) -> dict:
    """``sessions``: {day: {"cands": {prefer: [rows best first]}, "market": {source: way}, "nifty_pct": float}}."""
    from ideas.tomorrow_watchlist import against_market
    days = sorted(sessions)

    def lists(day: str, name: str) -> tuple[list[dict], int | None, str | None, str | None]:
        prefer, market = name.split("|", 1)
        cands = sessions[day]["cands"][prefer]
        source, mode = (None, None) if market == "None" else market.split("|")
        way = sessions[day]["market"].get(source) if source else None
        return listed(cands, way, mode, top_n), way, mode, prefer

    control = {d: {h: base.slot_net(lists(d, CONTROL)[0], top_n, h) for h in base.HORIZONS} for d in days}
    stress = {d: base.slot_net(lists(d, CONTROL)[0], top_n, 1, base.STRESS_PCT) for d in days}
    variants = {}
    up_trend = [d for d in days if sessions[d]["market"].get("trend") == 1]
    down_trend = [d for d in days if sessions[d]["market"].get("trend") == -1]
    up_days = [d for d in days if (sessions[d]["nifty_pct"] or 0) >= UP_DAY_PCT]
    for name in VARIANTS:
        diff, h3, st, plc = {}, {}, {}, {}
        for d in days:
            picks, way, mode, prefer = lists(d, name)
            diff[d] = base.slot_net(picks, top_n, 1) - control[d][1]
            h3[d] = base.slot_net(picks, top_n, 3) - control[d][3]
            st[d] = base.slot_net(picks, top_n, 1, base.STRESS_PCT) - stress[d]
            if mode == "drop":
                plc[d] = placebo(sessions[d]["cands"][prefer], way, top_n, 1)
        v = verdict(diff, st, plc if plc else None) if name != CONTROL else {"control": True}
        v["h1_per_slot_pct"] = round(mean(base.slot_net(lists(d, name)[0], top_n, 1) for d in days), 4) if days else None
        if name != CONTROL:
            v["h3_mean_diff_pct"] = round(mean(h3.values()), 4) if h3 else 0.0
            v["h3_t"] = round(base.t_stat(list(h3.values())), 2)
        for label, group in (("trend_up_sessions", up_trend), ("trend_down_sessions", down_trend), ("nifty_up_1_5pct_sessions", up_days)):
            got = [lists(d, name)[0] for d in group]
            mix = [make_up(g) for g in got]
            v[label] = {"sessions": len(group), "calls": sum(m["calls"] for m in mix), "puts": sum(m["puts"] for m in mix),
                        "both": sum(m["both"] for m in mix),
                        "h1_per_slot_pct": round(mean(base.slot_net(g, top_n, 1) for g in got), 4) if got else None}
        variants[name] = v
    both_sides = sum(1 for d in days for c in sessions[d]["cands"]["None"][:top_n] if c.get("two_sided"))
    against_up = sum(1 for d in up_trend for c in sessions[d]["cands"]["None"][:top_n] if against_market(c, 1))
    passing = sorted((n for n, v in variants.items() if v.get("passes")), key=lambda n: -variants[n]["t"])
    return {"sessions": len(days), "first": days[0] if days else None, "last": days[-1] if days else None,
            "control_h1_per_slot_pct": round(mean(control[d][1] for d in days), 4) if days else None,
            "control_h3_per_slot_pct": round(mean(control[d][3] for d in days), 4) if days else None,
            "control_picks_naming_an_option_and_a_stock_side_that_disagree": both_sides,
            "control_puts_on_trend_up_sessions": against_up,
            "variants": variants, "passing": passing, "answer": passing[0] if passing else None}


# ── per name ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _two_sided(pick: Mapping) -> bool:
    """The pick's option side and one of its stock setups point opposite ways (the HAL case)."""
    from ideas.tomorrow_watchlist_result import direction
    opt = {direction(t) for t in pick["types"] if t["kind"] == "OPTION"}
    eq = {direction(t) for t in pick["types"] if t["kind"] == "EQUITY"}
    return bool(eq) and not pick.get("direction_note") and bool(eq - opt)


def name_rows(job: tuple) -> list[dict]:
    """Every development session's pick of one name under each ``prefer`` (nothing after the last outcome bar is read)."""
    from ideas.ideas.equity import daily_contexts
    from shared.contracts.ideas_params import load_params
    from ideas import tomorrow_watchlist as tw
    from option_charges import load_costs
    key, folder, wanted, nifty_change, next_of, last_allowed = job
    bars = [b for b in base.load_bars(Path(folder)) if b.session <= date.fromisoformat(last_allowed)]
    if len(bars) < 3:
        return []
    params, cfg, costs = load_params(), tw.load_settings(), load_costs()
    ctxs = daily_contexts(key, bars, lookback=int(params["equity"]["breakout"]["lookback_sessions"]), tick_size=0.05)
    stretches = tw.stretch_series(bars, ctxs)
    out = []
    for i in range(1, len(bars) - 1):
        day = bars[i].session.isoformat()
        if day not in wanted or next_of.get(day) != bars[i + 1].session.isoformat():
            continue
        fee = base.fee_pct(costs, bars[i + 1].session)
        for prefer in PREFERS:
            pick = tw.score_day(key, bars, ctxs, i, stretches[i], nifty_change=nifty_change.get(day), events=[], params=params,
                                cfg=cfg, prefer=prefer)
            if pick is None:
                continue
            row = base.pick_row(pick, bars, i, fee)
            row.update(prefer=str(prefer), types=[{k: t[k] for k in ("family", "side", "kind", "level")} for t in pick["types"]],
                       direction_note=pick["direction_note"], two_sided=_two_sided(pick))
            out.append(row)
    return out


def run(data: Path, out: Path, workers: int) -> dict:
    from ideas import tomorrow_watchlist as tw
    cfg = tw.load_settings()
    nifty = base.load_bars(data / "NIFTY_50")
    sessions = [b.session.isoformat() for b in nifty]
    dev = base.development(sessions)
    change = {b.session.isoformat(): (b.close - a.close) / a.close * 100.0 for a, b in zip(nifty, nifty[1:])}
    next_of = dict(zip(sessions, sessions[1:]))
    last_allowed = dev[-1]
    index = {s: k for k, s in enumerate(sessions)}
    wanted = {d for d in dev[base.WARMUP_SESSIONS:] if index[d] + max(base.HORIZONS) < len(sessions)
              and sessions[index[d] + max(base.HORIZONS)] <= last_allowed}
    closes = [(b.session, b.close) for b in nifty]
    by_day: dict[str, dict] = {d: {"cands": {str(p): [] for p in PREFERS}, "nifty_pct": change.get(d),
                                   "market": {"trend": closed_day_week_trend(closes, date.fromisoformat(next_of[d]), PREREG["trend"]),
                                              "nifty_day": tw.market_way(change.get(d))}}
                               for d in wanted}
    keys = base.universe_keys(data)
    jobs = [(k, str(data / k), wanted, change, next_of, last_allowed) for k in keys]
    with Pool(study_resources.announce(workers, data)) as pool:   # T-3137: CPUs and free memory
        for rows in pool.imap_unordered(name_rows, jobs, chunksize=4):
            for r in rows:
                by_day[r["session"]]["cands"][r["prefer"]].append(r)
    for day in by_day.values():
        for rows in day["cands"].values():
            rows.sort(key=lambda r: (-r["score"], r["symbol"]))
    report = {"label": "RECONSTRUCTED", "ticket": TICKET, "config_version": config_version(), "tries": len(VARIANTS) - 1,
              "universe": len(keys), "top_n": cfg.top_n, "development_last": last_allowed, "holdout_read": False,
              "measure": "the share's move after futures fees, not an option result", **analyse(by_day, cfg.top_n)}
    out.write_text(json.dumps(report, indent=1, sort_keys=True), encoding="utf-8", newline="\n")
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="action", required=True)
    go = sub.add_parser("run")
    go.add_argument("--data", required=True, type=Path)
    go.add_argument("--out", required=True, type=Path)
    go.add_argument("--workers", type=int, default=6)
    reg = sub.add_parser("register")
    reg.add_argument("--evaluated-at", required=True)
    args = parser.parse_args(argv)
    if args.action == "register":
        from backtest import trial_ledger
        rows = trial_ledger.study_rows(TICKET, "backtest.tools.tomorrow_watchlist_side_study", [LAYER], args.evaluated_at,
                                       config_version(), FAMILY)
        print(trial_ledger.register(rows))
        return 0
    report = run(args.data, args.out, args.workers)
    print({k: report[k] for k in ("sessions", "first", "last", "universe", "development_last", "answer", "passing")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
