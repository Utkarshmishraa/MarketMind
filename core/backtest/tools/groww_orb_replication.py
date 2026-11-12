"""T-3225 (owner 8 Nov 2026): Groww's published NIFTY opening-range backtests rebuilt on our data, as an independent
check of our bar data and of how we replay a rule. RESEARCH ONLY: no live rule, card, alert or setting changes; no Kite
call; reads the backtest cache read-only.

Source: "Are You Entering NIFTY Breakouts Too Early? | ORB Backtested Over 6 Years", Trading with Groww, 7 Nov 2026,
https://www.youtube.com/watch?v=A0PszCOfm5s (figures from its description and narration, ``PUBLISHED``). Their data:
NIFTY 50 spot, 1-minute candles, Jan 2020 - Sep 2026, 1,668 sessions, points before costs.

Their rules (one trade a day per strategy; no target; out at the 15:29 bar if no stop):
  opening range   high / low of the first 5, 15, 30 or 60 minutes from the session open (shared.session, CM_NONCAS:
                  the index candles run to the non-CAS close, backtest.core.data.full_session_bars);
  BREAKOUT        the first bar to CLOSE above the high (long) or below the low (short) enters at that close; stop =
                  a close beyond the other side of the range;
  RETEST          ignore the first breakout; after a close back inside the range, the next close beyond the SAME side
                  enters; stop the other side;
  REVERSAL        after the first breakout and a close back inside, a close beyond the OTHER side enters that way;
                  stop the side first broken.
The places where their words allow more than one reading are ``Reading`` fields; every reading tried is a row of
``backtest/research_searches.jsonl`` (--record). The default reading is the plain one: stop filled at the close of
the bar that closes beyond, out at the close of the 15:29 bar, the 09:15 bar inside the range, a reversal needs a
close back inside, a retest keeps waiting after an opposite break.

Sessions: only a full regular-length session counts (its bars cover the regular era's minutes; a Muhurat session, a
DR-site Saturday with two windows or a shortened day such as 24 Feb 2021 is left out and listed). Groww's 1,668 equals
the count of full 5-minute NIFTY sessions we hold for Jan 2020 - Sep 2026, so they appear to have done the same.

Data: our NIFTY 50 1-minute series (backtest.core.data.Cache "minute": Kite historical) starts 22 Oct 2024. The span
before has only 5-minute bars, so the tool runs the SAME rules on 5-minute bars as a labelled PROXY_5M (a 5-minute
opening range is one bar; a breakout is a 5-minute close) and measures what the coarser bar does to each number on the
sessions where both exist (``calibration``). Costs: one NIFTY futures round trip by the trade date's schedule
(config/costs.yaml ``futures`` through option_charges.schedule_for; engine.equity_costs; the dated NIFTY lot,
engine.dated_lot, used as the futures lot by its session date) in index points; the bid/ask spread is NOT measured for
futures and is shown only as a stated scenario (``SPREAD_SCENARIO_POINTS``).

    python -m backtest.tools.groww_orb_replication --out <dir> [--record]   (MIA_BACKTEST_DATA_DIR = the data root)
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path

TICKET, STUDY = "T-3225", "backtest.tools.groww_orb_replication"
SYMBOL, ROOT = "NIFTY 50", "NIFTY"
RANGES = (5, 15, 30, 60)
KINDS = ("BREAKOUT", "RETEST", "REVERSAL")
SPAN = ("2020-01-01", "2026-09-30")            # Groww's span
NOON_SPEC = "CM_NONCAS.open+165m"              # their noon cut as a schedule anchor: the open + 2 h 45 in every era
SPREAD_SCENARIO_POINTS = 0.5                    # ASSUMED, a scenario only: half a point of spread paid per side
SOURCE = "https://www.youtube.com/watch?v=A0PszCOfm5s (Trading with Groww, 7 Nov 2026; description and narration)"
LABEL = "RESEARCH · NIFTY 50 spot points (Kite index bars) · replication of a published study · not a strategy of ours"

# What they published (None: not stated). Retest 5m points from the description; 15m reversal points "about 4,300 with
# 182 fewer trades" than 5m; filters as narrated. win / pf as fractions.
PUBLISHED = {
    "BREAKOUT|5": {"trades": 1664, "points": -742}, "BREAKOUT|15": {"points": 3290},
    "BREAKOUT|30": {"points": 6739, "win": 0.49}, "BREAKOUT|60": {"trades": 1579, "points": 8346, "win": 0.51, "pf": 1.16},
    "RETEST|5": {"points": 6101}, "RETEST|15": {"points_sign": 1}, "RETEST|30": {"trades": 1381, "points": 7336},
    "RETEST|60": {"points_sign": 1, "note": "highest win rate of the four retests"},
    "REVERSAL|5": {"trades": 883, "points": 4690, "win": 0.44}, "REVERSAL|15": {"trades": 883 - 182, "points": 4300},
    "REVERSAL|30": {"points": 2889}, "REVERSAL|60": {"trades": 342, "points": 2955, "win": 0.52},
    "SHARE|5": {"share": 0.53}, "SHARE|15": {"share": 0.42}, "SHARE|30": {"share": 0.32}, "SHARE|60": {"share": 0.22},
    "F1 BREAKOUT|60 range>0.5% entry<12:00": {"trades": 648, "points": 7010, "note": "about 84 % of 8,346"},
    "F2 RETEST|30 range<=0.5% within 60m": {"trades": 730, "points": 6487},
    "F3 REVERSAL|5 entry<12:00": {"trades": 599, "points": 5424, "win": 0.44},
    "F3b REVERSAL|5 entry>=12:00": {"points": -1355, "win": 0.44},
}
TOLERANCE = {"trades_pct": 3.0, "win_pts": 2.0, "points_pct": 15.0, "points_floor": 500.0}


@dataclass(frozen=True)
class Reading:
    """One reading of their words. Defaults = the plain reading."""
    stop_fill: str = "close"            # close: the close of the bar that closes beyond; level: the range side
    stop_trigger: str = "close"         # close: a bar CLOSES beyond; touch: a bar's high / low reaches it
    exit_at: str = "close"              # close: the 15:29 bar's close; open: its open (the 15:28 close, near enough)
    range_skips_first_bar: bool = False  # True: the range starts after the 09:15 bar
    reversal_needs_inside: bool = True   # False: a close beyond the other side straight from outside also counts
    retest_cancelled_by_opposite: bool = False  # True: a close beyond the other side first ends the retest wait
    entry_on_exit_bar: bool = False      # True: a break on the 15:29 bar is a (zero-point) trade


READINGS = {
    "R0 plain": Reading(),
    "R1 stop filled at the level": Reading(stop_fill="level"),
    "R2 stop on touch, filled at the level": Reading(stop_trigger="touch", stop_fill="level"),
    "R3 out at the 15:29 open": Reading(exit_at="open"),
    "R4 range without the 09:15 bar": Reading(range_skips_first_bar=True),
    "R5 reversal straight from outside": Reading(reversal_needs_inside=False),
    "R6 retest ends at an opposite break": Reading(retest_cancelled_by_opposite=True),
    "R7 a break on the 15:29 bar trades": Reading(entry_on_exit_bar=True),
}


@dataclass(frozen=True)
class Trade:
    session: str
    kind: str
    minutes: int
    side: str
    entry_at: str
    entry: float
    exit_at: str
    exit: float
    outcome: str                # STOP | TIME
    points: float
    range_high: float
    range_low: float
    range_pct: float            # (high - low) / the session's first open, in %
    first_break_at: str


# ── pure ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def day_trades(bars: list, minutes: int, bar_minutes: int, open_at: datetime, exit_bar_at: datetime,
               reading: Reading = Reading()) -> dict[str, Trade | None]:
    """The day's BREAKOUT, RETEST and REVERSAL trade of one opening range (``minutes``) on one session's bars (open time
    stamped, ascending). ``exit_bar_at``: the open of the 15:29 bar (the session's last regular bar)."""
    out: dict[str, Trade | None] = {k: None for k in KINDS}
    start = open_at + timedelta(minutes=bar_minutes if reading.range_skips_first_bar else 0)
    end = open_at + timedelta(minutes=minutes)
    rng = [b for b in bars if start <= b.ts < end]
    after = [b for b in bars if end <= b.ts <= exit_bar_at]
    if not rng or not after or after[-1].ts != exit_bar_at or start >= end:
        return out
    hi, lo = opening_range(rng)
    pct = (hi - lo) / bars[0].open * 100.0
    last = len(after) - 1
    can_enter = (lambda j: j <= last) if reading.entry_on_exit_bar else (lambda j: j < last)

    def side_of(close: float) -> str | None:
        return "LONG" if close > hi else "SHORT" if close < lo else None

    first = next((j for j, b in enumerate(after) if side_of(b.close)), None)
    if first is None or not can_enter(first):
        return out
    up = side_of(after[first].close)
    first_at = after[first].ts.isoformat()

    def walk(kind: str, j: int, side: str) -> Trade:
        entry = after[j].close
        exit_px, exit_bar, outcome = None, after[last], "TIME"
        for b in after[j + 1:last + (0 if reading.exit_at == "open" else 1)]:
            if reading.stop_trigger == "touch":
                hit = b.low <= lo if side == "LONG" else b.high >= hi
                gap = b.open if (b.open < lo if side == "LONG" else b.open > hi) else None
            else:
                hit = b.close < lo if side == "LONG" else b.close > hi
                gap = None
            if hit:
                level = lo if side == "LONG" else hi
                exit_px = b.close if reading.stop_fill == "close" else (gap if gap is not None else level)
                exit_bar, outcome = b, "STOP"
                break
        if exit_px is None:
            exit_px = after[last].close if reading.exit_at == "close" else after[last].open
        pts = exit_px - entry if side == "LONG" else entry - exit_px
        return Trade(after[0].ts.date().isoformat(), kind, minutes, side, after[j].ts.isoformat(), entry,
                     exit_bar.ts.isoformat(), exit_px, outcome, round(pts, 2), hi, lo, round(pct, 4), first_at)

    out["BREAKOUT"] = walk("BREAKOUT", first, up)
    inside = next((j for j in range(first + 1, last + 1) if side_of(after[j].close) is None), None)
    if inside is not None:
        for j in range(inside + 1, last + 1):
            s = side_of(after[j].close)
            if s == up:
                if can_enter(j):
                    out["RETEST"] = walk("RETEST", j, up)
                break
            if s is not None and reading.retest_cancelled_by_opposite:
                break
    rev = reversal_entry([b.close for b in after], hi, lo, reading.reversal_needs_inside)
    if rev is not None and can_enter(rev[0]):
        out["REVERSAL"] = walk("REVERSAL", rev[0], rev[1])
    return out


def opening_range(rng: list) -> tuple[float, float]:
    """(high, low) of the opening range's bars: the one reading of the range, the study's and the live detector's (T-3236)."""
    return max(b.high for b in rng), min(b.low for b in rng)


def reversal_entry(closes: list, hi: float, lo: float, needs_inside: bool = True) -> tuple[int, str, str] | None:
    """REVERSAL on the closes after the opening range: (index of the entry close, its side, the side first broken), or None. The first close
    beyond the range sets the first side; after a close back inside (``needs_inside``; else straight from the first break) the first close
    beyond the OTHER side is the entry, and the side first broken is its stop. Reads only the closes it is given, so a live pass handing the
    closes up to its last closed candle sees the entry exactly when that candle is it (T-3236: ``backtest.alert_filter`` orb_reversal)."""
    def side_of(close: float) -> str | None:
        return "LONG" if close > hi else "SHORT" if close < lo else None

    first = next((j for j, c in enumerate(closes) if side_of(c)), None)
    if first is None:
        return None
    up = side_of(closes[first])
    rev_from = next((j for j in range(first + 1, len(closes)) if side_of(closes[j]) is None), None) if needs_inside else first
    if rev_from is None:
        return None
    other = "SHORT" if up == "LONG" else "LONG"
    j = next((k for k in range(rev_from + 1, len(closes)) if side_of(closes[k]) == other), None)
    return None if j is None else (j, other, up)


def stats(trades: list, cost_of=None) -> dict:
    """Trades, total points, win rate (points > 0), profit factor, mean; after ``cost_of(trade)`` points when given."""
    pts = [t.points - (cost_of(t) if cost_of else 0.0) for t in trades]
    if not pts:
        return {"trades": 0, "points": 0.0, "win": None, "pf": None, "mean": None}
    pos, neg = sum(p for p in pts if p > 0), -sum(p for p in pts if p <= 0)
    return {"trades": len(pts), "points": round(sum(pts), 1), "win": round(sum(p > 0 for p in pts) / len(pts), 4),
            "pf": round(pos / neg, 3) if neg > 0 else None, "mean": round(sum(pts) / len(pts), 2)}


@lru_cache(maxsize=4096)
def noon(session: str) -> time:
    """Their noon cut on ``session`` (``NOON_SPEC`` through shared.session.resolve_time)."""
    import shared.session
    return shared.session.resolve_time(NOON_SPEC, date.fromisoformat(session))


def before_noon(t: Trade) -> bool:
    return datetime.fromisoformat(t.entry_at).time() < noon(t.session)


FILTERS = {
    "F1 BREAKOUT|60 range>0.5% entry<12:00": ("BREAKOUT", 60, lambda t: t.range_pct > 0.5 and before_noon(t)),
    "F2 RETEST|30 range<=0.5% within 60m":
        ("RETEST", 30, lambda t: t.range_pct <= 0.5 and datetime.fromisoformat(t.entry_at)
         - datetime.fromisoformat(t.first_break_at) <= timedelta(minutes=60)),
    "F3 REVERSAL|5 entry<12:00": ("REVERSAL", 5, before_noon),
    "F3b REVERSAL|5 entry>=12:00": ("REVERSAL", 5, lambda t: not before_noon(t)),
}


def table(trades: list, cost_of=None) -> dict:
    """Every variant, reversal share and filter of one trade list."""
    by: dict = defaultdict(list)
    for t in trades:
        by[f"{t.kind}|{t.minutes}"].append(t)
    out = {f"{k}|{m}": stats(by[f"{k}|{m}"], cost_of) for k in KINDS for m in RANGES}
    for m in RANGES:
        n = len(by[f"BREAKOUT|{m}"])
        out[f"SHARE|{m}"] = {"share": round(len(by[f"REVERSAL|{m}"]) / n, 4) if n else None}
    for name, (kind, m, keep) in FILTERS.items():
        out[name] = stats([t for t in by[f"{kind}|{m}"] if keep(t)], cost_of)
    return out


def compare(ours: dict, published: dict = PUBLISHED, tol: dict = TOLERANCE) -> dict:
    """Per published figure: ours, theirs, and AGREE / DIFFER within ``TOLERANCE``."""
    rows = {}
    for key, theirs in published.items():
        mine = ours.get(key) or {}
        checks = {}
        if "trades" in theirs and mine.get("trades") is not None:
            checks["trades"] = abs(mine["trades"] - theirs["trades"]) <= theirs["trades"] * tol["trades_pct"] / 100
        if "points" in theirs and mine.get("points") is not None:
            band = max(abs(theirs["points"]) * tol["points_pct"] / 100, tol["points_floor"])
            checks["points"] = abs(mine["points"] - theirs["points"]) <= band
        if "points_sign" in theirs and mine.get("points") is not None:
            checks["points_sign"] = (mine["points"] > 0) == (theirs["points_sign"] > 0)
        if "win" in theirs and mine.get("win") is not None:
            checks["win"] = abs(mine["win"] - theirs["win"]) * 100 <= tol["win_pts"]
        if "pf" in theirs and mine.get("pf") is not None:
            checks["pf"] = abs(mine["pf"] - theirs["pf"]) <= 0.05
        if "share" in theirs and mine.get("share") is not None:
            checks["share"] = abs(mine["share"] - theirs["share"]) * 100 <= tol["win_pts"]
        rows[key] = {"ours": mine, "theirs": theirs, "checks": checks,
                     "verdict": "AGREE" if checks and all(checks.values()) else "DIFFER" if checks else "NO_FIGURE"}
    return rows


def agreement(rows: dict) -> int:
    """How many published figures a reading reproduces (each check counts once)."""
    return sum(v for r in rows.values() for v in r["checks"].values())


def compare_rates(ours: dict, sessions: int, theirs_sessions: int = 1668, published: dict = PUBLISHED,
                  tol: dict = TOLERANCE) -> dict:
    """The scale-free part of ``compare`` for a span other than theirs: trades per session, win rate, profit factor
    and reversal share (total points depend on the years, so they are left out)."""
    scaled = {k: {"trades": round(v["trades"] / sessions * theirs_sessions)} if v.get("trades") else {}
              for k, v in ours.items()}
    rows = compare({k: {**v, **scaled.get(k, {})} for k, v in ours.items()},
                   {k: {f: x for f, x in t.items() if f not in ("points", "points_sign")} for k, t in published.items()},
                   tol)
    return {k: r for k, r in rows.items() if r["checks"]}


def bar_adjusted(proxy: dict, exact_overlap: dict, proxy_overlap: dict, sessions: int, overlap: int) -> dict:
    """ESTIMATE: the 5-minute proxy on the full span moved by what the 1-minute bar changed on the sessions both hold
    (trades by the ratio, points by the per-session difference, share recomputed)."""
    out = {}
    for k, p in proxy.items():
        e, q = exact_overlap.get(k) or {}, proxy_overlap.get(k) or {}
        if "share" in p:
            continue
        if not p.get("trades") or not q.get("trades") or not overlap:
            out[k] = p
            continue
        out[k] = {"trades": round(p["trades"] * e["trades"] / q["trades"]),
                  "points": round(p["points"] + (e["points"] - q["points"]) * sessions / overlap, 1)}
    for m in RANGES:
        b, r = out.get(f"BREAKOUT|{m}", {}), out.get(f"REVERSAL|{m}", {})
        out[f"SHARE|{m}"] = {"share": round(r["trades"] / b["trades"], 4) if b.get("trades") and r.get("trades") else None}
    return out


# ── data ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def regular_session(day: date, n_bars: int, bar_minutes: int, sched) -> tuple[bool, str]:
    """(kept, why): a full regular-length session. The regular era's continuous CM_NONCAS minutes must equal the day's
    own (a Muhurat session or a DR-site Saturday differs) and the bars must cover them."""
    base = next((e for e in sched.eras if e.covers(day)), None)
    if base is None:
        return False, "no era covers the date"
    w = (base.segments.get("CM_NONCAS") or {}).get("continuous")
    regular = (datetime.combine(day, w[1]) - datetime.combine(day, w[0])).seconds // 60 if w else None
    own = sched.session_minutes(day, "CM_NONCAS", any_day=True)
    special = sched.special_session(day)
    if special is not None and own != regular:
        return False, f"special session ({special.name}, {own} minutes)"
    if regular is None or n_bars * bar_minutes < regular:
        return False, f"short: {n_bars} bars of {bar_minutes} minutes"
    return True, ""


def sessions_of(bars: list, bar_minutes: int, first: str, last: str, sched) -> tuple[dict, dict]:
    """({session: bars} kept, {session: why} left out) inside [first, last]."""
    from backtest.core.data import by_session
    kept, dropped = {}, {}
    for day, rows in sorted(by_session(bars).items()):
        if not first <= day.isoformat() <= last:
            continue
        ok, why = regular_session(day, len(rows), bar_minutes, sched)
        if ok:
            kept[day] = rows
        else:
            dropped[day.isoformat()] = why
    return kept, dropped


def run_trades(days: dict, bar_minutes: int, reading: Reading, sched) -> list[Trade]:
    from shared.contracts.session_date import IST
    out = []
    for day, rows in days.items():
        open_at = datetime.combine(day, sched.open_time(day, "CM_NONCAS", any_day=True), IST)
        last_open = datetime.combine(day, sched.close_time(day, "CM_NONCAS", any_day=True), IST) - timedelta(minutes=bar_minutes)
        for m in RANGES:
            out += [t for t in day_trades(rows, m, bar_minutes, open_at, last_open, reading).values() if t]
    return out


def futures_cost(config: dict, costs: dict):
    """cost_of(trade) in index points: one NIFTY futures round trip at the trade's entry / exit (spot) prices by the
    trade date's fee schedule, statutory and broker only (no spread)."""
    import option_charges
    from backtest.core import engine
    model = engine.modelled_settings(config)

    def cost_of(t: Trade) -> float:
        day = date.fromisoformat(t.session)
        block = (option_charges.schedule_for(dict(costs), day)[0] or {})["futures"]
        lot = engine.dated_lot(ROOT, day, model, 75)[0]
        rupees = engine.equity_costs(t.entry, t.exit, lot, "BUY" if t.side == "LONG" else "SELL", block)["total"]
        return rupees / lot
    return cost_of


def by_part(trades: list, key, cost_of=None) -> dict:
    groups: dict = defaultdict(list)
    for t in trades:
        groups[key(t)].append(t)
    return {k: table(v, cost_of) for k, v in sorted(groups.items())}


def run(out: Path, record: bool = False) -> dict:
    import shared.session
    from option_charges import load_costs
    from backtest.core import data_root, load_config
    from backtest.core.data import Cache
    from backtest.tools.index_study_common import research_split
    config, sched = load_config(), shared.session.load()
    cache = Cache(data_root(config), config)
    one, five = cache.bars("minute", SYMBOL), cache.bars("5minute", SYMBOL)
    m1, m1_out = sessions_of(one, 1, "2000-01-01", "2099-12-31", sched)
    m5, m5_out = sessions_of(five, 5, *SPAN, sched)
    in_span = {d: r for d, r in m1.items() if SPAN[0] <= d.isoformat() <= SPAN[1]}
    later = {d: r for d, r in m1.items() if d.isoformat() > SPAN[1]}
    cost_of = futures_cost(config, load_costs())
    spread = lambda t: cost_of(t) + 2 * SPREAD_SCENARIO_POINTS
    all5 = sorted({b.session.isoformat() for b in five})
    holdout = research_split(all5)["holdout"]
    report = {"label": LABEL, "source": SOURCE, "span": SPAN, "tolerance": TOLERANCE,
              "coverage": {"minute_sessions_held": [min(m1).isoformat(), max(m1).isoformat(), len(m1)] if m1 else None,
                           "minute_sessions_in_span": len(in_span), "minute_left_out": m1_out,
                           "five_minute_full_sessions_in_span": len(m5), "five_minute_left_out": m5_out,
                           "minute_sessions_after_span": len(later),
                           "s2_holdout_from_of_the_5m_series": holdout[0] if holdout else None},
              "readings": {}, "costs": {"basis": "config/costs.yaml futures, dated (option_charges.schedule_for); "
                                                 "engine.dated_lot NIFTY by session date; no spread",
                                        "spread_scenario_points_per_side": SPREAD_SCENARIO_POINTS}}
    for name, reading in READINGS.items():
        exact = run_trades(in_span, 1, reading, sched)
        rows = table(exact)
        rates = compare_rates(rows, len(in_span))
        report["readings"][name] = {"reading": asdict(reading), "exact_1m_in_span": rows, "rates": rates,
                                    "agree": agreement(rates), "checks": sum(len(r["checks"]) for r in rates.values())}
    best = max(READINGS, key=lambda n: report["readings"][n]["agree"])
    r0 = READINGS["R0 plain"]
    mid = sorted(m5)[len(m5) // 2].isoformat() if m5 else SPAN[1]   # the second half starts here
    proxy = run_trades(m5, 5, r0, sched)
    overlap = {d: m5[d] for d in in_span if d in m5}
    exact0 = run_trades(in_span, 1, r0, sched)
    proxy_overlap = run_trades(overlap, 5, r0, sched)
    report["proxy_5m_full_span"] = {"gross": table(proxy), "comparison": compare(table(proxy)),
                                    "after_futures_costs": table(proxy, cost_of),
                                    "after_costs_and_spread_scenario": table(proxy, spread),
                                    "by_year": by_part(proxy, lambda t: t.session[:4]),
                                    "by_half": by_part(proxy, lambda t: "H1" if t.session < mid else "H2"),
                                    "second_half_from": mid}
    report["calibration_on_1m_sessions"] = {"sessions": len(overlap), "exact_1m": table(exact0),
                                            "proxy_5m": table(proxy_overlap)}
    adjusted = bar_adjusted(table(proxy), table(exact0), table(proxy_overlap), len(m5), len(overlap))
    report["bar_adjusted_estimate"] = {"label": "ESTIMATE: 5-minute proxy moved by the 1-minute bar effect measured on "
                                                "the sessions both hold", "table": adjusted, "comparison": compare(adjusted)}
    report["exact_1m_span"] = {"reading": "R0 plain", "gross": table(exact0), "after_futures_costs": table(exact0, cost_of),
                               "after_costs_and_spread_scenario": table(exact0, spread),
                               "by_year": by_part(exact0, lambda t: t.session[:4]),
                               "comparison_per_session": per_session(table(exact0), len(in_span))}
    report["best_reading_on_1m"] = best
    held = run_trades(later, 1, r0, sched)
    report["after_their_span_1m"] = {"sessions": [min(later).isoformat(), max(later).isoformat(), len(later)] if later else None,
                                     "gross": table(held), "after_futures_costs": table(held, cost_of)}
    out.mkdir(parents=True, exist_ok=True)
    (out / "groww_orb_report.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    with (out / "groww_orb_trades_proxy5m.jsonl").open("w", encoding="utf-8") as sink:
        for t in proxy:
            sink.write(json.dumps(asdict(t)) + "\n")
    if record:
        from backtest import trial_ledger
        tried = len(READINGS) * (len(KINDS) * len(RANGES) + len(FILTERS)) + len(KINDS) * len(RANGES) + len(FILTERS)
        trial_ledger.append_jsonl(Path(trial_ledger.__file__).resolve().parent / "research_searches.jsonl", [{
            "ticket": TICKET, "study": STUDY, "exploratory": True, "evaluated_at": "2026-11-08",
            "combinations_tried": tried, "readings": sorted(READINGS),
            "note": "Groww's published NIFTY opening-range study (5/15/30/60-minute range x first breakout / retest / "
                    "reversal and their three in-sample filters) rebuilt on our NIFTY 50 bars: every reading of their "
                    "words on the 1-minute sessions we hold (Oct 2024 - Sep 2026) plus the plain reading on 5-minute "
                    "bars for Jan 2020 - Sep 2026; a replication of someone else's rules, nothing fitted or promoted; "
                    "reads sessions inside the S2 holdout of the NIFTY series (an external check, not a selection); "
                    "any ORB rule promoted later carries this total; on top of the earlier totals"}])
    return report


def per_session(ours: dict, sessions: int, theirs_sessions: int = 1668) -> dict:
    """Their totals per session beside ours (different years: a scale check, not a match)."""
    rows = {}
    for key, theirs in PUBLISHED.items():
        mine = ours.get(key) or {}
        if "points" in theirs and mine.get("points") is not None and sessions:
            rows[key] = {"ours_pts_per_session": round(mine["points"] / sessions, 2),
                         "theirs_pts_per_session": round(theirs["points"] / theirs_sessions, 2)}
    return rows


# ── text ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def fmt(s: dict) -> str:
    if "share" in s:
        return f"share {s['share']:.0%}" if s.get("share") is not None else "-"
    if not s.get("trades"):
        return "0 trades"
    pf = f"{s['pf']:.2f}" if s.get("pf") is not None else "-"
    return f"{s['trades']:>5} tr {s['points']:>9,.0f} pts win {s['win']:.0%} PF {pf}"


def theirs_text(t: dict) -> str:
    bits = [f"{t['trades']} tr" if "trades" in t else "", f"{t['points']:,} pts" if "points" in t else "",
            "positive" if t.get("points_sign") else "", f"win {t['win']:.0%}" if "win" in t else "",
            f"PF {t['pf']}" if "pf" in t else "", f"share {t['share']:.0%}" if "share" in t else ""]
    return " ".join(b for b in bits if b)


def text_of(report: dict) -> str:
    c = report["coverage"]
    lines = [report["label"], f"Source: {report['source']}", "",
             f"Coverage: 1-minute {c['minute_sessions_held']} ({c['minute_sessions_in_span']} in their span); "
             f"5-minute full sessions in their span {c['five_minute_full_sessions_in_span']}; "
             f"S2 holdout of the 5-minute series from {c['s2_holdout_from_of_the_5m_series']}",
             f"Left out (5-minute): {c['five_minute_left_out']}", f"Left out (1-minute): {c['minute_left_out']}", "",
             "A. Their figures vs ours on 5-minute bars, Jan 2020 - Sep 2026 (PROXY_5M, plain reading, before costs)"]
    for key, row in report["proxy_5m_full_span"]["comparison"].items():
        lines.append(f"  {key:<42} ours {fmt(row['ours']):<44} theirs {theirs_text(row['theirs']):<34} {row['verdict']}")
    lines += ["", f"B. What the 5-minute bar does: the same sessions ({report['calibration_on_1m_sessions']['sessions']}) "
                  "on 1-minute (exact) and 5-minute (proxy) bars"]
    cal = report["calibration_on_1m_sessions"]
    for key in cal["exact_1m"]:
        lines.append(f"  {key:<42} 1m {fmt(cal['exact_1m'][key]):<44} 5m {fmt(cal['proxy_5m'][key])}")
    lines += ["", "K. ESTIMATE: the 5-minute proxy moved by the 1-minute bar effect of B (trades by ratio, points by the "
                  "per-session difference)"]
    for key, row in report["bar_adjusted_estimate"]["comparison"].items():
        o = row["ours"]
        mine = fmt(o) if "share" in o else f"{o.get('trades', '-'):>5} tr {o.get('points', 0):>9,.0f} pts"
        lines.append(f"  {key:<42} est {mine:<28} theirs {theirs_text(row['theirs']):<34} {row['verdict']}")
    lines += ["", "C. Readings on the 1-minute sessions in their span: scale-free figures (trades per session scaled to "
                  "1,668, win rate, PF, reversal share) that agree within tolerance, then gross points"]
    for name, r in report["readings"].items():
        rows = r["exact_1m_in_span"]
        lines.append(f"  {name:<40} agree {r['agree']}/{r['checks']}  " + "  ".join(
            f"{k.split('|')[0][:3]}{k.split('|')[1]} {rows[k]['points']:>6,.0f}" for k in rows if k.split('|')[0] in KINDS))
    lines.append(f"  closest to their figures: {report['best_reading_on_1m']}")
    lines.append("  scale-free checks of the plain reading:")
    for key, row in report["readings"]["R0 plain"]["rates"].items():
        lines.append(f"    {key:<40} " + ", ".join(f"{f} {'ok' if ok else 'off'}" for f, ok in row["checks"].items())
                     + f"  (ours, trades scaled to 1,668 sessions: {fmt(row['ours'])}; theirs {theirs_text(row['theirs'])})")
    lines += ["", "D. Exact 1-minute rules (plain reading), points per session vs theirs"]
    for key, v in report["exact_1m_span"]["comparison_per_session"].items():
        lines.append(f"  {key:<42} ours {v['ours_pts_per_session']:>6} theirs {v['theirs_pts_per_session']:>6}")
    for title, block in (("E. After one NIFTY futures round trip (statutory + broker, dated), 5-minute proxy",
                          report["proxy_5m_full_span"]["after_futures_costs"]),
                         (f"F. Same plus a {SPREAD_SCENARIO_POINTS}-point spread per side (ASSUMED scenario)",
                          report["proxy_5m_full_span"]["after_costs_and_spread_scenario"]),
                         ("G. Exact 1-minute rules after futures costs", report["exact_1m_span"]["after_futures_costs"]),
                         ("H. After their span (1-minute, Oct-Nov 2026), gross", report["after_their_span_1m"]["gross"])):
        lines += ["", title] + [f"  {k:<42} {fmt(v)}" for k, v in block.items()]
    lines += ["", "I. By year (5-minute proxy, gross points)"]
    for year, t in report["proxy_5m_full_span"]["by_year"].items():
        lines.append(f"  {year} " + " ".join(f"{k.split('|')[0][:3]}{k.split('|')[1]}:{t[k]['points']:,.0f}"
                                            for k in t if k.split('|')[0] in KINDS))
        lines.append("       " + " ".join(f"{k.split(' ')[0]}:{t[k]['points']:,.0f}({t[k]['trades']})"
                                         for k in FILTERS))
    lines += ["", f"J. By half (5-minute proxy, gross points; H2 from {report['proxy_5m_full_span']['second_half_from']})"]
    for half, t in report["proxy_5m_full_span"]["by_half"].items():
        lines.append(f"  {half} " + " ".join(f"{k.split(' ')[0] if k[0] == 'F' else k}:{t[k]['points']:,.0f}"
                                            for k in t if 'points' in t[k]))
    return "\n".join(lines) + "\n"


# ── T-3231: the nightly research rule (backtest/research_rules.py) ──────────────────────────────────────────────────────
RULE_PRIMARY = "R0 plain"
RULE_LINES = tuple(f"{k}|{m}" for k in KINDS for m in RANGES) + tuple(FILTERS)


def research_rule(inp) -> list[dict]:
    """Their rules (``run_trades`` / ``day_trades`` and ``FILTERS``) on the full regular sessions of ``inp.intraday`` (``regular_session``), every
    reading of their words (R0 plain is the primary; R1-R7 its neighbours); one line per kind x range and per filter. A trade is in and out the
    same session, so nothing stays OPEN. On 5-minute bars this is the labelled PROXY_5M of the tool."""
    from backtest.research_rules import event
    sched, minutes = inp.schedule, int(inp.bar_minutes)
    days = {d: rows for d, rows in sorted((inp.intraday or {}).items()) if inp.scored(d) and regular_session(d, len(rows), minutes, sched)[0]}
    out = []
    for name, reading in READINGS.items():
        label = "primary" if name == RULE_PRIMARY else name
        if not inp.wants(label):
            continue
        for t in run_trades(days, minutes, reading, sched):
            side = 1 if t.side == "LONG" else -1
            day = date.fromisoformat(t.session)
            lines = [f"{t.kind}|{t.minutes}"] + [f for f, (kind, m, keep) in FILTERS.items() if kind == t.kind and m == t.minutes and keep(t)]
            for line in lines:
                out.append(event(line, label, side, day, day, t.entry, t.range_low if side > 0 else t.range_high, None, t.points / t.entry * 100,
                                 t.outcome, t.entry, t.exit))
    return out


research_rule.tries = [(line, "primary" if name == RULE_PRIMARY else name) for line in RULE_LINES for name in READINGS]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--record", action="store_true", help="append the readings tried to research_searches.jsonl")
    args = parser.parse_args(argv)
    report = run(args.out, args.record)
    text = text_of(report)
    (args.out / "groww_orb_report.txt").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
