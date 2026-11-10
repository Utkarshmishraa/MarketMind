"""Owner 9 Nov 2026 ("refactor, not change"): the "What to fix" behaviour checks over your OWN closed trades (T-353,
D-010), moved back from git (trades/analytics.py before the 9 Nov Trades rebuild). Each check states its rule, its n and
its rupee impact; below its minimum sample it says so. A pattern in your records, never advice, never a block (D-006).
No broker call, no network, no randomness without a fixed seed."""
from __future__ import annotations

import json
import random
import statistics
from collections import defaultdict
from datetime import date, time, timedelta
from hashlib import sha256
from typing import Any

import shared.session

from trades.analytics import _percentile, _r2

CAPTION = "A pattern in your records, not a diagnosis. Correlation only; small samples mislead."
# Behaviour-check thresholds (design section 4) and their minimum samples. Versioned by hash; a change is visible.
RULES: dict[str, Any] = {
    "min_n": {"headline": 20, "side": 5, "bucket": 5, "equity": 2, "frequency_days": 5, "concentration": 10},
    "bootstrap": {"resamples": 2000, "seed": 20261006},
    "revenge": {"window_minutes": 30, "lots_multiple": 1.5, "min_losing_exits_followed": 10},
    "disposition": {"min_each_side": 10},
    "overtrading": {"percentile": 90, "min_sessions": 20},
    "opening": {"minutes": 5, "min_flagged": 10},        # T-492: first N minutes after the schedule open (09:15)
    "late_day": {"after": "14:45", "min_flagged": 10},
    "oversizing": {"lots_multiple": 2.0, "window": 60, "min_flagged": 5, "min_total": 30},
    "stop_discipline": {"worse_than_stop_r": 0.25, "min_with_stops": 10},
}
CONFIG_VERSION = sha256(json.dumps(RULES, sort_keys=True).encode()).hexdigest()[:12]


def _brief(t: dict) -> dict:
    return {"id": t["id"], "name": t["name"], "entry_at": t["entry_at"].isoformat() if t["entry_at"] else None,
            "exit_at": t["exit_at"].isoformat(), "pnl": t["pnl"], "lots": t["lots"], "r": t["r"]}


# ── overview metrics ─────────────────────────────────────────────────────────────────────────────────────────────

# ── behaviour checks ("what to fix") ───────────────────────────────────────────────────────────────────────────

def _finding(cid: str, title: str, rule: str, flagged: list[dict], base: list[dict], status: str = "OK",
             have: int | None = None, need: int | None = None, extra: dict | None = None) -> dict:
    out = {"id": cid, "title": title, "rule": rule, "config_version": CONFIG_VERSION, "caption": CAPTION,
           "status": status, "n_base": len(base), "n_flagged": len(flagged)}
    if status != "OK":
        out.update(have=have, need=need, impact_inr=None, effect=None, trades=[])
        return out
    flagged_ids = {t["id"] for t in flagged}
    rest = [t["pnl"] for t in base if t["id"] not in flagged_ids and t["pnl"] is not None]
    fp = [t["pnl"] for t in flagged if t["pnl"] is not None]
    exp_f = statistics.fmean(fp) if fp else None
    exp_r = statistics.fmean(rest) if rest else None
    impact = (sum(fp) - (exp_r or 0.0) * len(fp)) if fp else None
    out.update(effect={"expectancy_flagged": _r2(exp_f), "n_flagged_priced": len(fp), "expectancy_rest": _r2(exp_r),
                       "n_rest": len(rest), "sum_flagged": _r2(sum(fp)) if fp else None},
               impact_inr=_r2(impact), trades=[_brief(t) for t in flagged], **(extra or {}))
    return out


def _hhmm(text: str) -> time:
    return time.fromisoformat(text)


def behaviour(trades: list[dict]) -> list[dict]:
    rules = RULES
    priced = [t for t in trades if t["pnl"] is not None]
    lots_known = [t["lots"] for t in trades if t["lots"] is not None]
    median_lots = statistics.median(lots_known) if lots_known else None
    out = []

    # Revenge: entry within N min after a losing exit on the same day, with lots > k x median lots.
    rv = rules["revenge"]
    by_entry = sorted([t for t in trades if t["entry_at"]], key=lambda t: t["entry_at"])
    losing_exits = [t for t in priced if t["pnl"] < 0]
    followed, flagged = 0, []
    for loss in losing_exits:
        nxt = [t for t in by_entry if t["entry_at"] >= loss["exit_at"]
               and t["entry_at"].date() == loss["exit_at"].date() and t["id"] != loss["id"]]
        if nxt:
            followed += 1
        for t in nxt:
            if (t["entry_at"] - loss["exit_at"]) <= timedelta(minutes=rv["window_minutes"]) and median_lots \
                    and t["lots"] is not None and t["lots"] > rv["lots_multiple"] * median_lots and t not in flagged:
                flagged.append(t)
    rule = (f"entry within {rv['window_minutes']} min after a losing exit the same day with lots > "
            f"{rv['lots_multiple']}x your median ({median_lots if median_lots is not None else '—'})")
    if followed < rv["min_losing_exits_followed"]:
        out.append(_finding("REVENGE", "Bigger entries right after a loss", rule, [], trades, "LOW_SAMPLE", followed,
                            rv["min_losing_exits_followed"]))
    else:
        out.append(_finding("REVENGE", "Bigger entries right after a loss", rule, flagged, trades,
                            extra={"losing_exits_followed": followed}))

    # Averaging down needs each add's price vs the running average; the stored leg keeps order values, not
    # per-fill prices with sides, so it is not measurable yet (never guessed).
    out.append({**_finding("AVERAGING_DOWN", "Adding to a losing position",
                           "add price worse than the position's running average (long)", [], trades,
                           "NOT_MEASURABLE", 0, 5), "reason": "per-fill prices are not stored with each closed leg yet"})

    # Disposition: losers held longer than winners (median ratio > 1, bootstrap CI excluding 1).
    ds = rules["disposition"]
    w_h = [t["hold"] for t in priced if t["pnl"] > 0 and t["hold"] is not None]
    l_h = [t["hold"] for t in priced if t["pnl"] < 0 and t["hold"] is not None]
    rule = "median holding time of losers / winners > 1.0 with the bootstrap 95% CI above 1"
    if min(len(w_h), len(l_h)) < ds["min_each_side"]:
        out.append(_finding("DISPOSITION", "Holding losers longer than winners", rule, [], trades, "LOW_SAMPLE",
                            min(len(w_h), len(l_h)), ds["min_each_side"]))
    else:
        ratio = statistics.median(l_h) / statistics.median(w_h) if statistics.median(w_h) else None
        rng = random.Random(rules["bootstrap"]["seed"])
        boots = []
        for _ in range(rules["bootstrap"]["resamples"]):
            wm = statistics.median([w_h[rng.randrange(len(w_h))] for _ in w_h])
            lm = statistics.median([l_h[rng.randrange(len(l_h))] for _ in l_h])
            if wm:
                boots.append(lm / wm)
        boots.sort()
        ci = [round(boots[int(0.025 * (len(boots) - 1))], 3), round(boots[int(0.975 * (len(boots) - 1))], 3)] \
            if boots else None
        hit = ratio is not None and ratio > 1 and ci is not None and ci[0] > 1
        med_w = statistics.median(w_h)
        flagged = [t for t in priced if hit and t["pnl"] < 0 and t["hold"] is not None and t["hold"] > med_w]
        out.append(_finding("DISPOSITION", "Holding losers longer than winners", rule, flagged, trades,
                            extra={"ratio": _r2(ratio), "ratio_ci95": ci, "detected": hit}))

    # Overtrading: days above the p90 of trades/day.
    ot = rules["overtrading"]
    per_day: dict[date, list[dict]] = defaultdict(list)
    for t in trades:
        if t["entry_at"]:
            per_day[t["entry_at"].date()].append(t)
    rule = f"days with more trades than your {ot['percentile']}th percentile of trades per day"
    if len(per_day) < ot["min_sessions"]:
        out.append(_finding("OVERTRADING", "Busy days", rule, [], trades, "LOW_SAMPLE", len(per_day),
                            ot["min_sessions"]))
    else:
        cut = _percentile(sorted(len(v) for v in per_day.values()), ot["percentile"])
        flagged = [t for v in per_day.values() if len(v) > cut for t in v]
        out.append(_finding("OVERTRADING", "Busy days", rule + f" ({cut:g})", flagged, trades,
                            extra={"threshold_trades_per_day": cut}))

    # Opening minutes / late-day entries.
    op = rules["opening"]

    def _opening_window(day: date) -> tuple[time, time] | None:
        opened = shared.session.session_open_at(day)      # T-492: the open comes from the session schedule
        return (opened.time(), (opened + timedelta(minutes=op["minutes"])).time()) if opened else None

    def _in_opening(t: dict) -> bool:
        window = _opening_window(t["entry_at"].date())
        return window is not None and window[0] <= t["entry_at"].time() < window[1]

    flagged = [t for t in trades if t["entry_at"] and _in_opening(t)]
    latest = max((t["entry_at"].date() for t in trades if t["entry_at"]), default=None)
    shown = _opening_window(latest) if latest else None
    rule = (f"entries {shown[0]:%H:%M}-{shown[1]:%H:%M} IST" if shown
            else f"entries in the first {op['minutes']} minutes after the open")
    out.append(_finding("OPENING_MINUTES", "Entries in the first minutes", rule, flagged, trades)
               if len(flagged) >= op["min_flagged"] else
               _finding("OPENING_MINUTES", "Entries in the first minutes", rule, [], trades, "LOW_SAMPLE",
                        len(flagged), op["min_flagged"]))
    ld = rules["late_day"]
    flagged = [t for t in trades if t["entry_at"] and t["entry_at"].time() > _hhmm(ld["after"])
               and t["exit_at"].date() == t["entry_at"].date()]
    rule = f"intraday entries after {ld['after']} IST"
    out.append(_finding("LATE_DAY", "Late-day entries", rule, flagged, trades)
               if len(flagged) >= ld["min_flagged"] else
               _finding("LATE_DAY", "Late-day entries", rule, [], trades, "LOW_SAMPLE", len(flagged),
                        ld["min_flagged"]))

    # Oversizing: lots > k x the median lots of the previous `window` trades (entry order).
    ov = rules["oversizing"]
    flagged = []
    sized = [t for t in by_entry if t["lots"] is not None]
    for i, t in enumerate(sized):
        prev = [p["lots"] for p in sized[max(0, i - ov["window"]):i]]
        if len(prev) >= 5 and t["lots"] > ov["lots_multiple"] * statistics.median(prev):
            flagged.append(t)
    rule = f"lots > {ov['lots_multiple']}x the median lots of your previous {ov['window']} trades"
    if len(sized) < ov["min_total"] or len(flagged) < ov["min_flagged"]:
        have, need = (len(sized), ov["min_total"]) if len(sized) < ov["min_total"] else (len(flagged), ov["min_flagged"])
        out.append(_finding("OVERSIZING", "Oversized trades", rule, [], trades, "LOW_SAMPLE", have, need))
    else:
        losses = sum(t["pnl"] for t in priced if t["pnl"] < 0)
        share = sum(t["pnl"] for t in flagged if t["pnl"] is not None and t["pnl"] < 0) / losses if losses else None
        out.append(_finding("OVERSIZING", "Oversized trades", rule, flagged, trades,
                            extra={"share_of_total_loss": _r2(share)}))

    # Stop discipline: exit worse than the recorded stop by more than x R (R <= -(1 + x)).
    sd = rules["stop_discipline"]
    with_r = [t for t in trades if t["r"] is not None]
    rule = f"exit worse than the recorded stop by more than {sd['worse_than_stop_r']}R (R < -{1 + sd['worse_than_stop_r']})"
    if len(with_r) < sd["min_with_stops"]:
        out.append(_finding("STOP_DISCIPLINE", "Exits past the stop", rule, [], trades, "LOW_SAMPLE", len(with_r),
                            sd["min_with_stops"]))
    else:
        flagged = [t for t in with_r if t["r"] < -(1 + sd["worse_than_stop_r"])]
        out.append(_finding("STOP_DISCIPLINE", "Exits past the stop", rule, flagged, with_r))
    return out


def top_fixes(findings: list[dict], k: int = 3) -> list[dict]:
    """Top findings by rupee impact (most negative first); only measured ones with a cost."""
    ranked = [f for f in findings if f["status"] == "OK" and f["n_flagged"] and f.get("impact_inr") is not None
              and f["impact_inr"] < 0]
    return sorted(ranked, key=lambda f: f["impact_inr"])[:k]


# ── results by idea type (T-2512) ─────────────────────────────────────────────────────────────────────────────────
