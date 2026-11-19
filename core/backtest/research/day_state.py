"""T-3761 / T-3762: what the market did after a state, and the day-type call by the first hour, as COUNTS on our own history.
RESEARCH, UNCALIBRATED, never a gate and never an alert (D-013). Pure functions on one index's 1-minute bars; the store reads
and the nightly job around them belong to their owners.

Day type (T-3762), definitions fixed before any figure (the ticket's pre-registration; the order is ours, stated here):

* ``TREND_UP`` / ``TREND_DOWN``  the close is in the top / bottom 20 % of the day's range AND the day's range is above 1.2 x
                                 the median range of the 20 sessions before it;
* ``REVERSAL``                   not a trend day, and the close is on the other side of the open from the first hour's direction;
* ``RANGE``                      none of the above.
A day with fewer than 20 earlier sessions is NOT LABELLED (``None``), never forced into a class.

The call is made once, ``CALL_AFTER_OPEN_MINUTES`` after the session's open (the open from ``shared.session``, so a special
session's own open moves it; 10:15 on a normal day). Its features come only from bars before that minute: the gap against the
previous close, the first hour's drive against the typical range, and the opening range (first 15 minutes) against its typical
size. The call is the day type that most often followed the same three classes in the history given, and only when that class
has at least ``MIN_CALL_N`` earlier days, beats its own base rate and its Wilson lower bound is above the base rate; otherwise
"no call". Its record is the share of calls that were right, next to how often that type happens (``grade_calls``).

State base rates (T-3761): ``base_rates`` counts, per state, how often each outcome followed it, with n, the percentage, its
interval and the all-days rate; a state with fewer than ``MIN_STATE_N`` days says "too rare to read". Development and the frozen
holdout are separate record lists the caller passes; the holdout is read once, through backtest.core.holdout_once.

Every threshold below is an UNCALIBRATED convention, labelled as such wherever the figures are shown.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta
from statistics import median

from backtest.baseline import wilson_interval
from shared import session as session_clock

LABEL = ("RESEARCH / UNCALIBRATED: counts on our own recorded index history; a base rate is how often something followed, "
         "not a forecast, and never blocks or approves an alert")
TREND_UP, TREND_DOWN, REVERSAL, RANGE = "TREND_UP", "TREND_DOWN", "REVERSAL", "RANGE"
DAY_TYPES = (TREND_UP, TREND_DOWN, REVERSAL, RANGE)
TREND_CLOSE_SHARE = 0.20        # pre-registered: the close in the top / bottom 20 % of the day's range
TREND_RANGE_MULT = 1.2          # pre-registered: and a range above 1.2 x the 20-day median
RANGE_HISTORY = 20              # sessions behind the "typical" range
CALL_AFTER_OPEN_MINUTES = 60    # the call time: one hour after the open (10:15 on a normal day)
OPENING_RANGE_MINUTES = 15
GAP_FLAT_PCT = 0.30             # UNCALIBRATED: a gap smaller than this is "flat"
DRIVE_STRONG = 0.50             # UNCALIBRATED: the first hour moved at least half a typical day range
MIN_CALL_N = 30                 # UNCALIBRATED: earlier days a bucket needs before it may call
MIN_STATE_N = 100               # T-3761: below this a state is "too rare to read"


def _pct(a: float, b: float) -> float:
    return (a - b) / b * 100.0


def session_record(bars: list, day: date, prev_close: float | None = None, schedule=None) -> dict | None:
    """One session's summary and its call-time features from the index's 1-minute bars (``ts`` aware, open/high/low/close).
    None when the day has no bars or no session open. ``features`` is None when no bar closed before the call minute."""
    rows = sorted((b for b in bars if b.ts.astimezone(session_clock.IST).date() == day), key=lambda b: b.ts)
    opened = session_clock.session_open_at(day, schedule=schedule, any_day=True)
    if not rows or opened is None:
        return None
    high, low = max(b.high for b in rows), min(b.low for b in rows)
    out = {"session": day.isoformat(), "open": rows[0].open, "close": rows[-1].close, "high": high, "low": low,
           "range_pct": _pct(high, low) if low > 0 else None, "prev_close": prev_close, "features": None}
    cut = opened + timedelta(minutes=CALL_AFTER_OPEN_MINUTES)
    early = [b for b in rows if b.ts < cut]
    if early:
        o_end = opened + timedelta(minutes=OPENING_RANGE_MINUTES)
        o_rows = [b for b in early if b.ts < o_end] or early
        out["call_price"] = early[-1].close
        out["features"] = {
            "gap_pct": _pct(rows[0].open, prev_close) if prev_close else None,
            "drive_pct": _pct(early[-1].close, rows[0].open),
            "opening_range_pct": _pct(max(b.high for b in o_rows), min(b.low for b in o_rows))}
    return out


def label_day(record: dict, earlier: list[dict]) -> str | None:
    """The day type of ``record`` against the ``RANGE_HISTORY`` sessions before it (``earlier``, oldest first), or None."""
    ranges = [r["range_pct"] for r in earlier[-RANGE_HISTORY:] if r.get("range_pct")]
    if len(ranges) < RANGE_HISTORY or not record.get("range_pct"):
        return None
    span = record["high"] - record["low"]
    if span <= 0:
        return RANGE
    position = (record["close"] - record["low"]) / span
    if record["range_pct"] > TREND_RANGE_MULT * median(ranges):
        if position >= 1.0 - TREND_CLOSE_SHARE:
            return TREND_UP
        if position <= TREND_CLOSE_SHARE:
            return TREND_DOWN
    drive = (record.get("features") or {}).get("drive_pct")
    if drive:
        went_up = record["close"] > record["open"]
        if (drive > 0 and not went_up) or (drive < 0 and went_up):
            return REVERSAL
    return RANGE


def bucket(features: dict | None, typical_range_pct: float | None, typical_or_pct: float | None) -> tuple | None:
    """The three classes the call reads: gap, first-hour drive against the typical range, opening range against its typical size."""
    if not features or not typical_range_pct or not typical_or_pct or features.get("gap_pct") is None:
        return None
    gap = features["gap_pct"]
    g = "gap_up" if gap >= GAP_FLAT_PCT else "gap_down" if gap <= -GAP_FLAT_PCT else "flat_open"
    ratio = features["drive_pct"] / typical_range_pct
    d = "drive_up" if ratio >= DRIVE_STRONG else "drive_down" if ratio <= -DRIVE_STRONG else "drive_weak"
    o = "wide_open_range" if features["opening_range_pct"] >= typical_or_pct else "narrow_open_range"
    return (g, d, o)


def history(records: list[dict]) -> list[dict]:
    """Every record with its ``day_type`` and its ``bucket`` set from the sessions before it only (no look-ahead). Oldest first."""
    out: list[dict] = []
    for r in sorted(records, key=lambda x: x["session"]):
        earlier = out[-RANGE_HISTORY:]
        ranges = [e["range_pct"] for e in earlier if e.get("range_pct")]
        ors = [e["features"]["opening_range_pct"] for e in earlier if e.get("features")]
        t_range = median(ranges) if len(ranges) >= RANGE_HISTORY else None
        t_or = median(ors) if len(ors) >= RANGE_HISTORY else None
        out.append({**r, "day_type": label_day(r, out), "bucket": bucket(r.get("features"), t_range, t_or)})
    return out


def call_day_type(bucket_key: tuple | None, earlier: list[dict]) -> dict:
    """The call for a session whose call-time bucket is ``bucket_key``, from ``earlier`` labelled records (``history`` rows)."""
    base = {"label": LABEL, "call": None, "bucket": list(bucket_key) if bucket_key else None}
    labelled = [r for r in earlier if r.get("day_type")]
    if bucket_key is None or not labelled:
        return {**base, "reason": "no call: the call-time features are not available"}
    all_rate = {t: sum(1 for r in labelled if r["day_type"] == t) / len(labelled) for t in DAY_TYPES}
    same = [r for r in labelled if r.get("bucket") == bucket_key]
    if len(same) < MIN_CALL_N:
        return {**base, "n": len(same), "reason": f"no call: only {len(same)} earlier days like this (needs {MIN_CALL_N})"}
    counts = Counter(r["day_type"] for r in same)
    top, k = counts.most_common(1)[0]
    lo, _hi = wilson_interval(k, len(same))
    detail = {**base, "n": len(same), "top": top, "share": round(k / len(same), 4), "interval": wilson_interval(k, len(same)),
              "base_rate": round(all_rate[top], 4)}
    if lo <= all_rate[top]:
        return {**detail, "reason": "no call: the best type is not clearly more common than on any day"}
    return {**detail, "call": top, "reason": None}


def grade_calls(rows: list[dict]) -> dict:
    """The call record: ``rows`` carry ``call`` and ``day_type`` (what happened). Per called type: calls, right, the hit
    share with its interval, and how often that type happens on all labelled days ("called trend 61 % right when trend
    days are 22 % of days"). Days with no call are counted, not graded."""
    labelled = [r for r in rows if r.get("day_type")]
    base = {t: sum(1 for r in labelled if r["day_type"] == t) / len(labelled) if labelled else None for t in DAY_TYPES}
    by: dict[str, list[bool]] = defaultdict(list)
    for r in labelled:
        if r.get("call"):
            by[r["call"]].append(r["call"] == r["day_type"])
    out = {t: {"calls": len(v), "right": sum(v), "hit_rate": round(sum(v) / len(v), 4),
               "interval": wilson_interval(sum(v), len(v)), "base_rate": None if base[t] is None else round(base[t], 4)}
           for t, v in by.items()}
    return {"label": LABEL, "days": len(labelled), "no_call": sum(1 for r in labelled if not r.get("call")), "by_call": out}


# ---- T-3761: what followed a state ------------------------------------------------------------------------------------

def next_day_gap(record: dict, nxt: dict | None) -> float | None:
    return _pct(nxt["open"], record["close"]) if nxt and record.get("close") else None


def outcomes_of(record: dict, nxt: dict | None, typical_range_pct: float | None) -> dict:
    """The outcome columns of one session: close against the call-time price, close against the open, range against the
    typical range, and the next session's gap direction. A column is None when it cannot be read."""
    call_price = record.get("call_price")
    gap = next_day_gap(record, nxt)
    return {"close_vs_call": None if call_price is None else ("up" if record["close"] > call_price else "down"),
            "close_vs_open": "up" if record["close"] > record["open"] else "down",
            "range_vs_typical": None if not typical_range_pct or not record.get("range_pct")
            else ("wider" if record["range_pct"] > typical_range_pct else "narrower"),
            "next_gap": None if gap is None else ("up" if gap > 0 else "down")}


def base_rates(rows: list[dict], state_of, columns: tuple = ("close_vs_call", "close_vs_open", "range_vs_typical", "next_gap")) -> dict:
    """{state: {"n", "too_rare", column: {value: {"k", "pct", "interval", "all_days_pct"}}}} over ``rows`` (each a dict with an
    ``outcomes`` dict; ``state_of(row)`` -> a hashable state key or None to skip). ``all_days_pct`` is the same value's share
    over every row, so a state is read against the plain day."""
    allc: dict[str, Counter] = {c: Counter() for c in columns}
    n_all: dict[str, int] = {c: 0 for c in columns}
    groups: dict = defaultdict(list)
    for r in rows:
        state = state_of(r)
        for c in columns:
            v = r["outcomes"].get(c)
            if v is not None:
                allc[c][v] += 1
                n_all[c] += 1
        if state is not None:
            groups[state].append(r)
    out = {}
    for state, members in sorted(groups.items(), key=lambda kv: str(kv[0])):
        entry: dict = {"n": len(members), "too_rare": len(members) < MIN_STATE_N}
        if not entry["too_rare"]:
            for c in columns:
                vals = [m["outcomes"].get(c) for m in members if m["outcomes"].get(c) is not None]
                counts = Counter(vals)
                entry[c] = {v: {"k": k, "pct": round(k / len(vals) * 100, 1), "interval": wilson_interval(k, len(vals)),
                                "all_days_pct": round(allc[c][v] / n_all[c] * 100, 1) if n_all[c] else None}
                            for v, k in sorted(counts.items())}
        else:
            entry["words"] = "too rare to read"
        out[state] = entry
    return {"label": LABEL, "days": len(rows), "min_n": MIN_STATE_N, "states": out}
