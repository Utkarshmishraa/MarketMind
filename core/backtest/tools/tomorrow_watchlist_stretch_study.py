"""T-3183 (owner, 7 Nov 2026: why is PIIND on the list, at its lowest with no reversal): does ranking down or removing
stretched picks improve Tomorrow's watchlist on the next sessions, after costs, against a control? RESEARCH only: nothing
here changes a live rule, database or service, and nothing calls Kite.

Only three stored lists exist (5, 6 and 8 Nov 2026), so the past lists are RECONSTRUCTED from the stored day candles, label
RECONSTRUCTED, through the one scoring (ideas.tomorrow_watchlist.score_day, stretch_series), each session from its own and
earlier bars. What a reconstruction cannot have: the next session's results and expiries (their points are absent), the F&O
list of the day (the names on any monthly NSE list since Oct 2025: survivors), and option prices (below).

Fixed before any outcome was computed (PREREG, its digest is the config version in the research record):
* Sessions: the DEVELOPMENT sessions of index_study_common.research_split (T-3317: the pinned research holdout start) over every stored NIFTY 50 session, after the first
  WARMUP_SESSIONS, with every outcome bar inside development. The holdout is not read.
* Trade, on the underlying, for the pick's first named level only (the screen's trigger): entry when the next session
  reaches the level, at the level, or at the open when it opened past it; exit at that session's close (H1, the primary) or
  at the close 3 sessions on (H3). A day candle cannot order a stop against a close, so no stop is modelled.
* Costs: the futures fee schedule of config/costs.yaml by entry date for one round trip on a NOTIONAL_RUPEES contract.
  A stress run adds STRESS_PCT per round trip, an UNMEASURED slippage scenario (no futures spread is measured). Option premium,
  spread and time decay are NOT in this test: every figure is the share's move, not an option result.
* Metric: per session, the net % summed over the list's fired picks and divided by top_n (an empty slot earns 0, so a shorter
  list is comparable).
* Control: today's list unchanged. Variants: STRETCH_RULES x MODES x SCOPES, 30 tries, all in the research record. DROP removes
  the flagged picks; DOWNRANK puts them behind every unflagged candidate, so the next-ranked names take their places.
* Placebo, since removing anything looks good when the average pick loses after costs: the same number of picks removed at
  random, in expectation (kept net minus all net x kept / all, no random numbers).
* A rule passes only with ALL of: H1 mean difference against the control > 0 and t >= MIN_T (the certification t, with 30 tries
  in mind), > 0 under the stress cost, > 0 in each half of development, > 0 in at least MIN_YEARS_POSITIVE of its calendar years,
  and against the placebo mean > 0 with t >= MIN_PLACEBO_T. The passing rule with the highest t is the answer; none: the list
  only states the stretch.

    python -m backtest.tools.tomorrow_watchlist_stretch_study run --data <replay data>/backtest/day --out r.json --workers 6
    python -m backtest.tools.tomorrow_watchlist_stretch_study register --evaluated-at YYYY-MM-DD
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
from collections import defaultdict
from datetime import date, datetime
from multiprocessing import Pool
from pathlib import Path
from statistics import mean, median
from typing import Callable, Mapping

from backtest.tools import study_resources

TICKET = "T-3183"
FAMILY = "TOMORROW_WATCHLIST_STRETCH"
LAYER = "UNDERLYING_REPLAY"
WARMUP_SESSIONS = 260
HORIZONS = (1, 3)
NOTIONAL_RUPEES = 1_500_000.0
STRESS_PCT = 0.20
MIN_T = 3.0
MIN_PLACEBO_T = 2.0
MIN_YEARS_POSITIVE = 0.6
MODES = ("DROP", "DOWNRANK")
SCOPES = ("BOTH", "DOWN", "UP")


def _on_side(way: str, value, low: float, high: float) -> bool:
    return value is not None and (value <= low if way == "down" else value >= high)


def _far_from_ema(way: str, s: Mapping, pct: float) -> bool:
    from ideas.tomorrow_watchlist import far_from_ema20
    return far_from_ema20(way, s, pct)


STRETCH_RULES: dict[str, Callable[[str, Mapping], bool]] = {
    "RSI_DAY_30_70": lambda w, s: _on_side(w, s.get("rsi_day"), 30, 70),
    "RSI_DAY_WEEK_30_70": lambda w, s: _on_side(w, s.get("rsi_day"), 30, 70) and _on_side(w, s.get("rsi_week"), 30, 70),
    "EMA20_10PCT": lambda w, s: _far_from_ema(w, s, 10.0),
    "EMA20_15PCT": lambda w, s: _far_from_ema(w, s, 15.0),
    "EMA20_10PCT_RSI_DAY": lambda w, s: _far_from_ema(w, s, 10.0) and _on_side(w, s.get("rsi_day"), 30, 70),
}
PREREG = {"ticket": TICKET, "warmup": WARMUP_SESSIONS, "horizons": HORIZONS, "notional": NOTIONAL_RUPEES, "stress": STRESS_PCT,
          "min_t": MIN_T, "min_placebo_t": MIN_PLACEBO_T, "min_years": MIN_YEARS_POSITIVE, "rules": sorted(STRETCH_RULES),
          "modes": MODES, "scopes": SCOPES, "primary": "H1 net per slot, session paired against the unchanged list"}
VARIANTS = ["(today's list)"] + [f"{r}|{m}|{s}" for r in STRETCH_RULES for m in MODES for s in SCOPES]


def config_version() -> str:
    return hashlib.sha256(json.dumps(PREREG, sort_keys=True).encode()).hexdigest()[:12]


# ── pure ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def fee_pct(costs: Mapping, entry_day: date, notional: float = NOTIONAL_RUPEES) -> float:
    """One futures round trip as % of the notional, by the schedule of the entry date (config/costs.yaml ``futures``)."""
    from option_charges import schedule_for
    rates = (schedule_for(dict(costs), entry_day)[0] or {})["futures"]
    b = rates["brokerage"]
    brokerage = min(b["cap_rupees_per_order"], notional * b["pct_per_order"] / 100.0) * b["orders_per_round_trip"]
    turnover = 2 * notional
    exchange = turnover * rates["nse_txn_pct"] / 100.0
    sebi, ipft = turnover * rates["sebi_rupees_per_crore"] / 1e7, turnover * rates["ipft_rupees_per_crore"] / 1e7
    gst = (brokerage + exchange + sebi + ipft) * rates["gst_pct"] / 100.0
    stt, stamp = notional * rates["stt_sell_pct"] / 100.0, notional * rates["stamp_buy_pct"] / 100.0
    return (brokerage + exchange + sebi + ipft + gst + stt + stamp) / notional * 100.0


def trade_gross(way: str, level: float, next_bar, exit_close: float) -> float | None:
    """The share's move in % from the entry to ``exit_close``, on the pick's side; None when the level was not reached."""
    if way == "up":
        if next_bar.high < level:
            return None
        entry = max(next_bar.open, level)
        return (exit_close - entry) / entry * 100.0
    if next_bar.low > level:
        return None
    entry = min(next_bar.open, level)
    return (entry - exit_close) / entry * 100.0


def flagged(row: Mapping, rule: str, scope: str) -> bool:
    return (scope == "BOTH" or row["way"] == scope.lower()) and STRETCH_RULES[rule](row["way"], row["stretch"])


def apply_mode(candidates: list[dict], top_n: int, rule: str, mode: str, scope: str) -> list[dict]:
    """The list under a rule. ``candidates``: the session's picks, best first."""
    if mode == "DROP":
        return [c for c in candidates[:top_n] if not flagged(c, rule, scope)]
    return sorted(candidates, key=lambda c: flagged(c, rule, scope))[:top_n]   # sorted is stable: ranks stay within each group


def slot_net(picks: list[dict], top_n: int, horizon: int, extra_pct: float = 0.0) -> float:
    """Net % summed over the fired picks, per slot of the list (an empty slot earns 0)."""
    total = 0.0
    for p in picks:
        gross = p["gross"][str(horizon)]
        if gross is not None:
            total += gross - p["fee"] - extra_pct
    return total / top_n


def placebo_diff(candidates: list[dict], top_n: int, rule: str, scope: str, horizon: int) -> float:
    """What the rule's removals earn over removing as many at random: kept net minus all net x kept / all, per slot."""
    listed = candidates[:top_n]
    kept = [c for c in listed if not flagged(c, rule, scope)]
    if not listed:
        return 0.0
    return slot_net(kept, top_n, horizon) - slot_net(listed, top_n, horizon) * len(kept) / len(listed)


def t_stat(values: list[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    avg = sum(values) / n
    sd = math.sqrt(sum((v - avg) ** 2 for v in values) / (n - 1))
    return avg / (sd / math.sqrt(n)) if sd else 0.0


def verdict(diff: Mapping[str, float], stress: Mapping[str, float], placebo: Mapping[str, float]) -> dict:
    """The pre-registered bar for one variant. Each input: {session iso: per-slot difference}."""
    days = sorted(diff)
    values = [diff[d] for d in days]
    half = len(days) // 2
    years: dict[str, list[float]] = defaultdict(list)
    for d in days:
        years[d[:4]].append(diff[d])
    year_means = {y: round(mean(v), 4) for y, v in sorted(years.items())}
    share = sum(1 for v in year_means.values() if v > 0) / len(year_means) if year_means else 0.0
    out = {"sessions": len(days), "mean_diff_pct": round(mean(values), 4) if values else 0.0, "t": round(t_stat(values), 2),
           "stress_mean_diff_pct": round(mean(stress.values()), 4) if stress else 0.0,
           "first_half_mean": round(mean(values[:half]), 4) if half else 0.0,
           "second_half_mean": round(mean(values[half:]), 4) if half else 0.0,
           "years_positive": round(share, 2), "year_means": year_means,
           "placebo_mean_pct": round(mean(placebo.values()), 4) if placebo else 0.0,
           "placebo_t": round(t_stat(list(placebo.values())), 2)}
    out["passes"] = bool(out["mean_diff_pct"] > 0 and out["t"] >= MIN_T and out["stress_mean_diff_pct"] > 0
                         and out["first_half_mean"] > 0 and out["second_half_mean"] > 0 and share >= MIN_YEARS_POSITIVE
                         and out["placebo_mean_pct"] > 0 and out["placebo_t"] >= MIN_PLACEBO_T)
    return out


def group_figures(rows: list[dict]) -> dict:
    """What a group of picks did next session: how often the level was reached, the net result, and the owner's own measures
    (a further 1 % beyond the close on the pick's side, and the close against the close)."""
    fired = [r for r in rows if r["gross"]["1"] is not None]
    nets = [r["gross"]["1"] - r["fee"] for r in fired]
    h3 = [r["gross"]["3"] - r["fee"] for r in fired if r["gross"]["3"] is not None]
    return {"picks": len(rows), "reached_level_pct": round(100.0 * len(fired) / len(rows), 1) if rows else None,
            "net_per_fired_h1_pct": round(mean(nets), 3) if nets else None,
            "median_net_h1_pct": round(median(nets), 3) if nets else None,
            "won_h1_pct": round(100.0 * sum(1 for n in nets if n > 0) / len(nets), 1) if nets else None,
            "net_per_fired_h3_pct": round(mean(h3), 3) if h3 else None,
            "extended_1pct_share": round(100.0 * sum(1 for r in rows if r["extended_1pct"]) / len(rows), 1) if rows else None,
            "next_close_with_side_median_pct": round(median(r["close_with_side"] for r in rows), 3) if rows else None}


def analyse(by_session: Mapping[str, list[dict]], top_n: int) -> dict:
    """Every variant against the control, on the sessions given (candidates best first)."""
    days = sorted(by_session)
    control = {d: {h: slot_net(by_session[d][:top_n], top_n, h) for h in HORIZONS} for d in days}
    stress = {d: slot_net(by_session[d][:top_n], top_n, 1, STRESS_PCT) for d in days}
    listed = [c for d in days for c in by_session[d][:top_n]]
    variants = {}
    for name in VARIANTS[1:]:
        rule, mode, scope = name.split("|")
        diff, h3, st, plc = {}, {}, {}, {}
        for d in days:
            picks = apply_mode(by_session[d], top_n, rule, mode, scope)
            diff[d] = slot_net(picks, top_n, 1) - control[d][1]
            h3[d] = slot_net(picks, top_n, 3) - control[d][3]
            st[d] = slot_net(picks, top_n, 1, STRESS_PCT) - stress[d]
            plc[d] = placebo_diff(by_session[d], top_n, rule, scope, 1)
        v = verdict(diff, st, plc)
        v["h3_mean_diff_pct"] = round(mean(h3.values()), 4) if h3 else 0.0
        v["h3_t"] = round(t_stat(list(h3.values())), 2)
        v["flagged_picks"] = sum(1 for c in listed if flagged(c, rule, scope))
        variants[name] = v
    groups = {"all_picks": group_figures(listed)}
    for rule in STRETCH_RULES:
        for scope in SCOPES:
            yes = [c for c in listed if flagged(c, rule, scope)]
            no = [c for c in listed if not flagged(c, rule, scope) and (scope == "BOTH" or c["way"] == scope.lower())]
            groups[f"{rule}|{scope}"] = {"stretched": group_figures(yes), "rest": group_figures(no)}
    passing = sorted((n for n, v in variants.items() if v["passes"]), key=lambda n: -variants[n]["t"])
    return {"sessions": len(days), "first": days[0] if days else None, "last": days[-1] if days else None,
            "control_h1_per_slot_pct": round(mean(control[d][1] for d in days), 4) if days else None,
            "control_h3_per_slot_pct": round(mean(control[d][3] for d in days), 4) if days else None,
            "groups": groups, "variants": variants, "passing": passing, "answer": passing[0] if passing else None}


# ── reading the day candles, one worker per name ─────────────────────────────────────────────────────────────────────
def load_bars(folder: Path) -> list:
    from ideas.clock import IST
    from ideas.ideas.series import Bar
    rows = []
    for part in sorted(folder.glob("*.json.gz")):
        with gzip.open(part, "rt", encoding="utf-8") as handle:
            rows += json.load(handle)["candles"]
    out = []
    for r in rows:
        if all(isinstance(v, (int, float)) and v > 0 for v in r[1:5]):
            out.append(Bar(datetime.fromisoformat(f"{r[0][:19]}+05:30").astimezone(IST), float(r[1]), float(r[2]), float(r[3]),
                           float(r[4]), float(r[5] or 0)))
    return out


def pick_row(pick: Mapping, bars: list, i: int, fee: float) -> dict:
    """One pick and what its first named level did after bar ``i``."""
    from ideas.tomorrow_watchlist_result import direction
    first = pick["types"][0]
    way, level, close = direction(first), float(first["level"]), bars[i].close
    nxt = bars[i + 1]
    gross = {}
    for h in HORIZONS:
        exit_bar = bars[i + h] if i + h < len(bars) else None
        gross[str(h)] = None if exit_bar is None else trade_gross(way, level, nxt, exit_bar.close)
    extended = nxt.low <= close * 0.99 if way == "down" else nxt.high >= close * 1.01
    with_side = (nxt.close - close) / close * 100.0 * (-1 if way == "down" else 1)
    return {"session": bars[i].session.isoformat(), "symbol": pick["symbol"], "score": pick["score"], "way": way,
            "stretch": pick["stretch"], "gross": gross, "fee": fee, "extended_1pct": extended, "close_with_side": with_side}


def name_rows(job: tuple) -> list[dict]:
    """Every session's pick of one name (development sessions only; nothing after the last outcome bar is read)."""
    from ideas.ideas.equity import daily_contexts
    from ideas.ideas.params import load_params
    from ideas import tomorrow_watchlist as tw
    from option_charges import load_costs
    key, folder, wanted, nifty_change, next_of, last_allowed = job
    bars = [b for b in load_bars(Path(folder)) if b.session <= date.fromisoformat(last_allowed)]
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
        pick = tw.score_day(key, bars, ctxs, i, stretches[i], nifty_change=nifty_change.get(day), events=[], params=params, cfg=cfg)
        if pick is not None:
            out.append(pick_row(pick, bars, i, fee_pct(costs, bars[i + 1].session)))
    return out


def universe_keys(root: Path) -> list[str]:
    """The names on any monthly NSE F&O list, by the names they carry today, and the indices; never India VIX."""
    from ideas.tomorrow_watchlist import KEY_TO_ROOT
    listed = Path(__file__).resolve().parents[1] / "data" / "fo_list_monthly.json"
    payload = json.loads(listed.read_text(encoding="utf-8"))
    renames = {r["old"]: r["new"] for r in payload.get("renames") or []}
    names = {renames.get(s, s) for rows in payload["lists"].values() for s in rows} | set(KEY_TO_ROOT)
    return sorted(k for k in names if (root / k).is_dir())


def development(sessions: list[str]) -> list[str]:
    from backtest.tools.index_study_common import research_split
    return research_split(sessions)["development"]


def run(data: Path, out: Path, workers: int) -> dict:
    from ideas import tomorrow_watchlist as tw
    cfg = tw.load_settings()
    nifty = load_bars(data / "NIFTY_50")
    sessions = [b.session.isoformat() for b in nifty]
    dev = development(sessions)
    change = {b.session.isoformat(): (b.close - a.close) / a.close * 100.0 for a, b in zip(nifty, nifty[1:])}
    next_of = dict(zip(sessions, sessions[1:]))
    last_allowed = dev[-1]
    index = {s: k for k, s in enumerate(sessions)}
    wanted = {d for d in dev[WARMUP_SESSIONS:] if index[d] + max(HORIZONS) < len(sessions)
              and sessions[index[d] + max(HORIZONS)] <= last_allowed}
    keys = universe_keys(data)
    jobs = [(k, str(data / k), wanted, change, next_of, last_allowed) for k in keys]
    by_session: dict[str, list[dict]] = defaultdict(list)
    with Pool(study_resources.announce(workers, data)) as pool:   # T-3137: CPUs and free memory
        for rows in pool.imap_unordered(name_rows, jobs, chunksize=4):
            for r in rows:
                by_session[r["session"]].append(r)
    for rows in by_session.values():
        rows.sort(key=lambda r: (-r["score"], r["symbol"]))
    report = {"label": "RECONSTRUCTED", "ticket": TICKET, "config_version": config_version(), "tries": len(VARIANTS) - 1,
              "universe": len(keys), "top_n": cfg.top_n, "development_last": last_allowed,
              "holdout_read": False, **analyse(by_session, cfg.top_n)}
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
        rows = trial_ledger.study_rows(TICKET, "backtest.tools.tomorrow_watchlist_stretch_study", [LAYER], args.evaluated_at,
                                       config_version(), FAMILY)
        print(trial_ledger.register(rows))
        return 0
    report = run(args.data, args.out, args.workers)
    print({k: report[k] for k in ("sessions", "first", "last", "universe", "development_last", "answer", "passing")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
