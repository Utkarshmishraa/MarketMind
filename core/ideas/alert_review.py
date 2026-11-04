"""T-1343 phase 1: the nightly alert review. Deterministic flaw tags per LIVE entered idea, from stored evidence only.

What a tag says: "this alert had this flaw", measured after the session from what MIA recorded (idea events, the
notification log, the paper ledger, the archived 1-minute bars of the underlying, the recorded quote tape and the
owner's closed trades). It is a REVIEW LABEL: nothing here gates, sizes, routes, silences or approves anything, no
gate / policy / risk module imports it (guard test), and no code path writes a live rule from it. The owner approves
every rule change through the normal ticket + gate + deploy (phase 2, T-1346, adds replay-tested candidates).

Definitions and cuts: docs/reviews/2026-10/t1343-flaw-tags-v1-prereg.md (written before any scoring); the cuts are in
config/alert_review.yaml (all UNCALIBRATED). The tag version is the definitions version plus a hash of the cuts, so a
changed cut writes new rows and rows of an older version are never rewritten.

Every row is (idea_id, event_id, tag, tag_version, status, value, reason): TAGGED (the flaw is present; ``value``
holds the measured numbers), CLEAR (checked and absent) or UNAVAILABLE (an input is missing; ``reason`` says which and
the ticket that fixes it). A missing input is never CLEAR.

Inputs (read only): the paper ledger's LIVE rows of the session (ideas/paper_ledger.py; which ideas were
entered and how they ended), idea_events / idea_notify_log / idea_alert_snapshots of the trading database, the
successor chain (ideas.ideas.store.successor_id), the archived 1-minute bars of the underlying
(``<minute dir>/minute/<SYMBOL>.json``, parsed by ideas.ideas.series.bars_from_kite, resampled to 5 minutes by
ideas.bar_source.resample, ATR from shared.contracts.indicators.atr), the session's quote tape
(ideas.session_outcomes.session_tape) and the Trade Tracker's closed trades
(ideas.personal_summary_router.fetch_past_day). T-1587: an idea's own trade is its recorded idea-position link
first (idea_position_links ENTERED / CLOSED with a Tracker position id: a Desk approval, or the automatic AUTO_ALERT link
of a buy made in Kite), joined to the Tracker trade of that id for the fill; only ideas without one fall back to the
ideas.ideas.personal_match SESSION_MATCH. No market-data client and no broker client is used: a session
whose bars are not archived yet is DEFERRED, never fetched.

Storage: two tables in the paper-ledger side file (``<db stem>-paper-ledger.sqlite3``, the paper_replay precedent), no
new database file. A run replaces the current version's rows of its session (idempotent); no row is ever updated.

Batch job (config/batches.yaml ``alert_review``, after paper_ledger):
    python -m ideas.alert_review --session YYYY-MM-DD
Exit 2 = configuration / missing input (idea database not found): not retried (T-930).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from shared.contracts.event_kinds import closes_idea
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2519: the one list of the data folders
from ideas.paper_ledger import LIVE, PaperLedger, ledger_path
from ideas import clock as clk, reward_risk

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

SCHEMA_VERSION = "alert_review/1"
TAG_DEFINITIONS = "flaw_tags/2"   # /2 (T-1351): + REENTRY_AFTER_STOP
LABEL = "PAPER / SIMULATED"
TAGGED, CLEAR, UNAVAILABLE = "TAGGED", "CLEAR", "UNAVAILABLE"
EXIT_CONFIG_ERROR = 2
CONFIG_FILE = Path(__file__).resolve().parents[1] / "config" / "alert_review.yaml"
MINUTE_DIR_ENV = "MIA_MINUTE_HISTORY_DIR"
DEFAULT_MINUTE_DIR = BACKTEST_DATA_DIR / "minute_history"
TAPE_WINDOW_S = 60
ENTRY_TYPES = ("ACTIVATED", "NEW_IDEA")
PREMIUM_RULES = {"last_5m_high"}
STALE_GATE_CODES = {"REGIME_STALE", "VIX_STALE", "OWN_BARS_STALE"}   # T-2270: own bars split from NIFTY's


def _minute_file_name(symbol) -> str:
    """The minute-archive file stem: an index by its Kite spot name (one alias home, shared.contracts.kite_names:
    NIFTY / NIFTY 50 -> NIFTY_50), a stock by its own name."""
    from shared.contracts.kite_names import INDEX_SPOT_NAMES, index_root
    root = index_root(str(symbol))
    return (INDEX_SPOT_NAMES[root] if root else str(symbol)).replace(" ", "_")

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

TABLE = """
CREATE TABLE IF NOT EXISTS alert_review_tags (
  session TEXT NOT NULL, idea_id TEXT NOT NULL, event_id TEXT, chain_id TEXT NOT NULL, tag TEXT NOT NULL,
  tag_version TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('TAGGED','CLEAR','UNAVAILABLE')),
  value_json TEXT, reason TEXT, CHECK (status <> 'UNAVAILABLE' OR reason IS NOT NULL),
  PRIMARY KEY (idea_id, tag, tag_version));
CREATE INDEX IF NOT EXISTS alert_review_tags_session ON alert_review_tags(session, tag_version);
CREATE TRIGGER IF NOT EXISTS alert_review_tags_no_update BEFORE UPDATE ON alert_review_tags
  BEGIN SELECT RAISE(ABORT, 'alert review tags are never rewritten (T-1343)'); END;
CREATE TABLE IF NOT EXISTS alert_review_runs (
  session TEXT NOT NULL, tag_version TEXT NOT NULL, built_at TEXT NOT NULL, ideas INTEGER NOT NULL,
  rows INTEGER NOT NULL, tagged INTEGER NOT NULL, unavailable INTEGER NOT NULL, fingerprint TEXT NOT NULL,
  inputs_json TEXT NOT NULL, PRIMARY KEY (session, tag_version));
"""
COLUMNS = ("session", "idea_id", "event_id", "chain_id", "tag", "tag_version", "status", "value_json", "reason")


# -- configuration ---------------------------------------------------------------------------------------------------
def load_cuts(path: Path = CONFIG_FILE) -> dict:
    import yaml
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return dict(data["tags"])


def tag_version(cuts: dict) -> str:
    digest = hashlib.sha256(json.dumps(cuts, sort_keys=True).encode()).hexdigest()[:8]
    return f"{TAG_DEFINITIONS}@{digest}"


# -- small helpers ---------------------------------------------------------------------------------------------------
def _num(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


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


def bearish(row: dict) -> bool | None:
    """True when the idea profits from a fall of the underlying (long PE / short CE / short stock)."""
    from ideas.paper_replay import direction
    bet = direction(row)
    return None if bet is None else bet == "BEARISH"


# -- bars ------------------------------------------------------------------------------------------------------------
def minute_file(minute_dir: Path, symbol: str) -> Path:
    name = _minute_file_name(symbol)
    return Path(minute_dir) / "minute" / f"{name}.json"


def session_minute_bars(minute_dir: Path, symbol: str, session: date) -> list | None:
    """The archived 1-minute candles of ``symbol`` for ``session`` (ideas.candles.Candle, closed), or None when
    the archive has no bar of that session. Read only; never fetched."""
    from ideas.candles import UTC, Candle
    from ideas.ideas.series import bars_from_kite
    path = minute_file(minute_dir, symbol)
    try:
        candles = json.loads(path.read_text(encoding="utf-8")).get("candles") or []
    except (OSError, ValueError):
        return None
    day = session.isoformat()
    bars = [b for b in bars_from_kite([c for c in candles if str(c[0])[:10] == day]) if b.session == session]
    if not bars:
        return None
    return [Candle(b.ts.astimezone(UTC), b.ts.astimezone(UTC) + timedelta(minutes=1), b.open, b.high, b.low, b.close,
                   int(b.volume), True, "1m") for b in bars]


def five_minute_bars(bars_1m: list) -> list:
    from ideas.bar_source import resample
    return resample(bars_1m, "5m", max(b.close_time for b in bars_1m))


def entry_bucket(family: str | None, at: datetime) -> datetime:
    """Open (UTC) of the 5-minute underlying bar the entry belongs to. A staged idea's event time is the trigger
    minute (the bar holding it); every other family's entry event is stamped at its 5-minute bar's CLOSE."""
    from ideas.bar_source import bucket_open
    from ideas.ideas.lifecycle import STAGED_FAMILIES
    return bucket_open(at if family in STAGED_FAMILIES else at - timedelta(minutes=1), 5)


# -- evidence of one idea --------------------------------------------------------------------------------------------
def entry_event(events: list[dict]) -> dict | None:
    return next((e for e in events if e["type"] in ENTRY_TYPES), None)


def exit_event(events: list[dict], entry: dict | None) -> dict | None:
    """The event that ended the idea at or after its entry. T-2530: the one rule ``closes_idea`` (a terminal kind, or a
    staged target TARGET_n_HIT the engine marked final), so an idea that ended on its final staged target has an
    exit."""
    after = _at((entry or {}).get("at"))
    for e in events:
        if (closes_idea(e["type"], (e.get("detail") or {}).get("final"))
                and (after is None or (_at(e["at"]) or after) >= after)):
            return e
    return None


def level_inputs(events: list[dict]) -> dict | None:
    return next((e["detail"]["level_inputs"] for e in events if isinstance(e["detail"].get("level_inputs"), dict)),
                None)


def seen_after_s(event: dict) -> float | None:
    late = event["detail"].get("late_detection")
    if isinstance(late, dict) and _num(late.get("seconds")) is not None:
        return _num(late["seconds"])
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
    stop_atr, daily = _num(li.get("stop_atr")), _num(li.get("atr"))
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
    value = {"reward_risk_t1": _num(entry["detail"]["evidence"].get("reward_risk_t1")), "shown": bool(shown),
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
        return _row(tag, TAGGED, {"seconds": _num(late.get("seconds")), "target_seconds": _num(late.get("target_seconds"))})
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
    fill, entry = _num(match.get("entry_price")), _num(row.get("card_entry"))
    if fill is None and match.get("reason"):
        return _missing(tag, match["reason"])
    if fill is None or not entry:
        return _missing(tag, "matched trade has no entry price, or the idea no entry")
    side = str(row.get("side") or "BUY").upper()
    sign = 1 if side == "BUY" else -1
    pct = round(sign * (fill - entry) / entry * 100, 2)
    # T-1522: the one helper from the fill; T1 by name (the journal row keeps the first target only)
    rr = reward_risk.value(fill, _num(row.get("stop")), [_num(row.get("target_1"))], "t1", side=side)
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
        bid, ask = _num(leg.get("bidprice")), _num(leg.get("askPrice"))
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
assert tuple(TAGGERS) == TAG_ORDER


def tag_idea(ev: dict, bars5: list | None, bars_reason: str | None, cuts: dict) -> list[dict]:
    """Every tag of one idea (pure): ``ev`` is the evidence bundle built by ``evidence``."""
    ctx = _bar_context(ev, bars5, bars_reason)
    return [TAGGERS[tag](ev, ctx, cuts) for tag in TAG_ORDER]


# -- successor chains ------------------------------------------------------------------------------------------------
def chains(idea_ids: set[str], shown_entry: dict[str, bool]) -> dict[str, dict]:
    """{idea_id: {chain_id, position, size, earlier_shown}} over the successor links (store.successor_id) among
    ``idea_ids``; an idea outside any chain is its own chain of size 1."""
    from ideas.ideas.store import successor_id
    nxt = {i: successor_id(i) for i in idea_ids}
    nxt = {i: s for i, s in nxt.items() if s in idea_ids}
    has_prev = set(nxt.values())
    out: dict[str, dict] = {}
    for root in sorted(i for i in idea_ids if i not in has_prev):
        members, cursor = [root], root
        while cursor in nxt and nxt[cursor] not in members:
            cursor = nxt[cursor]
            members.append(cursor)
        for pos, member in enumerate(members):
            out[member] = {"chain_id": root, "position": pos, "size": len(members),
                           "earlier_shown": any(shown_entry.get(m) for m in members[:pos])}
    for i in idea_ids - set(out):   # a cycle (never expected): each its own chain
        out[i] = {"chain_id": i, "position": 0, "size": 1, "earlier_shown": False}
    return out


# -- re-entries after a stop (T-1351) --------------------------------------------------------------------------------
def _contract_key(payload: dict) -> tuple | None:
    if not payload.get("symbol") or not payload.get("side"):
        return None
    option_type = (payload.get("contract") or {}).get("option_type") if payload.get("kind") == "OPTION" else None
    return payload["symbol"], payload.get("kind"), payload["side"], option_type


def reentries(found: dict) -> dict[str, dict | None]:
    """{idea_id: {} (none) | the earlier stopped idea's fact | None (payload / events missing)} over the session's
    ideas (``read_session``): an idea is a re-entry when an earlier idea on its contract ended at its stop before this
    idea's first event. Pure."""
    from shared.contracts.event_kinds import STOP_HIT_KINDS
    stops: dict[tuple, list] = {}
    for idea_id in found["ids"]:
        key = _contract_key(found["payloads"].get(idea_id) or {})
        stop = next((e for e in found["events"].get(idea_id, []) if e["type"] in STOP_HIT_KINDS), None)
        entry = entry_event(found["events"].get(idea_id, []))
        if key is not None and stop is not None and _at(stop["at"]) is not None:
            stops.setdefault(key, []).append((_at(stop["at"]), idea_id, stop, entry))
    out: dict[str, dict | None] = {}
    for idea_id in found["ids"]:
        key = _contract_key(found["payloads"].get(idea_id) or {})
        events = found["events"].get(idea_id, [])
        first = _at(events[0]["at"]) if events else None
        if key is None or first is None:
            out[idea_id] = None
            continue
        earlier = [s for s in stops.get(key, []) if s[1] != idea_id and s[0] <= first]
        if not earlier:
            out[idea_id] = {}
            continue
        at, other, stop, entry = max(earlier, key=lambda s: (s[0], s[1]))
        out[idea_id] = {"earlier_stopped": other, "stop_event": stop["type"], "stop_at": clk.ist_hhmm(at),
                        "earlier_entry": _num((entry or {}).get("price")), "earlier_exit": _num(stop.get("price"))}
    return out


# -- reading one session (read only) ---------------------------------------------------------------------------------
def _table(conn, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def ledger_rows(ledger: PaperLedger, session: str) -> list[dict] | None:
    """The session's LIVE paper-ledger rows, or None when the ledger has no run for the session."""
    if not ledger.exists():
        return None
    with ledger.read() as conn:
        if not _table(conn, "paper_ledger_runs") or conn.execute(
                "SELECT 1 FROM paper_ledger_runs WHERE session=?", (session,)).fetchone() is None:
            return None
        rows = [dict(r) for r in conn.execute("SELECT * FROM paper_ledger WHERE session=? AND provenance=? "
                                              "ORDER BY entry_at, idea_id", (session, LIVE))]
    return rows


def read_session(store, session: str, ledger_ids: list[str]) -> dict:
    """Events, payloads, notify rows and first-shown snapshots of the session's LIVE ideas (read only)."""
    with store.connect() as conn:
        quarantined = ({r[0] for r in conn.execute("SELECT idea_id FROM idea_quarantine")}
                       if _table(conn, "idea_quarantine") else set())
        ids = {r[0] for r in conn.execute("SELECT idea_id FROM ideas WHERE mode=? AND opened_session=?", (LIVE, session))}
        ids = (ids | set(ledger_ids)) - quarantined
        marks = ",".join("?" * len(ids)) or "''"
        events: dict[str, list[dict]] = {}
        for r in conn.execute(f"SELECT event_id, idea_id, type, at, price, bar_time, detected_at, detail_json FROM "
                              f"idea_events WHERE mode=? AND void_reason IS NULL AND idea_id IN ({marks}) "
                              f"ORDER BY at, rowid", (LIVE, *sorted(ids))):
            item = dict(r)
            item["detail"] = json.loads(item.pop("detail_json") or "{}")
            events.setdefault(item["idea_id"], []).append(item)
        payloads = {r[0]: json.loads(r[1]) for r in conn.execute(
            f"SELECT idea_id, payload_json FROM ideas WHERE idea_id IN ({marks})", tuple(sorted(ids)))}
        notify = {r[0]: int(r[1]) for r in conn.execute(
            f"SELECT event_id, shown FROM idea_notify_log WHERE mode=? AND idea_id IN ({marks})", (LIVE, *sorted(ids)))} \
            if _table(conn, "idea_notify_log") else {}
        snapshots: dict[str, dict] = {}
        if _table(conn, "idea_alert_snapshots"):
            for r in conn.execute(f"SELECT * FROM idea_alert_snapshots WHERE mode=? AND idea_id IN ({marks}) "
                                  f"ORDER BY first_shown_at", (LIVE, *sorted(ids))):
                snapshots.setdefault(r["idea_id"], dict(r))
        links: dict[str, dict] = {}
        if _table(conn, "idea_position_links"):   # T-1587: the latest recorded link of the idea (journal.load order)
            for r in conn.execute(f"SELECT idea_id, link_id, state, link_basis, position_id, approved_at, entered_at "
                                  f"FROM idea_position_links WHERE idea_id IN ({marks}) "
                                  f"ORDER BY COALESCE(approved_at, ''), link_id", tuple(sorted(ids))):
                links[r["idea_id"]] = dict(r)
    return {"ids": ids, "events": events, "payloads": payloads, "notify": notify, "snapshots": snapshots,
            "links": links}


RECORDED = "RECORDED_LINK"
TAKEN_STATES = ("ENTERED", "CLOSED")


def recorded_match(link: dict | None, by_id: dict[str, dict] | None, trades_reason: str | None) -> dict | None:
    """T-1587: the match a recorded idea-position link gives (ideas.ideas.store idea_position_links): the Desk
    approval link or the automatic AUTO_ALERT link of a buy made in Kite. An ENTERED / CLOSED link with a Tracker
    position id is MATCHED on that position (the fill price is the Tracker trade with that id; ``entry_price`` None when
    the Tracker read failed or did not list it). Any other link gives None: the session match decides (a lapsed or
    skipped approval does not prove the owner did not buy it in Kite later)."""
    if not link or link.get("state") not in TAKEN_STATES or not link.get("position_id"):
        return None
    pid = str(link["position_id"])
    basis = f"{RECORDED} ({link.get('link_basis') or 'UNKNOWN'})"
    trade = (by_id or {}).get(pid)
    reason = None
    if trade is None:
        reason = (f"the linked Tracker position {pid} was not in the Tracker read" if by_id is not None
                  else f"the fill of the linked Tracker position {pid} was not read ({trades_reason or 'no Tracker read'})")
    return {"state": "MATCHED", "position_id": pid, "basis": basis, "link_basis": link.get("link_basis"),
            "entry_price": (trade or {}).get("entry_price"), "reason": reason}


def trade_matches(rows: list[dict], found: dict, session: date, trades: list[dict] | None,
                  trades_reason: str | None = None) -> dict[str, dict] | None:
    """{idea_id: match} for the session's rows. T-1587: a recorded link (``recorded_match``) wins, for a shown or an
    unshown alert alike (the owner bought a held card in Kite on 23 Oct); otherwise the personal_match SESSION_MATCH for
    ideas whose entry alert was shown, NOT_SHOWN for the others. Without a Tracker read only the recorded links are
    known; None when there is neither."""
    links = found.get("links") or {}
    by_id = None if trades is None else {str(t.get("id")): t for t in trades}
    out: dict[str, dict] = {}
    for row in rows:
        recorded = recorded_match(links.get(row["idea_id"]), by_id, trades_reason)
        if recorded is not None:
            out[row["idea_id"]] = recorded
    if trades is None:
        return out or None
    from ideas.ideas import personal_match
    linked = {m["position_id"] for m in out.values()}
    positions = [{"id": t.get("id"), "tradingsymbol": t.get("tradingsymbol"), "side": t.get("side"),
                  "opened_at": t.get("entry_at"), "entry_price": t.get("entry_price")} for t in trades
                 if str(t.get("id")) not in linked]   # a position a recorded link holds is never matched twice
    shown = []
    for row in rows:
        if row["idea_id"] in out:
            continue
        events = found["events"].get(row["idea_id"], [])
        entry = entry_event(events)
        if entry is None or not found["notify"].get(entry["event_id"]):
            out[row["idea_id"]] = {"state": "NOT_SHOWN"}
            continue
        shown.append({"idea_id": row["idea_id"], "kind": row.get("kind"), "symbol": row.get("symbol"),
                      "side": row.get("side"), "contract": {"tradingsymbol": row.get("tradingsymbol")},
                      "events": [e for e in events if e["type"] in personal_match.ALERT_EVENTS
                                 and found["notify"].get(e["event_id"])]})
    by_id = {str(p["id"]): p for p in positions}
    for idea_id, result in personal_match.match(shown, positions, session).items():
        if result["state"] == "MATCHED":
            result = {**result, "entry_price": (by_id.get(str(result["position_id"])) or {}).get("entry_price")}
        out[idea_id] = result
    return out


def evidence(row: dict, found: dict, chain: dict, matches: dict | None, trades_reason: str | None, tape,
             tape_reason: str | None, reentry: dict | None = None) -> dict:
    events = found["events"].get(row["idea_id"], [])
    entry = entry_event(events)
    return {"row": row, "events": events, "entry": entry, "exit": exit_event(events, entry),
            "level_inputs": level_inputs(events), "notify": found["notify"], "chain": chain,
            "snapshot": found["snapshots"].get(row["idea_id"]), "bearish": bearish(row),
            "trade_match": None if matches is None else matches.get(row["idea_id"]), "trades_reason": trades_reason,
            "tape": tape, "tape_reason": tape_reason, "reentry": reentry}


def tag_session(rows: list[dict], found: dict, session: date, cuts: dict, bars_of, trades: list[dict] | None,
                trades_reason: str | None, tape, tape_reason: str | None) -> list[dict]:
    """Every tag row of the session's LIVE entered ideas (pure given its inputs; ``bars_of(symbol)`` -> (5m bars or
    None, reason)). Deterministic: the same inputs give the same rows in the same order."""
    version = tag_version(cuts)
    live = [r for r in rows if r.get("provenance") == LIVE]
    shown_entry = {}
    for idea_id in found["ids"]:
        entry = entry_event(found["events"].get(idea_id, []))
        shown_entry[idea_id] = bool(entry and found["notify"].get(entry["event_id"]))
    chain_of = chains(set(found["ids"]) | {r["idea_id"] for r in live}, shown_entry)
    matches = trade_matches(live, found, session, trades, trades_reason)
    again = reentries(found)
    out = []
    for row in sorted(live, key=lambda r: (str(r.get("entry_at") or ""), r["idea_id"])):
        ev = evidence(row, found, chain_of[row["idea_id"]], matches, trades_reason, tape, tape_reason,
                      again.get(row["idea_id"]))
        bars5, why = bars_of(row.get("symbol"))
        for item in tag_idea(ev, bars5, why, cuts):
            out.append({"session": session.isoformat(), "idea_id": row["idea_id"],
                        "event_id": (ev["entry"] or {}).get("event_id"), "chain_id": ev["chain"]["chain_id"],
                        "tag": item["tag"], "tag_version": version, "status": item["status"],
                        "value_json": None if item["value"] is None else json.dumps(item["value"], sort_keys=True),
                        "reason": item["reason"]})
    return out


# -- storage ---------------------------------------------------------------------------------------------------------
def fingerprint(rows: list[dict]) -> str:
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()[:16]


def write_session(ledger: PaperLedger, session: str, version: str, rows: list[dict], inputs: dict) -> dict:
    """Replace the current version's rows of ``session`` in one transaction; other versions are never touched."""
    with ledger.connect() as conn:
        conn.executescript(TABLE)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM alert_review_tags WHERE session=? AND tag_version=?", (session, version))
        conn.executemany(f"INSERT INTO alert_review_tags ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})",
                         [tuple(r[c] for c in COLUMNS) for r in rows])
        summary = {"session": session, "tag_version": version, "ideas": len({r["idea_id"] for r in rows}),
                   "rows": len(rows), "tagged": sum(r["status"] == TAGGED for r in rows),
                   "unavailable": sum(r["status"] == UNAVAILABLE for r in rows), "fingerprint": fingerprint(rows)}
        conn.execute("INSERT OR REPLACE INTO alert_review_runs (session, tag_version, built_at, ideas, rows, tagged, "
                     "unavailable, fingerprint, inputs_json) VALUES (?,?,?,?,?,?,?,?,?)",
                     (session, version, clk.now().isoformat(), summary["ideas"], summary["rows"],
                      summary["tagged"], summary["unavailable"], summary["fingerprint"],
                      json.dumps(inputs, sort_keys=True)))
    return summary


# -- the flaw board (GET) --------------------------------------------------------------------------------------------
MULTIPLE = ("{m} tags are shown side by side: intervals are not adjusted for multiple comparisons, and a tag's "
            "association with an outcome is not its cause.")
BOARD_NOTE = ("PAPER / SIMULATED: outcomes are the paper ledger's 1 lot at the card's entry, stop and targets (net "
              "after costs where modelled), counted once per successor chain. Review labels only: no tag changes a "
              "rule, and no order was or will be placed, modified or cancelled.")
CANDIDATES_SEARCH = ("The nightly search replays one changed setting at a time on recorded days (replay, simulated) "
                     "and scores the winners once on held-back days; losing tries are only counted.")


def candidates_summary(ledger: PaperLedger) -> dict:
    """T-1346 (live 29 Oct: the board still said 'not built'): what the nightly candidate search has stored, in plain
    words. OPEN = at least one candidate passed the held-back test; NONE_OPEN = nothing to decide. Read only."""
    from ideas.alert_candidates import CandidateStore
    try:
        rows = CandidateStore(ledger).rows()
    except Exception:  # noqa: BLE001 - display only: the board still loads, the summary says it could not be read
        return {"status": "UNAVAILABLE", "open": None, "last_scored": None,
                "note": "The tuning-candidate results could not be read; check Operations."}
    opened = sum(1 for r in rows if r.get("open"))
    last = max((str(r.get("evaluated_at") or "")[:10] for r in rows), default="") or None
    when = f" Last scored {last}." if last else ""
    if opened:
        return {"status": "OPEN", "open": opened, "last_scored": last,
                "note": f"{opened} candidate{'s' if opened != 1 else ''} beat the current rules on held-back days: "
                        f"decide under Tuning candidates.{when} {CANDIDATES_SEARCH}"}
    return {"status": "NONE_OPEN", "open": 0, "last_scored": last,
            "note": f"No candidate has beaten the current rules on held-back days yet, so there is nothing to decide."
                    f"{when} {CANDIDATES_SEARCH}"}


def _envelope(ledger: PaperLedger, **body) -> dict:
    return {"schema": SCHEMA_VERSION, "label": LABEL, "basis": "PAPER", "simulated": True,
            "decision_support_only": True, "orders": "none: the alert review never places, modifies or cancels an order",
            "live_rule_change": "none: tags are review labels; the owner approves any rule change (ticket + gate)",
            "note": BOARD_NOTE, "candidates": candidates_summary(ledger), **body}


def _outcome(rows: list[dict], cfg: dict | None) -> dict:
    from ideas.paper_scores import OK, score_cell
    block = score_cell(rows, cfg) if rows else {**score_cell([], cfg)}
    priced = [r for r in rows if r.get("status") == "CLOSED" and _num(r.get("net_rupees_1_lot")) is not None]
    block["net_rupees_1_lot"] = (round(sum(float(r["net_rupees_1_lot"]) for r in priced), 2)
                                 if block["status"] == OK and priced else None)
    block["net_rupees_priced"] = len(priced) if block["status"] == OK else None
    return block


def board(tag_rows: list[dict], ledger_by_id: dict[str, dict], cfg: dict | None = None) -> list[dict]:
    """Per tag: chains tagged / clear / unavailable (with reasons), and the paper outcome of the tagged chains vs the
    clear ones; one outcome per successor chain (its newest member that has a ledger row)."""
    out = []
    for tag in TAG_ORDER:
        mine = [r for r in tag_rows if r["tag"] == tag]
        per_chain: dict[str, list[dict]] = {}
        for r in mine:
            per_chain.setdefault(r["chain_id"], []).append(r)
        status_of, outcome_of = {}, {}
        for chain_id, members in per_chain.items():
            states = {m["status"] for m in members}
            status_of[chain_id] = TAGGED if TAGGED in states else CLEAR if CLEAR in states else UNAVAILABLE
            ranked = sorted((m for m in members if m["idea_id"] in ledger_by_id),
                            key=lambda m: (str(ledger_by_id[m["idea_id"]].get("entry_at") or ""), m["idea_id"]))
            if ranked:
                outcome_of[chain_id] = ledger_by_id[ranked[-1]["idea_id"]]
        group, kind, meaning = TAGS[tag]
        reasons = Counter(r["reason"] for r in mine if r["status"] == UNAVAILABLE)
        out.append({"tag": tag, "group": group, "kind": kind, "meaning": meaning, "meaning_short": MEANING_SHORT[tag],
                    "chains": {s: sum(v == s for v in status_of.values()) for s in (TAGGED, CLEAR, UNAVAILABLE)},
                    "alerts": {s: sum(r["status"] == s for r in mine) for s in (TAGGED, CLEAR, UNAVAILABLE)},
                    "unavailable_reasons": [{"reason": k, "n": v} for k, v in sorted(reasons.items(),
                                                                                      key=lambda kv: (-kv[1], kv[0]))],
                    "tagged": _outcome([outcome_of[c] for c, s in sorted(status_of.items()) if s == TAGGED
                                        and c in outcome_of], cfg),
                    "untagged": _outcome([outcome_of[c] for c, s in sorted(status_of.items()) if s == CLEAR
                                          and c in outcome_of], cfg)})
    return effects(out, cfg)


# Owner 5 Nov 2026 ("the trader can't tell if a flaw hurts"): per tag, does the flaw go with a lower target-1-first
# rate than the clear alerts? A pooled two-proportion test per tag (backtest.baseline.two_proportion_p), Holm across
# the tags that have enough decided outcomes on BOTH sides (validation.yaml reporting.min_n), alpha = 1 - ci_level.
# TOO_FEW when either side is below min_n: no difference is shown then. Association only, never the cause.
HURTS, HELPS, NO_CLEAR_EFFECT, TOO_FEW = "HURTS", "HELPS", "NO_CLEAR_EFFECT", "TOO_FEW"
EFFECT_BASIS = ("target 1 hit before the stop, share of decided paper outcomes (one per successor chain), flagged vs "
                "clear alerts; two-proportion test, Holm-adjusted across the {m} flaws with enough outcomes on both "
                "sides at alpha {alpha}")


def effects(tags: list[dict], cfg: dict | None) -> list[dict]:
    from backtest.baseline import holm, two_proportion_p
    from ideas.paper_scores import OK
    alpha = round(1.0 - float((cfg or {}).get("ci_level", 0.95)), 6)
    pvals = {t["tag"]: (two_proportion_p(t["tagged"]["hits"], t["tagged"]["n"], t["untagged"]["hits"], t["untagged"]["n"])
                        if t["tagged"]["status"] == OK and t["untagged"]["status"] == OK else None) for t in tags}
    tested = holm(pvals, alpha)
    basis = EFFECT_BASIS.format(m=len(tested), alpha=alpha)
    for t in tags:
        if t["tag"] not in tested:
            t["effect"] = {"verdict": TOO_FEW, "diff_pts": None, "p": None, "p_adjusted": None, "basis": basis}
            continue
        diff = round((t["tagged"]["hit_rate"] - t["untagged"]["hit_rate"]) * 100, 1)
        adjusted, rejected = tested[t["tag"]]
        verdict = (HURTS if diff < 0 else HELPS) if rejected and diff else NO_CLEAR_EFFECT
        t["effect"] = {"verdict": verdict, "diff_pts": diff, "p": pvals[t["tag"]], "p_adjusted": adjusted, "basis": basis}
    return tags


def board_view(ledger: PaperLedger, weeks: int = 1, cuts: dict | None = None, cfg: dict | None = None,
               feedback=None) -> dict:
    """GET body: the flaw board of the current tag version over the last ``weeks`` weeks of tagged sessions (anchored
    on the newest tagged session). Read only: never creates the ledger file or a table."""
    cuts = cuts or load_cuts()
    version = tag_version(cuts)
    if not ledger.exists():
        return _envelope(ledger, status="UNAVAILABLE", tag_version=version, reason="the paper ledger has not been built yet")
    with ledger.read() as conn:
        if not _table(conn, "alert_review_tags"):
            return _envelope(ledger, status="UNAVAILABLE", tag_version=version,
                             reason="no alert review stored yet (nightly batch job alert_review)")
        sessions = [r[0] for r in conn.execute("SELECT session FROM alert_review_runs WHERE tag_version=? "
                                               "ORDER BY session", (version,))]
        if not sessions:
            return _envelope(ledger, status="UNAVAILABLE", tag_version=version,
                             reason="no alert review stored for the current tag version yet")
        start = (date.fromisoformat(sessions[-1]) - timedelta(days=7 * max(1, int(weeks)) - 1)).isoformat()
        window = [s for s in sessions if s >= start]
        marks = ",".join("?" * len(window))
        tag_rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM alert_review_tags WHERE tag_version=? AND session IN ({marks}) ORDER BY session, idea_id, "
            f"tag", (version, *window))]
        ledger_by_id = {r["idea_id"]: dict(r) for r in conn.execute(
            f"SELECT * FROM paper_ledger WHERE provenance=? AND session IN ({marks})", (LIVE, *window))} \
            if _table(conn, "paper_ledger") else {}
        held_rows = ([dict(r) for r in conn.execute(f"SELECT * FROM paper_held_track WHERE session IN ({marks}) "
                                                    f"ORDER BY session, entry_at, idea_id", window)]
                     if _table(conn, "paper_held_track") else None)
    from ideas.paper_scores import _settings
    cfg = cfg or _settings()
    tags = board(tag_rows, ledger_by_id, cfg)
    return _envelope(ledger, status="OK", tag_version=version, weeks=int(weeks), sessions=window,
                     owner_feedback=owner_feedback(feedback, window),
                     ideas=len({r["idea_id"] for r in tag_rows}), chains=len({r["chain_id"] for r in tag_rows}),
                     min_n=int(cfg["min_n"]), min_n_source="config/validation.yaml reporting.min_n",
                     multiple_comparisons=MULTIPLE.format(m=len(tags)), cuts=cuts, tags=tags,
                     held_track=held_block(held_rows), your_takes=takes_block(list(ledger_by_id.values())))


def held_block(rows: list[dict] | None) -> dict:
    """T-1588: the held-idea counterfactual track of the board's sessions, per family x market type (held_track.score)."""
    from ideas import held_track
    if rows is None:
        return {"status": "UNAVAILABLE", "reason": "no held track stored yet (nightly batch job paper_ledger)"}
    return {"status": "OK", "label": "HELD (counterfactual) / PAPER", "note": held_track.NOTE,
            **held_track.score(rows, held_track.promotion_rule())}


def takes_block(rows: list[dict]) -> dict:
    """T-1587: how many of the board's entered ideas carry the owner's own take from a recorded idea-position link (the
    paper ledger's taken / take_basis), and the paper net of the taken ones. Counts only; a missing link is unknown."""
    if not rows or "taken" not in rows[0]:
        return {"status": "UNAVAILABLE", "reason": "the paper ledger rows carry no take yet (rebuilt by the next run)"}
    taken = [r for r in rows if r.get("taken") == 1]
    priced = [r for r in taken if _num(r.get("net_rupees_1_lot")) is not None]
    return {"status": "OK", "ideas": len(rows), "taken": len(taken),
            "skipped": sum(r.get("taken") == 0 for r in rows), "no_link": sum(r.get("taken") is None for r in rows),
            "by_basis": dict(sorted(Counter(r.get("take_basis") for r in taken).items(), key=lambda kv: str(kv[0]))),
            "taken_paper_net_rupees_1_lot": round(sum(float(r["net_rupees_1_lot"]) for r in priced), 2) if priced else None,
            "note": "Paper net at the card's entry, not your fills; your fills are in the Trade Tracker."}


def owner_feedback(feedback, sessions: list[str]) -> dict:
    """T-1594: the owner's own Day review marks over the board's sessions, per idea family (counts only). Evidence for
    the review beside the tags; it never changes a tag, an outcome or a rule."""
    if feedback is None or not sessions:
        return {"status": "UNAVAILABLE", "reason": "no Day review marks read", "reviewed": 0, "families": {}}
    from ideas import day_review
    rows = feedback.between(sessions[0], sessions[-1])
    return {"status": "OK", "reviewed": len(rows), "families": day_review.family_counts(rows),
            "basis": "your Day review marks (worked / did not work / right to skip, fixed tags), counts only"}


# -- the batch job ---------------------------------------------------------------------------------------------------
def _tracker_trades(url: str | None, session: str) -> tuple[list[dict] | None, str | None]:
    import asyncio
    from ideas.personal_summary_router import fetch_past_day
    body, reason = asyncio.run(fetch_past_day(url, session))
    if body is None:
        return None, reason
    items = body.get("items") if isinstance(body, dict) else None
    return ([i for i in items if isinstance(i, dict)], None) if isinstance(items, list) else \
        (None, "unexpected Trade Tracker response")


def run(store, ledger: PaperLedger, session: date, cuts: dict, minute_dir: Path, *, rows: list[dict] | None = None,
        trades: list[dict] | None = None, trades_reason: str | None = None, tape=None, tape_reason: str | None = None,
        allow_missing_bars: bool = False) -> dict:
    """Tag one session and store it. Returns {"deferred": bool, "reason", "summary", "rows"}."""
    iso = session.isoformat()
    if rows is None:
        rows = ledger_rows(ledger, iso)
        if rows is None:
            return {"deferred": True, "reason": f"the paper ledger has no run for {iso} yet (job paper_ledger)",
                    "summary": None, "rows": []}
    live = [r for r in rows if r.get("provenance") == LIVE]
    cache: dict[str, tuple[list | None, str | None]] = {}

    def bars_of(symbol):
        if symbol not in cache:
            minute = session_minute_bars(minute_dir, symbol, session) if symbol else None
            cache[symbol] = ((five_minute_bars(minute), None) if minute else
                             (None, f"the {iso} 1-minute bars of {symbol} are not archived (job minute_history)"))
        return cache[symbol]

    symbols = sorted({r.get("symbol") for r in live if r.get("symbol")})
    archived = [s for s in symbols if bars_of(s)[0] is not None]
    if live and not archived and not allow_missing_bars:
        return {"deferred": True, "reason": f"no underlying 1-minute bars archived for {iso} yet (job minute_history)",
                "summary": None, "rows": []}
    found = read_session(store, iso, [r["idea_id"] for r in live])
    tagged = tag_session(live, found, session, cuts, bars_of, trades, trades_reason, tape, tape_reason)
    inputs = {"ideas": len(live), "underlyings": len(symbols), "underlyings_archived": len(archived),
              "trades": None if trades is None else len(trades), "trades_reason": trades_reason,
              "tape": tape is not None, "tape_reason": tape_reason}
    summary = write_session(ledger, iso, tag_version(cuts), tagged, inputs)
    return {"deferred": False, "reason": None, "summary": summary, "rows": tagged}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="T-1343 nightly alert review: flaw tags per LIVE entered idea "
                                                 "(review labels only; never an order, never a rule change).")
    parser.add_argument("--session", required=True, help="IST session date YYYY-MM-DD")
    parser.add_argument("--db", default=None, help="trading database (default: ORCHESTRATOR_DB_PATH or "
                                                   "orchestrator/data/orchestrator.sqlite3)")
    parser.add_argument("--ledger", default=None, help="default: <db stem>-paper-ledger.sqlite3 next to --db")
    parser.add_argument("--minute-dir", default=None, help=f"archived bars root (default {MINUTE_DIR_ENV} or "
                                                           "replay_lab/data/minute_history)")
    parser.add_argument("--tapes", nargs="*", default=None, help="quote tape roots (default MIA_QUOTE_TAPE_DIR)")
    parser.add_argument("--tracker-url", default=None, help="Trade Tracker (default TRADE_TRACKER_URL or "
                                                            "http://127.0.0.1:8002)")
    parser.add_argument("--no-tracker", action="store_true", help="do not read the owner's trades (CHASED_FILL "
                                                                  "UNAVAILABLE)")
    parser.add_argument("--trades-file", default=None,
                        help="the owner's trades as a JSON list of Tracker trade items (instead of the Tracker read)")
    parser.add_argument("--from-outcomes", action="store_true",
                        help="tag from the session outcomes read model when the paper ledger has no run yet "
                             "(same rows the ledger would store; costs not modelled)")
    parser.add_argument("--allow-missing-bars", action="store_true",
                        help="tag although no underlying bars are archived (bar tags UNAVAILABLE) instead of deferring")
    parser.add_argument("--json", default=None, help="also write the tag rows to this JSON file")
    args = parser.parse_args(argv)
    session = date.fromisoformat(args.session)
    from ideas.config import trading_db_path
    db = Path(args.db) if args.db else trading_db_path()
    if not db.is_file():
        print(f"CONFIG: idea database not found: {db}", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    try:
        cuts = load_cuts()
    except (OSError, KeyError, ValueError) as exc:
        print(f"CONFIG: config/alert_review.yaml unreadable ({type(exc).__name__})", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    from ideas import paper_ledger, session_outcomes
    from ideas.ideas.store import IdeaStore
    store = IdeaStore(db, LIVE)   # read use only (never initialised here)
    ledger = PaperLedger(Path(args.ledger) if args.ledger else ledger_path(db))
    rows = ledger_rows(ledger, session.isoformat())
    if rows is None and args.from_outcomes:
        rows, _ = paper_ledger.build_rows(store, session, None, args.tapes)
    tape, basis = (session_outcomes.session_tape(session) if args.tapes is None
                   else session_outcomes.session_tape(session, args.tapes))
    if args.no_tracker:
        trades, trades_reason = None, "the owner's trades were not read (--no-tracker)"
    elif args.trades_file:
        trades, trades_reason = json.loads(Path(args.trades_file).read_text(encoding="utf-8")), None
    else:
        url = args.tracker_url or os.getenv("TRADE_TRACKER_URL", "http://127.0.0.1:8002").strip() or None
        trades, trades_reason = _tracker_trades(url, session.isoformat())
    minute_dir = Path(args.minute_dir or os.getenv(MINUTE_DIR_ENV, "").strip() or DEFAULT_MINUTE_DIR)
    result = run(store, ledger, session, cuts, minute_dir, rows=rows, trades=trades, trades_reason=trades_reason,
                 tape=tape, tape_reason=basis.get("reason"), allow_missing_bars=args.allow_missing_bars)
    if result["deferred"]:
        paper_ledger.report_job(0, 0, None, detail=f"alert review {session}: DEFERRED, {result['reason']}",
                                deferred=True)
        print(f"DEFERRED: {result['reason']}")
        return 0
    mine = result["summary"]
    detail = (f"alert review {mine['session']}: {mine['ideas']} ideas, {mine['rows']} tag rows ({mine['tagged']} "
              f"tagged, {mine['unavailable']} unavailable), version {mine['tag_version']}")
    paper_ledger.report_job(mine["rows"], mine["rows"], mine["ideas"] * len(TAG_ORDER), detail=detail)
    if args.json:
        Path(args.json).write_text(json.dumps(result["rows"], indent=1, sort_keys=True), encoding="utf-8")
    print(detail)
    return 0


if __name__ == "__main__":
    sys.exit(main())
