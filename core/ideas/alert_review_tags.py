"""The alert review's flaw tags (split out of ideas.alert_review, T-4133): what each tag means (TAGS, MEANING_SHORT), the
statuses a tag row takes, and the one rule per tag that marks a sent idea TAGGED, CLEAR or UNAVAILABLE from its own
events, its 5-minute bars and the configured cuts. PAPER / SIMULATED; logic role: pure functions of what the caller
passes (bars, events, cuts); no I/O, no clock."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from ideas import clock as clk, reward_risk
from shared.contracts.numeric import to_float


TAGGED, CLEAR, UNAVAILABLE = "TAGGED", "CLEAR", "UNAVAILABLE"
TAPE_WINDOW_S = 60
PREMIUM_RULES = {"last_5m_high"}
STALE_GATE_CODES = {"REGIME_STALE", "VIX_STALE", "OWN_BARS_STALE"}   # T-2270: own bars split from NIFTY's


# tag -> (group, kind, plain-language meaning). kind: TUNABLE (a rule parameter could change it, phase-2 candidates),
# SELECTION (which alerts reach the owner), DEFECT (a bug to fix by ticket, never a tuning candidate).
TAGS: dict[str, tuple[str, str, str]] = {
    "WICK_ACTIVATION": ("ACTIVATION", "TUNABLE",
                        "entry bar only poked through the recent range and the underlying closed back inside it"),
    "PREMIUM_ONLY_TRIGGER": ("ACTIVATION", "TUNABLE",
                             "entry fired on the option premium alone; the underlying made no new low/high"),
    "LEVELS_OUT_OF_SCALE": ("LEVELS", "TUNABLE",
                            "stop distance (from the daily ATR) is many times the 5-minute range of the underlying"),
    "RR_FAIL_SHOWN": ("SELECTION", "SELECTION", "shown to you although its reward:risk check failed at entry"),
    "REGIME_UNMAPPED": ("SELECTION", "DEFECT", "the market regime at entry has no name in the backtest vocabulary"),
    "LATE": ("TIMING", "SELECTION", "seen later than the 90-second target after its bar closed"),
    "VERY_OLD_ENTRY": ("TIMING", "SELECTION", "shown as an entry long after its bar (an old setup shown as new)"),
    "REPEAT_ALERT": ("REPEATS", "DEFECT", "the same setup alerted again under a new idea id (successor chain)"),
    "REENTRY_AFTER_STOP": ("REPEATS", "SELECTION",
                           "a new entry on a contract whose earlier idea the same day had already hit its stop"),
    "STALE_INPUT": ("DATA", "DEFECT", "an input (regime snapshot, gate data or first-shown quote) was stale"),
    "CHASED_FILL": ("YOUR_FILL", "SELECTION", "your buy was well past the idea's entry (reward:risk from your price shown)"),
    "EXIT_DETECTED_LATE": ("HARD_TO_EXIT", "DEFECT", "the stop/target/exit was seen long after its bar"),
    "EXIT_ILLIQUID": ("HARD_TO_EXIT", "TUNABLE", "the recorded bid/ask spread at the exit was wide"),
}
TAG_ORDER = tuple(TAGS)


# Owner 5 Nov 2026 (Backtest > Tuning: "the meaning text is missing"): the meaning in a few plain words for the flaw's
# row (a card face holds at most layout.json glanceWords words a line); the full meaning above is its tooltip.
MEANING_SHORT: dict[str, str] = {
    "WICK_ACTIVATION": "Entry bar only poked the range",
    "PREMIUM_ONLY_TRIGGER": "Entry fired on premium alone",
    "LEVELS_OUT_OF_SCALE": "Stop far wider than bars",
    "RR_FAIL_SHOWN": "Shown despite failed reward:risk",
    "REGIME_UNMAPPED": "Market regime had no name",
    "LATE": "Seen over 90 s late",
    "VERY_OLD_ENTRY": "Old setup shown as new",
    "REPEAT_ALERT": "Same setup alerted again",
    "REENTRY_AFTER_STOP": "New entry after same-day stop",
    "STALE_INPUT": "An input was stale",
    "CHASED_FILL": "Your buy was past entry",
    "EXIT_DETECTED_LATE": "Exit seen long after bar",
    "EXIT_ILLIQUID": "Exit spread was wide",
}


def _at(value) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00").replace(" ", "T"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _row(tag: str, status: str, value=None, reason: str | None = None) -> dict:
    return {"tag": tag, "status": status, "value": value, "reason": reason}


def _missing(tag: str, reason: str) -> dict:
    return _row(tag, UNAVAILABLE, None, reason)


def entry_bucket(family: str | None, at: datetime) -> datetime:
    """Open (UTC) of the 5-minute underlying bar the entry belongs to. A staged idea's event time is the trigger
    minute (the bar holding it); every other family's entry event is stamped at its 5-minute bar's CLOSE."""
    from ideas.bar_source import bucket_open
    from ideas.ideas.lifecycle import STAGED_FAMILIES
    return bucket_open(at if family in STAGED_FAMILIES else at - timedelta(minutes=1), 5)


def seen_after_s(event: dict) -> float | None:
    late = event["detail"].get("late_detection")
    if isinstance(late, dict) and to_float(late.get("seconds")) is not None:
        return to_float(late["seconds"])
    bar, seen = _at(event.get("bar_time") or event.get("at")), _at(event.get("detected_at"))
    return (seen - bar).total_seconds() if bar and seen else None


# -- the tags --------------------------------------------------------------------------------------------------------
def _bar_context(ev: dict, bars5: list | None, why: str | None):
    """(bars, index of the entry bar) or (None, reason)."""
    if bars5 is None:
        return None, why or "the session's 1-minute bars of the underlying are not archived"
    entry = ev["entry"]
    at = _at(entry.get("at")) if entry else None
    if at is None:
        return None, "no entry event time"
    bucket = entry_bucket(ev["row"].get("family"), at)
    index = next((i for i, b in enumerate(bars5) if b.open_time == bucket), None)
    if index is None:
        return None, f"no archived 5-minute bar of the underlying at {clk.ist_hhmm(bucket)}"
    return (bars5, index), None


def tag_wick(ev, ctx, cuts) -> dict:
    tag = "WICK_ACTIVATION"
    found, why = ctx
    if found is None:
        return _missing(tag, why)
    bars, k = found
    down = ev["bearish"]
    if down is None:
        return _missing(tag, "direction unknown (option without CE / PE)")
    n, after = int(cuts["wick_range_bars"]), int(cuts["wick_reclaim_bars"])
    if k < n:
        return _missing(tag, f"fewer than {n} completed 5-minute bars before the entry bar")
    prior, bar = bars[k - n:k], bars[k]
    level = min(b.low for b in prior) if down else max(b.high for b in prior)
    extreme = bar.low if down else bar.high
    value = {"range_level": level, "range_bars": n, "bar_at": clk.ist_hhmm(bar.open_time), "bar_extreme": extreme,
             "bar_close": bar.close}
    if not (extreme < level if down else extreme > level):
        return _row(tag, CLEAR, {**value, "broke_range": False})
    for j, later in enumerate(bars[k:k + 1 + after]):
        if (later.close > level) if down else (later.close < level):
            return _row(tag, TAGGED, {**value, "broke_range": True, "underlying_reclaim": True,
                                      "reclaim_at": clk.ist_hhmm(later.open_time), "reclaim_close": later.close,
                                      "bars_after_entry": j})
    return _row(tag, CLEAR, {**value, "broke_range": True, "underlying_reclaim": False})


def tag_premium_only(ev, ctx, cuts) -> dict:
    tag = "PREMIUM_ONLY_TRIGGER"
    li = ev["level_inputs"] or {}
    reasons = " ".join(str(r) for e in ev["events"] for r in (e["detail"].get("reasons") or []))
    premium = li.get("entry_rule") in PREMIUM_RULES or "premium high" in reasons
    if not premium:
        if not li and str(ev["row"].get("family") or "").startswith("STAGED"):
            return _missing(tag, "the staged idea stored no level inputs (entry rule unknown)")
        return _row(tag, CLEAR, {"entry_rule": li.get("entry_rule"), "trigger": "underlying level"})
    found, why = ctx
    if found is None:
        return _missing(tag, why)
    bars, k = found
    down = ev["bearish"]
    if down is None:
        return _missing(tag, "direction unknown (option without CE / PE)")
    if k == 0:
        return _missing(tag, "the entry bar is the session's first bar (no earlier session extreme)")
    before = min(b.low for b in bars[:k]) if down else max(b.high for b in bars[:k])
    extreme = bars[k].low if down else bars[k].high
    value = {"entry_rule": li.get("entry_rule") or "premium high", "bar_at": clk.ist_hhmm(bars[k].open_time),
             "bar_extreme": extreme, "session_extreme_before": before}
    confirmed = extreme < before if down else extreme > before
    return _row(tag, CLEAR if confirmed else TAGGED, {**value, "underlying_new_extreme": confirmed})


def tag_levels_scale(ev, ctx, cuts) -> dict:
    tag = "LEVELS_OUT_OF_SCALE"
    li = ev["level_inputs"] or {}
    stop_atr, daily = to_float(li.get("stop_atr")), to_float(li.get("atr"))
    if stop_atr is None or daily is None:
        return _missing(tag, "levels are not ATR-scaled for this idea (no level_inputs stop_atr / atr stored; the "
                             "5-minute ATR is not stored at entry either)")
    found, why = ctx
    if found is None:
        return _missing(tag, why)
    bars, k = found
    period = int(cuts["atr_period"])
    from shared.contracts import indicators as mi
    prior = bars[:k]
    series = mi.atr([b.high for b in prior], [b.low for b in prior], [b.close for b in prior], period) if prior else []
    five = series[-1] if series else None
    if not five:
        return _missing(tag, f"fewer than {period} completed 5-minute bars before the entry (no {period}-bar ATR)")
    distance = stop_atr * daily
    ratio = round(distance / five, 2)
    value = {"ratio": ratio, "stop_distance_points": round(distance, 2), "daily_atr": round(daily, 2),
             "atr_5m": round(five, 2), "stop_atr": stop_atr}
    return _row(tag, TAGGED if ratio > float(cuts["levels_scale_ratio_max"]) else CLEAR, value)


def tag_rr_fail_shown(ev, ctx, cuts) -> dict:
    tag = "RR_FAIL_SHOWN"
    entry = ev["entry"]
    gate = ((entry or {}).get("detail", {}).get("evidence") or {}).get("risk_gate_at_entry")
    if not isinstance(gate, dict):
        return _missing(tag, "no risk check stored on the entry event")
    shown = ev["notify"].get(entry["event_id"])
    if shown is None:
        return _missing(tag, "no notification-log row for the entry event")
    failed = "risk_reward" in (gate.get("failed") or [])
    value = {"reward_risk_t1": to_float(entry["detail"]["evidence"].get("reward_risk_t1")), "shown": bool(shown),
             "rr_failed": failed}
    return _row(tag, TAGGED if failed and shown else CLEAR, value)


def tag_regime_unmapped(ev, ctx, cuts) -> dict:
    tag = "REGIME_UNMAPPED"
    regime = (((ev["entry"] or {}).get("detail") or {}).get("evidence") or {}).get("regime")
    if not isinstance(regime, dict) or not regime.get("canonical"):
        return _missing(tag, "no regime snapshot stored on the entry event")
    value = {"canonical": regime["canonical"], "native": regime.get("native")}
    return _row(tag, TAGGED if regime["canonical"] == "UNMAPPED" else CLEAR, value)


def tag_late(ev, ctx, cuts) -> dict:
    tag = "LATE"
    entry = ev["entry"]
    late = (entry or {}).get("detail", {}).get("late_detection")
    if isinstance(late, dict):
        return _row(tag, TAGGED, {"seconds": to_float(late.get("seconds")), "target_seconds": to_float(late.get("target_seconds"))})
    if entry is None or seen_after_s(entry) is None:
        return _missing(tag, "the entry event has no bar time / detection time")
    return _row(tag, CLEAR, {"seconds": round(seen_after_s(entry), 1)})


def tag_very_old(ev, ctx, cuts) -> dict:
    tag = "VERY_OLD_ENTRY"
    seconds = seen_after_s(ev["entry"]) if ev["entry"] else None
    if seconds is None:
        return _missing(tag, "the entry event has no bar time / detection time")
    minutes = round(seconds / 60, 1)
    return _row(tag, TAGGED if seconds > float(cuts["very_old_entry_minutes"]) * 60 else CLEAR,
                {"minutes_after_bar": minutes, "cut_minutes": float(cuts["very_old_entry_minutes"])})


def tag_repeat(ev, ctx, cuts) -> dict:
    tag = "REPEAT_ALERT"
    chain = ev["chain"]
    shown = bool(ev["entry"] and ev["notify"].get(ev["entry"]["event_id"]))
    value = {"chain_id": chain["chain_id"], "position": chain["position"], "chain_size": chain["size"],
             "earlier_shown": chain["earlier_shown"], "shown": shown}
    return _row(tag, TAGGED if chain["earlier_shown"] and shown else CLEAR, value)


def tag_reentry(ev, ctx, cuts) -> dict:
    """T-1351: the latest earlier idea of the session on the same contract (stock: symbol and side; option: underlying,
    side and CE / PE) whose stop was hit before this idea's first event (``reentries``)."""
    tag = "REENTRY_AFTER_STOP"
    found = ev["reentry"]
    if found is None:
        return _missing(tag, "the idea's payload or first event was not stored")
    if not found:
        return _row(tag, CLEAR, {"earlier_stopped": None})
    return _row(tag, TAGGED, found)


def tag_stale(ev, ctx, cuts) -> dict:
    tag = "STALE_INPUT"
    entry = ev["entry"]
    if entry is None:
        return _missing(tag, "no entry event")
    limit = float(cuts["stale_input_seconds"])
    found = []
    gate = entry["detail"].get("backtest_gate") or {}
    codes = {r.get("code") for r in gate.get("reasons") or [] if isinstance(r, dict)} & STALE_GATE_CODES
    found += sorted(codes)
    regime = (entry["detail"].get("evidence") or {}).get("regime") or {}
    seen, as_of = _at(entry.get("detected_at")), _at(regime.get("as_of"))
    regime_age = round((seen - as_of).total_seconds(), 1) if seen and as_of else None
    if regime_age is not None and regime_age > limit:
        found.append("REGIME_SNAPSHOT_OLD")
    snap = ev["snapshot"]
    quote_age = None
    if snap:
        shown_at, quote_at = _at(snap.get("first_shown_at")), _at(snap.get("quote_as_of"))
        quote_age = round((shown_at - quote_at).total_seconds(), 1) if shown_at and quote_at else None
        if snap.get("quote_missing_reason") or quote_age is None or quote_age > limit:
            found.append("FIRST_SHOWN_QUOTE_STALE")
    value = {"stale": found, "regime_age_s": regime_age, "quote_age_s": quote_age}
    if found:
        return _row(tag, TAGGED, value)
    if regime_age is None:
        return _row(tag, UNAVAILABLE, value, "no regime snapshot time on the entry event")
    if not snap:
        return _row(tag, UNAVAILABLE, value, "the first-shown quote snapshot was never written (T-1345)")
    return _row(tag, CLEAR, value)


def tag_chased(ev, ctx, cuts) -> dict:
    tag = "CHASED_FILL"
    match = ev["trade_match"]
    if match is None:
        return _missing(tag, ev["trades_reason"] or "the owner's trades were not read")
    if match.get("state") == "NOT_SHOWN":
        return _row(tag, CLEAR, {"match": "NOT_SHOWN", "note": "the entry alert was not shown"})
    if match["state"] == "NONE":
        return _row(tag, CLEAR, {"match": "NONE", "basis": match.get("basis")})
    if match["state"] != "MATCHED":
        return _missing(tag, f"own trade match ambiguous ({match.get('reason')}) and no recorded idea-position link")
    row = ev["row"]
    fill, entry = to_float(match.get("entry_price")), to_float(row.get("card_entry"))
    if fill is None and match.get("reason"):
        return _missing(tag, match["reason"])
    if fill is None or not entry:
        return _missing(tag, "matched trade has no entry price, or the idea no entry")
    side = str(row.get("side") or "BUY").upper()
    sign = 1 if side == "BUY" else -1
    pct = round(sign * (fill - entry) / entry * 100, 2)
    # T-1522: the one helper from the fill; T1 by name (the journal row keeps the first target only)
    rr = reward_risk.value(fill, to_float(row.get("stop")), [to_float(row.get("target_1"))], "t1", side=side)
    value = {"fill": fill, "card_entry": entry, "pct_past_entry": pct, "reward_risk_from_fill": rr,
             "basis": match.get("basis"), "position_id": match.get("position_id")}
    return _row(tag, TAGGED if pct > float(cuts["chase_pct"]) else CLEAR, value)


def tag_exit_late(ev, ctx, cuts) -> dict:
    tag = "EXIT_DETECTED_LATE"
    out = ev["exit"]
    if out is None:
        return _missing(tag, "no exit yet (idea open at the review)")
    seconds = seen_after_s(out)
    if seconds is None:
        return _missing(tag, "the exit event has no bar time / detection time")
    value = {"exit": out["type"], "bar_at": clk.ist_hhmm(_at(out.get("bar_time") or out.get("at"))),
             "seen_at": clk.ist_hhmm(_at(out.get("detected_at"))), "minutes_after_bar": round(seconds / 60, 1)}
    return _row(tag, TAGGED if seconds > float(cuts["exit_late_minutes"]) * 60 else CLEAR, value)


def tag_exit_illiquid(ev, ctx, cuts) -> dict:
    tag = "EXIT_ILLIQUID"
    out = ev["exit"]
    if out is None:
        return _missing(tag, "no exit yet (idea open at the review)")
    tape = ev["tape"]
    if tape is None:
        return _missing(tag, ev["tape_reason"] or "no quote tape for this session")
    at = _at(out.get("detected_at")) or _at(out.get("at"))
    symbol = ev["row"].get("tradingsymbol")
    best = None
    for probe in (at, at + timedelta(seconds=TAPE_WINDOW_S)):
        quote = tape.quote_at(symbol, probe, relabel=False)
        recorded = _at(((quote or {}).get("replay") or {}).get("recorded_at"))
        leg = (quote or {}).get("leg") or {}
        bid, ask = to_float(leg.get("bidprice")), to_float(leg.get("askPrice"))
        if recorded is None or abs((recorded - at).total_seconds()) > TAPE_WINDOW_S or not bid or not ask or ask < bid:
            continue
        gap = abs((recorded - at).total_seconds())
        if best is None or gap < best[0]:
            best = (gap, bid, ask, recorded)
    if best is None:
        return _missing(tag, f"no recorded two-sided quote within {TAPE_WINDOW_S} s of the exit")
    _, bid, ask, recorded = best
    spread = round((ask - bid) / ((ask + bid) / 2) * 100, 2)
    value = {"bid": bid, "ask": ask, "spread_pct": spread, "quote_at": recorded.isoformat()}
    return _row(tag, TAGGED if spread > float(cuts["exit_spread_pct_max"]) else CLEAR, value)


TAGGERS = {"WICK_ACTIVATION": tag_wick, "PREMIUM_ONLY_TRIGGER": tag_premium_only,
           "LEVELS_OUT_OF_SCALE": tag_levels_scale, "RR_FAIL_SHOWN": tag_rr_fail_shown,
           "REGIME_UNMAPPED": tag_regime_unmapped, "LATE": tag_late, "VERY_OLD_ENTRY": tag_very_old,
           "REPEAT_ALERT": tag_repeat, "REENTRY_AFTER_STOP": tag_reentry, "STALE_INPUT": tag_stale, "CHASED_FILL": tag_chased,
           "EXIT_DETECTED_LATE": tag_exit_late, "EXIT_ILLIQUID": tag_exit_illiquid}


def tag_idea(ev: dict, bars5: list | None, bars_reason: str | None, cuts: dict) -> list[dict]:
    """Every tag of one idea (pure): ``ev`` is the evidence bundle built by ``evidence``."""
    ctx = _bar_context(ev, bars5, bars_reason)
    return [TAGGERS[tag](ev, ctx, cuts) for tag in TAG_ORDER]
