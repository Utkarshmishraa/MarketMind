"""T-3761 / T-3762 (wired): the day-type call by the first hour, with its record next to the base rate, for Home's card.

The nightly step ``day_state`` (backtest.tools.research_night) stores, over NIFTY 50's recorded sessions, the call each 3-class
bucket (gap, first-hour drive, opening range) would make, the record of those calls on the DEVELOPMENT sessions (right of called,
next to how often that day type happens on any day) and the typical ranges the classes are read against
(shared.contracts.night_results ``day_state``). At call time (``CALL_AFTER_OPEN_MINUTES`` after the session's open, the open from
shared.session, 10:15 on a normal day) this module classes today's NIFTY from the 5-minute bars the service already holds
(shared.contracts.day_features, the same arithmetic the night used) and looks the bucket up. A bucket with too few earlier days, or
whose best type is not clearly more common than on any day, says "no call". RESEARCH / UNCALIBRATED counts, never a forecast:
nothing here gates, alerts, approves or sizes anything. An unverified day fails closed (no call).
"""
from __future__ import annotations

from datetime import datetime, timedelta

import shared.session as session_clock
from shared.contracts import day_features as df, night_results

DAY_WORDS = {"TREND_UP": "a trend-up day", "TREND_DOWN": "a trend-down day", "REVERSAL": "a reversal day", "RANGE": "a range day"}
SHORT_WORDS = {"TREND_UP": "trend-up", "TREND_DOWN": "trend-down", "REVERSAL": "reversal", "RANGE": "range"}
BUCKET_WORDS = {"gap_up": "gapped up", "gap_down": "gapped down", "flat_open": "opened flat", "drive_up": "first hour up", "drive_down": "first hour down",
                "drive_weak": "first hour quiet", "wide_open_range": "wide opening range", "narrow_open_range": "narrow opening range"}
UNAVAILABLE_WORDS = "The day-type table has not been built yet (it is built after the close from the stored NIFTY 50 history)."


def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.0f}%"


def record_rows(body: dict) -> list[dict]:
    """The call record per called type: how many calls, how many right, the hit rate beside how often that type happens."""
    rows = []
    for t, v in ((body.get("record") or {}).get("by_call") or {}).items():
        rows.append({"type": t, "words": SHORT_WORDS.get(t, t.lower()), "calls": v["calls"], "right": v["right"], "hit_rate": v["hit_rate"],
                     "base_rate": v.get("base_rate"),
                     "line": f"{SHORT_WORDS.get(t, t.lower())}: right {pct(v['hit_rate'])} of {v['calls']} calls; it is {pct(v.get('base_rate'))} of all days"})
    return sorted(rows, key=lambda r: -r["calls"])


def todays_call(body: dict, bars: list, day, schedule) -> dict:
    """Today's call from ``bars`` (NIFTY 50 5-minute bars the service holds, today's among them) and the stored table."""
    yesterday = session_clock.previous_session(day, schedule=schedule).isoformat()
    if body.get("through") != yesterday or body.get("through_close") is None:   # the gap needs yesterday's close: fail closed
        return {"call": None, "reason": f"no call: the table was last built through {body.get('through') or 'no session'}, not yesterday's close"}
    opened = session_clock.session_open_at(day, schedule=schedule)
    cut = opened + timedelta(minutes=df.CALL_AFTER_OPEN_MINUTES) if opened else None
    early = sorted((b for b in bars if cut and b.ts < cut), key=lambda b: b.ts)
    if len(early) >= 2 and early[-1].ts + (early[-1].ts - early[-2].ts) < cut:   # the first hour's last bar has not closed in the held bars yet
        return {"call": None, "waiting": True, "reason": "the first hour's last bar is not held yet"}
    rec = df.session_record(bars, day, body["through_close"], schedule)
    features = (rec or {}).get("features")
    if features is None:
        return {"call": None, "reason": "no call: the first hour's bars are not held"}
    key = df.bucket(features, body.get("typical_range_pct"), body.get("typical_opening_range_pct"))
    if key is None:
        return {"call": None, "reason": "no call: the opening gap or the typical ranges are not known"}
    entry = (body.get("call_table") or {}).get("|".join(key))
    seen = ", ".join(BUCKET_WORDS.get(k, k) for k in key)
    if entry is None:
        return {"call": None, "bucket": seen, "reason": "no call: no earlier day looked like this one"}
    out = {"call": entry.get("call"), "bucket": seen, "n": entry.get("n"), "share": entry.get("share"), "base_rate": entry.get("base_rate"),
           "top": entry.get("top"), "reason": entry.get("reason")}
    if out["call"]:
        out["words"] = (f"{DAY_WORDS.get(out['call'], out['call'])}: after days that {seen}, it followed {pct(out['share'])} of {out['n']} times, "
                        f"against {pct(out['base_rate'])} of all days")
    return out


def card(body: dict | None, bars: list, now: datetime, schedule=None) -> dict:
    """The card's body: its state (UNAVAILABLE, CLOSED, WAITING, CALLED, NO_CALL), the call time, today's call and the record."""
    sched = schedule or session_clock.load()
    out = {"title": "Day type call by the first hour", "label": (body or {}).get("label"), "state": "UNAVAILABLE", "today": None,
           "record": [], "through": None, "note": None}
    if not body:
        return {**out, "note": UNAVAILABLE_WORDS}
    out.update(record=record_rows(body), through=body.get("through"), sample={"scored_sessions": body.get("scored_sessions"),
               "scored_from": body.get("scored_from"), "scored_to": body.get("scored_to"), "days": (body.get("record") or {}).get("days"),
               "no_call": (body.get("record") or {}).get("no_call")}, scoring_note=body.get("scoring_note"))
    ist = now.astimezone(session_clock.IST)
    day = ist.date()
    opened = session_clock.session_open_at(day, schedule=sched) if sched.is_trading_day(day) else None
    if opened is None:
        return {**out, "state": "CLOSED", "note": "Not a trading session today: the call is made after the first hour of a session."}
    call_at = opened + timedelta(minutes=df.CALL_AFTER_OPEN_MINUTES)
    out["call_at"] = call_at.astimezone(session_clock.IST).strftime("%H:%M")
    out["title"] = f"Day type call by {out['call_at']}"
    if now < call_at:
        return {**out, "state": "WAITING", "note": f"The call is made at {out['call_at']}, after the first hour."}
    today = todays_call(body, bars, day, sched)
    if today.get("waiting"):
        return {**out, "state": "WAITING", "note": f"The call is made at {out['call_at']}, once the first hour's last bar has closed."}
    return {**out, "state": "CALLED" if today.get("call") else "NO_CALL", "today": today}
