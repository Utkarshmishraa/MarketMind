"""What the studied alert channel says it did, as numbers: per-idea plan geometry, outcome classes, claimed returns and
the selection effects in them. RESEARCH, PURE (no I/O, no bars): every function takes the parsed idea dicts of the
R-117 audit (``local-data/research/alert-channel-audit/trades.json``) and returns aggregates. Real posts are never
copied into the repository or into a report: only counts, rates and quantiles leave this module.

Everything here is the channel's OWN CLAIM read from its posts (UNCALIBRATED, measured on N): a priced exit is a price the
channel wrote, not a fill anyone got. What the claims do not say is counted, not filled in: an idea with no closing post,
an "exit alert" without a price or an exit without a price is ``unpriced``; ``win_rate_bounds`` brackets the win rate
between "every unpriced idea lost" and "every unpriced idea won as the priced ones did".

Return conventions (``claimed``):
* R unit = entry - stop (the channel's own stated stop); an idea without a stated stop has no R.
* ``final``    = the closing post's price, else the stop (class "stop hit", no price) or the entry (class "cost exit", no price).
* ``first``    = the first partial booking's price (a first booking is the channel's own "target 1" style post).
* ``blend``    = equal weight over every booked partial price and the final price: the channel never states the
                 fractions, so equal weight is an ASSUMPTION (the bounds ``first`` and ``final`` bracket it).
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import datetime
from statistics import median

LABEL = ("UNCALIBRATED / measured on N: the studied channel's own claims read from its posts; a priced exit is a price it "
         "wrote, not a fill; no verdict below the stated minimum sample")
MIN_N = 30   # no rate or verdict below this many judged ideas (the research library's own minimum, UNCALIBRATED)

SUSPECT_MULT = 5.0   # a booked price above 5 x the entry premium is a parse artefact (an underlying level read as a premium), not a claim
PRICED_OUTCOMES = ("exit at price", "book profit", "target 1", "target 2", "partial only", "partial then cost exit")
STOP_OUTCOMES = ("stop hit",)
COST_OUTCOMES = ("cost exit",)
UNPRICED_OUTCOMES = ("exit without price", "exit alert (no price)", "invalidated", "no closing post")


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float | None, float | None]:
    """The Wilson score interval of k successes in n (None, None for n = 0)."""
    if n <= 0:
        return None, None
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return round(max(centre - half, 0.0), 4), round(min(centre + half, 1.0), 4)


def quartiles(values: list[float]) -> dict | None:
    """{n, q1, median, q3, mean} (None for no values)."""
    v = sorted(float(x) for x in values if x is not None and math.isfinite(float(x)))
    if not v:
        return None

    def q(p: float) -> float:
        i = (len(v) - 1) * p
        lo = int(math.floor(i))
        hi = min(lo + 1, len(v) - 1)
        return v[lo] + (v[hi] - v[lo]) * (i - lo)
    return {"n": len(v), "q1": round(q(.25), 4), "median": round(q(.5), 4), "q3": round(q(.75), 4),
            "mean": round(sum(v) / len(v), 4)}


def when(stamp: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(stamp) if stamp else None
    except ValueError:
        return None


def minute_of_day(stamp: str | None) -> int | None:
    t = when(stamp)
    return None if t is None else t.hour * 60 + t.minute


def instrument(trade: dict) -> str:
    """INDEX / STOCK / FUTURE (a futures idea is not an option idea) / OTHER (MCX and BSE-listed names are not NSE F&O)."""
    if trade.get("side") == "FUT":
        return "FUTURE"
    if trade.get("underlying") in ("MCX", "BSE"):
        return "OTHER"    # the exchanges' own shares: a stock option, but a name that is also a venue; kept apart in the reports
    return "INDEX" if trade.get("is_index") else "STOCK"


def option_idea(trade: dict) -> bool:
    return trade.get("side") in ("CE", "PE") and trade.get("action") == "BUY"


def plan_geometry(trade: dict) -> dict | None:
    """The premium plan the idea states: stop %, target % of the entry premium, the first reward to risk. None without a
    usable entry and stop (``0 < stop < entry``)."""
    e, s = trade.get("entry"), trade.get("stop")
    if not e or not s or not 0 < s < e:
        return None
    tg = [t for t in trade.get("targets") or [] if t and t > e]
    out = {"stop_pct": round((e - s) / e, 4), "n_targets": len(tg)}
    for i, t in enumerate(tg[:4], 1):
        out[f"t{i}_pct"] = round((t - e) / e, 4)
    if tg:
        out["rr1"] = round((tg[0] - e) / (e - s), 3)
    return out


def claimed(trade: dict) -> dict:
    """The channel's own claimed result of one idea (module docstring): {"kind": "priced" | "stop" | "cost" | "unpriced",
    "first", "final", "blend" returns on the entry, the same in R}."""
    e, s = trade.get("entry"), trade.get("stop")
    outcome = trade.get("outcome")
    base = {"outcome": outcome, "kind": "unpriced", "first": None, "final": None, "blend": None,
            "first_r": None, "final_r": None, "blend_r": None}
    if not e or e <= 0:
        return base
    parts = [p["price"] for p in trade.get("partials") or [] if p.get("price")]
    close = trade.get("close_price")
    if outcome in STOP_OUTCOMES:
        final, kind = (close if close else s), "stop"
    elif outcome in COST_OUTCOMES:
        final, kind = (close if close else e), "cost"
    elif outcome in PRICED_OUTCOMES and (close or parts):
        final, kind = (close if close else parts[-1]), "priced"
    elif close and outcome not in UNPRICED_OUTCOMES:
        final, kind = close, "priced"
    else:
        return base
    if final is None:
        return base
    if outcome == "partial then cost exit":
        final = e                   # the last leg is the cost exit, at the entry
        legs = parts + [e]
    else:                           # a closing price equal to the last booking is that booking, not a second leg
        legs = parts + ([final] if (not parts or final != parts[-1]) else [])
    if any(p > SUSPECT_MULT * e for p in legs):
        return {**base, "kind": "suspect"}
    blend = sum(legs) / len(legs)
    first = parts[0] if parts else final
    out = {**base, "kind": kind}
    risk = e - s if s and 0 < s < e else None
    for name, price in (("first", first), ("final", final), ("blend", blend)):
        out[name] = round((price - e) / e, 4)
        out[f"{name}_r"] = None if not risk else round((price - e) / risk, 4)
    return out


def rate(k: int, n: int) -> dict:
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "rate": round(k / n, 4) if n else None, "lo": lo, "hi": hi,
            "sufficient": n >= MIN_N}


def outcome_summary(trades: list[dict], key: str = "blend") -> dict:
    """Outcome classes, win / scratch / loss shares on the PRICED-or-implied ideas, mean and median claimed return and R,
    the payoff ratio, and the win-rate bounds that bracket the unpriced ideas."""
    rows = [(t, claimed(t)) for t in trades]
    classes = Counter(c["outcome"] for _t, c in rows)
    suspect = sum(1 for _t, c in rows if c["kind"] == "suspect")
    judged = [c for _t, c in rows if c["kind"] not in ("unpriced", "suspect")]
    unpriced = len(rows) - len(judged) - suspect
    vals = [c[key] for c in judged if c[key] is not None]
    wins = sum(1 for v in vals if v > 0.005)
    loss = sum(1 for v in vals if v < -0.005)
    scratch = len(vals) - wins - loss
    rs = [c[f"{key}_r"] for c in judged if c[f"{key}_r"] is not None]
    gain = [v for v in vals if v > 0.005]
    lose = [-v for v in vals if v < -0.005]
    payoff = (sum(gain) / len(gain)) / (sum(lose) / len(lose)) if gain and lose else None
    n = len(vals)
    total = len(rows) - suspect
    low_wins = wins                       # every unpriced idea lost
    high_wins = wins + unpriced * (wins / n if n else 0.0)   # every unpriced idea won at the priced rate (not a maximum: a bound for a reader)
    return {"ideas": len(rows), "classes": dict(classes), "priced_or_implied": n, "unpriced": unpriced, "parse_suspect": suspect,
            "unpriced_share": round(unpriced / len(rows), 4) if rows else None,
            "win": rate(wins, n), "scratch_share": round(scratch / n, 4) if n else None,
            "loss_share": round(loss / n, 4) if n else None,
            "mean_return": round(sum(vals) / n, 4) if n else None,
            "median_return": round(median(vals), 4) if vals else None,
            "mean_r": round(sum(rs) / len(rs), 4) if rs else None, "median_r": round(median(rs), 4) if rs else None,
            "r_n": len(rs), "payoff_ratio": None if payoff is None else round(payoff, 3),
            "win_rate_if_unpriced_all_lost": round(low_wins / total, 4) if total else None,
            "win_rate_if_unpriced_like_priced": round(high_wins / total, 4) if total else None,
            "return_basis": key}


def hold_minutes(trade: dict) -> float | None:
    a, b = when(trade.get("idea_time")), when(trade.get("close_time"))
    return None if a is None or b is None else (b - a).total_seconds() / 60.0


def lifecycle(trades: list[dict]) -> dict:
    """How the channel manages an idea: share with a partial booking, a stop moved to cost, a target post, held overnight,
    the time from idea to first target and to the closing post (minutes, quartiles), the share of ideas exited on the
    idea's own day."""
    n = len(trades)
    if not n:
        return {"ideas": 0}
    first_target = []
    same_day = []
    for t in trades:
        a = when(t.get("idea_time"))
        hits = t.get("target_hits") or []
        if a and hits and when(hits[0].get("time")):
            first_target.append((when(hits[0]["time"]) - a).total_seconds() / 60.0)
        b = when(t.get("close_time"))
        if a and b:
            same_day.append(a.date() == b.date())
    return {"ideas": n,
            "partial_booking": round(sum(1 for t in trades if t.get("partials")) / n, 4),
            "stop_to_cost": round(sum(1 for t in trades if any(u.get("to") == "cost" for u in t.get("stop_updates") or [])) / n, 4),
            "any_stop_update": round(sum(1 for t in trades if t.get("stop_updates")) / n, 4),
            "target_post": round(sum(1 for t in trades if t.get("target_hits")) / n, 4),
            "t2_post": round(sum(1 for t in trades if any((h.get("n") or 0) >= 2 for h in t.get("target_hits") or [])) / n, 4),
            "held_overnight": round(sum(1 for t in trades if t.get("held_overnight")) / n, 4),
            "closed_on_idea_day": round(sum(same_day) / len(same_day), 4) if same_day else None,
            "minutes_to_first_target": quartiles(first_target),
            "minutes_to_close_post": quartiles([m for m in (hold_minutes(t) for t in trades) if m is not None and m >= 0])}


def geometry_summary(trades: list[dict]) -> dict:
    g = [plan_geometry(t) for t in trades]
    g = [x for x in g if x]
    out = {"ideas": len(trades), "with_plan": len(g)}
    for k in ("stop_pct", "t1_pct", "t2_pct", "t3_pct", "rr1"):
        out[k] = quartiles([x[k] for x in g if k in x])
    out["n_targets"] = dict(Counter(x["n_targets"] for x in g))
    out["entry_type"] = dict(Counter(t.get("entry_type") for t in trades))
    return out


def time_profile(trades: list[dict], width: int = 30) -> dict[str, int]:
    """Ideas by IST half hour of the post."""
    out: Counter = Counter()
    for t in trades:
        m = minute_of_day(t.get("idea_time"))
        if m is not None:
            lo = m // width * width
            out[f"{lo // 60:02d}:{lo % 60:02d}"] += 1
    return dict(sorted(out.items()))


def group(trades: list[dict], key) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for t in trades:
        out[str(key(t))].append(t)
    return dict(sorted(out.items()))


def by_year_side(trades: list[dict]) -> dict:
    return {k: len(v) for k, v in group(trades, lambda t: f"{(t.get('idea_time') or '')[:4]}|{instrument(t)}|{t.get('side')}").items()}


def verified_summary(rows: list[dict]) -> dict:
    """The audit's checked-against-our-bars ideas: ``rows`` are ``verified.json`` rows whose ``option_check`` status is
    "checked". Their plan result after OUR costs (per lot, net), against the same ideas' claimed outcome class."""
    ok = [r for r in rows if (r.get("option_check") or {}).get("status") == "checked"]
    net = [r["plan_result_per_lot_net"] for r in ok if r.get("plan_result_per_lot_net") is not None]
    gross = [(r["option_check"] or {}).get("plan_result_per_lot_gross") for r in ok]
    gross = [g for g in gross if g is not None]
    costs = [r["cost_per_lot"] for r in ok if r.get("cost_per_lot") is not None]
    wins = sum(1 for v in net if v > 0)
    t1 = [(r["option_check"] or {}).get("t1_before_stop") for r in ok]
    return {"checked": len(ok), "net_per_lot": quartiles(net), "gross_per_lot": quartiles(gross),
            "cost_per_lot": quartiles(costs), "win_after_costs": rate(wins, len(net)),
            "t1_before_stop": dict(Counter(str(x) for x in t1)),
            "outcome_classes": dict(Counter(r.get("outcome_posted") for r in ok)),
            "sufficient": len(net) >= MIN_N,
            "note": "57-idea sample (Oct-Nov 2026, our recorded 1-minute option bars): measured on N, selected by what our "
                    "capture held, one rising market; no verdict below the minimum"}
